"""OpenAI OAuth Provider.

openai-oauth (https://github.com/EvanZhouDev/openai-oauth) 프록시를 통해
ChatGPT 계정 인증으로 OpenAI API를 무료로 사용.

사전 준비:
    1. npx @openai/codex login   ← ChatGPT 계정으로 OAuth 인증
    2. npx openai-oauth           ← 로컬 프록시 시작

프록시가 실행 중이면 자동으로 감지하여 OpenAI API 키 없이 사용할 수 있다.
OPENAI_API_KEY가 설정된 경우에도, 프록시가 살아있으면 이 프로바이더가
일반 OpenAI보다 우선 사용된다 (비용 절감).

포트 탐색:
    openai-oauth의 기본 포트는 10531이지만, 다른 프로그램이 점유하면
    자동으로 인접 포트(10532~10540)로 올려서 시작한다.
    이 프로바이더도 동일 범위를 스캔해서 프록시를 자동 발견한다.
    OPENAI_OAUTH_BASE_URL 환경변수를 설정하면 스캔 없이 고정 URL을 사용한다.
"""

import logging
import re
import threading
import time
from typing import Callable, Optional

from .. import oauth_quota
from .base import (
    DEFAULT_THINKING_BUDGET,
    TRUNCATED_MARK,
    LlmProviderError,
    LlmResponse,
    thinking_options,
)
from .openai_provider import OpenAiProvider

_logger = logging.getLogger(__name__)

# openai-oauth 기본 포트 및 스캔 범위
_DEFAULT_PORT = 10531
_PORT_SCAN_RANGE = range(10531, 10541)  # 10531~10540


class OAuthQuotaError(LlmProviderError):
    """OAuth 를 부르지 않았다(또는 한도 오류를 받았다) — 남은 사용량 때문이다.

    라우터는 이 오류를 보면 남은 순서에서 Claude 쪽(claude_cli·anthropic)을 앞으로 당긴다
    (2026-10-27 사용자 지시: 넘친 몫은 ollama 가 아니라 Claude 가 마무리).
    """


# 한도·로그인 오류 — 같은 요청을 되풀이해도 결과가 같으니 Claude 로 넘긴다(BRIEF 2026-10-27).
_LIMIT_STATUS = (401, 402, 403, 429)
_LIMIT_TEXT = re.compile(
    r"\b(401|402|403|429)\b|quota|usage[ _]limit|rate[ _]limit|out of credits|insufficient_quota",
    re.IGNORECASE,
)


def is_limit_error(exc: BaseException) -> bool:
    """프록시가 낸 오류가 한도·로그인 문제인가. 원인 사슬(__cause__)까지 본다."""
    seen = 0
    e: Optional[BaseException] = exc
    while e is not None and seen < 4:
        if getattr(e, "status_code", None) in _LIMIT_STATUS:
            return True
        if _LIMIT_TEXT.search(str(e)):
            return True
        e = e.__cause__ or e.__context__
        seen += 1
    return False


class OAuthQuotaGuard:
    """앱(서버 프로세스)용 OAuth 문지기 — 정본 QuotaGate(llm/oauth_quota.py)를 감싼다.

    QuotaGate 는 배치 한 번을 위한 것이라 한 번 멈추면 끝까지 멈춘다. 서버는 며칠 떠 있으므로
    여기서 두 가지를 더한다.
      - 시간 재조회: 호출 20회마다(QuotaGate) 외에 OK_TTL_SEC 가 지나도 다시 읽는다.
      - 막힘 풀기: 막힌 뒤 BLOCK_TTL_SEC 가 지나면 새로 읽어 본다(5시간 창이 리셋되면 다시 OAuth).

    캐시 시간의 근거(추정 — 호출당 소비 %는 아직 실측 없음):
      - 조회 한 번이 `codex app-server` 를 띄워 약 2～5초 걸린다(yoon 실측, BRIEF 2026-10-27).
        요청마다 읽으면 쪽마다 그만큼 늦어지고 자식 프로세스가 겹친다.
      - 같은 계정을 Codex CLI·yoon 배치도 쓴다. 우리 호출 수(20회)만으로는 남들이 쓴 양을 못 보므로
        시간으로도 묶는다. 5분이면 우리 쪽 20회 상한과 비슷한 주기이고, 예비 10%를 넘어설 만큼
        남들이 5분 안에 쓰는 일은 드물다고 본다(추정).
      - 막힌 동안 5분마다 한 번만 읽는다. 리셋 뒤 최대 5분 더 Claude 로 가는 것이 비용의 전부다.
    """

    OK_TTL_SEC = 300.0
    BLOCK_TTL_SEC = 300.0

    def __init__(
        self,
        reader: Optional[Callable[[], dict]] = None,
        reserve_pct: int = oauth_quota.RESERVE_PCT,
        every: int = oauth_quota.RECHECK_EVERY,
        clock: Callable[[], float] = time.monotonic,
    ):
        # reader 를 부를 때 고른다 — 시험이 모듈의 read_quota 를 갈아끼울 수 있게
        self._reader = reader
        self.reserve, self.every, self._clock = reserve_pct, every, clock
        self._gate: Optional[oauth_quota.QuotaGate] = None
        self._read_at = 0.0
        self._lock = threading.Lock()
        self.calls = 0  # 이 프로세스에서 OAuth 로 보낸 호출
        self.overflowed = 0  # 남은 사용량 때문에 Claude 로 넘긴 건

    def _timed_read(self) -> dict:
        self._read_at = self._clock()
        return (self._reader or oauth_quota.read_quota)()

    def _new_gate(self) -> oauth_quota.QuotaGate:
        self._gate = oauth_quota.QuotaGate(
            reserve_pct=self.reserve, every=self.every, reader=self._timed_read,
            say=lambda line: _logger.warning(line.strip()),
        )
        return self._gate

    def _reason(self, g: oauth_quota.QuotaGate) -> str:
        head = f"OAuth 남은 사용량: {g.stopped}"
        if g.last:
            head += " — " + oauth_quota.describe(g.last).split(": ", 1)[-1]
        return head + " — Claude 로 넘김"

    def check(self) -> Optional[str]:
        """None 이면 불러도 된다. 문자열이면 막힌 이유(폴백 알림에 그대로 싣는다)."""
        with self._lock:
            now = self._clock()
            g = self._gate
            if g is None or (g.stopped and now - self._read_at >= self.BLOCK_TTL_SEC):
                g = self._new_gate()
            elif not g.stopped and g.last is not None and now - self._read_at >= self.OK_TTL_SEC:
                g._since = g.every  # 다음 allow() 가 다시 읽게 한다
            if g.allow():
                return None
            self.overflowed += 1
            return self._reason(g)

    def note_call(self) -> None:
        with self._lock:
            self.calls += 1
            if self._gate is not None:
                self._gate.note_call()

    def block(self, why: str) -> str:
        """한도 오류를 받았다 — 다시 읽기 전까지(BLOCK_TTL_SEC) OAuth 를 부르지 않는다."""
        with self._lock:
            g = self._gate or self._new_gate()
            g.stopped = f"한도 오류({why})"
            self._read_at = self._clock()
            self.overflowed += 1
            return self._reason(g)

    def status_line(self) -> str:
        """화면·로그용 한 줄 — 새로 읽지 않는다."""
        g = self._gate
        head = (
            oauth_quota.describe(g.last) if g and g.last else "OAuth 남은 사용량: 아직 조회 안 함"
        )
        if g and g.stopped:
            head += f" · 멈춤: {g.stopped}"
        return f"{head} · OAuth {self.calls}회 · Claude {self.overflowed}건"


_DEFAULT_GUARD: Optional[OAuthQuotaGuard] = None
_DEFAULT_GUARD_LOCK = threading.Lock()


def default_quota_guard() -> OAuthQuotaGuard:
    """프로세스 하나에 문지기 하나 — 라우터를 여러 개 만들어도 같은 캐시를 쓴다."""
    global _DEFAULT_GUARD
    with _DEFAULT_GUARD_LOCK:
        if _DEFAULT_GUARD is None:
            _DEFAULT_GUARD = OAuthQuotaGuard()
        return _DEFAULT_GUARD


class OpenAiOAuthProvider(OpenAiProvider):
    """openai-oauth 프록시를 통한 OpenAI API 호출.

    OpenAiProvider를 상속하여 클라이언트 생성과 가용성 체크만 오버라이드.
    호출 로직(call, call_stream, call_with_image)은 부모 클래스 것을 그대로 사용.
    """

    provider_id = "openai_oauth"
    display_name = "OpenAI (OAuth)"
    supports_image = True
    # ChatGPT 구독 한도를 쓴다. 종량 과금이 아니므로 금액은 0으로 기록되지만
    # 한도는 소모된다 — 남은 한도는 OpenAI 쪽에서 확인해야 한다.
    billing_model = "subscription"
    # 기본 모델(D-143, 2026-10-18). v1.4.3까지는 4월에 넣은 gpt-5.4-mini였는데, 지금 프록시
    # 목록(/v1/models)에 없어 자동 모드의 2순위가 늘 500으로 실패했다. .env `OPENAI_OAUTH_MODEL`
    # (설정 화면에서도 고른다)이 이긴다 — default_model().
    DEFAULT_MODEL = "gpt-6.1-sol"
    # 호출자가 사고를 정하지 않았을 때 보낼 추론 강도(사용자 결정 2026-10-18).
    # .env `OPENAI_OAUTH_EFFORT`
    DEFAULT_EFFORT = "medium"
    EFFORTS = ("minimal", "low", "medium", "high", "xhigh")

    # API 키가 아니라 ChatGPT 계정으로 로그인한다. 프록시가 브라우저를 열어
    # 인증을 받으므로 앱이 대신할 수 없다.
    setup_kind = "cli_signin"
    setup_steps = (
        "npx -y openai-oauth   (Windows에서는 start_server.bat가 자동 기동)",
        "브라우저가 열리면 ChatGPT 계정으로 로그인",
    )
    # 설정 화면 칸(base.connection_info) — 부모(OpenAI 키)의 값을 덮는다: 키 없음, 기본 모델은 .env
    KEY_ID = None
    KEY_REQUIRED = False
    KEY_PLACEHOLDER = ""
    HELP_URL = None
    MODEL_FIELD = "openai_oauth_model"

    # is_available()에서 발견한 프록시 URL을 캐싱.
    # 매 호출마다 포트 스캔을 반복하지 않기 위함.
    _discovered_url: Optional[str] = None

    # 프록시에서 발견된 모델 목록을 캐싱 (list_models 용)
    _discovered_models: Optional[list[dict]] = None

    # 《없더라》를 기억해 두는 시각. 화면을 열 때마다 2.4초를 다시 내지 않기 위함.
    # 짧게 잡아 프록시를 나중에 띄웠을 때 오래 기다리지 않게 한다.
    _miss_until: float = 0.0
    MISS_TTL_SEC = 30.0

    # 남은 사용량 문지기(2026-10-27). None 이면 프로세스 공용(default_quota_guard).
    # 시험이 갈아끼운다.
    quota_guard: Optional[OAuthQuotaGuard] = None

    def _quota(self) -> OAuthQuotaGuard:
        return self.quota_guard or default_quota_guard()

    async def _quota_gate(self) -> None:
        """부르기 직전 — 남은 사용량을 보고, 막혔으면 프록시를 부르지 않고 OAuthQuotaError.

        조회는 `codex app-server` 자식 프로세스라 막히는 호출이다 — 스레드로 돌려
        이벤트 루프를 잡지 않는다.
        """
        import asyncio

        guard = self._quota()
        reason = await asyncio.to_thread(guard.check)
        if reason:
            raise OAuthQuotaError(reason)
        guard.note_call()

    def _limit_to_quota(self, exc: Exception) -> Exception:
        """한도·로그인 오류면 문지기를 막고 OAuthQuotaError 로 바꾼다. 아니면 그대로."""
        if isinstance(exc, OAuthQuotaError) or not is_limit_error(exc):
            return exc
        why = " ".join(str(exc).split())[:80] or type(exc).__name__
        return OAuthQuotaError(self._quota().block(why))

    async def call(self, prompt, **kwargs) -> LlmResponse:
        self._deny_remote()  # 원격 요청이면 이 PC의 구독 로그인을 쓰지 않는다
        await self._quota_gate()
        try:
            return await super().call(prompt, **kwargs)
        except Exception as e:  # noqa: BLE001 — 한도 오류만 바꾸고 나머지는 그대로 올린다
            err = self._limit_to_quota(e)
            if err is e:
                raise
            raise err from e

    async def call_stream(self, prompt, **kwargs) -> LlmResponse:
        self._deny_remote()  # 원격 요청이면 이 PC의 구독 로그인을 쓰지 않는다
        await self._quota_gate()
        try:
            return await super().call_stream(prompt, **kwargs)
        except Exception as e:  # noqa: BLE001
            err = self._limit_to_quota(e)
            if err is e:
                raise
            raise err from e

    def default_model(self) -> str:
        """모델을 지정하지 않은 호출이 쓸 모델 — .env `OPENAI_OAUTH_MODEL`, 없으면 DEFAULT_MODEL."""
        return (self.config.get("openai_oauth_model") or "").strip() or self.DEFAULT_MODEL

    def reasoning_effort(self, think) -> str:
        """보낼 추론 강도.

        입력: think — None(호출자가 정하지 않음)·True·False·문자열("high" 등).
        출력: "low"·"medium" 같은 강도.
          - None·True → 설정값(.env `OPENAI_OAUTH_EFFORT`, 없으면 medium). 사용자가 정한 기본이다
          - False     → "low". 사고 끔(D-074, OCR 기본)은 그대로 둔다
          - 문자열    → 그대로
        """
        if isinstance(think, str) and think:
            return think
        if think is False:
            return "low"
        configured = (self.config.get("openai_oauth_effort") or "").strip().lower()
        return configured if configured in self.EFFORTS else self.DEFAULT_EFFORT

    def _text_reasoning_kwargs(self, model: str, kwargs: dict) -> dict:
        """텍스트 호출에도 추론 강도를 보낸다 — 전에는 비전만 보냈다(D-143)."""
        if not self._is_reasoning_model(model):
            return {}
        return {"reasoning_effort": self.reasoning_effort(kwargs.get("think"))}

    def _reasoning_extra_tokens(self, model: str, kwargs: dict) -> int:
        """추론 토큰 몫(D-083). 추론 토큰도 같은 상한에서 빠지므로, medium 이상을 보내면서
        상한을 그대로 두면 긴 JSON 답이 잘린다. 호출자가 준 사고 예산이 있으면 그것, 없으면 기본값.
        """
        if not self._is_reasoning_model(model):
            return 0
        if self.reasoning_effort(kwargs.get("think")) in ("minimal", "low"):
            return 0
        # think를 비워 둔 호출은 thinking_options가 0을 돌려주므로, 준 예산을 직접 읽는다
        # (thinking_budget=128을 주고도 4,096이 더해지던 것 — D-143 릴리스 리뷰).
        try:
            given = int(kwargs.get("thinking_budget") or 0)
        except (TypeError, ValueError):
            given = 0
        return given if given > 0 else (thinking_options(kwargs)[1] or DEFAULT_THINKING_BUDGET)

    async def _check_default_model(self, model: str) -> None:
        """기본 모델이 프록시 목록(/v1/models)에 있는지 본다 — 없으면 부르지 않는다(D-143).

        왜: 목록에 없는 모델을 부르면 프록시가 메시지 없는 500을 낸다(gpt-5.4-mini, 2026-10-18).
        그 500은 원인을 알려 주지 않고 한도만 쓴다. 목록을 못 받았으면(None) 막지 않는다 —
        받았는데 비어 있는 것([])은 《없다》로 본다.
        """
        if self._discovered_models is None:
            await self.is_available()
        if self._discovered_models is None:
            return
        ids = {m.get("id") for m in self._discovered_models}
        if model not in ids:
            listed = ", ".join(sorted(i for i in ids if i and not i.startswith("gpt-image")))
            raise LlmProviderError(
                f"ChatGPT 계정 기본 모델 {model}이(가) 프록시 목록에 없습니다 — 부르지 않았습니다. "
                f"프록시가 내는 모델: {listed}. 설정 「LLM 연결」의 OpenAI(OAuth) 칸에서 "
                "기본 모델을 고르거나 서고 .env에 OPENAI_OAUTH_MODEL=<모델 이름>을 적으세요."
            )

    def _get_base_url(self) -> str:
        """프록시 URL 조회.

        우선순위:
            1. 환경변수 OPENAI_OAUTH_BASE_URL (고정)
            2. is_available()에서 자동 발견한 URL (캐시)
            3. 기본 포트 10531
        원격 요청이면 주소를 주지 않는다 — 모든 프록시 호출이 이 주소를 거치는 마지막 그물.
        """
        self._deny_remote()
        explicit = self.config.get("OPENAI_OAUTH_BASE_URL")
        if explicit:
            return explicit
        if self._discovered_url:
            return self._discovered_url
        return f"http://127.0.0.1:{_DEFAULT_PORT}/v1"

    async def _probe_port(self, port: int) -> Optional[list[dict]]:
        """특정 포트에 openai-oauth 프록시가 있는지 HTTP로 확인.

        반환: 성공 시 모델 리스트 [{id, ...}, ...], 실패 시 None.
        """
        try:
            import httpx

            url = f"http://127.0.0.1:{port}/v1/models"
            # 0.7초: 프록시는 로컬이라 있으면 수십 ms 안에 답한다. 2초로 두면 다른 프로그램이
            # 잡고 답하지 않는 포트(AnySign4PC의 10531)마다 2초씩 설정 화면이 멈춘다
            # (2026-09-05 실측).
            async with httpx.AsyncClient(timeout=0.7, trust_env=False) as client:
                resp = await client.get(
                    url,
                    headers={"Authorization": "Bearer oauth-proxy"},
                )
                if resp.status_code != 200:
                    return None
                # OpenAI 호환 프록시는 {"object": "list", "data": [...]} 형태
                data = resp.json()
                if isinstance(data, dict) and "data" in data:
                    return data["data"]
                return None
        except Exception:
            return None

    async def is_available(self) -> bool:
        """openai-oauth 프록시가 실행 중인지 확인.

        OPENAI_OAUTH_BASE_URL이 설정되어 있으면 해당 URL만 확인.
        아니면 10531~10540 범위를 스캔하여 프록시를 자동 발견한다.
        openai-oauth는 기본 포트가 점유되어 있으면 다음 포트로 올리므로
        이 범위를 확인해야 안정적으로 연결할 수 있다.
        원격 요청이면 확인하지 않고 False다(llm/credentials.py).
        """
        from llm import credentials

        if credentials.subscription_blocked_reason(self.provider_id):
            return False
        explicit = self.config.get("OPENAI_OAUTH_BASE_URL")
        if explicit:
            # 고정 URL이면 해당 URL만 확인
            try:
                from urllib.parse import urlparse

                port = urlparse(explicit).port or _DEFAULT_PORT
                models = await self._probe_port(port)
                if models is not None:
                    self._discovered_url = explicit
                    self._discovered_models = models
                    return True
            except Exception:
                pass
            self._discovered_url = None
            self._discovered_models = None
            return False

        # 포트 스캔: 캐시된 포트 먼저 시도 후, 나머지 스캔
        if self._discovered_url:
            try:
                from urllib.parse import urlparse

                cached_port = urlparse(self._discovered_url).port
                if cached_port:
                    models = await self._probe_port(cached_port)
                    if models is not None:
                        self._discovered_models = models
                        return True
            except Exception:
                pass

        # 못 찾은 결과를 잠깐 기억한다.
        #
        # 왜: 프록시가 안 떠 있으면 10개 포트가 모두 타임아웃해 **2.4초**가
        # 걸린다(동시 실행으로 20초에서 줄인 값이다). 그런데 이 확인은
        # /api/llm/status·/api/llm/models가 부르고, 그 둘은 화면을 열 때마다
        # 불린다. 프록시가 그 사이에 뜨는 일은 드무니 짧게 기억한다.
        import time as _time

        now = _time.monotonic()
        if self._miss_until and now < self._miss_until:
            return False

        # 전체 범위 스캔 — 10개 포트를 **동시에** 훑는다.
        #
        # 왜 직렬로 하면 안 되는가: 프록시가 안 떠 있으면 포트마다 2초씩
        # 기다려 총 20초가 걸린다. 그동안 설정 화면은 《로딩 중》에 멈춰 있고,
        # 이 프로바이더 하나 때문에 나머지 넷의 상태도 못 본다.
        # 실측(2026-07-26): 직렬 20.2초 → 동시 2초 남짓.
        import asyncio

        ports = list(_PORT_SCAN_RANGE)
        results = await asyncio.gather(
            *(self._probe_port(p) for p in ports), return_exceptions=True
        )
        for port, models in zip(ports, results):
            # 낮은 포트를 우선한다 — openai-oauth가 기본 포트부터 올리므로
            # 여러 개가 떠 있으면 먼저 뜬 것이 정본일 가능성이 높다.
            if isinstance(models, list):
                self._discovered_url = f"http://127.0.0.1:{port}/v1"
                self._discovered_models = models
                _logger.info(f"openai-oauth 프록시 발견: port {port}")
                return True

        self._discovered_url = None
        self._discovered_models = None
        self._miss_until = now + self.MISS_TTL_SEC
        return False

    async def list_models(self) -> list[dict]:
        """프록시에서 제공하는 모델 목록 반환.

        is_available()에서 캐싱된 목록을 사용한다.
        캐시가 없으면 다시 프록시에 질의한다.
        """
        self._deny_remote()  # 원격 요청이면 이 PC의 구독 로그인을 쓰지 않는다
        if not self._discovered_models:
            await self.is_available()  # 캐시 없으면 다시 확인
        # 이미지 생성 전용(gpt-image-*)은 대화·비전 호출이 안 되므로 뺀다.
        return [
            {
                "name": m.get("id", "unknown"),
                "vision": True,  # ChatGPT 모델은 대부분 비전 지원
                "cost": "free",
            }
            for m in (self._discovered_models or [])
            if "image" not in str(m.get("id", ""))
        ]

    async def call_with_image(self, prompt, image, **kwargs) -> LlmResponse:
        """남은 사용량을 먼저 보고 _call_with_image_now 를 부른다(2026-10-27)."""
        self._deny_remote()  # 원격 요청이면 이 PC의 구독 로그인을 쓰지 않는다
        await self._quota_gate()
        try:
            return await self._call_with_image_now(prompt, image, **kwargs)
        except Exception as e:  # noqa: BLE001
            err = self._limit_to_quota(e)
            if err is e:
                raise
            raise err from e

    async def _call_with_image_now(
        self,
        prompt,
        image,
        *,
        image_mime="image/png",
        system=None,
        response_format="text",
        model=None,
        max_tokens=4096,
        **kwargs,
    ) -> LlmResponse:
        """ChatGPT 계정(프록시)으로 이미지 분석 — **Responses API**로 보낸다.

        왜 chat.completions가 아닌가: openai-oauth 프록시는 chat.completions의 data: URL 이미지를
        《URL scheme must be http or https, got data:》(500)로 거부한다. 같은 이미지를
        Responses API의 input_image로 보내면 받는다(2026-09-06 실측). 이 경로가 막혀 있어
        《gpt는 OAuth로》 쓰는 사용자는 LLM OCR이 전부 실패했다.
        """
        import base64 as _b64
        import time as _time

        selected_model = model or self.default_model()
        if not model:
            await self._check_default_model(selected_model)
        client = self._create_client()
        data_uri = f"data:{image_mime};base64,{_b64.b64encode(image).decode('ascii')}"

        think, thinking_budget = thinking_options(kwargs)
        # 호출자가 사고를 정하지 않아도 medium을 보내므로(D-143) 추론 몫을 상한에 더한다
        thinking_budget = max(thinking_budget, self._reasoning_extra_tokens(selected_model, kwargs))
        req = {
            "model": selected_model,
            "input": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_image", "image_url": data_uri},
                        {"type": "input_text", "text": prompt},
                    ],
                }
            ],
            "max_output_tokens": max_tokens + thinking_budget,
        }
        if system:
            req["instructions"] = system
        if response_format == "json":
            req["text"] = {"format": {"type": "json_object"}}
        if self._is_reasoning_model(selected_model):
            # 호출자가 정하지 않았으면(None) 설정 강도 — 전에는 None도 "low"였다(D-143)
            req["reasoning"] = {"effort": self.reasoning_effort(think)}

        t0 = _time.monotonic()
        try:
            response = await client.responses.create(**req)
        except Exception as e:
            msg = str(e)
            # 이 프록시 판이 모르는 인자는 빼고 한 번 더 — 형식 강제·추론 옵션은 없어도 돈다.
            # 단, 《인자를 거부한》 오류(400)일 때만이다. 로그인 만료(401)·한도(429)·연결 실패에
            # 같은 요청을 되풀이하면 한도만 축나고 결과는 같다(Codex 지적 2026-09-06).
            if ("text" in req or "reasoning" in req) and self._is_param_rejection(e):
                req.pop("text", None)
                req.pop("reasoning", None)
                try:
                    response = await client.responses.create(**req)
                except Exception as e2:  # noqa: BLE001
                    raise LlmProviderError(
                        f"OpenAI(OAuth) vision 호출 실패: {str(e2)[:200]}"
                    ) from e2
            else:
                raise LlmProviderError(f"OpenAI(OAuth) vision 호출 실패: {msg[:200]}") from e
        elapsed = _time.monotonic() - t0

        text = (getattr(response, "output_text", None) or "").strip()
        status = str(getattr(response, "status", "") or "")
        incomplete = getattr(response, "incomplete_details", None)
        reason = str(getattr(incomplete, "reason", "") or "") if incomplete else ""
        if response_format == "json" and (status == "incomplete" or reason == "max_output_tokens"):
            raise LlmProviderError(
                f"OpenAI(OAuth) vision JSON output {TRUNCATED_MARK} (reason={reason or status}, "
                f"max_tokens={max_tokens}, thinking_budget={thinking_budget})"
            )
        if response_format == "json" and not text:
            raise LlmProviderError(f"OpenAI(OAuth) vision empty JSON output (status={status})")
        usage = getattr(response, "usage", None)
        tokens_in = getattr(usage, "input_tokens", None) if usage else None
        tokens_out = getattr(usage, "output_tokens", None) if usage else None
        return LlmResponse(
            text=text,
            provider=self.provider_id,
            model=getattr(response, "model", None) or selected_model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=0.0,  # 구독 한도 — 금액은 0이지만 한도를 쓴다
            elapsed_sec=round(elapsed, 2),
            raw={"id": getattr(response, "id", None), "status": status},
        )

    @staticmethod
    def _is_param_rejection(exc: Exception) -> bool:
        """프록시가 《모르는 인자》라고 거부한 오류인가 — 그때만 인자를 빼고 다시 부른다.

        입력: 예외. 출력: 400 계열이거나 문구가 인자 거부를 말하면 True.
        401(로그인)·403·429(한도)·5xx·연결 오류는 False — 다시 보내도 같다.
        """
        status = getattr(exc, "status_code", None)
        if status in (401, 403, 429) or (isinstance(status, int) and status >= 500):
            return False
        if status == 400:
            return True
        msg = str(exc).lower()
        marks = (
            "unknown parameter", "unsupported", "unrecognized", "invalid_request", "not supported",
        )
        return any(k in msg for k in marks)

    def _create_client(self):
        """openai-oauth 프록시를 가리키는 AsyncOpenAI 클라이언트 생성.

        프록시는 인증을 자체 처리하므로 API 키가 불필요하다.
        OpenAI SDK가 api_key 필수이므로 더미 값을 넣는다.
        """
        import openai

        return openai.AsyncOpenAI(
            api_key="oauth-proxy",  # 프록시가 인증 처리, 더미 값
            base_url=self._get_base_url(),
        )

    def _estimate_cost(
        self, model: str, tokens_in: Optional[int], tokens_out: Optional[int]
    ) -> float:
        """OAuth 프록시는 ChatGPT 계정 크레딧을 사용하므로 API 비용은 0."""
        return 0.0

"""LLM Router — 다단 폴백 + 모델 선택 + 비교.

모든 LLM 호출의 단일 진입점.
provider를 직접 호출하지 말고, 항상 이 Router를 통해 호출한다.

사용법:
    from src.llm.config import LlmConfig
    from src.llm.router import LlmRouter

    config = LlmConfig(library_root=Path("./test_library"))
    router = LlmRouter(config)

    # 자동 폴백
    response = await router.call("이 문장을 번역해줘")

    # 특정 모델 지정
    response = await router.call(
        "번역해줘",
        force_provider="ollama",
        force_model="glm-5:cloud"
    )

    # 비교
    results = await router.compare(
        "번역해줘",
        targets=["ollama", ("gemini", "gemini-2.5-flash")]
    )
"""

import asyncio
import logging
import shutil
import time
from typing import Optional

from . import credentials, fallback_notice
from .config import LlmConfig
from .providers.anthropic_provider import AnthropicProvider
from .providers.base import (
    TRUNCATED_MARK,
    BaseLlmProvider,
    LlmProviderError,
    LlmResponse,
    LlmUnavailableError,
)
from .providers.claude_cli_provider import ClaudeCliProvider
from .providers.gemini_provider import GeminiProvider
from .providers.ollama import OllamaProvider
from .providers.openai_compat_provider import COMPAT_IDS, make_compat_providers
from .providers.openai_oauth_provider import OAuthQuotaError, OpenAiOAuthProvider
from .providers.openai_provider import OpenAiProvider
from .usage_tracker import UsageTracker

_logger = logging.getLogger(__name__)

# OAuth 넘침분을 맡는 Claude 쪽 공급자 — 이 순서로 앞으로 당긴다(2026-10-27 사용자 지시).
CLAUDE_OVERFLOW_IDS = ("claude_cli", "anthropic")

# LLM_AUTO_ORDER가 없을 때 「자동」에 넣지 않는 공급자 — 고를 때(force_provider)만 쓴다.
# 값이 없을 때 자동 순서가 예전 여섯과 완전히 같아야 하기 때문이다(새 공급자를 더해도 사용자
# 모르게 자동 경로·과금이 바뀌지 않게).
NOT_AUTO_BY_DEFAULT = frozenset(COMPAT_IDS)

# LLM_AUTO_ORDER의 모르는 id — 프로세스에서 한 번만 경고한다(라우터는 설정 저장마다 새로 만든다)
_WARNED_UNKNOWN_AUTO_IDS: set[str] = set()


def provider_group(provider) -> str:
    """화면 묶음(vendor·relay·local·signin). group()이 없는 가짜 공급자(시험)는 vendor."""
    try:
        g = provider.group()
    except Exception:  # noqa: BLE001 — 칸 하나 때문에 목록이 죽으면 안 된다
        return "vendor"
    return g if g in ("vendor", "relay", "local", "signin") else "vendor"


def _codex_installed() -> bool:
    """codex CLI 가 PATH 에 있는가 — oauth_quota._codex_cmd 와 같은 판정."""
    return bool(shutil.which("codex") or shutil.which("codex.cmd"))


class ProviderQueue:
    """자동 모드의 시도 순서. OAuth 가 남은 사용량 때문에 막히면(OAuthQuotaError) 남은 순서에서
    Claude 쪽(claude_cli → anthropic)을 맨 앞으로 당긴다.

    왜: 사용자 지시(2026-10-27) — 「남은 사용량이 감당 못할 거 같으면 자동으로 네가
    마저 처리하도록」.
    OAuth 다음 순위(Gemini·OpenAI)나 Ollama 로 넘기지 않는다. 1순위 Ollama 는 그대로다 — OAuth 를
    부르려던 지점만 바뀐다. OVERFLOW_ONLY 공급자(claude_cli)는 넘침이 있을 때만 시도한다.

    사용:
        q = ProviderQueue(zip(providers, avail_results))
        for provider in q:
            try: ...
            except Exception as e:
                q.failed(e)
    """

    def __init__(self, pairs):
        self._q = list(pairs)
        self.overflow: Optional[str] = None  # 넘침 사유(OAuth 남은 사용량 …)

    def __iter__(self):
        while self._q:
            provider, ok = self._q.pop(0)
            if ok is not True:
                # Codex 가 없는 PC(배포판)는 OAuth 를 쓸 수 없다 — 그 자리에서 Claude 쪽을 당긴다
                # (2026-10-27 사용자 결정 「코덱스 없으면 클로드로 넘기도록 해」). Codex 는 있는데
                # 프록시만 안 뜬 PC 는 OAuth 를 쓸 수 있는 PC 라 평소 순서를 둔다.
                if provider.provider_id == "openai_oauth" and not _codex_installed():
                    self.failed(OAuthQuotaError(
                        "Codex CLI 가 없어 OpenAI(OAuth)를 쓸 수 없음 — Claude 로 넘김"
                    ))
                continue
            if getattr(provider, "OVERFLOW_ONLY", False) and not self.overflow:
                continue
            yield provider

    def failed(self, err: BaseException) -> None:
        if self.overflow is None and isinstance(err, OAuthQuotaError):
            self.overflow = str(err)
            rank = {pid: i for i, pid in enumerate(CLAUDE_OVERFLOW_IDS)}
            claude = sorted(
                (x for x in self._q if x[0].provider_id in rank),
                key=lambda x: rank[x[0].provider_id],
            )
            rest = [x for x in self._q if x[0].provider_id not in rank]
            self._q = claude + rest
            _logger.warning("%s", self.overflow)


class LlmRouter:
    """LLM 호출 단일 진입점."""

    # is_available() 캐시 TTL (초).
    # Ollama(HTTP 3s) 같은 느린 체크를
    # 매 호출마다 반복하지 않기 위해 캐시한다.
    _AVAIL_TTL_OK = 120  # 사용 가능 → 2분간 재확인 안 함
    _AVAIL_TTL_FAIL = 30  # 사용 불가 → 30초간 재확인 안 함

    def __init__(self, config: Optional[LlmConfig] = None):
        self.config = config or LlmConfig()
        self.usage_tracker = UsageTracker(self.config)

        # 등록한 공급자 전부 — 앞 여섯의 순서가 곧 「자동」의 기본 순서다
        # (로컬·구독 → 저렴 → 중간 → 최후). 구독(OAuth)은 《무료》가 아니라 한도가 있다(D-056)
        self._registered: list[BaseLlmProvider] = [
            # 1순위: 로컬 무료·클라우드 구독 한도 (텍스트 kimi-k3:cloud, D-143)
            OllamaProvider(self.config),
            OpenAiOAuthProvider(self.config),  # 2순위: 구독 한도 (ChatGPT OAuth 프록시)
            # OAuth 넘침분 전용(2026-10-27) — 남은 사용량이 예비분 이하·조회 실패·한도 오류일 때만.
            # 평소 순서에서는 건너뛴다(ProviderQueue·OVERFLOW_ONLY). 자동 순서를 바꿔도 같다
            ClaudeCliProvider(self.config),
            GeminiProvider(self.config),  # 3순위: 저렴 (비전 포함)
            OpenAiProvider(self.config),  # 4순위: 중간 (비전 포함)
            AnthropicProvider(self.config),  # 5순위: 최후 폴백
            # OpenAI 호환(openrouter·lmstudio·openai_compat) — LLM_AUTO_ORDER에 넣었을 때만 자동
            *make_compat_providers(self.config),
        ]
        # 「자동」에 쓰는 공급자(순서 그대로). 자동 경로(call·call_stream·call_with_image·compare·
        # _state의 JSON 자동 모드)는 모두 self.providers를 돈다 — 그래서 이 목록이 곧 자동 순서다.
        self._providers: list[BaseLlmProvider] = self._resolve_auto_order(self._registered)
        self._providers_overridden = False

        # is_available() 캐시: {provider_id: (결과, 타임스탬프)}
        self._avail_cache: dict[str, tuple[bool, float]] = {}

    # ── 「자동」 순서 ──

    @property
    def providers(self) -> list[BaseLlmProvider]:
        """「자동」에 쓰는 공급자 목록(시도 순서)."""
        return self._providers

    @providers.setter
    def providers(self, value) -> None:
        # 시험·도구가 목록을 갈아 끼우면 그것이 전부다 — 화면 목록(all_providers)에도 등록분을
        # 덧붙이지 않는다(가짜 공급자 시험이 진짜 공급자에 접속하지 않게).
        self._providers = list(value) if value is not None else []
        self._providers_overridden = True

    def _resolve_auto_order(self, registered: list[BaseLlmProvider]) -> list[BaseLlmProvider]:
        """설정 `LLM_AUTO_ORDER`(쉼표로 나눈 id)를 읽어 자동 순서를 정한다.

        입력: 등록한 공급자 전부. 출력: 자동에 쓸 공급자(그 순서).
          - 값이 없으면 등록 순서에서 NOT_AUTO_BY_DEFAULT(새 셋)만 뺀 것 — 예전 여섯과 같다.
          - 값이 있으면 그 순서대로, 거기 있는 것만. 모르는 id는 무시하고 한 번만 경고한다.
          - 아는 id가 하나도 없으면 기본 순서로 돌아간다(경고) — 자동이 통째로 비면 모든 자동
            호출이 《사용 가능한 provider 없음》으로 죽는다.
        서고 .env에 저장되고, 설정 저장(POST /api/settings/llm-keys)이 라우터를 다시 만든다.
        """
        default = [p for p in registered if p.provider_id not in NOT_AUTO_BY_DEFAULT]
        raw = (self.config.get("llm_auto_order") or "").strip()
        if not raw:
            return default
        by_id = {p.provider_id: p for p in registered}
        ids = list(dict.fromkeys(s.strip() for s in raw.split(",") if s.strip()))
        unknown = [i for i in ids if i not in by_id and i not in _WARNED_UNKNOWN_AUTO_IDS]
        if unknown:
            _WARNED_UNKNOWN_AUTO_IDS.update(unknown)
            _logger.warning(
                "LLM_AUTO_ORDER의 모르는 프로바이더를 무시합니다: %s (아는 것: %s)",
                ", ".join(unknown[:10]),
                ", ".join(by_id),
            )
        chosen = [by_id[i] for i in ids if i in by_id]
        if not chosen:
            _logger.warning(
                "LLM_AUTO_ORDER에 아는 프로바이더가 없어 기본 순서를 씁니다: %s", raw[:200]
            )
            return default
        return chosen

    def all_providers(self) -> list[BaseLlmProvider]:
        """화면 목록용 — 자동 순서의 것 먼저(그 순서), 그다음 자동에 없는 등록분(등록 순서).

        왜 자동 순서가 먼저인가: 설정 화면은 《위에서부터 시도합니다》라고 보여 준다.
        providers를 갈아 끼웠으면(시험) 그 목록만 돌려준다.
        """
        if self._providers_overridden:
            return list(self._providers)
        seen = {p.provider_id for p in self._providers}
        return list(self._providers) + [p for p in self._registered if p.provider_id not in seen]

    def in_auto(self, provider_id: str) -> bool:
        """그 공급자가 「자동」 순서에 들어 있는가."""
        return any(p.provider_id == provider_id for p in self._providers)

    async def is_available_cached(self, provider: BaseLlmProvider) -> bool:
        """is_available() 결과를 캐싱하여 반환.

        왜 캐싱하는가:
            Ollama는 HTTP(3초) 체크가 필요하다.
            자동 폴백에서 매번 순차 호출하면 사용 불가 프로바이더마다 수 초 낭비.
            짧은 TTL로 캐싱하면 첫 호출 후 거의 즉시 건너뛸 수 있다.
        """
        pid = provider.provider_id
        # 요청 키로 판정한 가용성(또는 원격 요청의 가용성)은 공용 캐시에 넣지도, 거기서 읽지도
        # 않는다 — 넣으면 키를 보낸 요청의 《openai 사용 가능》이 2분 동안 서버 키 없는 요청에
        # 돌아가고, 읽으면 원격 요청이 서버 키로 낸 판정을 받는다. 키 유무 확인은 싸다
        # (느린 것은 구독형의 HTTP 확인인데, 원격이면 구독형은 확인 없이 False다).
        if credentials.request_scoped():
            try:
                return bool(await provider.is_available())
            except Exception:
                return False
        cached = self._avail_cache.get(pid)
        if cached:
            ok, ts = cached
            ttl = self._AVAIL_TTL_OK if ok else self._AVAIL_TTL_FAIL
            if time.monotonic() - ts < ttl:
                return ok

        try:
            ok = await provider.is_available()
        except Exception:
            ok = False
        self._avail_cache[pid] = (ok, time.monotonic())
        return ok

    def invalidate_cache(self, provider_id: Optional[str] = None):
        """가용성 캐시를 무효화한다. 설정 변경 시 호출."""
        if provider_id:
            self._avail_cache.pop(provider_id, None)
        else:
            self._avail_cache.clear()

    @staticmethod
    def _intended_model(provider: BaseLlmProvider, purpose: str, vision: bool) -> Optional[str]:
        """자동 모드에서 그 공급자가 부르려던 모델 — 실패 꼬리표에 적는다. 모르면 None."""
        try:
            if vision:
                return None  # 비전 모델은 호출 안에서 고른다(Ollama _pick_vision_model)
            if hasattr(provider, "default_text_model"):
                return provider.default_text_model(purpose)
            if hasattr(provider, "default_model"):
                return provider.default_model()
        except Exception:  # noqa: BLE001 — 꼬리표 하나 때문에 폴백이 죽으면 안 된다
            return None
        return getattr(provider, "DEFAULT_MODEL", None)

    def _note(self, trail: list, provider, purpose: str, err: Exception, vision: bool = False):
        """앞 순위 실패 한 건을 적는다. 오류문은 한 줄로 줄인다(머리·토스트에 실린다)."""
        # 자르기 전에 가린다 — 자른 뒤 가리면 160자 경계에 걸린 키 앞부분이 남는다
        msg = " ".join(credentials.scrub(str(err)).split())[:160] or type(err).__name__
        trail.append(
            {
                "provider": provider.provider_id,
                "model": self._intended_model(provider, purpose, vision),
                "error": msg,
            }
        )

    def _finish(self, response: LlmResponse, trail: list, purpose: str) -> LlmResponse:
        """답을 돌려주기 전에 앞 순위 실패를 답·서버 기록·요청 꼬리표에 남긴다 (D-143).

        왜: 예전에는 모두 실패했을 때만 알렸다. 4월 기본 모델이 반년 동안 404·500을 내는 사이에도
        답은 3순위에서 조용히 왔고, 흔적은 사용 기록의 공급자 이름뿐이었다(2026-10-18).
        """
        if trail:
            response.fallback = list(trail)
            line = fallback_notice.describe(trail, f"{response.provider}/{response.model}")
            _logger.warning("LLM 자동 폴백(%s) — 앞 순위 실패: %s", purpose, line)
            fallback_notice.record(line)
        return response

    def _unavailable_message(self, errors: list) -> str:
        """모두 실패했을 때의 안내 — 지금 기본 모델 이름을 적는다(옛 이름을 박아 두지 않는다)."""
        ollama = self._get_provider("ollama")
        model = OllamaProvider.DEFAULT_TEXT_MODEL
        if ollama is not None and hasattr(ollama, "default_text_model"):
            model = ollama.default_text_model("text")
        if credentials.is_remote():
            return credentials.scrub(
                "사용 가능한 LLM provider가 없습니다.\n"
                + credentials.REMOTE_NO_KEY_HINT
                + "\n\n시도 결과:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )
        return credentials.scrub(
            "사용 가능한 LLM provider가 없습니다.\n"
            "확인 사항:\n"
            f"  1. Ollama: ollama serve (텍스트 기본 모델 {model}"
            " 필요 — 서고 .env OLLAMA_TEXT_MODEL로 바꿀 수 있습니다)\n"
            "  2. OpenAI OAuth: start_server.bat 또는 npx.cmd -y openai-oauth\n"
            "  3. API 키: .env에 GOOGLE_API_KEY, OPENAI_API_KEY 등\n\n"
            "시도 결과:\n" + "\n".join(f"  - {e}" for e in errors)
        )

    def _get_provider(self, provider_id: str) -> Optional[BaseLlmProvider]:
        """provider_id로 provider 객체를 찾는다 — 자동 순서 먼저, 그다음 자동에 없는 등록분.

        그래서 자동에서 뺀 공급자(새 셋 등)도 force_provider로 고를 수 있다. 시험이 providers를
        갈아 끼웠으면 그 목록 안에서만 찾는다(all_providers와 같은 규칙).
        """
        for p in self.all_providers():
            if p.provider_id == provider_id:
                return p
        return None

    async def _claude_overflow(
        self, err: OAuthQuotaError, purpose: str, invoke, image: bool = False
    ):
        """사람이 OAuth 를 골랐는데 남은 사용량 때문에 막혔다 — Claude 쪽이 마무리한다(2026-10-27).

        고른 모델(force_model)은 OAuth 모델이라 넘기지 않는다. Claude 쪽도 못 하면 사유를
        모두 적어 올린다 — 조용히 버리지 않는다.
        """
        trail: list[dict] = []
        oauth = self._get_provider("openai_oauth")
        if oauth is not None:
            self._note(trail, oauth, purpose, err, vision=image)
        errors = [f"openai_oauth: {err}"]
        for pid in CLAUDE_OVERFLOW_IDS:
            p = self._get_provider(pid)
            if p is None or (image and not p.supports_image):
                continue
            if not await self.is_available_cached(p):
                errors.append(f"{pid}: 사용 불가")
                continue
            try:
                response = await invoke(p)
            except Exception as e2:  # noqa: BLE001 — 다음 Claude 쪽으로
                self._avail_cache.pop(pid, None)
                errors.append(f"{pid}: {e2}")
                self._note(trail, p, purpose, e2, vision=image)
                continue
            self.usage_tracker.log(response, purpose=purpose)
            return self._finish(response, trail, purpose)
        raise LlmProviderError(
            "OpenAI(OAuth)가 남은 사용량 때문에 막혔고 Claude 쪽도 처리하지 못했습니다:\n"
            + "\n".join(f"  - {e}" for e in errors)
        ) from err

    async def call(
        self,
        prompt: str,
        *,
        system: Optional[str] = None,
        response_format: str = "text",
        force_provider: Optional[str] = None,
        force_model: Optional[str] = None,
        purpose: str = "text",
        max_tokens: int = 4096,
        **kwargs,
    ) -> LlmResponse:
        """LLM 호출. 자동 폴백 또는 명시적 모델 선택.

        기본 동작: 우선순위에 따라 provider를 순서대로 시도.

        모델 선택 옵션 (품질 테스트·비교용):
            force_provider: 특정 provider만 사용
            force_model: 특정 모델 지정 (force_provider와 함께 사용)
        """
        # ── 명시적 선택 모드 ──
        if force_provider:
            provider = self._get_provider(force_provider)
            if not provider:
                available = [p.provider_id for p in self.all_providers()]
                raise LlmProviderError(
                    f"provider '{force_provider}'을(를) 찾을 수 없습니다. 사용 가능: {available}"
                )
            blocked = credentials.subscription_blocked_reason(force_provider)
            if blocked:
                raise LlmProviderError(blocked)
            if not await provider.is_available():
                raise LlmProviderError(
                    f"provider '{force_provider}'이(가) 현재 사용할 수 없습니다. "
                    + (
                        "Ollama 서버가 3초 안에 응답하지 않았습니다 — `ollama serve`가 떠 있는지, "
                        "모델을 막 받는 중이 아닌지 확인하세요."
                        if force_provider == "ollama"
                        else "API 키·네트워크를 확인하세요. 모델 선택을 《자동》으로 두면 "
                        "다른 프로바이더로 넘어갑니다."
                    )
                )

            try:
                response = await provider.call(
                    prompt,
                    system=system,
                    response_format=response_format,
                    model=force_model,
                    max_tokens=max_tokens,
                    purpose=purpose,
                    **kwargs,
                )
            except OAuthQuotaError as e:
                return await self._claude_overflow(
                    e,
                    purpose,
                    lambda p: p.call(
                        prompt, system=system, response_format=response_format,
                        max_tokens=max_tokens, purpose=purpose, **kwargs,
                    ),
                )
            self.usage_tracker.log(response, purpose=purpose)
            return response

        # ── 자동 폴백 모드 ──
        # 1단계: 모든 프로바이더의 가용성을 병렬로 사전 체크 (캐시 활용).
        #   Ollama(3s) 등 순차 체크 시 낭비 방지
        #   병렬 체크 + 캐시 → 첫 호출 max(5,3)=5초, 이후 ~0초
        avail_results = await asyncio.gather(
            *[self.is_available_cached(p) for p in self.providers],
            return_exceptions=True,
        )

        # 2단계: 사용 가능한 프로바이더만 우선순위대로 호출
        errors = []
        trail: list[dict] = []  # 앞 순위 실패 — 답과 함께 돌려주고 기록에 남긴다(D-143)
        vision_call = False
        skipped_providers = []
        queue = ProviderQueue(zip(self.providers, avail_results))
        for provider in queue:
            # 특정 purpose에서 소형 모델이 부적합한 프로바이더는 건너뛴다.
            # 예: 표점(punctuation), 주석(annotation)은 JSON 구조화 출력이 필요하여
            #      이 목록을 만들 때의 소형 로컬 기본 모델로는 품질이 떨어졌다(ollama.py 참조).
            #      Gemini, OpenAI 등 더 capable한 프로바이더로 넘긴다.
            skip_purposes = getattr(provider, "SKIP_FOR_PURPOSES", set())
            if purpose in skip_purposes:
                skipped_providers.append(provider.provider_id)
                _logger.info(
                    f"purpose '{purpose}': {provider.provider_id} 건너뜀 (SKIP_FOR_PURPOSES)"
                )
                continue

            try:
                response = await provider.call(
                    prompt,
                    system=system,
                    response_format=response_format,
                    max_tokens=max_tokens,
                    purpose=purpose,
                    **kwargs,
                )
                self.usage_tracker.log(response, purpose=purpose)
                return self._finish(response, trail, purpose)

            except Exception as e:
                # 호출 실패 시 캐시 무효화 (다음에 재체크)
                self._avail_cache.pop(provider.provider_id, None)
                errors.append(f"{provider.provider_id}: {e}")
                self._note(trail, provider, purpose, e, vision=vision_call)
                queue.failed(e)
                continue

        # 모든 프로바이더가 실패/건너뛰기된 경우,
        # 건너뛴 프로바이더라도 시도한다 (완전 불가보다 저품질이 나음).
        if skipped_providers:
            _logger.warning(
                f"purpose '{purpose}': capable 프로바이더 없음, "
                f"건너뛴 {skipped_providers}로 폴백 시도"
            )
            for provider, ok in zip(self.providers, avail_results):
                if ok is not True or provider.provider_id not in skipped_providers:
                    continue
                try:
                    response = await provider.call(
                        prompt,
                        system=system,
                        response_format=response_format,
                        max_tokens=max_tokens,
                        purpose=purpose,
                        **kwargs,
                    )
                    self.usage_tracker.log(response, purpose=purpose)
                    return self._finish(response, trail, purpose)
                except Exception as e:
                    errors.append(f"{provider.provider_id}(폴백): {e}")
                    self._note(trail, provider, purpose, e)

        raise LlmUnavailableError(self._unavailable_message(errors))

    async def call_stream(
        self,
        prompt: str,
        *,
        system: Optional[str] = None,
        response_format: str = "text",
        force_provider: Optional[str] = None,
        force_model: Optional[str] = None,
        purpose: str = "text",
        max_tokens: int = 4096,
        progress_callback=None,
        **kwargs,
    ) -> LlmResponse:
        """LLM 스트리밍 호출. call()과 동일한 폴백 로직 + 실시간 진행률.

        기존 call()을 수정하지 않고 별도 메서드로 추가.
        progress_callback: {"type":"progress","elapsed_sec":N,...} 딕셔너리를 받는 콜백.
        """
        # ── 명시적 선택 모드 ──
        if force_provider:
            provider = self._get_provider(force_provider)
            if not provider:
                available = [p.provider_id for p in self.all_providers()]
                raise LlmProviderError(
                    f"provider '{force_provider}'을(를) 찾을 수 없습니다. 사용 가능: {available}"
                )
            blocked = credentials.subscription_blocked_reason(force_provider)
            if blocked:
                raise LlmProviderError(blocked)
            if not await provider.is_available():
                raise LlmProviderError(
                    f"provider '{force_provider}'이(가) 현재 사용할 수 없습니다. "
                    + (
                        "Ollama 서버가 3초 안에 응답하지 않았습니다 — `ollama serve`가 떠 있는지, "
                        "모델을 막 받는 중이 아닌지 확인하세요."
                        if force_provider == "ollama"
                        else "API 키·네트워크를 확인하세요. 모델 선택을 《자동》으로 두면 "
                        "다른 프로바이더로 넘어갑니다."
                    )
                )

            try:
                response = await provider.call_stream(
                    prompt,
                    system=system,
                    response_format=response_format,
                    model=force_model,
                    max_tokens=max_tokens,
                    purpose=purpose,
                    progress_callback=progress_callback,
                    **kwargs,
                )
            except OAuthQuotaError as e:
                return await self._claude_overflow(
                    e,
                    purpose,
                    lambda p: p.call_stream(
                        prompt, system=system, response_format=response_format,
                        max_tokens=max_tokens, purpose=purpose,
                        progress_callback=progress_callback, **kwargs,
                    ),
                )
            self.usage_tracker.log(response, purpose=purpose)
            return response

        # ── 자동 폴백 모드 ──
        avail_results = await asyncio.gather(
            *[self.is_available_cached(p) for p in self.providers],
            return_exceptions=True,
        )

        errors = []
        trail: list[dict] = []  # 앞 순위 실패 — 답과 함께 돌려주고 기록에 남긴다(D-143)
        vision_call = False
        skipped_providers = []
        queue = ProviderQueue(zip(self.providers, avail_results))
        for provider in queue:
            # purpose별 소형 모델 건너뛰기 (call()과 동일 로직)
            skip_purposes = getattr(provider, "SKIP_FOR_PURPOSES", set())
            if purpose in skip_purposes:
                skipped_providers.append(provider.provider_id)
                continue

            try:
                response = await provider.call_stream(
                    prompt,
                    system=system,
                    response_format=response_format,
                    max_tokens=max_tokens,
                    purpose=purpose,
                    progress_callback=progress_callback,
                    **kwargs,
                )
                self.usage_tracker.log(response, purpose=purpose)
                return self._finish(response, trail, purpose)

            except Exception as e:
                self._avail_cache.pop(provider.provider_id, None)
                errors.append(f"{provider.provider_id}: {e}")
                self._note(trail, provider, purpose, e, vision=vision_call)
                queue.failed(e)
                continue

        # 건너뛴 프로바이더로 폴백
        if skipped_providers:
            for provider, ok in zip(self.providers, avail_results):
                if ok is not True or provider.provider_id not in skipped_providers:
                    continue
                try:
                    response = await provider.call_stream(
                        prompt,
                        system=system,
                        response_format=response_format,
                        max_tokens=max_tokens,
                        purpose=purpose,
                        progress_callback=progress_callback,
                        **kwargs,
                    )
                    self.usage_tracker.log(response, purpose=purpose)
                    return self._finish(response, trail, purpose)
                except Exception as e:
                    errors.append(f"{provider.provider_id}(폴백): {e}")
                    self._note(trail, provider, purpose, e)

        raise LlmUnavailableError(self._unavailable_message(errors))

    async def call_with_image(
        self,
        prompt: str,
        image: bytes,
        *,
        image_mime: str = "image/png",
        force_provider: Optional[str] = None,
        force_model: Optional[str] = None,
        purpose: str = "vision",
        **kwargs,
    ) -> LlmResponse:
        """이미지 분석 호출. supports_image인 provider만 시도.

        fallback_on_truncation=False 를 주면 출력 잘림(TRUNCATED_MARK)은 다음
        프로바이더로 넘기지 않고 그대로 올린다 (D-083). 잘림은 《이 프로바이더가
        못 쓴다》가 아니라 《예산이 모자랐다》이므로, 사고를 끄고 같은 프로바이더에
        다시 묻는 것이 맞다. 그냥 넘기면 무료 로컬 모델의 잘림이 곧바로 유료 API
        호출이 된다 — ollama.py가 경고하는 바로 그 비용 누출이다.
        """
        no_fallback_on_truncation = kwargs.pop("fallback_on_truncation", True) is False
        if force_provider:
            provider = self._get_provider(force_provider)
            if not provider:
                raise LlmProviderError(f"provider '{force_provider}' 없음")
            if not provider.supports_image:
                raise LlmProviderError(f"'{force_provider}'은(는) 이미지 미지원")
            blocked = credentials.subscription_blocked_reason(force_provider)
            if blocked:
                raise LlmProviderError(blocked)
            if not await provider.is_available():
                raise LlmProviderError(f"'{force_provider}' 사용 불가")

            try:
                response = await provider.call_with_image(
                    prompt,
                    image,
                    image_mime=image_mime,
                    model=force_model,
                    **kwargs,
                )
            except OAuthQuotaError as e:
                return await self._claude_overflow(
                    e,
                    purpose,
                    lambda p: p.call_with_image(prompt, image, image_mime=image_mime, **kwargs),
                    image=True,
                )
            self.usage_tracker.log(response, purpose=purpose)
            return response

        # 비전 지원 프로바이더의 가용성을 병렬 체크
        vision_providers = [p for p in self.providers if p.supports_image]
        avail_results = await asyncio.gather(
            *[self.is_available_cached(p) for p in vision_providers],
            return_exceptions=True,
        )

        errors = []
        trail: list[dict] = []
        vision_call = True
        queue = ProviderQueue(zip(vision_providers, avail_results))
        for provider in queue:
            try:
                response = await provider.call_with_image(
                    prompt,
                    image,
                    image_mime=image_mime,
                    **kwargs,
                )
                self.usage_tracker.log(response, purpose=purpose)
                return self._finish(response, trail, purpose)
            except Exception as e:
                if no_fallback_on_truncation and TRUNCATED_MARK in str(e).lower():
                    raise
                self._avail_cache.pop(provider.provider_id, None)
                errors.append(f"{provider.provider_id}: {e}")
                self._note(trail, provider, purpose, e, vision=vision_call)
                queue.failed(e)
                continue

        raise LlmUnavailableError(
            credentials.scrub(
                "이미지 분석 가능한 provider가 없습니다.\n"
                + (credentials.REMOTE_NO_KEY_HINT + "\n" if credentials.is_remote() else "")
                + "시도 결과:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )
        )

    async def compare(
        self,
        prompt: str,
        *,
        targets: Optional[list] = None,
        image: Optional[bytes] = None,
        system: Optional[str] = None,
        purpose: str = "comparison",
        **kwargs,
    ) -> list:
        """여러 모델에 같은 입력을 보내서 결과를 비교.

        targets: ["ollama", ("gemini", "gemini-2.5-flash"), "anthropic"]
                 None이면 사용 가능한 모든 provider.

        반환: list[LlmResponse | Exception]
        """
        # 대상 결정
        if targets is None:
            pairs = []
            for p in self.providers:
                if image and not p.supports_image:
                    continue
                if await p.is_available():
                    pairs.append((p.provider_id, None))
        else:
            pairs = []
            for t in targets:
                if isinstance(t, str):
                    pairs.append((t, None))
                elif isinstance(t, (list, tuple)) and len(t) == 2:
                    pairs.append((t[0], t[1]))

        # 병렬 호출
        async def _one(pid, model):
            try:
                if image:
                    return await self.call_with_image(
                        prompt,
                        image,
                        system=system,
                        force_provider=pid,
                        force_model=model,
                        purpose=purpose,
                        **kwargs,
                    )
                else:
                    return await self.call(
                        prompt,
                        system=system,
                        force_provider=pid,
                        force_model=model,
                        purpose=purpose,
                        **kwargs,
                    )
            except Exception as e:
                return e

        results = await asyncio.gather(*[_one(pid, m) for pid, m in pairs])

        self.usage_tracker.log_comparison(purpose, pairs, results)
        return list(results)

    async def get_available_models(self) -> list[dict]:
        """GUI 드롭다운용 모델 목록.

        list_models() 메서드가 있는 프로바이더(아래 EXPANDABLE — Ollama·OpenAI·
        ChatGPT 계정·Gemini·Anthropic·OpenAI 호환 셋)는 개별 모델을 각각 표시한다.
        자동에 없는 공급자도 싣는다(고를 수는 있다). 항목마다 group(vendor·relay·local·signin)과
        in_auto(「자동」 순서에 들어 있는가)를 붙인다. vision은 True·False 외에 None(모름)일 수
        있다.
        """
        models = []

        # list_models()를 지원하는 프로바이더 ID
        EXPANDABLE = {"ollama", "openai", "openai_oauth", "gemini", "anthropic", *COMPAT_IDS}

        for provider in self.all_providers():
            start = len(models)
            await self._append_models(models, provider, EXPANDABLE)
            group, in_auto = provider_group(provider), self.in_auto(provider.provider_id)
            for item in models[start:]:
                item["group"] = group
                item["in_auto"] = in_auto

        return models

    async def _append_models(self, models: list, provider, EXPANDABLE) -> None:
        """get_available_models의 한 공급자 몫 — models에 항목을 덧붙인다."""
        available = await provider.is_available()

        if provider.provider_id in EXPANDABLE and available:
            try:
                provider_models = await provider.list_models()
                for m in provider_models:
                    # 《cloud》가 붙은 Ollama 모델과 ChatGPT 계정 모델은 무료가 아니라
                    # 구독 한도다.
                    # 계정 카드와 같은 규칙(billing_for_model)을 쓴다 — 여기만 달랐다(D-056).
                    if provider.provider_id == "ollama":
                        cost = (
                            "free"
                            if provider.billing_for_model(m["name"]) == "free"
                            else "subscription"
                        )
                    elif provider.provider_id == "openai_oauth":
                        cost = "subscription"
                    else:
                        cost = m.get("cost", "paid")
                    # 은퇴한 클라우드 모델은 《○ (은퇴)》로 보이고 고를 수 없다 — 목록에 있어도
                    # 부르면 410이다(2026-09-11).
                    retired = bool(m.get("retired"))
                    models.append(
                        {
                            "provider": provider.provider_id,
                            "model": m["name"],
                            "available": not retired,
                            "display": f"{provider.display_name} — {m['name']}"
                            + (" (은퇴한 모델 — 부르면 410)" if retired else ""),
                            "cost": cost,
                            "vision": m.get("vision", False),
                        }
                    )
            except Exception:
                models.append(
                    {
                        "provider": provider.provider_id,
                        "model": "(조회 실패)",
                        "available": False,
                        "display": f"{provider.display_name} (모델 목록 조회 실패)",
                        "cost": "free" if provider.provider_id == "ollama" else "paid",
                        "vision": False,
                    }
                )
        else:
            models.append(
                {
                    "provider": provider.provider_id,
                    # 앱에 든 기본 모델이 없는 공급자(OpenAI 호환 셋)는 빈 이름 대신 auto
                    "model": getattr(provider, "DEFAULT_MODEL", "auto") or "auto",
                    "available": available,
                    "display": provider.display_name,
                    # 쓸 수 있을 때의 갈래와 같은 규칙 — ChatGPT 계정은 무료가 아니라
                    # 구독 한도다(D-056). 이 줄만 《free》로 남아 있었다(2026-10-11 재확인)
                    "cost": (
                        "free" if provider.provider_id in ("ollama", "lmstudio")
                        else "subscription"
                        if provider.provider_id in ("openai_oauth", "claude_cli")
                        else "paid"
                    ),
                    "vision": provider.supports_image,
                }
            )

    async def get_status(self) -> dict:
        """각 provider의 가용 상태. GET /api/llm/status에서 사용(자동에 없는 공급자도 싣는다)."""
        status = {}
        for provider in self.all_providers():
            try:
                avail = await provider.is_available()
                info = {
                    "available": avail,
                    "display_name": provider.display_name,
                }

                if provider.provider_id == "ollama" and avail:
                    models = await provider.list_models()
                    info["models"] = [m["name"] for m in models]
                if provider.provider_id == "openai_oauth" and hasattr(provider, "_quota"):
                    # 마지막으로 읽은 남은 사용량 — 여기서 새로 읽지 않는다(app-server 2～5초)
                    info["quota"] = provider._quota().status_line()

                status[provider.provider_id] = info
            except Exception as e:
                status[provider.provider_id] = {
                    "available": False,
                    "error": credentials.scrub(str(e)),
                }
        return status

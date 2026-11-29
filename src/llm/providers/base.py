"""LLM provider 추상 클래스 + 통합 응답 모델.

모든 provider는 BaseLlmProvider를 구현한다.
router.py가 우선순위에 따라 순서대로 시도.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# ─── 추론(thinking) 옵션 — 프로바이더 공통 해석 (D-083) ────────────────
#
# 호출자는 kwargs로 두 값을 넘길 수 있다.
#   think            : None(지정 안 함) | False(끔) | True(켬) | "low"/"medium"/"high"
#   thinking_budget  : 사고에 허용하는 토큰 수. think가 켜져 있을 때만 의미가 있다.
#
# 왜 공통 헬퍼인가:
#   D-074가 관측한 「thinking 2,742자 / response 0자」의 원인은 사고와 답변이
#   **한 상한을 나눠 쓰는** 것이었다. 프로바이더마다 상한의 이름이 다르지만
#   (num_predict / max_output_tokens / max_tokens / max_completion_tokens)
#   「답변 예산 + 사고 예산」으로 잡아야 한다는 규칙은 같다. 네 곳이 각자
#   해석하면 한 곳이 어긋나고, 어긋난 곳은 조용히 빈 응답을 낸다.

# 사고를 켰는데 예산을 안 준 경우의 기본값. 로컬 4B 모델 1쪽 기준 실측치
# (D-074: 사고문 2,742자 ≈ 2,000토큰 안쪽)에 여유를 두었다. 실측으로 조정한다.
DEFAULT_THINKING_BUDGET = 4096


def thinking_options(kwargs: dict) -> tuple:
    """kwargs에서 (think, thinking_budget)을 꺼내 정리한다.

    입력: 프로바이더 call*()이 받은 **kwargs.
    출력: (think, budget)
        think  — None | False | True | str. None이면 《지정 안 함》이라 페이로드에 넣지 않는다.
        budget — int. think가 꺼져 있으면 0. 켜져 있고 예산이 없으면 기본값.

    예산이 0이 아닌 것은 think가 True/str일 때뿐이다. 그래서 호출자는
    `max_tokens + budget`을 그대로 상한에 더하면 된다 — 사고가 꺼져 있으면
    아무것도 더해지지 않는다.
    """
    think = kwargs.get("think", None)
    if isinstance(think, str) and not think.strip():
        think = None
    enabled = bool(think) if not isinstance(think, str) else True
    if not enabled:
        return think, 0
    raw = kwargs.get("thinking_budget")
    try:
        budget = int(raw) if raw is not None else DEFAULT_THINKING_BUDGET
    except (TypeError, ValueError):
        budget = DEFAULT_THINKING_BUDGET
    if budget <= 0:
        budget = DEFAULT_THINKING_BUDGET
    return think, budget


# 잘림 예외 메시지에 반드시 들어가는 표식. `_state._is_retryable_llm_error`가
# "truncated"로 재시도 여부를 판단하고, LlmOcrEngine이 이것으로 《사고 끈 재시도》
# 사다리를 탄다. 프로바이더마다 다른 문장을 쓰면 사다리가 한 곳에서 끊어진다.
TRUNCATED_MARK = "truncated"


@dataclass
class LlmResponse:
    """모든 provider가 반환하는 통합 응답 모델.

    어떤 provider를 썼든 호출자는 동일한 형식을 받는다.
    """

    text: str  # 응답 텍스트
    provider: str  # "ollama", "gemini", "openai", "anthropic" 등
    model: str  # 실제 사용된 모델명
    tokens_in: Optional[int] = None  # 입력 토큰 (추정 가능할 때)
    tokens_out: Optional[int] = None  # 출력 토큰
    cost_usd: Optional[float] = None  # 추정 비용 (무료면 0.0)
    elapsed_sec: Optional[float] = None  # 응답 시간 (비교용)
    raw: Optional[dict] = None  # provider별 원본 응답 (디버깅)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    # 자동 폴백에서 이 답보다 앞서 실패한 공급자 [{provider, model, error}] (D-143). 비어 있으면
    # 첫 순위가 답한 것이다. 라우터만 채운다 — 공급자를 직접 부르면 늘 비어 있다.
    fallback: list = field(default_factory=list)


class LlmProviderError(Exception):
    """개별 provider 호출 실패."""

    pass


class LlmUnavailableError(Exception):
    """모든 provider가 사용 불가."""

    pass


class BaseLlmProvider(ABC):
    """LLM provider 추상 클래스.

    각 provider는 이것을 구현한다.
    router.py가 우선순위에 따라 순서대로 시도.
    """

    provider_id: str = ""
    display_name: str = ""
    supports_image: bool = False

    # 과금 방식. 사용량을 사용자에게 어떻게 보여줄지가 이 값에 따라 달라진다.
    #
    #   "metered"      — 쓴 만큼 돈이 나간다(Gemini·OpenAI·Anthropic).
    #                    실제 금액을 보여 줘야 한다.
    #   "subscription" — 구독 한도를 소모한다(Ollama 클라우드, OpenAI OAuth).
    #                    금액은 0이지만 **공짜가 아니다.** $0.00이라고 띄우면
    #                    한도를 쓰고 있다는 사실이 가려지므로, 호출 횟수와
    #                    토큰을 보여 주고 한도는 제공자 대시보드로 안내한다.
    #   "free"         — 로컬 실행이라 소모하는 것이 없다(Ollama 로컬 모델).
    #
    # 왜 이 구분이 필요한가: 폴백 순서만 보고 《무료로 돌 것》이라 여겼는데
    # 실제로는 유료 API가 처리하고 있던 일이 있었다. 어느 방식으로 얼마를
    # 쓰는지 사용자가 그 자리에서 알 수 있어야 한다.
    billing_model: str = "metered"

    def billing_for_model(self, model: str | None = None) -> str:
        """이 호출의 과금 방식을 돌려준다.

        입력: model — 실제로 쓴 모델 이름(같은 프로바이더도 모델에 따라 다를 수 있다).
        출력: "metered" | "subscription" | "free"

        기본은 클래스 값을 그대로 쓴다. Ollama처럼 로컬·클라우드가 섞인
        프로바이더는 이 메서드를 재정의한다.
        """
        return self.billing_model

    # 이 프로바이더를 쓰려면 사용자가 무엇을 해야 하는가.
    #
    #   "env_key"    — .env에 API 키를 넣는다. 배포판에서는 각자 자기 키를 쓴다.
    #   "cli_signin" — 터미널에서 로그인한다(구독형). 앱이 대신 해 줄 수 없다.
    #   "local"      — 설치하고 띄우기만 하면 된다. 계정이 필요 없다.
    #
    # 왜 필요한가: API 키 방식은 《.env에 키를 넣으세요》로 끝나지만, 구독형은
    # 터미널 로그인이 필요하고 그 사실이 어디에도 적혀 있지 않으면 사용자는
    # 《왜 안 되는지》 알 수 없다. 폴백이 조용히 다음 프로바이더로 넘어가므로
    # 화면에는 아무 표시도 남지 않는다(D-056).
    setup_kind: str = "env_key"

    # 로그인·설정에 필요한 명령. setup_kind에 맞춰 화면에 그대로 보여 준다.
    setup_steps: tuple[str, ...] = ()

    def __init__(self, config):
        self.config = config

    def __init_subclass__(cls, **kwargs):
        """이 패키지의 공급자 클래스는 정적 값을 연결 정의(`src/llm/providers.json`)에서 받는다.

        왜: 값을 클래스와 JSON 두 곳에 적으면 한쪽만 고쳐진다 — 웹 판은 JSON만 읽는다(D-157).
        자기 provider_id를 직접 정한 클래스만 얹는다(OpenAI 호환은 인스턴스마다 다르므로
        __init__에서 얹는다). 시험의 가짜 공급자(다른 모듈)는 건드리지 않는다.
        """
        super().__init_subclass__(**kwargs)
        if "provider_id" in cls.__dict__ and cls.__module__.startswith("llm.providers."):
            from .. import provider_catalog

            provider_catalog.apply(cls, cls.provider_id)

    # ── 설정 화면 「LLM 연결」이 그리는 칸 ──
    #
    # 값은 연결 정의(`src/llm/providers.json`)에서 온다 — 위 __init_subclass__가 얹는다. 화면
    # (llm-connections.js)·웹 판이 같은 정의를 읽고, `/api/llm/accounts`가 `connection`으로 실어
    # 보낸다(connection_info). 아래는 정의에 없는 시험용 가짜 공급자의 기본값일 뿐이다.
    #
    #   KEY_ID          — 키 이름. 브라우저 저장(localStorage `ctb.llmKeys`)·요청 머리
    #                     (X-CTB-LLM-Credentials)·서고 .env 저장(POST /api/settings/llm-keys)이
    #                     모두 같은 이름을 쓴다. None이면 키 칸이 없다(로그인·로컬).
    #   KEY_REQUIRED    — 키가 없으면 못 쓰는가(False면 《키가 필요하면》 칸).
    #   KEY_PLACEHOLDER — 키 칸에 흐리게 보일 안내 글. 「sk-…」 같은 키 앞머리를 넣지 않는다 —
    #                     /api/llm/accounts가 키처럼 보이는 문자열을 내보내지 않는다는 시험
    #                     (test_accounts_route_never_leaks_api_keys)이 그것을 새는 키로 본다.
    #   HELP_URL        — 키를 받는 곳(새 창 링크).
    #   URL_FIELD       — 주소를 저장할 칸 이름(/api/settings/llm-keys). None이면 주소 칸이 없다.
    #   URL_DEFAULT     — 주소 칸이 비었을 때 쓰는 주소.
    #   MODEL_FIELD     — 「자동」에서 쓸 기본 모델을 저장할 칸 이름. None이면 앱이 정한다.
    #   MODEL_LIST      — 모델 목록을 받을 수 있는가. False면 화면은 직접 입력 칸을 보인다.
    #   GROUP           — 화면 묶음. None이면 setup_kind로 가린다(group()).
    #   OVERFLOW_ONLY   — 「자동」에 넣어도 OAuth가 넘칠 때만 쓴다(claude_cli).
    KEY_ID: str | None = None
    KEY_REQUIRED: bool = False
    KEY_PLACEHOLDER: str = ""
    HELP_URL: str | None = None
    URL_FIELD: str | None = None
    URL_DEFAULT: str | None = None
    MODEL_FIELD: str | None = None
    MODEL_LIST: bool = True
    GROUP: str | None = None
    OVERFLOW_ONLY: bool = False

    def builtin_model(self) -> str | None:
        """앱에 든 기본 모델(설정 화면 「앱 기본」). 없으면 None. Ollama는 재정의한다."""
        return getattr(self, "DEFAULT_MODEL", "") or None

    def connection_url(self) -> str | None:
        """지금 쓰는 주소(화면에 보일 것). 주소 칸이 없는 공급자는 None."""
        return None

    def connection_info(self) -> dict:
        """설정 화면 한 연결의 칸 정의 — 위 클래스 값을 dict로. `/api/llm/accounts`의 `connection`.

        출력: {key_id, key_required, key_placeholder, help_url, url_field, url_value, url_default,
               model_field, model_list, builtin_model, overflow_only}
        url_value는 지금 쓰는 주소다. 키 값은 싣지 않는다(키는 KEY_ID 이름만).
        """
        return {
            "key_id": self.KEY_ID,
            "key_required": self.KEY_REQUIRED,
            "key_placeholder": self.KEY_PLACEHOLDER,
            "help_url": self.HELP_URL,
            "url_field": self.URL_FIELD,
            "url_value": self.connection_url(),
            "url_default": self.URL_DEFAULT,
            "model_field": self.MODEL_FIELD,
            "model_list": self.MODEL_LIST,
            "builtin_model": self.builtin_model(),
            # 「자동」에 넣어도 OAuth가 넘칠 때만 쓰는 공급자(claude_cli) — 순서 칸에 그렇게 적는다
            "overflow_only": bool(self.OVERFLOW_ONLY),
        }

    def group(self) -> str:
        """화면 묶음 — vendor(회사 API 키)·relay(여러 회사 중계)·local(이 PC)·signin(구독 로그인).

        연결 정의의 group을 쓴다. 정의가 null이거나 없으면(가짜 공급자) setup_kind로 가린다:
        cli_signin → signin, local → local, 그 밖 → vendor. 호환 주소(openai_compat_provider.py)는
        null이라 주소로 가린다(재정의).
        """
        if self.GROUP:
            return self.GROUP
        return {"cli_signin": "signin", "local": "local"}.get(self.setup_kind, "vendor")

    def _deny_remote(self) -> None:
        """원격 요청(다른 기기·터널)이면 이 PC의 것으로 도는 공급자는 여기서 멈춘다 — 한국어 사유로.

        구독형(Ollama·ChatGPT OAuth 프록시·Claude Code)은 이 PC 주인의 로그인과 한도로 돈다.
        LM Studio·서버에 적어 둔 호환 주소도 이 PC의 자원이다
        (credentials.SERVER_RESOURCE_PROVIDERS).
        API 키 공급자는 키가 요청에서 오므로 이 검사가 필요 없다(config.get_api_key가 가른다).
        구독형 공급자는 호출 입구(call·call_stream·call_with_image·list_models 등)에서 부른다.
        """
        from .. import credentials

        blocked = credentials.subscription_blocked_reason(self.provider_id)
        if blocked:
            raise LlmProviderError(blocked)

    async def account_info(self) -> dict | None:
        """로그인한 계정 정보를 돌려준다. 알 수 없으면 None.

        출력 예: {"account": "user@example.com", "plan": "pro"}

        왜 이 메서드가 있는가:
            구독형 프로바이더는 《서비스가 떠 있다》와 《로그인돼 있다》가 다르다.
            Ollama 서버는 로그인 없이도 뜨지만 클라우드 모델을 부르면 실패한다.
            is_available()만 보면 《사용 가능》으로 보이므로, 실행하고 나서야
            안 되는 것을 알게 된다.

        기본은 None이다 — 조회할 방법이 확인되지 않은 프로바이더는
        **있는 것처럼 만들지 않는다.** 남은 한도는 어느 프로바이더도
        제공하지 않으므로 이 메서드로 돌려주지 않는다(D-056).
        """
        return None

    @abstractmethod
    async def is_available(self) -> bool:
        """이 provider가 현재 사용 가능한지 확인."""
        ...

    @abstractmethod
    async def call(
        self,
        prompt: str,
        *,
        system: Optional[str] = None,
        response_format: str = "text",  # "text" | "json"
        model: Optional[str] = None,
        max_tokens: int = 4096,
        purpose: str = "text",
        **kwargs,
    ) -> LlmResponse:
        """텍스트 프롬프트로 LLM 호출."""
        ...

    async def call_stream(
        self,
        prompt: str,
        *,
        system: Optional[str] = None,
        response_format: str = "text",
        model: Optional[str] = None,
        max_tokens: int = 4096,
        purpose: str = "text",
        progress_callback=None,
        **kwargs,
    ) -> "LlmResponse":
        """스트리밍 LLM 호출. 기본 구현은 call()을 감싸서 heartbeat를 생성한다.

        왜 이렇게 하는가:
            네이티브 스트리밍을 지원하지 않는 프로바이더(Anthropic 등)도
            heartbeat 이벤트를 통해 사용자에게 '처리 중'임을 알릴 수 있다.
            네이티브 스트리밍을 지원하는 프로바이더(Ollama, OpenAI, Gemini)는
            이 메서드를 오버라이드하여 토큰 단위 진행률을 제공한다.

        입력:
            progress_callback — 선택적 콜백.
                {"type":"progress","elapsed_sec":N,"provider":"..."} dict를 받는다.
                SSE 이벤트로 변환하여 프론트엔드에 전달된다.
        출력: LlmResponse (call()과 동일).
        """
        import asyncio
        import time

        t0 = time.monotonic()

        # call()을 태스크로 실행하면서 2초마다 heartbeat 전송
        call_task = asyncio.create_task(
            self.call(
                prompt,
                system=system,
                response_format=response_format,
                model=model,
                max_tokens=max_tokens,
                purpose=purpose,
                **kwargs,
            )
        )

        while not call_task.done():
            await asyncio.sleep(2.0)
            if progress_callback and not call_task.done():
                progress_callback(
                    {
                        "type": "progress",
                        "elapsed_sec": round(time.monotonic() - t0, 1),
                        "provider": self.provider_id,
                    }
                )

        return call_task.result()

    @abstractmethod
    async def call_with_image(
        self,
        prompt: str,
        image: bytes,
        *,
        image_mime: str = "image/png",
        system: Optional[str] = None,
        response_format: str = "text",
        model: Optional[str] = None,
        max_tokens: int = 4096,
        **kwargs,
    ) -> LlmResponse:
        """이미지 + 텍스트 프롬프트로 LLM 호출.

        supports_image=False인 provider에서 호출하면 NotImplementedError.
        """
        ...

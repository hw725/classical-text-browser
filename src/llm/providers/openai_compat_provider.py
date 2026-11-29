"""OpenAI 호환 공통 프로바이더 — OpenRouter·LM Studio·사람이 넣은 호환 주소.

왜 하나의 클래스인가:
    셋 다 OpenAI Chat Completions 꼴(`/v1/chat/completions`·`/v1/models`)을 받는다. 다른 것은
    주소·키·과금·《원격 요청에서 써도 되는가》뿐이다. 그래서 `OpenAiOAuthProvider`가 하듯
    `OpenAiProvider`를 상속해 `_create_client`(base_url)와 훅 몇 개만 바꾸고, 셋은 같은 클래스의
    인스턴스(설정표 `CompatSpec`만 다르다)로 둔다. 호출 본체(call·call_stream·call_with_image)는
    부모 것을 그대로 쓴다 — 한쪽만 고쳐지는 일이 없게.

셋의 차이:
    - openrouter    : 주소 https://openrouter.ai/api/v1(고정), 키 OPENROUTER_API_KEY(필수),
                      원격 요청이면 요청 키만.
    - lmstudio      : 주소 LMSTUDIO_URL(기본 http://127.0.0.1:1234/v1), 키 없음, 원격 사용 불가.
    - openai_compat : 주소 OPENAI_COMPAT_URL(사람이 넣음, 필수), 키 OPENAI_COMPAT_API_KEY(선택),
                      원격 사용 불가.

    원격 요청(다른 기기·터널) 규칙은 llm/credentials.py가 정본이다 — LM Studio는 이 PC의 자원이고,
    호환 주소는 서버 주인이 적어 둔 주소라 남의 요청에 쓰지 않는다(SERVER_RESOURCE_PROVIDERS).
    OpenRouter 키는 `LlmConfig.get_api_key("openrouter")`를 거치므로 원격이면 요청 키만 쓴다.

지키는 것:
    - 모델을 안 정했으면 아무 모델로나 부르지 않는다 — 한국어로 《모델을 고르세요》 실패.
    - 모델 목록을 OpenAI 본가의 정규식으로 거르지 않는다(`vendor/model` 꼴이 다 사라진다).
      비전 여부는 OpenRouter만 목록(`architecture.input_modalities`)에서 읽고, 나머지는
      《모름》(None)으로 둔다 — 지어내지 않고, 이미지 호출을 막지도 않는다.
    - `response_format: json_object`를 모르는 서버(400)면 그 인자를 빼고 한 번만 다시 부른다.
    - 단가는 OpenRouter 목록이 준 것만 쓴다. 모르면 0과 《단가 모름》(raw["pricing"]).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional

from .. import credentials
from .base import LlmProviderError, LlmResponse
from .openai_provider import OpenAiProvider

_logger = logging.getLogger(__name__)

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True)
class CompatSpec:
    """OpenAI 호환 공급자 하나의 설정표.

    provider_id   : 라우터·요청 키·화면이 쓰는 이름.
    group         : 화면 묶음 — "relay"(여러 회사 중계)·"local"(이 PC). None이면 주소로 가린다.
    default_url   : 주소 설정이 비었을 때 쓸 주소. None이면 사람이 반드시 넣어야 한다.
    url_key       : 주소를 읽을 설정 이름(LlmConfig.get — 환경변수는 대문자). None이면 주소 고정.
    key_id        : 키를 읽을 이름(LlmConfig.get_api_key·요청 키 id). None이면 키를 쓰지 않는다.
    key_required  : 키가 없으면 사용 불가인가.
    model_key     : 기본 모델을 읽을 설정 이름.
    modality_list : 모델 목록이 `architecture.input_modalities`를 주는가(OpenRouter).
    """

    provider_id: str
    display_name: str
    group: Optional[str]
    default_url: Optional[str]
    url_key: Optional[str]
    key_id: Optional[str]
    key_required: bool
    model_key: str
    billing_model: str
    setup_kind: str
    setup_steps: tuple[str, ...]
    modality_list: bool = False


OPENROUTER = CompatSpec(
    provider_id="openrouter",
    display_name="OpenRouter (여러 회사 중계)",
    group="relay",
    default_url="https://openrouter.ai/api/v1",
    url_key=None,
    key_id="openrouter",
    key_required=True,
    model_key="openrouter_model",
    billing_model="metered",
    setup_kind="env_key",
    setup_steps=(
        "https://openrouter.ai/settings/keys 에서 키 발급(판정 모델과 같은 키)",
        "설정 ▸ LLM 연결의 OpenRouter 칸에 붙여 넣고 「저장」",
        "모델은 `vendor/model` 꼴로 고른다(서고 .env OPENROUTER_MODEL)",
    ),
    modality_list=True,
)

LMSTUDIO = CompatSpec(
    provider_id="lmstudio",
    display_name="LM Studio (이 PC)",
    group="local",
    default_url="http://127.0.0.1:1234/v1",
    url_key="lmstudio_url",
    key_id=None,
    key_required=False,
    model_key="lmstudio_model",
    billing_model="free",
    setup_kind="local",
    setup_steps=(
        "LM Studio에서 모델을 받고 Developer ▸ Start Server",
        "주소가 다르면 서고 .env에 LMSTUDIO_URL=http://127.0.0.1:<포트>/v1",
        "쓸 모델은 서고 .env LMSTUDIO_MODEL 또는 화면의 「모델」 칸",
    ),
)

OPENAI_COMPAT = CompatSpec(
    provider_id="openai_compat",
    display_name="OpenAI 호환 주소",
    group=None,
    default_url=None,
    url_key="openai_compat_url",
    key_id="openai_compat",
    key_required=False,
    model_key="openai_compat_model",
    # 무엇이 붙을지 모른다 — 《청구될 수 있다》 쪽으로 둔다(무료로 오해하게 하지 않는다)
    billing_model="metered",
    setup_kind="env_key",
    setup_steps=(
        "서고 .env에 OPENAI_COMPAT_URL=https://…/v1 (OpenAI Chat Completions 꼴을 받는 주소)",
        "키가 필요하면 OPENAI_COMPAT_API_KEY, 쓸 모델은 OPENAI_COMPAT_MODEL",
    ),
)

COMPAT_SPECS: dict[str, CompatSpec] = {
    s.provider_id: s for s in (OPENROUTER, LMSTUDIO, OPENAI_COMPAT)
}
COMPAT_IDS: tuple[str, ...] = tuple(COMPAT_SPECS)


def _field(obj, name):
    """목록 항목에서 필드 하나 — SDK 모델(추가 필드 허용)과 dict 둘 다."""
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


class OpenAiCompatProvider(OpenAiProvider):
    """OpenAI Chat Completions 꼴을 받는 주소로 부른다. 인스턴스마다 CompatSpec이 다르다."""

    supports_image = True  # 비전은 모델마다 다르다 — 막지 않고, 모르는 것은 목록에 None으로
    DEFAULT_MODEL = ""  # 앱에 든 기본 모델이 없다 — 사람이 고른다
    MODELS: list = []  # 손 목록 없음(OpenAI 본가 목록을 보이면 거짓이다)
    PRICING: dict = {}
    PROBE_TIMEOUT_SEC = 0.7  # LM Studio는 이 PC라 있으면 수십 ms 안에 답한다
    _PLACEHOLDER_KEY = "not-needed"  # SDK가 빈 키를 거부한다 — 키 없는 서버용 자리값

    def __init__(self, config, spec: CompatSpec):
        super().__init__(config)
        self.spec = spec
        self.provider_id = spec.provider_id
        self.display_name = spec.display_name
        self.billing_model = spec.billing_model
        self.setup_kind = spec.setup_kind
        self.setup_steps = spec.setup_steps
        self._models_cache = None  # 인스턴스마다 — 셋이 한 캐시를 나눠 쓰면 목록이 섞인다
        # OpenRouter 목록이 준 단가 {모델: {"input", "output"}} (1K 토큰당 USD)
        self._prices: dict[str, dict[str, float]] = {}

    # ── 주소·키·모델 ──

    def _url_env(self) -> Optional[str]:
        return self.spec.url_key.upper() if self.spec.url_key else None

    def _key_env(self) -> Optional[str]:
        return self.config.API_KEY_ENV.get(self.spec.key_id) if self.spec.key_id else None

    def _model_env(self) -> str:
        return self.spec.model_key.upper()

    def _configured_url(self) -> Optional[str]:
        """설정에서 읽은 주소(뒤 `/` 정리). 없으면 기본 주소, 그것도 없으면 None."""
        raw = ""
        if self.spec.url_key:
            raw = (self.config.get(self.spec.url_key) or "").strip()
        url = raw or (self.spec.default_url or "")
        return url.rstrip("/") or None

    def _url_problem(self) -> Optional[str]:
        """주소를 쓸 수 없는 이유(한국어). 쓸 수 있으면 None."""
        from core.env_settings import validate_base_url

        url = self._configured_url()
        if not url:
            return (
                f"{self.display_name}: 주소가 없습니다 — 서고 .env에 "
                f"{self._url_env()}=https://…/v1 을 적으세요."
            )
        why = validate_base_url(url)
        if why:
            return f"{self.display_name}: {self._url_env() or '주소'} — {why}"
        return None

    def base_url(self) -> str:
        """부를 주소. 원격 요청이면(LM Studio·호환 주소) 여기서 멈춘다 — 모든 호출이 거치는 그물."""
        self._deny_remote()
        problem = self._url_problem()
        if problem:
            raise LlmProviderError(problem)
        return self._configured_url()  # type: ignore[return-value]

    def _api_key(self) -> Optional[str]:
        """키 — LlmConfig.get_api_key로만 읽는다(요청 키 → 이 PC 요청일 때만 서버 키)."""
        if not self.spec.key_id:
            return None
        return self.config.get_api_key(self.spec.key_id)

    def default_model(self) -> str:
        """모델을 지정하지 않은 호출이 쓸 모델 — 서고 .env의 값. 없으면 빈 문자열."""
        return (self.config.get(self.spec.model_key) or "").strip()

    async def _check_default_model(self, model: str) -> None:
        """모델을 안 정했으면 부르지 않는다 — 아무 모델로나 부르면 엉뚱한 과금·품질이 된다."""
        if not model:
            raise LlmProviderError(
                f"{self.display_name}: 모델을 고르세요 — 화면의 「모델」 칸에서 고르거나 "
                f"서고 .env에 {self._model_env()}=<모델 이름>을 적으세요. "
                "정하지 않은 채 아무 모델로나 부르지 않습니다."
            )

    def _create_client(self):
        """이 공급자의 주소를 가리키는 AsyncOpenAI 클라이언트."""
        import openai

        url = self.base_url()
        key = self._api_key()
        if self.spec.key_required and not key:
            hint = f" {credentials.REMOTE_NO_KEY_HINT}" if credentials.is_remote() else ""
            raise LlmProviderError(f"{self._key_env()}가 설정되지 않았습니다.{hint}")
        return openai.AsyncOpenAI(api_key=key or self._PLACEHOLDER_KEY, base_url=url)

    def group(self) -> str:
        """화면 묶음 — relay·local. 호환 주소는 호스트가 이 PC면 local, 아니면 relay."""
        if self.spec.group:
            return self.spec.group
        from urllib.parse import urlsplit

        try:
            host = (urlsplit(self._configured_url() or "").hostname or "").lower()
        except ValueError:
            host = ""
        return "local" if host in _LOOPBACK_HOSTS else "relay"

    def connection_url(self) -> Optional[str]:
        """지금 쓰는 주소(주소 칸이 있는 것만). 검사를 통과한 주소만 보인다."""
        from core.env_settings import validate_base_url

        if not self.spec.url_key:
            return None
        url = self._configured_url()
        return url if url and validate_base_url(url) is None else None

    def connection_info(self) -> dict:
        """설정 화면 칸 — 설정표(CompatSpec)에서 낸다. 클래스 값(OpenAI 키)을 물려받지 않는다."""
        info = super().connection_info()
        is_or = self.spec.key_id == "openrouter"
        info.update(
            key_id=self.spec.key_id,
            key_required=self.spec.key_required,
            key_placeholder=(
                "API 키 붙여 넣기" if is_or else ("키(있으면)" if self.spec.key_id else "")
            ),
            help_url="https://openrouter.ai/settings/keys" if is_or else None,
            url_field=self.spec.url_key,
            url_default=self.spec.default_url if self.spec.url_key else None,
            model_field=self.spec.model_key,
            # 호환 주소는 무엇이 붙을지 몰라 /models를 주지 않는 서버도 있다 — 화면은 직접 입력
            model_list=self.spec.provider_id != OPENAI_COMPAT.provider_id,
            builtin_model=None,  # 앱이 정한 기본 모델이 없다(D-154)
        )
        return info

    # ── 가용성 ──

    async def is_available(self) -> bool:
        """쓸 수 있는가. 원격 차단·키·주소는 설정만 보고, LM Studio만 실제로 닿는지 본다.

        호환 주소는 접속해 보지 않는다 — 설정 화면을 열 때마다 바깥 서버에 접속하지 않게.
        """
        if credentials.subscription_blocked_reason(self.provider_id):
            return False
        if self.spec.key_required and not self._api_key():
            return False
        if self._url_problem():
            return False
        if self.spec.provider_id == LMSTUDIO.provider_id:
            return await self._probe()
        return True

    async def _probe(self) -> bool:
        """`GET {주소}/models`가 200인가. 시스템 프록시를 타지 않는다(로컬 호출)."""
        try:
            import httpx

            async with httpx.AsyncClient(timeout=self.PROBE_TIMEOUT_SEC, trust_env=False) as c:
                resp = await c.get(f"{self._configured_url()}/models")
                return resp.status_code == 200
        except Exception:  # noqa: BLE001 — 안 떠 있는 것이 정상 상태의 하나다
            return False

    def setup_hint(self) -> Optional[str]:
        """쓸 수 없을 때 화면 카드에 적을 한 줄(한국어). 설정만 보고 접속하지 않는다."""
        blocked = credentials.subscription_blocked_reason(self.provider_id)
        if blocked:
            return blocked
        if self.spec.key_required and not self._api_key():
            same = ", 판정 모델과 같은 키" if self.spec.key_id == "openrouter" else ""
            return (
                f"{self.display_name}: 키가 없습니다 — 설정 ▸ LLM 연결에 넣으세요"
                f"({self._key_env()}{same})."
            )
        problem = self._url_problem()
        if problem:
            return problem
        if self.spec.provider_id == LMSTUDIO.provider_id:
            return (
                f"{self.display_name}: {self._configured_url()}에 닿지 않습니다 — LM Studio의 "
                "Developer ▸ Start Server를 켜세요(주소가 다르면 서고 .env LMSTUDIO_URL)."
            )
        return None

    def status_override(self) -> Optional[tuple[str, str]]:
        """설정 화면 상태를 공급자가 직접 정할 때 (status, note). 아니면 None(일반 규칙).

        왜: 「OpenAI 호환 주소」는 키가 선택 사항인데 setup_kind가 env_key라 일반 규칙이
        쓸 수 없으면 늘 「키 필요」라고 했다(2026-11-29 지적). 이 연결에 모자란 것은 주소나
        모델이다 — 그것을 말한다.
        원격 차단 사유는 일반 규칙(setup_hint)이 그대로 알린다. 접속해 보지 않는다(설정만 본다).
        """
        if self.spec.provider_id != OPENAI_COMPAT.provider_id:
            return None
        if credentials.subscription_blocked_reason(self.provider_id):
            return None
        problem = self._url_problem()
        if problem:
            return "needs_url", problem
        if not self.default_model():
            return (
                "needs_model",
                f"{self.display_name}: 모델이 없습니다 — ③에 그 서버가 쓰는 모델 이름을 넣으세요"
                f"(서고 .env {self._model_env()}).",
            )
        return None

    def model_hint(self) -> Optional[str]:
        """쓸 수는 있는데 기본 모델이 없을 때의 한 줄. 정했으면 None."""
        if self.default_model():
            return None
        return (
            f" 기본 모델이 정해지지 않아 「자동」에서는 실패하고 넘어갑니다 — 서고 .env "
            f"{self._model_env()}에 적거나 화면의 「모델」 칸에서 고르세요."
        )

    # ── 호출 ──

    @staticmethod
    def _is_reasoning_model(model: str) -> bool:
        """추론 강도(reasoning_effort)를 보내지 않는다 — 이 인자를 모르는 호환 서버가 많다."""
        return False

    def _json_mode_rejected(self, exc: Exception) -> bool:
        """json_object를 보냈는데 400이면 그 인자를 빼고 한 번만 더 부른다(부모의 분기)."""
        return getattr(exc, "status_code", None) == 400

    def _mark_pricing(self, resp: LlmResponse, requested: str) -> LlmResponse:
        """답에 단가 출처를 적는다 — 모르는 값을 0으로만 두면 《무료》로 읽힌다.

        입력: 답, 부른 모델 이름(비용은 부모가 이 이름으로 계산한다). 출력: 같은 답(raw에 표시).
        """
        raw = dict(resp.raw or {})
        if self.billing_model == "free":
            raw["pricing"] = "로컬(무료)"
        elif requested in self._prices:
            raw["pricing"] = "OpenRouter 목록 단가"
        else:
            raw["pricing"] = "단가 모름"
        resp.raw = raw
        return resp

    async def call(self, prompt, **kwargs) -> LlmResponse:
        self._deny_remote()  # 모델 확인보다 먼저 — 원격이면 사유가 《모델》이 아니라 《원격》이다
        requested = kwargs.get("model") or self.default_model()
        return self._mark_pricing(await super().call(prompt, **kwargs), requested)

    async def call_stream(self, prompt, **kwargs) -> LlmResponse:
        self._deny_remote()
        requested = kwargs.get("model") or self.default_model()
        return self._mark_pricing(await super().call_stream(prompt, **kwargs), requested)

    async def call_with_image(self, prompt, image, **kwargs) -> LlmResponse:
        self._deny_remote()
        requested = kwargs.get("model") or self.default_model()
        return self._mark_pricing(
            await super().call_with_image(prompt, image, **kwargs), requested
        )

    def _estimate_cost(
        self, model: str, tokens_in: Optional[int], tokens_out: Optional[int]
    ) -> float:
        """목록이 준 단가로만 계산한다. 모르면 0 — 지어낸 단가를 쓰지 않는다(《단가 모름》 표시)."""
        price = self._prices.get(model)
        if not price:
            return 0.0
        cost = (tokens_in or 0) / 1000 * price["input"] + (tokens_out or 0) / 1000 * price["output"]
        return round(cost, 6)

    # ── 모델 목록 ──

    def _vision_of(self, row) -> Optional[bool]:
        """이미지를 받는 모델인가. OpenRouter만 목록에서 읽고, 모르면 None."""
        if not self.spec.modality_list:
            return None
        arch = _field(row, "architecture")
        mods = _field(arch, "input_modalities") if arch is not None else None
        if not isinstance(mods, (list, tuple)):
            return None
        return "image" in mods

    def _price_of(self, row) -> Optional[dict[str, float]]:
        """OpenRouter `pricing`(토큰당 USD 문자열) → 1K 토큰당. 못 읽으면 None."""
        pricing = _field(row, "pricing")
        if pricing is None:
            return None
        try:
            p_in = float(_field(pricing, "prompt"))
            p_out = float(_field(pricing, "completion"))
        except (TypeError, ValueError):
            return None
        if p_in < 0 or p_out < 0:  # OpenRouter는 가변 단가를 -1로 적는다
            return None
        return {"input": p_in * 1000, "output": p_out * 1000}

    async def list_models(self) -> list[dict]:
        """드롭다운용 모델 목록 — `/models`를 **거르지 않고** 그대로. 10분 동안 기억한다.

        못 받으면 빈 목록(기본 모델을 정해 두었으면 그것 하나). OpenAI 본가의 손 목록으로
        내려가지 않는다 — 그 이름은 이 주소에 없다.
        출력: [{"name", "vision": True|False|None, "cost"}]
        """
        self._deny_remote()
        now = time.time()
        shared = not credentials.request_scoped()
        if shared and self._models_cache and now - self._models_cache[0] < self._MODELS_TTL:
            return self._models_cache[1]
        rows = None
        try:
            client = self._create_client()
            page = await client.models.list()
            rows = list(getattr(page, "data", None) or [])
        except Exception as e:  # noqa: BLE001 — 목록을 못 받아도 화면은 뜬다
            _logger.debug("%s 모델 목록 조회 실패: %s", self.provider_id, credentials.scrub(str(e)))
        result: list[dict] = []
        for row in rows or []:
            mid = _field(row, "id")
            if not isinstance(mid, str) or not mid:
                continue
            price = self._price_of(row) if self.spec.modality_list else None
            if price is not None:
                self._prices[mid] = price
            if self.billing_model == "free":
                cost = "free"
            elif price is None:
                cost = "unknown"
            else:
                cost = "free" if price["input"] == 0 and price["output"] == 0 else "paid"
            result.append({"name": mid, "vision": self._vision_of(row), "cost": cost})
        result.sort(key=lambda m: m["name"])
        configured = self.default_model()
        if configured and configured not in {m["name"] for m in result}:
            # /models를 주지 않는 서버도 있다 — 사람이 정한 모델은 고를 수 있게 남긴다
            result.insert(0, {"name": configured, "vision": None, "cost": "unknown"})
        if shared and rows is not None:
            self._models_cache = (now, result)
        return result


def make_compat_provider(provider_id: str, config) -> OpenAiCompatProvider:
    """id 하나로 인스턴스를 만든다. 모르는 id면 KeyError."""
    return OpenAiCompatProvider(config, COMPAT_SPECS[provider_id])


def make_compat_providers(config) -> list[OpenAiCompatProvider]:
    """라우터에 등록할 셋 — openrouter·lmstudio·openai_compat 순서."""
    return [make_compat_provider(pid, config) for pid in COMPAT_IDS]

"""OpenAI Provider.

OpenAI Chat Completions API 호출.
비전(이미지 분석) 지원.

환경변수: OPENAI_API_KEY
"""

import base64
import logging
import re
import time
from typing import Optional

from .. import credentials, provider_catalog
from .base import (
    TRUNCATED_MARK,
    BaseLlmProvider,
    LlmProviderError,
    LlmResponse,
    thinking_options,
)


class OpenAiProvider(BaseLlmProvider):
    """OpenAI API 호출. 비전 포함."""

    # 이름·과금·설정 방법·키 칸·기본 모델 칸은 연결 정의(src/llm/providers.json)에서 온다
    # (BaseLlmProvider.__init_subclass__). 상속하는 OAuth는 자기 id의 정의로, 호환 셋은 인스턴스마다
    # 자기 정의로 덮는다. 기본 모델은 서고 .env OPENAI_MODEL(③에서 고른다)이 이긴다.
    provider_id = "openai"
    supports_image = True
    DEFAULT_MODEL = provider_catalog.builtin_model("openai")

    def _create_client(self):
        """AsyncOpenAI 클라이언트 생성.

        서브클래스(예: OpenAiOAuthProvider)에서 오버라이드하여
        base_url이나 인증 방식을 변경할 수 있다.
        """
        import openai

        api_key = self.config.get_api_key("openai")
        if not api_key:
            raise LlmProviderError("OPENAI_API_KEY가 설정되지 않았습니다.")
        return openai.AsyncOpenAI(api_key=api_key)

    # 모델 목록은 API(/v1/models)에서 받는다 — 손으로 적은 목록은 반년이면 낡는다(2026-09-05:
    # gpt-5.6까지 나왔는데 목록은 gpt-5.2까지였다). 아래는 API를 못 부를 때의 폴백이자
    # 가격·비전 힌트다. 가격(1K 토큰당 USD)은 공식 표에서 확인한 것만 적는다 —
    # 없는 모델은 _estimate_cost의 기본값으로 추정한다. 출처: https://platform.openai.com/docs/pricing
    # 앞 넷은 2026-11-29 공식 모델 표(developers.openai.com/api/docs/models)의 현행 플래그십이다
    # (D-159, 모두 글·이미지 입력). 그 뒤 앞 세대는 지우지 않는다 — 서고 .env OPENAI_MODEL에
    # 옛 이름이 적혀 있을 수 있다.
    MODELS = [
        {"name": "gpt-6.1-terra", "vision": True, "cost": "low", "input": 0.001, "output": 0.005},
        {"name": "gpt-6-luna", "vision": True, "cost": "lowest", "input": 0.0001, "output": 0.0005},
        {"name": "gpt-6.2-sol", "vision": True, "cost": "medium", "input": 0.002, "output": 0.01},
        {"name": "gpt-6.2-astra", "vision": True, "cost": "high", "input": 0.008, "output": 0.04},
        {
            "name": "gpt-5-nano",
            "vision": True,
            "cost": "lowest",
            "input": 0.00005,
            "output": 0.0004,
        },
        {"name": "gpt-5-mini", "vision": True, "cost": "low", "input": 0.00025, "output": 0.002},
        {"name": "gpt-5.4-mini", "vision": True, "cost": "low"},
        {"name": "gpt-5", "vision": True, "cost": "medium", "input": 0.00125, "output": 0.01},
        {"name": "gpt-5.4", "vision": True, "cost": "medium"},
        {"name": "gpt-5.2", "vision": True, "cost": "high", "input": 0.00175, "output": 0.014},
        {"name": "gpt-5.5", "vision": True, "cost": "high"},
        {"name": "gpt-5.6", "vision": True, "cost": "high"},
        {"name": "gpt-4.1", "vision": True, "cost": "high", "input": 0.002, "output": 0.008},
    ]

    # 가격표 (1K tokens 기준, USD) — 가격이 확인된 것만
    PRICING = {
        m["name"]: {"input": m["input"], "output": m["output"]} for m in MODELS if "input" in m
    }

    # API 목록에서 남길 것: 대화 모델. 실시간·음성·이미지 생성·임베딩·검색 전용은 뺀다.
    # gpt-6은 D-159(2026-11-29)에 더했다 — 빠져 있어 API 목록을 받는 순간 현행 세대가 통째로
    # 사라지고 gpt-5 세대만 드롭다운에 남았다(gpt-image·gpt-realtime은 머리가 달라 걸리지 않는다).
    _MODEL_KEEP = re.compile(r"^(gpt-6|gpt-5|gpt-4\.1|o[1-9])")
    _MODEL_DROP = re.compile(
        r"realtime|audio|tts|transcribe|image|embedding|moderation|search|codex|instruct"
    )
    _DATED = re.compile(r"-20\d\d-\d\d-\d\d$")
    _models_cache: Optional[tuple[float, list[dict]]] = None
    _MODELS_TTL = 600.0

    async def is_available(self) -> bool:
        """OPENAI_API_KEY가 설정되어 있는지 확인."""
        return bool(self.config.get_api_key("openai"))

    # ── 서브클래스가 바꿔 끼우는 자리(D-143) ──
    # 종량 과금 OpenAI는 셋 다 예전 그대로다. ChatGPT 계정(OpenAiOAuthProvider)만 바꾼다 —
    # 기본 모델을 .env로 고르고, 프록시 목록에 없는 기본 모델은 부르지 않고, 추론 강도를 보낸다.

    def default_model(self) -> str:
        """모델을 지정하지 않은 호출이 쓸 모델. 출력: 모델 이름. .env OPENAI_MODEL이 있으면 그것."""
        return (self.config.get("openai_model") or "").strip() or self.DEFAULT_MODEL

    async def _check_default_model(self, model: str) -> None:
        """기본 모델로 부르기 전 확인. 쓸 수 없으면 LlmProviderError. 여기서는 아무것도 안 한다."""
        return None

    def _text_reasoning_kwargs(self, model: str, kwargs: dict) -> dict:
        """텍스트 호출(chat.completions)에 덧붙일 추론 인자. 여기서는 보내지 않는다(모델 기본)."""
        return {}

    def _reasoning_extra_tokens(self, model: str, kwargs: dict) -> int:
        """추론 토큰 몫으로 상한에 더할 수(D-083). 추론 인자를 보내지 않으면 0."""
        return 0

    @staticmethod
    def _reasoning_rejected(exc: Exception) -> bool:
        """400이 추론 인자를 거부한 것인가 — 그때만 인자를 빼고 한 번 더 부른다."""
        return "reasoning" in str(exc).lower()

    def _json_mode_rejected(self, exc: Exception) -> bool:
        """400이 `response_format: json_object`를 거부한 것으로 보고 빼고 한 번 더 부를 것인가.

        OpenAI 본가는 False — 예전 그대로 400을 올린다(본가는 json_object를 받으므로 400이면 다른
        원인이다). OpenAI 호환 공급자(LM Studio·일부 중계 모델)는 이 인자를 모르는 곳이 있어
        재정의한다(openai_compat_provider.py).
        """
        return False

    async def list_models(self) -> list[dict]:
        """드롭다운용 모델 목록 — API에서 받고, 못 받으면 MODELS. 10분 동안 기억한다.

        날짜 접미 판(gpt-5-mini-2025-08-07)은 별칭이 따로 있으므로 뺀다.
        """
        now = time.time()
        # 요청 키(또는 원격 요청)로 받은 목록은 공용 캐시와 섞지 않는다(llm/credentials.py)
        shared = not credentials.request_scoped()
        if shared and self._models_cache and now - self._models_cache[0] < self._MODELS_TTL:
            return self._models_cache[1]
        known = {m["name"]: m for m in self.MODELS}
        result: Optional[list[dict]] = None
        try:
            client = self._create_client()
            page = await client.models.list()
            ids = sorted(
                {
                    m.id
                    for m in page.data
                    if self._MODEL_KEEP.match(m.id)
                    and not self._MODEL_DROP.search(m.id)
                    and not self._DATED.search(m.id)
                },
                reverse=True,
            )
            if ids:
                result = [
                    {
                        "name": i,
                        "vision": known.get(i, {}).get("vision", not i.startswith("o")),
                        "cost": known.get(i, {}).get("cost", "unknown"),
                    }
                    for i in ids
                ]
        except Exception as e:  # noqa: BLE001 — 목록을 못 받아도 폴백으로 화면은 뜬다
            logging.getLogger(__name__).debug("OpenAI 모델 목록 조회 실패: %s", e)
        if result is None:
            result = [
                {"name": m["name"], "vision": m["vision"], "cost": m["cost"]} for m in self.MODELS
            ]
        if shared:
            self._models_cache = (now, result)
        return result

    def _estimate_cost(
        self, model: str, tokens_in: Optional[int], tokens_out: Optional[int]
    ) -> float:
        """토큰 수로 비용 추정."""
        pricing = self.PRICING.get(model, {"input": 0.0004, "output": 0.0016})
        cost = (tokens_in or 0) / 1000 * pricing["input"] + (tokens_out or 0) / 1000 * pricing[
            "output"
        ]
        return round(cost, 6)

    async def call(
        self,
        prompt,
        *,
        system=None,
        response_format="text",
        model=None,
        max_tokens=4096,
        purpose="text",
        **kwargs,
    ) -> LlmResponse:
        """OpenAI Chat Completions API로 텍스트 생성."""
        import openai

        selected_model = model or self.default_model()
        if not model:
            await self._check_default_model(selected_model)
        client = self._create_client()

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        create_kwargs = {
            "model": selected_model,
            "messages": messages,
            **self._text_reasoning_kwargs(selected_model, kwargs),
        }
        # OpenAI 최신 모델(gpt-5, o3 등)은 max_tokens 대신
        # max_completion_tokens를 사용한다.
        # 구형 모델 호환을 위해 먼저 max_completion_tokens를 시도하고,
        # 실패하면 max_tokens로 폴백한다.
        create_kwargs["max_completion_tokens"] = max_tokens + self._reasoning_extra_tokens(
            selected_model, kwargs
        )
        if response_format == "json":
            create_kwargs["response_format"] = {"type": "json_object"}

        t0 = time.monotonic()
        try:
            response = await client.chat.completions.create(**create_kwargs)
        except openai.BadRequestError as e:
            if "max_completion_tokens" in str(e):
                # 구형 모델: max_tokens로 폴백
                del create_kwargs["max_completion_tokens"]
                create_kwargs["max_tokens"] = max_tokens
                response = await client.chat.completions.create(**create_kwargs)
            elif "reasoning_effort" in create_kwargs and self._reasoning_rejected(e):
                # 이 모델·프록시가 추론 강도를 모른다 — 빼고 한 번 더(답은 모델 기본 강도)
                del create_kwargs["reasoning_effort"]
                response = await client.chat.completions.create(**create_kwargs)
            elif "response_format" in create_kwargs and self._json_mode_rejected(e):
                # JSON 형식 강제를 모르는 서버 — 빼고 한 번만 더(프롬프트가 JSON을 요구한다)
                del create_kwargs["response_format"]
                response = await client.chat.completions.create(**create_kwargs)
            else:
                raise
        elapsed = time.monotonic() - t0

        choice = response.choices[0] if response.choices else None
        message = choice.message if choice else None
        text = (message.content if message else "") or ""
        finish_reason = getattr(choice, "finish_reason", None) if choice else None
        finish_reason_s = str(finish_reason or "").lower()

        if response_format == "json" and finish_reason_s in ("length", "max_tokens"):
            raise LlmProviderError(
                f"OpenAI JSON output truncated (finish_reason={finish_reason_s}, "
                f"max_tokens={max_tokens})"
            )
        if response_format == "json" and not text.strip():
            raise LlmProviderError(
                f"OpenAI empty JSON output (finish_reason={finish_reason_s}, "
                f"max_tokens={max_tokens})"
            )

        tokens_in = response.usage.prompt_tokens if response.usage else None
        tokens_out = response.usage.completion_tokens if response.usage else None

        return LlmResponse(
            text=text or "",
            provider=self.provider_id,
            model=response.model or selected_model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=self._estimate_cost(selected_model, tokens_in, tokens_out),
            elapsed_sec=round(elapsed, 2),
            raw={"id": response.id, "finish_reason": finish_reason_s},
        )

    async def call_stream(
        self,
        prompt,
        *,
        system=None,
        response_format="text",
        model=None,
        max_tokens=4096,
        purpose="text",
        progress_callback=None,
        **kwargs,
    ) -> LlmResponse:
        """OpenAI 네이티브 스트리밍. stream=True로 청크 단위 수신.

        왜 네이티브 스트리밍을 사용하는가:
            OpenAI SDK는 stream=True를 지원하며, 토큰이 생성될 때마다
            delta.content로 부분 응답을 받을 수 있다.
            이를 통해 실시간 진행률 표시가 가능하다.
        """
        import openai

        selected_model = model or self.default_model()
        if not model:
            await self._check_default_model(selected_model)
        client = self._create_client()

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        create_kwargs = {
            "model": selected_model,
            "messages": messages,
            "stream": True,
            "max_completion_tokens": max_tokens
            + self._reasoning_extra_tokens(selected_model, kwargs),
            **self._text_reasoning_kwargs(selected_model, kwargs),
        }
        if response_format == "json":
            create_kwargs["response_format"] = {"type": "json_object"}

        t0 = time.monotonic()
        full_text = ""
        tokens_out = 0
        last_report = t0
        finish_reason = ""

        try:
            stream = await client.chat.completions.create(**create_kwargs)
        except openai.BadRequestError as e:
            if "max_completion_tokens" in str(e):
                del create_kwargs["max_completion_tokens"]
                create_kwargs["max_tokens"] = max_tokens
                stream = await client.chat.completions.create(**create_kwargs)
            elif "reasoning_effort" in create_kwargs and self._reasoning_rejected(e):
                del create_kwargs["reasoning_effort"]
                stream = await client.chat.completions.create(**create_kwargs)
            elif "response_format" in create_kwargs and self._json_mode_rejected(e):
                del create_kwargs["response_format"]
                stream = await client.chat.completions.create(**create_kwargs)
            else:
                raise

        async for chunk in stream:
            choice = chunk.choices[0] if chunk.choices else None
            if choice and getattr(choice, "finish_reason", None):
                finish_reason = str(choice.finish_reason).lower()
            delta = choice.delta if choice else None
            if delta and delta.content:
                full_text += delta.content
                tokens_out += 1

                now = time.monotonic()
                if progress_callback and (now - last_report) >= 1.0:
                    last_report = now
                    progress_callback(
                        {
                            "type": "progress",
                            "elapsed_sec": round(now - t0, 1),
                            "tokens": tokens_out,
                            "provider": self.provider_id,
                        }
                    )

        elapsed = time.monotonic() - t0

        if response_format == "json" and finish_reason in ("length", "max_tokens"):
            raise LlmProviderError(
                f"OpenAI stream JSON output truncated (finish_reason={finish_reason}, "
                f"max_tokens={max_tokens})"
            )
        if response_format == "json" and not full_text.strip():
            raise LlmProviderError(
                f"OpenAI stream empty JSON output (finish_reason={finish_reason}, "
                f"max_tokens={max_tokens})"
            )

        return LlmResponse(
            text=full_text,
            provider=self.provider_id,
            model=selected_model,
            tokens_in=None,
            tokens_out=tokens_out,
            cost_usd=self._estimate_cost(selected_model, None, tokens_out),
            elapsed_sec=round(elapsed, 2),
            raw={"stream": True, "finish_reason": finish_reason},
        )

    async def call_with_image(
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
        """OpenAI Vision으로 이미지 분석.

        이미지는 base64 data URI로 전달한다.
        """
        import openai

        # 기본 모델은 default_model()로 — 클래스 상수(DEFAULT_MODEL)를 직접 읽으면 .env로 고른
        # 모델·서브클래스의 기본이 이미지 호출에서만 무시된다(텍스트·스트리밍 경로와 같게 맞춤).
        # 확인(_check_default_model)은 클라이언트를 만들기 전에 — 못 쓰면 아무 데도 접속하지 않는다.
        selected_model = model or self.default_model()
        if not model:
            await self._check_default_model(selected_model)
        client = self._create_client()

        b64_data = base64.b64encode(image).decode("ascii")
        data_uri = f"data:{image_mime};base64,{b64_data}"

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": data_uri},
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        )

        # 사고 예산을 답변 예산에 더한다 (D-083). OpenAI 추론 모델은 추론 토큰이
        # max_completion_tokens 안에서 소모된다. 사고 강도는 reasoning_effort로
        # 조절하는데, 추론 모델이 아닌 곳에 보내면 400이 나므로 모델을 가려 보낸다.
        think, thinking_budget = thinking_options(kwargs)
        create_kwargs = self._vision_create_kwargs(
            selected_model, messages, max_tokens + thinking_budget, response_format, think
        )

        t0 = time.monotonic()
        try:
            response = await client.chat.completions.create(**create_kwargs)
        except openai.BadRequestError as e:
            if "max_completion_tokens" in str(e):
                create_kwargs["max_tokens"] = create_kwargs.pop("max_completion_tokens")
                response = await client.chat.completions.create(**create_kwargs)
            elif "response_format" in create_kwargs and self._json_mode_rejected(e):
                del create_kwargs["response_format"]
                response = await client.chat.completions.create(**create_kwargs)
            else:
                raise
        elapsed = time.monotonic() - t0

        choice = response.choices[0] if response.choices else None
        text = (choice.message.content if choice else "") or ""
        finish_reason = str(getattr(choice, "finish_reason", "") or "").lower()
        # 잘림·빈 응답은 실패로 드러낸다 (D-083 원칙 3). 텍스트 경로와 동일.
        if response_format == "json" and finish_reason in ("length", "max_tokens"):
            raise LlmProviderError(
                f"OpenAI vision JSON output {TRUNCATED_MARK} (finish_reason={finish_reason}, "
                f"max_tokens={max_tokens}, thinking_budget={thinking_budget})"
            )
        if response_format == "json" and not text.strip():
            raise LlmProviderError(
                f"OpenAI vision empty JSON output (finish_reason={finish_reason}, "
                f"max_tokens={max_tokens})"
            )
        tokens_in = response.usage.prompt_tokens if response.usage else None
        tokens_out = response.usage.completion_tokens if response.usage else None

        return LlmResponse(
            text=text,
            provider=self.provider_id,
            model=response.model or selected_model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=self._estimate_cost(selected_model, tokens_in, tokens_out),
            elapsed_sec=round(elapsed, 2),
            raw={"id": response.id, "finish_reason": finish_reason},
        )

    @staticmethod
    def _is_reasoning_model(model: str) -> bool:
        """reasoning_effort를 받는 모델인가. o-계열과 gpt-5·gpt-6 계열이 받는다.

        gpt-6은 D-143(2026-10-18)에 더했다 — ChatGPT 계정 기본이 gpt-6.1-sol이 되면서, 여기서
        거짓이면 사용자가 정한 추론 강도(medium)가 조용히 빠진다.
        """
        name = (model or "").lower()
        return name.startswith(("o1", "o3", "o4", "gpt-5", "gpt-6"))

    @classmethod
    def _vision_create_kwargs(
        cls, model: str, messages: list, max_completion_tokens: int, response_format: str, think
    ) -> dict:
        """비전 호출 인자를 조립한다. 순수 함수라 테스트로 고정한다.

        입력: 모델, 메시지, 상한(답변+사고), 응답 형식, think(None|bool|str)
        출력: client.chat.completions.create(**kwargs)에 넘길 dict

        reasoning_effort 대응:
          - think=None        → 보내지 않는다 (모델 기본)
          - think=False       → gpt-5/-mini/-nano는 "minimal", 그 외 추론 모델은 "low"(최소치)
          - think=True        → "medium"
          - think="low" 등    → 그대로
          추론 모델이 아니면 어떤 경우에도 보내지 않는다 — 400으로 호출이 죽는다.
        """
        kwargs = {
            "model": model,
            "messages": messages,
            "max_completion_tokens": max_completion_tokens,
        }
        if response_format == "json":
            kwargs["response_format"] = {"type": "json_object"}
        if think is not None and cls._is_reasoning_model(model):
            if isinstance(think, str):
                kwargs["reasoning_effort"] = think
            elif think:
                kwargs["reasoning_effort"] = "medium"
            else:
                kwargs["reasoning_effort"] = "minimal" if cls._accepts_minimal(model) else "low"
        return kwargs

    @staticmethod
    def _accepts_minimal(model: str) -> bool:
        """reasoning_effort="minimal"을 받는 모델인가.

        gpt-5·gpt-5-mini·gpt-5-nano(및 날짜 접미 판)만 받는다. gpt-5.1·5.2는
        none|low|medium|high 계열이라 "minimal"을 거부한다(400). gpt-6 세대도 minimal이 없다
        (6.2는 low~max, 6.1-terra·6-luna는 none~max — 공식 모델 표, 2026-11-29). 사고 끔이 OCR의
        기본값이라 이 판정이 틀리면 기본 경로가 통째로 죽는다.
        """
        name = (model or "").lower()
        base = name.split("-20", 1)[0]  # 날짜 접미 제거: gpt-5-mini-2025-08-07 → gpt-5-mini
        return base in ("gpt-5", "gpt-5-mini", "gpt-5-nano")

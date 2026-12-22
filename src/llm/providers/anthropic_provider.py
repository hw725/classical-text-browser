"""Anthropic Provider (4순위).

Anthropic Claude API 직접 호출. 최후 수단.
유료지만 가장 안정적. 고전 한문 분석에 Claude가 가장 정확할 수 있다.
"""

import base64
import copy
import json
import logging
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .. import credentials, provider_catalog
from .base import (
    TRUNCATED_MARK,
    BaseLlmProvider,
    LlmProviderError,
    LlmResponse,
    thinking_options,
)

# 고정 사고 예산(budget_tokens)을 받는 앞 세대 모델의 이름 머리. 그 밖은 adaptive다.
_BUDGET_THINKING_MODELS = (
    "claude-3",
    "claude-haiku-4-5",
    "claude-sonnet-4-5",
    "claude-opus-4-5",
    "claude-opus-4-1",
    "claude-opus-4-0",
    "claude-sonnet-4-0",
    "claude-opus-4-2025",
    "claude-sonnet-4-2025",
)

# 《사고 끔》을 모델마다 어떻게 보내는가 — 표는 JSON 한 곳(D-160).
# 왜 파일인가: 웹 판(web/js/llm.js)도 같은 표로 고쳐야 하고, 대조 시험이 같은 파일을 읽게 하려고.
_THINKING_OFF_PATH = Path(__file__).resolve().parent.parent / "anthropic_thinking_off.json"
# 날짜 접미(claude-haiku-4-5-20251001의 -20251001). 떼고 나서 표와 정확히 맞춘다.
_DATE_SUFFIX = re.compile(r"-\d{8}$")


@lru_cache(maxsize=1)
def _thinking_off_table() -> dict[str, dict]:
    """JSON 표를 {모델 이름: 보낼 인자} 한 겹 dict로 펴서 돌려준다(한 번만 읽는다).

    입력: 없음(파일 `src/llm/anthropic_thinking_off.json`).
    출력: {"claude-sonnet-5-5": {"thinking": {"type": "between_tools"}}, ...}
    """
    raw = json.loads(_THINKING_OFF_PATH.read_text(encoding="utf-8"))
    table: dict[str, dict] = {}
    for send_key, names in raw["models"].items():
        for name in names:
            table[name] = raw["send"][send_key]
    return table


class AnthropicProvider(BaseLlmProvider):
    """Anthropic Claude API 직접 호출."""

    # 이름·과금·설정 방법·키 칸·기본 모델 칸은 연결 정의(src/llm/providers.json)에서 온다
    # (BaseLlmProvider.__init_subclass__). 키는 화면(설정 ▸ LLM 연결)에서 넣는다(D-102·D-153).
    provider_id = "anthropic"
    supports_image = True
    DEFAULT_MODEL = provider_catalog.builtin_model("anthropic")

    def default_model(self) -> str:
        """모델을 지정하지 않은 호출(「자동」)이 쓸 모델. .env ANTHROPIC_MODEL이 있으면 그것."""
        return (self.config.get("anthropic_model") or "").strip() or self.DEFAULT_MODEL

    # 목록은 API(/v1/models)에서 받는다 — 손으로 적은 목록은 반년이면 낡는다(2026-09-05:
    # 목록이 sonnet-4 하나였다). 아래는 API를 못 부를 때의 폴백이자 층(cost) 힌트다.
    # 가격은 공식 표에서 확인한 것만 적는다 — 없는 모델은 _estimate_cost의 기본값으로 추정한다.
    # 앞 넷은 2026-11-29 공식 모델 개요(platform.claude.com/docs/en/about-claude/models/overview)의
    # 현행 세대다(D-159, 모두 이미지 입력·adaptive 사고). 그 뒤 앞 세대는 지우지 않는다 — 서고
    # .env ANTHROPIC_MODEL에 옛 이름이 적혀 있을 수 있다.
    MODELS = [
        {"name": "claude-sonnet-5-5", "vision": True, "cost": "medium"},
        {"name": "claude-haiku-5-5", "vision": True, "cost": "low"},
        {"name": "claude-opus-5-5", "vision": True, "cost": "high"},
        {"name": "claude-opus-5-6", "vision": True, "cost": "high"},
        {"name": "claude-sonnet-5-6", "vision": True, "cost": "medium"},
        {"name": "claude-fable-5-2", "vision": True, "cost": "high"},
        {"name": "claude-haiku-4-5-20251001", "vision": True, "cost": "low"},
        {"name": "claude-sonnet-5", "vision": True, "cost": "medium"},
        {"name": "claude-opus-5", "vision": True, "cost": "high"},
        {"name": "claude-fable-5-1", "vision": True, "cost": "high"},
    ]

    # 대략적 가격 (1K tokens 기준, USD). 확인된 것만 —
    # 출처: platform.claude.com/docs/en/about-claude/pricing (2026-11-29).
    # Haiku 5.5는 프롬프트 10만 토큰 이하 값이다(그 위는 입력 0.0005·출력 0.0025).
    PRICING = {
        "claude-sonnet-5-5": {"input": 0.002, "output": 0.01},
        "claude-haiku-5-5": {"input": 0.0001, "output": 0.0005},
        "claude-opus-5-5": {"input": 0.004, "output": 0.02},
        # 5.6 두 모델은 5.5와 같은 값이다(2026-12-22 확인).
        "claude-opus-5-6": {"input": 0.004, "output": 0.02},
        "claude-sonnet-5-6": {"input": 0.002, "output": 0.01},
        "claude-fable-5-2": {"input": 0.008, "output": 0.04},
        "claude-sonnet-5": {"input": 0.002, "output": 0.01},
        "claude-opus-5": {"input": 0.005, "output": 0.025},
        "claude-fable-5-1": {"input": 0.01, "output": 0.05},
        "claude-haiku-4-5-20251001": {"input": 0.001, "output": 0.005},
        "claude-sonnet-4-20250514": {"input": 0.003, "output": 0.015},
    }

    _models_cache: Optional[tuple[float, list[dict]]] = None
    _MODELS_TTL = 600.0

    @staticmethod
    def _cost_tier(model_id: str) -> str:
        if "haiku" in model_id:
            return "low"
        if "sonnet" in model_id:
            return "medium"
        return "high"

    async def list_models(self) -> list[dict]:
        """드롭다운용 모델 목록 — API에서 받고, 못 받으면 MODELS.

        날짜 접미가 붙은 id(claude-haiku-4-5-20251001)도 그대로 둔다 — Anthropic은 별칭이 없는
        모델이 있다. 10분 동안 기억한다.
        """
        now = time.time()
        # 요청 키(또는 원격 요청)로 받은 목록은 공용 캐시와 섞지 않는다(llm/credentials.py)
        shared = not credentials.request_scoped()
        if shared and self._models_cache and now - self._models_cache[0] < self._MODELS_TTL:
            return self._models_cache[1]
        result: Optional[list[dict]] = None
        api_key = self.config.get_api_key("anthropic")
        if api_key:
            try:
                import anthropic

                client = anthropic.AsyncAnthropic(api_key=api_key)
                page = await client.models.list(limit=100)
                ids = sorted(
                    {m.id for m in page.data if str(m.id).startswith("claude-")}, reverse=True
                )
                if ids:
                    result = [{"name": i, "vision": True, "cost": self._cost_tier(i)} for i in ids]
            except Exception as e:  # noqa: BLE001 — 목록을 못 받아도 폴백으로 화면은 뜬다
                logging.getLogger(__name__).debug("Anthropic 모델 목록 조회 실패: %s", e)
        if result is None:
            result = [dict(m) for m in self.MODELS]
        if shared:
            self._models_cache = (now, result)
        return result

    async def is_available(self) -> bool:
        """ANTHROPIC_API_KEY가 설정되어 있는지 확인."""
        return bool(self.config.get_api_key("anthropic"))

    def _estimate_cost(
        self, model: str, tokens_in: Optional[int], tokens_out: Optional[int]
    ) -> float:
        """토큰 수로 비용 추정."""
        pricing = self.PRICING.get(model, {"input": 0.003, "output": 0.015})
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
        """Claude API로 텍스트 생성."""
        import anthropic

        api_key = self.config.get_api_key("anthropic")
        if not api_key:
            raise LlmProviderError("ANTHROPIC_API_KEY가 설정되지 않았습니다.")

        client = anthropic.AsyncAnthropic(api_key=api_key)
        selected_model = model or self.default_model()

        messages = [{"role": "user", "content": prompt}]

        create_kwargs = {
            "model": selected_model,
            "max_tokens": max_tokens,
            "system": system or "",
            "messages": messages,
        }
        # 사고를 켜라고 하지 않았으면(think=None/False) 모델에 맞게 끈다(D-074·D-160).
        # 아무것도 안 보내면 현행 모델은 adaptive 사고가 켜져 max_tokens와 요금을 먹는다.
        # think=True의 텍스트 경로는 예전대로 사고 설정을 따로 보내지 않는다(모델 기본 = adaptive).
        think, _ = thinking_options(kwargs)
        if not think:
            create_kwargs.update(self.thinking_off_config(selected_model))

        t0 = time.monotonic()
        response = await client.messages.create(**create_kwargs)
        elapsed = time.monotonic() - t0

        # 현행 모델은 사고가 기본으로 켜져 있어 첫 블록이 thinking일 수 있다 — text 블록만 고른다.
        text = self._text_from_content(response.content)
        stop_reason = str(getattr(response, "stop_reason", "") or "")
        # 이미지 경로·Gemini와 같은 규칙(D-083 원칙 3): JSON이 잘렸거나 비었으면 실패로 드러낸다.
        # 사고를 끌 수 없는 모델(Opus 5.6 등)은 사고 토큰이 max_tokens를 먼저 써서 답이 잘리기 쉽다.
        if response_format == "json" and stop_reason == "max_tokens":
            raise LlmProviderError(
                f"Anthropic JSON output {TRUNCATED_MARK} (stop_reason={stop_reason}, "
                f"max_tokens={max_tokens})"
            )
        if response_format == "json" and not text.strip():
            raise LlmProviderError(
                f"Anthropic empty JSON output (stop_reason={stop_reason}, max_tokens={max_tokens})"
            )
        tokens_in = response.usage.input_tokens
        tokens_out = response.usage.output_tokens

        return LlmResponse(
            text=text,
            provider=self.provider_id,
            model=response.model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=self._estimate_cost(selected_model, tokens_in, tokens_out),
            elapsed_sec=round(elapsed, 2),
            raw={"id": response.id, "stop_reason": stop_reason},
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
        """Claude Vision으로 이미지 분석."""
        import anthropic

        api_key = self.config.get_api_key("anthropic")
        if not api_key:
            raise LlmProviderError("ANTHROPIC_API_KEY가 설정되지 않았습니다.")

        client = anthropic.AsyncAnthropic(api_key=api_key)
        selected_model = model or self.default_model()

        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": image_mime,
                            "data": base64.b64encode(image).decode("ascii"),
                        },
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        ]

        # 사고 예산을 답변 예산에 더한다 (D-083). Anthropic은 max_tokens가
        # budget_tokens보다 커야 한다는 제약이 있는데, 더해서 잡으면 항상 성립한다.
        think, thinking_budget = thinking_options(kwargs)
        create_kwargs = self._vision_create_kwargs(
            selected_model, messages, system, max_tokens, think, thinking_budget
        )

        t0 = time.monotonic()
        response = await client.messages.create(**create_kwargs)
        elapsed = time.monotonic() - t0

        text = self._text_from_content(response.content)
        stop_reason = str(getattr(response, "stop_reason", "") or "")
        # 잘림·빈 응답은 실패로 드러낸다 (D-083 원칙 3).
        if response_format == "json" and stop_reason == "max_tokens":
            raise LlmProviderError(
                f"Anthropic vision JSON output {TRUNCATED_MARK} (stop_reason={stop_reason}, "
                f"max_tokens={max_tokens}, thinking_budget={thinking_budget})"
            )
        if response_format == "json" and not text.strip():
            raise LlmProviderError(
                f"Anthropic vision empty JSON output (stop_reason={stop_reason}, "
                f"max_tokens={max_tokens})"
            )
        tokens_in = response.usage.input_tokens
        tokens_out = response.usage.output_tokens

        return LlmResponse(
            text=text,
            provider=self.provider_id,
            model=response.model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=self._estimate_cost(selected_model, tokens_in, tokens_out),
            elapsed_sec=round(elapsed, 2),
            raw={"id": response.id, "stop_reason": stop_reason},
        )

    @staticmethod
    def _text_from_content(content) -> str:
        """응답 content 블록에서 **text 블록만** 모아 본문을 만든다.

        왜 content[0].text를 쓰지 않는가:
            사고를 켜면 첫 블록이 thinking 블록이다. content[0].text는 거기서
            AttributeError로 죽거나, SDK 버전에 따라 사고문을 본문으로 돌려준다.
            후자는 D-074가 막은 바로 그 오염이다. 블록 type을 보고 고른다.
        """
        parts = []
        for block in content or []:
            if getattr(block, "type", None) == "text":
                parts.append(getattr(block, "text", "") or "")
        return "".join(parts)

    @staticmethod
    def _uses_thinking_budget(model: str) -> bool:
        """이 모델이 옛 사고 형식(budget_tokens)을 쓰는가.

        Claude 4.6 이후 모델은 `thinking: {"type": "adaptive"}`만 받는다 — Sonnet 5·5.5,
        Opus 4.7 이후, Fable·Haiku 5.5는 budget_tokens를 400으로 거부한다. 고정 예산을
        받는 것은 그 앞 세대뿐이라 그쪽을 이름으로 가린다(모르는 새 모델은 adaptive).
        """
        m = (model or "").lower()
        return m.startswith(_BUDGET_THINKING_MODELS)

    @staticmethod
    def _vision_create_kwargs(
        model: str, messages: list, system, max_tokens: int, think, thinking_budget: int
    ) -> dict:
        """비전 호출 인자를 조립한다. 순수 함수라 테스트로 고정한다.

        think가 켜져 있으면 max_tokens를 사고 예산 N만큼 늘리고(사고도 max_tokens에서 나간다),
        모델에 맞는 사고 설정을 넣는다:
          - 현행 모델(4.6 이후): thinking={"type":"adaptive"} — 깊이는 모델이 정한다.
            budget_tokens를 보내면 400이다.
          - 앞 세대(Haiku 4.5 등): thinking={"type":"enabled","budget_tokens":N}, 최소 1024.
        think=False/None이면 `thinking_off_config(model)`로 모델에 맞게 끈다(D-160) —
        현행 모델은 필드가 없으면 adaptive 사고가 켜지기 때문이다. 끄는 방법은 모델마다 달라
        (disabled가 400인 모델, 아예 못 끄는 모델이 있다) 표 하나로 가린다.
        """
        # 실제로 보내는 예산(최소 1024)을 상한에도 더한다. 원값을 더하면 예산이
        # 1024 미만일 때 max_tokens ≤ budget_tokens가 되어 400이 난다.
        budget = max(1024, thinking_budget) if think else 0
        kwargs = {
            "model": model,
            "max_tokens": max_tokens + budget,
            "system": system or "",
            "messages": messages,
        }
        if think:
            if AnthropicProvider._uses_thinking_budget(model):
                kwargs["thinking"] = {"type": "enabled", "budget_tokens": budget}
            else:
                kwargs["thinking"] = {"type": "adaptive"}
        else:
            kwargs.update(AnthropicProvider.thinking_off_config(model))
        return kwargs

    @staticmethod
    def thinking_off_config(model: Optional[str]) -> dict:
        """《사고 끔》일 때 messages.create에 더할 인자. 표는 `src/llm/anthropic_thinking_off.json`.

        입력: 모델 id(날짜 접미·대소문자·앞뒤 공백은 정리한다).
        출력: 더할 인자 dict — 다음 넷 중 하나(돌려준 dict는 사본이라 고쳐도 표가 안 바뀐다):
          - {"thinking": {"type": "between_tools"}} — Sonnet 5.5. "disabled"는 400이고, 이것이
            가장 낮은 단계(맨 앞 사고를 끈다). effort high 이하에서만 받는다 — 이 앱은 Anthropic에
            effort를 따로 올려 보내지 않으므로(기본 high) 언제나 성립한다.
          - {"thinking": {"type": "disabled"}} — Haiku 5.5·Opus 5·Sonnet 5·4.x 세대.
            4.6 이하는 필드가 없어도 꺼져 있지만, 보내도 같은 뜻이라 표를 단순하게 둔다.
          - {"output_config": {"effort": "low"}} — Opus 5.6·5.5, Sonnet 5.6, Fable, Mythos.
            사고를 끌 수 없다
            (between_tools·disabled 모두 400). 깊이만 가장 낮게 줄인다.
          - {} — 표에 없는 이름. 끄는 값을 잘못 보내면 400으로 호출이 통째로 죽으므로,
            모르는 새 모델에는 모델 기본(대개 adaptive)을 그대로 두는 쪽이 덜 위험하다.

        왜 접두어가 아니라 정확히 맞추는가:
            `claude-sonnet-5`는 `claude-sonnet-5-5`의 머리다. 접두어로 맞추면 Sonnet 5.5에
            "disabled"가 가서 400이 난다.
        """
        m = _DATE_SUFFIX.sub("", (model or "").strip().lower())
        return copy.deepcopy(_thinking_off_table().get(m, {}))

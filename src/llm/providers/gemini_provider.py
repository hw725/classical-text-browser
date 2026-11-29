"""Gemini Provider.

Google Gemini API 호출 (google-genai SDK).
비전(이미지 분석) 지원.

환경변수: GOOGLE_API_KEY
"""

import inspect
import logging
import re
import time
from typing import Optional

from .. import provider_catalog
from .base import (
    TRUNCATED_MARK,
    BaseLlmProvider,
    LlmProviderError,
    LlmResponse,
    thinking_options,
)


class GeminiProvider(BaseLlmProvider):
    """Google Gemini API 호출. 비전 포함."""

    # 이름·과금·설정 방법·키 칸·기본 모델 칸은 연결 정의(src/llm/providers.json)에서 온다
    # (BaseLlmProvider.__init_subclass__). 기본 모델은 서고 .env GEMINI_MODEL(③에서 고른다)이
    # 이기고, 비우면 DEFAULT_MODEL.
    provider_id = "gemini"
    supports_image = True
    DEFAULT_MODEL = provider_catalog.builtin_model("gemini")

    def default_model(self) -> str:
        """모델을 지정하지 않은 호출(「자동」)이 쓸 모델. .env GEMINI_MODEL이 있으면 그것."""
        return (self.config.get("gemini_model") or "").strip() or self.DEFAULT_MODEL

    # 손 목록 — API(models.list)를 못 부를 때의 폴백이자 층(cost)·단가 힌트다.
    # 앞 다섯은 2026-11-29 공식 문서의 현행 세대(D-159): Gemini 4 넷(모두 Text·Image·PDF 입력)과
    # 바로 앞 세대 Flash. 단가(1K 토큰당 USD)는 aistudio.google.com/docs/pricing의 Standard 값이다.
    # 예정된 인상이 적힌 모델(carbon·argon 12/1, 3.8-flash 2027-01-01)은 오른 뒤 값을 적는다 —
    # 예산 추정은 낮게 잡는 것보다 높게 잡는 쪽이 덜 위험하다.
    # 그 뒤는 앞 세대 — 지우지 않는다(서고 .env GEMINI_MODEL에 옛 이름이 적혀 있을 수 있다).
    MODELS = [
        {
            "name": "gemini-4-hydrogen",
            "vision": True,
            "cost": "low",
            "input": 0.0015,
            "output": 0.0075,
        },
        {"name": "gemini-4-carbon", "vision": True, "cost": "high", "input": 0.004, "output": 0.02},
        {"name": "gemini-4-neon", "vision": True, "cost": "medium", "input": 0.003,
         "output": 0.015},
        {"name": "gemini-4-argon", "vision": True, "cost": "high", "input": 0.004, "output": 0.02},
        {
            "name": "gemini-3.8-flash",
            "vision": True,
            "cost": "low",
            "input": 0.0015,
            "output": 0.0075,
        },
        {
            "name": "gemini-2.5-flash",
            "vision": True,
            "cost": "lowest",
            "input": 0.00015,
            "output": 0.0006,
        },
        {"name": "gemini-2.5-pro", "vision": True, "cost": "low", "input": 0.00125, "output": 0.01},
        {
            "name": "gemini-3-flash-preview",
            "vision": True,
            "cost": "low",
            "input": 0.00015,
            "output": 0.0006,
        },
        {
            "name": "gemini-3-pro-preview",
            "vision": True,
            "cost": "medium",
            "input": 0.00125,
            "output": 0.01,
        },
        {
            "name": "gemini-3.1-pro-preview",
            "vision": True,
            "cost": "high",
            "input": 0.00125,
            "output": 0.01,
        },
    ]

    PRICING = {m["name"]: {"input": m["input"], "output": m["output"]} for m in MODELS}

    @staticmethod
    def _normalize_finish_reason(reason) -> str:
        if reason is None:
            return ""
        if hasattr(reason, "name"):
            reason = reason.name
        return str(reason).strip().lower()

    @classmethod
    def _extract_finish_reason(cls, response_obj) -> str:
        candidates = getattr(response_obj, "candidates", None) or []
        if not candidates:
            return ""
        reason = getattr(candidates[0], "finish_reason", None)
        return cls._normalize_finish_reason(reason)

    @staticmethod
    def _is_truncated_finish_reason(reason: str) -> bool:
        if not reason:
            return False
        return any(token in reason for token in ("max_tokens", "length", "token_limit"))

    async def is_available(self) -> bool:
        """GOOGLE_API_KEY가 설정되어 있는지 확인."""
        return bool(self.config.get_api_key("gemini"))

    # API 목록에서 뺄 것 — 글을 만들지 않는 모델(임베딩·이미지·음성·실시간·영상 생성 등).
    # 남기는 조건은 supported_actions에 generateContent가 있는 것이고, 이 정규식은 그 가운데
    # 대화·이미지 읽기에 못 쓰는 특수 판을 한 번 더 거른다.
    _MODEL_DROP = re.compile(r"embedding|imagen|image-generation|-image|tts|audio|live|veo|aqa")
    _models_cache: Optional[tuple[float, list[dict]]] = None
    _MODELS_TTL = 600.0
    _LIST_TIMEOUT_SEC = 5.0  # 설정 화면이 기다린다 — 못 받으면 손 목록으로
    _LIST_MAX = 500  # 쪽을 끝없이 넘기지 않게

    async def list_models(self) -> list[dict]:
        """드롭다운용 모델 목록 — API(`client.aio.models.list()`)에서 받고, 못 받으면 MODELS.

        google-genai(3.6.1에서 확인, `google/genai/models.py` AsyncModels.list)는
        `AsyncPager[types.Model]`을 돌려준다. Model의 `name`은 `models/gemini-2.5-flash` 꼴,
        `supported_actions`는 `["generateContent", "countTokens", …]` 꼴의 문자열 목록이다.
        비전 여부는 API가 주지 않는다 — 손 목록에 있으면 그 값, 없으면 gemini-*는 True(이 계열은
        이미지 입력을 받는다), 그 밖은 None(모름). 10분 동안 기억한다(요청 키로 받은 목록은 따로).
        """
        import asyncio

        from .. import credentials

        now = time.time()
        shared = not credentials.request_scoped()
        if shared and self._models_cache and now - self._models_cache[0] < self._MODELS_TTL:
            return self._models_cache[1]
        fixed = [{"name": m["name"], "vision": m["vision"], "cost": m["cost"]} for m in self.MODELS]
        api_key = self.config.get_api_key("gemini")
        if not api_key:
            return fixed
        try:
            names = await asyncio.wait_for(self._fetch_model_names(api_key), self._LIST_TIMEOUT_SEC)
        except Exception as e:  # noqa: BLE001 — 목록을 못 받아도 손 목록으로 화면은 뜬다
            logging.getLogger(__name__).debug(
                "Gemini 모델 목록 조회 실패: %s", credentials.scrub(str(e))
            )
            return fixed
        if not names:
            return fixed
        known = {m["name"]: m for m in self.MODELS}
        result = [
            {
                "name": n,
                "vision": known[n]["vision"] if n in known
                else (True if n.startswith("gemini-") else None),
                "cost": known.get(n, {}).get("cost", "unknown"),
            }
            for n in sorted(names, reverse=True)
        ]
        if shared:
            self._models_cache = (now, result)
        return result

    async def _fetch_model_names(self, api_key: str) -> list[str]:
        """API에서 글 생성(generateContent)을 받는 모델 이름들(`models/` 접두를 뗀 것)."""
        from google import genai

        client = genai.Client(api_key=api_key)
        pager = await client.aio.models.list(config={"page_size": 100})
        out: list[str] = []
        seen = 0
        async for m in pager:
            seen += 1
            if seen > self._LIST_MAX:
                break
            name = str(getattr(m, "name", "") or "")
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" not in actions:
                continue
            short = name.split("/", 1)[1] if name.startswith("models/") else name
            if short and not self._MODEL_DROP.search(short):
                out.append(short)
        return list(dict.fromkeys(out))

    def _estimate_cost(
        self, model: str, tokens_in: Optional[int], tokens_out: Optional[int]
    ) -> float:
        """토큰 수로 비용 추정."""
        pricing = self.PRICING.get(model, {"input": 0.00015, "output": 0.0006})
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
        """Gemini API로 텍스트 생성.

        google-genai SDK의 비동기 인터페이스 사용:
          client.aio.models.generate_content()
        """
        from google import genai
        from google.genai import types

        api_key = self.config.get_api_key("gemini")
        if not api_key:
            raise LlmProviderError("GOOGLE_API_KEY가 설정되지 않았습니다.")

        client = genai.Client(api_key=api_key)
        selected_model = model or self.default_model()

        # Gemini는 system_instruction을 별도 파라미터로 받음
        # 사고 예산을 답변 예산에 더한다 (D-083) — 비전 경로와 같은 회계.
        # 텍스트 경로가 이것을 빠뜨려서, 목차 구조화(D-089)에서 2.5 flash가 기본 사고로
        # max_output_tokens 4096을 삼키고 한 쪽(30행)의 JSON도 잘렸다(실측 2026-09-03).
        # JSON을 요구하는 호출은 think를 지정하지 않았으면 《끔》으로 본다 — 기본 사고 끔(D-074).
        think, thinking_budget = thinking_options(kwargs)
        if think is None and response_format == "json":
            think, thinking_budget = False, 0
        config = types.GenerateContentConfig(
            max_output_tokens=max_tokens + thinking_budget,
        )
        if system:
            config.system_instruction = system
        if response_format == "json":
            config.response_mime_type = "application/json"
        thinking_config = self._build_thinking_config(types, selected_model, think, thinking_budget)
        if thinking_config is not None:
            config.thinking_config = thinking_config

        t0 = time.monotonic()
        response = await client.aio.models.generate_content(
            model=selected_model,
            contents=prompt,
            config=config,
        )
        elapsed = time.monotonic() - t0

        text = response.text or ""
        finish_reason = self._extract_finish_reason(response)
        if response_format == "json" and self._is_truncated_finish_reason(finish_reason):
            raise LlmProviderError(
                f"Gemini JSON output truncated (finish_reason={finish_reason}, "
                f"max_tokens={max_tokens})"
            )
        if response_format == "json" and not text.strip():
            raise LlmProviderError(
                f"Gemini empty JSON output (finish_reason={finish_reason}, max_tokens={max_tokens})"
            )
        tokens_in = getattr(response.usage_metadata, "prompt_token_count", None)
        tokens_out = getattr(response.usage_metadata, "candidates_token_count", None)

        return LlmResponse(
            text=text,
            provider=self.provider_id,
            model=selected_model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=self._estimate_cost(selected_model, tokens_in, tokens_out),
            elapsed_sec=round(elapsed, 2),
            raw={"model": selected_model, "finish_reason": finish_reason},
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
        """Gemini 네이티브 스트리밍. generate_content_stream() 사용.

        왜 네이티브 스트리밍을 사용하는가:
            google-genai SDK >=1.0.0은 generate_content_stream()을 지원한다.
            청크가 도착할 때마다 진행률을 전달하여 실시간 피드백이 가능하다.
            SDK 버전이 낮아 메서드가 없으면 기본 heartbeat 폴백으로 자동 전환한다.
        """
        from google import genai
        from google.genai import types

        api_key = self.config.get_api_key("gemini")
        if not api_key:
            raise LlmProviderError("GOOGLE_API_KEY가 설정되지 않았습니다.")

        client = genai.Client(api_key=api_key)
        selected_model = model or self.default_model()

        # generate_content_stream 메서드 확인 — 없으면 heartbeat 폴백
        if not hasattr(client.aio.models, "generate_content_stream"):
            return await super().call_stream(
                prompt,
                system=system,
                response_format=response_format,
                model=model,
                max_tokens=max_tokens,
                purpose=purpose,
                progress_callback=progress_callback,
                **kwargs,
            )

        # 사고 예산을 답변 예산에 더한다 (D-083) — 비전 경로와 같은 회계.
        # 텍스트 경로가 이것을 빠뜨려서, 목차 구조화(D-089)에서 2.5 flash가 기본 사고로
        # max_output_tokens 4096을 삼키고 한 쪽(30행)의 JSON도 잘렸다(실측 2026-09-03).
        # JSON을 요구하는 호출은 think를 지정하지 않았으면 《끔》으로 본다 — 기본 사고 끔(D-074).
        think, thinking_budget = thinking_options(kwargs)
        if think is None and response_format == "json":
            think, thinking_budget = False, 0
        config = types.GenerateContentConfig(
            max_output_tokens=max_tokens + thinking_budget,
        )
        if system:
            config.system_instruction = system
        if response_format == "json":
            config.response_mime_type = "application/json"
        thinking_config = self._build_thinking_config(types, selected_model, think, thinking_budget)
        if thinking_config is not None:
            config.thinking_config = thinking_config

        t0 = time.monotonic()
        full_text = ""
        tokens_out = 0
        last_report = t0
        finish_reason = ""

        stream_or_coro = client.aio.models.generate_content_stream(
            model=selected_model,
            contents=prompt,
            config=config,
        )

        # SDK 버전에 따라 반환 타입이 다를 수 있다.
        # - async iterator를 바로 반환하는 버전
        # - coroutine을 반환하고 await하면 async iterator가 되는 버전
        if inspect.isawaitable(stream_or_coro):
            stream = await stream_or_coro
        else:
            stream = stream_or_coro

        async for chunk in stream:
            chunk_finish_reason = self._extract_finish_reason(chunk)
            if chunk_finish_reason:
                finish_reason = chunk_finish_reason
            part_text = chunk.text or ""
            full_text += part_text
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

        if response_format == "json" and self._is_truncated_finish_reason(finish_reason):
            raise LlmProviderError(
                f"Gemini stream JSON output truncated (finish_reason={finish_reason}, "
                f"max_tokens={max_tokens})"
            )
        if response_format == "json" and not full_text.strip():
            raise LlmProviderError(
                f"Gemini stream empty JSON output (finish_reason={finish_reason}, "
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
            raw={"stream": True, "model": selected_model, "finish_reason": finish_reason},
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
        """Gemini Vision으로 이미지 분석.

        google-genai SDK는 Part(inline_data=...) 형식으로 이미지를 전달한다.
        """
        from google import genai
        from google.genai import types

        api_key = self.config.get_api_key("gemini")
        if not api_key:
            raise LlmProviderError("GOOGLE_API_KEY가 설정되지 않았습니다.")

        client = genai.Client(api_key=api_key)
        selected_model = model or self.default_model()

        # 사고 예산을 답변 예산에 더한다 (D-083).
        # Gemini 2.5 계열은 기본으로 사고하고, 사고 토큰이 max_output_tokens에
        # 포함된다. 그래서 상한을 답변 크기로만 잡으면 사고가 상한을 삼키고
        # 답변이 빈다 — Ollama와 같은 함정이다.
        think, thinking_budget = thinking_options(kwargs)
        config = types.GenerateContentConfig(
            max_output_tokens=max_tokens + thinking_budget,
        )
        if system:
            config.system_instruction = system
        # 답변 형식 강제 — 텍스트 경로와 같은 규칙 (D-033·D-083).
        if response_format == "json":
            config.response_mime_type = "application/json"
        thinking_config = self._build_thinking_config(types, selected_model, think, thinking_budget)
        if thinking_config is not None:
            config.thinking_config = thinking_config

        # 이미지 + 텍스트를 contents로 전달
        contents = [
            types.Part.from_bytes(data=image, mime_type=image_mime),
            prompt,
        ]

        t0 = time.monotonic()
        response = await client.aio.models.generate_content(
            model=selected_model,
            contents=contents,
            config=config,
        )
        elapsed = time.monotonic() - t0

        text = response.text or ""
        finish_reason = self._extract_finish_reason(response)
        # 잘림·빈 응답은 실패로 드러낸다 (D-083 원칙 3). 텍스트 경로와 동일.
        if response_format == "json" and self._is_truncated_finish_reason(finish_reason):
            raise LlmProviderError(
                f"Gemini vision JSON output {TRUNCATED_MARK} (finish_reason={finish_reason}, "
                f"max_tokens={max_tokens}, thinking_budget={thinking_budget})"
            )
        if response_format == "json" and not text.strip():
            raise LlmProviderError(
                f"Gemini vision empty JSON output (finish_reason={finish_reason}, "
                f"max_tokens={max_tokens})"
            )
        tokens_in = getattr(response.usage_metadata, "prompt_token_count", None)
        tokens_out = getattr(response.usage_metadata, "candidates_token_count", None)

        return LlmResponse(
            text=text,
            provider=self.provider_id,
            model=selected_model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=self._estimate_cost(selected_model, tokens_in, tokens_out),
            elapsed_sec=round(elapsed, 2),
            raw={"model": selected_model, "finish_reason": finish_reason},
        )

    _GEN = re.compile(r"^gemini-(\d+)(?:\.(\d+))?")

    @staticmethod
    def _thinking_level_generation(model: str) -> Optional[tuple[int, int]]:
        """사고를 단계(thinking_level)로 정하는 세대(3 이후)면 (주, 부) 판 번호, 아니면 None.

        입력: 모델 이름(예: gemini-4-hydrogen → (4, 0), gemini-3.8-flash → (3, 8))
        출력: (주, 부) 또는 None(2.5 이하·이름을 못 읽음 — 예전처럼 thinking_budget을 쓴다)
        """
        m = GeminiProvider._GEN.match((model or "").lower())
        if not m:
            return None
        gen = (int(m.group(1)), int(m.group(2) or 0))
        return gen if gen >= (3, 0) else None

    @staticmethod
    def _build_thinking_config(types_mod, model: str, think, thinking_budget: int):
        """think 요청을 Gemini ThinkingConfig로 옮긴다. 만들 수 없으면 None.

        입력:
          types_mod        — google.genai.types (테스트에서 대체 가능하도록 인자로 받는다)
          model            — 선택된 모델 이름
          think            — thinking_options()가 돌려준 값
          thinking_budget  — 사고 예산(토큰). think가 꺼져 있으면 0
        출력: ThinkingConfig 또는 None

        규칙:
          - think가 None(지정 안 함)이면 모델 기본 동작을 건드리지 않는다.
          - think=False → thinking_budget=0. 단 Pro 계열은 0을 거부하므로(최소치가
            있다) 그 경우는 건드리지 않는다. 억지로 0을 보내면 호출 자체가 실패한다.
          - think 켬 → 예산을 주고 사고문은 응답에 포함하지 않는다
            (include_thoughts=False). 사고문이 본문에 섞이는 것이 D-074의 사고였다.
        """
        thinking_cls = getattr(types_mod, "ThinkingConfig", None)
        if thinking_cls is None or think is None:
            return None
        level_gen = GeminiProvider._thinking_level_generation(model)
        if level_gen is not None:
            # Gemini 3 이후(D-159): 토큰 예산이 아니라 단계(thinking_level)로 정한다. 3.5 이후는
            # thinking_budget을 보내면 사용자 오류다(google-genai 3.6.1 types.py 설명).
            # 예산(토큰 수)은 max_output_tokens 여유로만 남는다(호출부가 더한다).
            #   - 켬 → "high": 공식 표의 모든 3·4 세대 모델이 받는 단계다.
            #   - 끔 → 끌 수 없는 모델이 있어 가장 낮은 단계로. minimal은 3.8 이전 Flash 계열만
            #     받고 Gemini 4·3.8-flash·Pro는 low가 최저다(aistudio.google.com/docs/thinking,
            #     2026-11-29 확인). 모르는 새 모델은 low — 표에 나온 모든 모델이 받는다.
            if think is False:
                minimal_ok = level_gen < (3, 8) and "pro" not in (model or "").lower()
                return thinking_cls(thinking_level="minimal" if minimal_ok else "low")
            return thinking_cls(thinking_level="high", include_thoughts=False)
        if think is False:
            if "pro" in (model or "").lower():
                return None
            return thinking_cls(thinking_budget=0)
        return thinking_cls(thinking_budget=thinking_budget, include_thoughts=False)

"""Anthropic — 사고를 끄라고 할 때(think=False/None) 모델마다 무엇을 보내는가 (D-160).

왜 이 시험이 있는가:
    현행 Claude 모델(5 세대 이후)은 요청에 `thinking` 필드가 없으면
    adaptive 사고가 **켜진다**.
    사고 토큰은 max_tokens와 요금에 들어간다. 그래서 《아무것도 보내지 않기》는 끄기가 아니다 —
    OCR 기본 경로(사고 끔, D-074)가 실제로는 사고를 하고, max_tokens가 빠듯하면 글이 잘리거나
    빈 답이 된다. 끄는 방법은 모델마다 다르다
    (공식 사고 문서 「Configuring thinking」 표, 2026-11-30):

      - Sonnet 5.5                  → thinking={"type":"between_tools"}  ("disabled"는 400)
      - Haiku 5.5·Opus 5·Sonnet 5·4.x → thinking={"type":"disabled"}
      - Opus 5.5·Fable·Mythos        → 끌 수 없다(둘 다 400)
                                       → output_config={"effort":"low"}
      - 모르는 새 이름              → 아무것도 보내지 않는다(400 위험)

    이 시험은 표의 이름마다 실제로 messages.create에 들어갈 인자를 고정한다.
    표 자체는 `src/llm/anthropic_thinking_off.json`에 있고,
    웹 판 대조 시험도 그 파일을 읽을 수 있다.
"""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from llm.providers.anthropic_provider import AnthropicProvider  # noqa: E402

TABLE_PATH = Path(__file__).resolve().parent.parent / "src" / "llm" / "anthropic_thinking_off.json"

BETWEEN = {"thinking": {"type": "between_tools"}}
DISABLED = {"thinking": {"type": "disabled"}}
EFFORT_LOW = {"output_config": {"effort": "low"}}

# 공식 표의 행 그대로 — (모델 id, 사고 끔에 보낼 것)
EXPECTED = [
    ("claude-sonnet-5-5", BETWEEN),
    ("claude-haiku-5-5", DISABLED),
    ("claude-opus-5", DISABLED),
    ("claude-sonnet-5", DISABLED),
    ("claude-opus-4-8", DISABLED),
    ("claude-opus-4-7", DISABLED),
    ("claude-opus-4-6", DISABLED),
    ("claude-sonnet-4-6", DISABLED),
    ("claude-opus-4-5", DISABLED),
    ("claude-sonnet-4-5", DISABLED),
    ("claude-haiku-4-5", DISABLED),
    ("claude-opus-5-5", EFFORT_LOW),
    ("claude-fable-5-2", EFFORT_LOW),
    ("claude-fable-5-1", EFFORT_LOW),
    ("claude-fable-5", EFFORT_LOW),
    ("claude-mythos-5-2", EFFORT_LOW),
    ("claude-mythos-5-1", EFFORT_LOW),
    ("claude-mythos-5", EFFORT_LOW),
    ("claude-mythos-preview", EFFORT_LOW),
    ("claude-opus-5-6", EFFORT_LOW),
    ("claude-sonnet-5-6", EFFORT_LOW),
]


@pytest.mark.parametrize("model,expected", EXPECTED)
def test_thinking_off_config_per_model(model, expected):
    assert AnthropicProvider.thinking_off_config(model) == expected


@pytest.mark.parametrize(
    "model,expected",
    [
        # 날짜가 붙은 id도 같은 행을 탄다 — 손 목록·API 목록에 이 꼴이 있다
        ("claude-haiku-4-5-20251001", DISABLED),
        ("claude-sonnet-4-5-20250929", DISABLED),
        ("claude-opus-4-5-20251101", DISABLED),
        # 대문자·앞뒤 공백(.env에 손으로 적은 값)
        ("  Claude-Sonnet-5-5 ", BETWEEN),
    ],
)
def test_dated_and_untidy_names(model, expected):
    assert AnthropicProvider.thinking_off_config(model) == expected


@pytest.mark.parametrize(
    "model",
    ["claude-sonnet-5-5-preview", "claude-sonnet-6", "claude", "", None, "claude-3-opus-20240229"],
)
def test_unknown_names_send_nothing(model):
    """표에 없는 이름은 보내지 않는다 — 끄는 값이 틀리면 400이라 호출이 통째로 죽는다.

    접두어로 맞추지 않는 것도 여기서 본다: `claude-sonnet-5`가 `claude-sonnet-5-5`의 머리라
    접두어로 맞추면 Sonnet 5.5에 "disabled"(400)가 간다.
    """
    assert AnthropicProvider.thinking_off_config(model) == {}


def test_returned_dict_is_a_copy():
    """돌려준 dict를 고쳐도 표가 바뀌지 않는다(다음 호출이 오염되지 않는다)."""
    got = AnthropicProvider.thinking_off_config("claude-haiku-5-5")
    got["thinking"]["type"] = "adaptive"
    assert AnthropicProvider.thinking_off_config("claude-haiku-5-5") == DISABLED


def test_table_file_covers_expected_and_nothing_else():
    """JSON 표의 행이 이 시험의 기대와 같다 — 표만 고치고 시험을 안 고치는 일을 막는다."""
    table = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
    rows = {name: send for send_key, names in table["models"].items()
            for name in names for send in [table["send"][send_key]]}
    assert rows == dict(EXPECTED)


# ─── 비전 경로 ───────────────────────────────────────────────────


@pytest.mark.parametrize("model,expected", EXPECTED)
@pytest.mark.parametrize("think", [False, None])
def test_vision_kwargs_off(model, expected, think):
    kw = AnthropicProvider._vision_create_kwargs(model, [], None, 1000, think, 0)
    assert kw["max_tokens"] == 1000
    for key in ("thinking", "output_config"):
        assert kw.get(key) == expected.get(key)


def test_vision_kwargs_on_unchanged():
    """think=True 경로는 그대로 — adaptive, 예산은 max_tokens 여유로."""
    kw = AnthropicProvider._vision_create_kwargs("claude-sonnet-5-5", [], None, 1000, True, 3000)
    assert kw["thinking"] == {"type": "adaptive"}
    assert kw["max_tokens"] == 4000
    assert "output_config" not in kw


# ─── 텍스트 경로 (가짜 클라이언트 — 실제 API를 부르지 않는다) ─────────


class _FakeMessages:
    def __init__(self, sink):
        self.sink = sink

    async def create(self, **kwargs):
        self.sink.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="ok")],
            usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            model=kwargs["model"],
            id="msg_fake",
            stop_reason="end_turn",
        )


def _provider_with_fake(monkeypatch, sink):
    import anthropic

    class _FakeClient:
        def __init__(self, **_):
            self.messages = _FakeMessages(sink)

    monkeypatch.setattr(anthropic, "AsyncAnthropic", _FakeClient)
    cfg = SimpleNamespace(get_api_key=lambda _p: "sk-fake", get=lambda _k, d=None: d)
    prov = AnthropicProvider.__new__(AnthropicProvider)
    prov.config = cfg
    return prov


@pytest.mark.parametrize("model,expected", [EXPECTED[0], EXPECTED[1], EXPECTED[11]])
def test_text_call_sends_off_config(monkeypatch, model, expected):
    sink: list = []
    prov = _provider_with_fake(monkeypatch, sink)
    asyncio.run(prov.call("p", model=model, max_tokens=500))
    sent = sink[0]
    assert sent["max_tokens"] == 500
    for key in ("thinking", "output_config"):
        assert sent.get(key) == expected.get(key)


def test_text_call_think_true_sends_no_off_config(monkeypatch):
    sink: list = []
    prov = _provider_with_fake(monkeypatch, sink)
    asyncio.run(prov.call("p", model="claude-sonnet-5-5", max_tokens=500, think=True))
    assert sink[0].get("thinking") != {"type": "between_tools"}
    assert "output_config" not in sink[0]


@pytest.mark.parametrize("stop,text", [("max_tokens", '{"a": 1'), ("end_turn", "")])
def test_text_json_truncated_or_empty_raises(monkeypatch, stop, text):
    """JSON을 부탁한 텍스트 호출이 잘리거나 비면 이미지 경로처럼 오류로 드러낸다(D-083 원칙 3)."""
    from llm.providers.base import LlmProviderError

    prov = _provider_with_fake(monkeypatch, [])

    async def create(self, **kwargs):
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            model=kwargs["model"],
            id="msg_fake",
            stop_reason=stop,
        )

    monkeypatch.setattr(_FakeMessages, "create", create)
    with pytest.raises(LlmProviderError):
        asyncio.run(prov.call("p", model="claude-opus-5-6", response_format="json"))
    if text:  # 글 답은 예전처럼 돌려주되 멈춘 까닭을 남긴다
        out = asyncio.run(prov.call("p", model="claude-opus-5-6"))
        assert out.text == text and out.raw["stop_reason"] == stop

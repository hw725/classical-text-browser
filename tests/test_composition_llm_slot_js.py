"""편성 「LLM에게 맡기기」 칸이 옛 ① 「이 책은 어떻게 나뉘나」를 통째로 품는가 (2026-12-02).

처음에는 이 칸이 ①과 「더 묻기」 창의 두 길을 대신 눌러 주는 지름길이었다(글 칸 하나 + 단추 둘).
그러자 같은 일을 하는 칸이 둘이 됐다 — 글 칸도 둘이었다. 사용자 결정으로 ①을 이 칸에 옮기고
지름길 단추와 ①② 번호·제목을 없앴다. 이 시험은 그 배치를 지킨다:

  1. 글 칸·「말로 넣기」·「더 묻기…」·모델·찾은 규약 한 줄이 칸 **안**에 있다(목록 바로 아래)
  2. 같은 일을 하는 둘째 글 칸·지름길 단추가 다시 생기지 않는다
  3. 「규칙·목차」에는 규칙·목차·「후보 보기」·「처음부터 다시」가 남고 번호·제목은 없다
  4. 전문을 세지 못하면 접힌 칸이 스스로 열린다 — 안 그러면 《확정본이 없다》를 아무도 못 본다
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.js_harness import run_js

_STATIC = Path(__file__).resolve().parents[1] / "src" / "app" / "static"


def _details(html: str, element_id: str) -> str:
    """id가 element_id인 <details>의 안쪽 글을 돌려준다(겹친 details도 센다)."""
    start = html.index(f'<details id="{element_id}"')
    depth = 0
    for m in re.finditer(r"<details\b|</details>", html[start:]):
        depth += 1 if m.group() != "</details>" else -1
        if depth == 0:
            return html[start : start + m.end()]
    raise AssertionError(f"{element_id}가 닫히지 않았다")


def test_llm_slot_holds_the_whole_say_step():
    html = (_STATIC / "index.html").read_text(encoding="utf-8")
    slot = _details(html, "comp-llm-slot")
    more = _details(html, "comp-list-more")
    for inside in (
        'id="comp-llm-say"',
        'id="comp-say-btn"',
        'id="comp-llm-btn"',
        'id="comp-llm-model-select"',
        'id="comp-verdict"',
        'id="comp-divergence"',
        'id="comp-signals-refresh"',
        'id="comp-talk-out"',
    ):
        assert inside in slot, inside
        assert html.count(inside) == 1, inside  # 둘째 사본이 없다
    for gone in ("comp-llm-slot-say", "comp-llm-slot-rules", "comp-llm-slot-split", "step-num"):
        assert gone not in html, gone
    assert "이 책은 어떻게 나뉘나" not in slot and "규칙 고르기</span>" not in more
    for kept in (
        'id="comp-signals-list"',
        'id="comp-toc-use"',
        'id="comp-signals-propose-btn"',
        'id="comp-list-reset"',
    ):
        assert kept in more, kept
    # 칸은 목록 구역 안, 「규칙·목차」 바로 앞에 있다
    assert html.index('id="comp-list-rows"') < html.index('id="comp-llm-slot"')
    assert html.index('id="comp-llm-slot"') < html.index('id="comp-list-more"')


SETUP = """
const els = {};
function el(id) { return (els[id] = els[id] || { id, open: false, textContent: "",
  classList: { remove() {}, add() {} }, querySelectorAll: () => [] }); }
const document = { getElementById: (id) => el(id) };
const signalState = { data: null };
"""

BODY = """
const before = el("comp-llm-slot").open;
_renderVerdict();
console.log(JSON.stringify({ before, after: el("comp-llm-slot").open,
  text: el("comp-verdict-text").textContent }));
"""


def test_slot_opens_itself_when_counting_failed(tmp_path):
    got = run_js(
        tmp_path,
        "composition-editor.js",
        ["_openLlmSlotForNotice", "_renderVerdict"],
        SETUP,
        BODY,
    )
    assert got["before"] is False and got["after"] is True
    assert "세지 못했습니다" in got["text"]

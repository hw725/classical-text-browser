"""편성 「LLM에게 맡기기」 칸(2026-12-02)이 기존 두 길을 그대로 부르는가.

D-167로 화면을 줄이며 LLM 길이 접힌 칸 안에 숨었다. 칸은 새 저장 길을 만들지 않고:
  1. 칸에 쓴 글을 ①의 글(comp-llm-say)로 옮겨 — 기존 함수가 모두 그것을 읽는다
  2. 「규칙 찾게 하기」는 표제 어휘·시작 표지 묻기를,
     「알려 주고 나누게 하기」는 구조 묻기 뒤 후보 보기를 부르고
  3. 「규칙·목차」를 펴 규칙 자리(②)를 보인다. 후보는 목록 자리에 선다(D-168). 저장은 부르지 않는다.
"""

from __future__ import annotations

from tests.js_harness import run_js

SETUP = """
const viewerState = { docId: "d1", partId: "vol1" };
const els = {};
function el(id) { return (els[id] = els[id] || { id, value: "", textContent: "", open: false,
  disabled: false, scrollIntoView() {} }); }
const document = { getElementById: (id) => el(id) };
el("comp-llm-slot-say").value = "○ 뒤에 날짜";
const called = [];
let counted = false;
function _signalsCurrent() { return counted; }
async function _startFlow() { called.push("count"); counted = true; }
async function _suggestRules() { called.push("words:" + el("comp-llm-say").value); }
async function _askLlmPatterns() { called.push("patterns:" + el("comp-llm-say").value); }
async function _askLlmStructure() { called.push("structure:" + el("comp-llm-say").value); }
async function _proposeBoundaries() { called.push("propose"); }
async function _applyProposals() { called.push("APPLY"); }
"""

BODY = """
await _runLlmSlot("rules");
const afterRules = [...called];
const openAfterRules = el("comp-list-more").open;
called.length = 0;
el("comp-list-more").open = false;
await _runLlmSlot("split");
console.log(JSON.stringify({ afterRules, openAfterRules, afterSplit: called,
  openAfterSplit: el("comp-list-more").open,
  disabled: el("comp-llm-slot-rules").disabled || el("comp-llm-slot-split").disabled }));
"""


def test_llm_slot_routes_to_existing_paths(tmp_path):
    got = run_js(tmp_path, "composition-editor.js", ["_runLlmSlot"], SETUP, BODY)
    assert got["afterRules"] == ["count", "words:○ 뒤에 날짜", "patterns:○ 뒤에 날짜"]
    assert got["afterSplit"] == ["structure:○ 뒤에 날짜", "propose"]
    assert got["openAfterRules"] and got["openAfterSplit"]
    assert not got["disabled"]

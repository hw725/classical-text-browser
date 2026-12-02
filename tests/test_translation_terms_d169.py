"""번역에 실리는 용어 풀이 — 같은 문헌 다른 기사의 일반 풀이도 자동으로(D-169).

1번 기사에서 확정한 풀이가 2번 기사 번역에는 실리지 않았다. 사람이 쓰려면 기사마다 참조 사전을
켜고 골라 「선택 항목 적용」을 눌러야 했다. 이제 서버가 고른다 — 조건은 넷이고 이 시험이 지킨다:

  1. scope가 general인 것만(이 글에서만 쓰인 뜻·범위 모름은 안 넘어간다)
  2. 사람이 확정한 것만(reviewed·accepted)
  3. 표제어가 번역할 글에 나오는 것만
  4. 문법(Grammar) 범주는 안 넘어간다
그리고: 넘어갈 때는 사전 뜻만(문맥 뜻은 그 기사의 것) · 같은 표제어는 가장 최근 확정 하나 ·
이 기사가 이미 확정한 표제어는 넘겨받지 않는다 · 등급은 《확정》보다 한 단계 아래.
"""

from __future__ import annotations

import json

from core.translation_terms import collect_translation_terms
from tests.js_harness import run_js


def _ann(head, *, scope="general", status="accepted", category="Concept", at="2026-12-01T10:00:00",
         meaning=None, ctx=None):
    return {
        "id": f"ann_{head}_{at[-8:]}",
        "status": status,
        "reviewed_at": at,
        "dictionary": {
            "headword": head,
            "headword_reading": "",
            "category": category,
            "scope": scope,
            "dictionary_meaning": f"{head}의 사전 뜻" if meaning is None else meaning,
            "contextual_meaning": f"{head}의 문맥 뜻" if ctx is None else ctx,
        },
    }


def _write(interp, part, page, blocks):
    folder = interp / "L7_annotation" / "main_text"
    folder.mkdir(parents=True, exist_ok=True)
    data = {
        "part_id": part,
        "page_number": page,
        "schema_version": "2.0",
        "blocks": [{"block_id": bid, "annotations": anns} for bid, anns in blocks.items()],
    }
    (folder / f"{part}_page_{page:03d}_annotation.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )


TEXT = "嗣後續蒙求之書出，李瀚所撰也。"


def _library(tmp_path):
    interp = tmp_path / "interp"
    # 2쪽 A 기사: 여러 조건의 풀이
    _write(interp, "vol1", 2, {
        "A": [
            _ann("嗣後"),                                   # 넘어간다
            _ann("續蒙求", scope="this_text_unit"),          # 이 글에서만 → 안 넘어감
            _ann("李瀚", status="draft"),                    # 검토 전 → 안 넘어감
            _ann("之", category="Grammar"),                  # 문법 → 안 넘어감
            _ann("蒙求", scope=None),                        # 범위 모름 → 안 넘어감
            _ann("宋朝"),                                    # 글에 안 나옴 → 안 넘어감
            _ann("撰", meaning=""),                          # 사전 뜻이 비었다 → 안 넘어감
        ],
    })
    # 5쪽 C 기사: 같은 표제어를 더 나중에 확정
    _write(interp, "vol1", 5, {"C": [_ann("嗣後", at="2026-12-02T09:00:00", meaning="나중 풀이")]})
    # 3쪽 B 기사(지금 번역하는 곳): 제 주석
    _write(interp, "vol1", 3, {"B": [_ann("書", ctx="여기서는 속몽구")]})
    return interp


def test_only_general_confirmed_present_nongrammar_terms_cross_units(tmp_path):
    interp = _library(tmp_path)
    got = collect_translation_terms(interp, "vol1", 3, "B", TEXT)
    assert [r["headword"] for r in got["confirmed"]] == ["書"]
    assert got["confirmed"][0]["meaning"] == "여기서는 속몽구"  # 제 기사는 문맥 뜻 먼저(D-131)
    assert [r["headword"] for r in got["shared"]] == ["嗣後"]
    shared = got["shared"][0]
    assert shared["meaning"] == "나중 풀이"  # 가장 최근에 확정한 것, 사전 뜻
    assert shared["origin"] == {"part_id": "vol1", "page": 5, "block_id": "C"}
    assert got["drafts"] == []


def test_own_confirmed_term_is_not_taken_from_elsewhere(tmp_path):
    interp = _library(tmp_path)
    got = collect_translation_terms(interp, "vol1", 2, "A", TEXT)
    # A 기사는 嗣後를 스스로 확정했다 — C 기사의 《나중 풀이》를 끌어오지 않는다
    assert "嗣後" in [r["headword"] for r in got["confirmed"]]
    assert "嗣後" not in [r["headword"] for r in got["shared"]]
    # 書는 B 기사에서 확정한 일반 풀이 → 넘어온다, 사전 뜻으로
    assert [(r["headword"], r["meaning"]) for r in got["shared"]] == [("書", "書의 사전 뜻")]


def test_same_page_other_unit_counts_as_another_unit(tmp_path):
    interp = tmp_path / "interp"
    _write(interp, "vol1", 2, {"A": [_ann("嗣後")], "B": []})
    got = collect_translation_terms(interp, "vol1", 2, "B", TEXT)
    assert [r["headword"] for r in got["shared"]] == ["嗣後"]
    # 주석 폴더가 없거나 파일이 깨져도 번역을 막지 않는다
    (interp / "L7_annotation" / "main_text" / "vol1_page_009_annotation.json").write_text(
        "{깨짐", encoding="utf-8"
    )
    assert collect_translation_terms(interp, "vol1", 2, "B", TEXT)["shared"]
    assert collect_translation_terms(tmp_path / "none", "vol1", 2, "B", TEXT) == {
        "confirmed": [], "drafts": [], "shared": []
    }


def test_prompt_grades_shared_terms_below_confirmed(tmp_path, monkeypatch):
    from app.routers import reading

    interp = _library(tmp_path)
    monkeypatch.setattr(reading, "require_repo_path", lambda kind, _id: interp)
    body = reading.AiTranslationRequest(
        text=TEXT, interp_id="i", part_id="vol1", page=3, block_id="B"
    )
    out = reading._translation_input(body)
    own = out.index("[확정 용어 풀이 — 번역은 이 풀이를 우선 따를 것]")
    shared = out.index("[같은 문헌의 다른 기사에서 확정한 일반 풀이 — 이 문맥과 맞으면 따를 것]")
    assert own < shared < out.index("[원문]")
    assert "- 嗣後 [Concept]: 나중 풀이" in out and "嗣後의 문맥 뜻" not in out
    assert "續蒙求" not in out.split("[원문]")[0]  # 이 글에서만 쓰인 뜻은 프롬프트에 없다
    assert out.endswith(TEXT)
    # 번역 지침이 새 머리말을 안다 — 모르면 모델이 그 덩어리를 원문의 일부로 옮긴다
    from app._state import _LLM_PROMPTS

    assert "[같은 문헌의 다른 기사에서 확정한 일반 풀이]" in _LLM_PROMPTS["translation"]["system"]


def test_dry_run_returns_terms_without_calling_a_model(tmp_path, monkeypatch):
    import asyncio

    from app.routers import reading

    interp = _library(tmp_path)
    monkeypatch.setattr(reading, "require_repo_path", lambda kind, _id: interp)

    async def boom(*a, **k):
        raise AssertionError("dry_run인데 모델을 불렀다")

    monkeypatch.setattr(reading, "_call_llm_text", boom)
    body = reading.AiTranslationRequest(
        text=TEXT, interp_id="i", part_id="vol1", page=3, block_id="B", dry_run=True
    )
    got = asyncio.run(reading.api_llm_translation(body))
    assert got["dry_run"] is True
    assert [r["headword"] for r in got["terms"]["shared"]] == ["嗣後"]


SETUP = """
const els = {};
function el(id) { return (els[id] = els[id] || { id, textContent: "", title: "" }); }
const document = { getElementById: (id) => el(id) };
const interpState = { interpId: "i1" };
const viewerState = { partId: "vol1", pageNum: 3 };
const transState = { blockId: "unit:B", originalText: "嗣後續蒙求" };
function _transApiBlockId() { return "B"; }
const sent = [];
let answer = { terms: { confirmed: [{ headword: "書" }], drafts: [],
  shared: [{ headword: "嗣後" }, { headword: "蒙求" }] } };
async function fetch(url, opt) {
  sent.push({ url, body: JSON.parse(opt.body) });
  return { ok: true, json: async () => answer };
}
"""

BODY = """
await _loadTransTermsNote();
const first = { text: el("trans-terms-note").textContent, title: el("trans-terms-note").title };
answer = { terms: { confirmed: [], drafts: [], shared: [] } };
await _loadTransTermsNote();
console.log(JSON.stringify({ first, none: el("trans-terms-note").textContent, sent }));
"""


def test_translation_tab_says_what_is_loaded_automatically(tmp_path):
    got = run_js(
        tmp_path, "translation-editor.js", ["_loadTransTermsNote", "_transTermsText"], SETUP, BODY
    )
    assert got["first"]["text"] == (
        "AI 번역에 자동으로 실립니다 — 이 기사의 주석 사전 1개 · 다른 기사에서 확정한 일반 풀이 2개"
    )
    assert "嗣後 · 蒙求" in got["first"]["title"]
    assert got["none"] == "자동으로 실리는 주석 사전이 없습니다"
    req = got["sent"][0]
    assert req["url"] == "/api/llm/translation" and req["body"]["dry_run"] is True
    assert req["body"]["block_id"] == "B" and req["body"]["page"] == 3

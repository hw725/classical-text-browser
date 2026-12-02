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

from core.translation_terms import collect_translation_terms, reuse_shared_terms
from tests.js_harness import run_js


def _ann(head, *, scope="general", status="accepted", category="Concept", at="2026-12-01T10:00:00",
         meaning=None, ctx=None):
    return {
        "id": f"ann_{abs(hash((head, at, scope, status))) % 0xFFFFFF:06x}",
        "target": {"start": 0, "end": 1},
        "type": "term",
        "content": {"label": head, "description": "", "references": []},
        "annotator": {"type": "llm", "model": None, "draft_id": None},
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


def test_dictionary_generation_reuses_confirmed_general_meaning(tmp_path):
    """사전을 만들 때 다른 기사의 확정 일반 풀이가 있으면 사전 뜻은 그것, 문맥 뜻은 새것."""
    interp = _library(tmp_path)
    generated = [
        _ann("嗣後", status="draft", meaning="LLM이 새로 쓴 뜻", ctx="B 기사에서의 뜻"),
        # 저쪽(A 기사)의 續蒙求는 《이 글에서만》이라 가져오지 않는다
        _ann("續蒙求", status="draft", meaning="LLM의 속몽구", ctx="B의 속몽구"),
        _ann("新語", status="draft", meaning="처음 보는 말"),
        {"id": "x", "status": "draft", "dictionary": None},  # 사전이 없는 항목도 섞여 온다
    ]
    generated[1]["dictionary"]["scope"] = None
    used = reuse_shared_terms(interp, "vol1", 3, "B", generated)
    assert used == 1
    d = generated[0]["dictionary"]
    assert d["dictionary_meaning"] == "나중 풀이"  # 가장 최근에 확정한 사전 뜻
    assert d["contextual_meaning"] == "B 기사에서의 뜻"  # 문맥 뜻은 이 기사의 것 그대로
    assert d["scope"] == "general" and "vol1 5쪽" in d["notes"]
    assert generated[0]["status"] == "draft"  # 가져온 것도 검토 전이다
    assert generated[1]["dictionary"]["dictionary_meaning"] == "LLM의 속몽구"
    assert generated[1]["dictionary"]["scope"] is None
    assert generated[2]["dictionary"]["dictionary_meaning"] == "처음 보는 말"
    # 다시 돌려도 메모가 겹쳐 쌓이지 않는다
    reuse_shared_terms(interp, "vol1", 3, "B", generated)
    assert d["notes"].count("가져왔습니다") == 1


def test_generation_routes_apply_reuse_before_saving(tmp_path, monkeypatch):
    """단계별 생성의 저장 길이 재사용을 거친다 — 저장된 파일에 다른 기사의 사전 뜻이 들어간다."""
    from app.routers import annotation as ann_router
    from core.annotation import load_annotations

    interp = _library(tmp_path)
    generated = [_ann("嗣後", status="draft", meaning="LLM이 새로 쓴 뜻", ctx="B에서")]
    generated[0]["id"] = "ann_0000aa"
    merged = ann_router._merge_generated_into_page(interp, "vol1", 3, "B", generated, "from_both")
    saved = load_annotations(interp, "vol1", 3)
    row = next(
        a for b in saved["blocks"] if b["block_id"] == "B" for a in b["annotations"]
        if a["id"] == "ann_0000aa"
    )
    assert row["dictionary"]["dictionary_meaning"] == "나중 풀이"
    assert row["dictionary"]["contextual_meaning"] == "B에서"
    assert any(a["id"] == "ann_0000aa" for a in merged)
    # 일괄 생성은 test_annotation_router_merge.py::test_batch_reuses_confirmed_general_meaning


def test_manual_confirmed_annotation_gets_review_stamp():
    """손으로 단 확정 주석에도 시각이 찍히고, 확정한 주석의 사전을 고치면 시각이 새로워진다."""
    from core.annotation import add_annotation, update_annotation

    data = {"part_id": "vol1", "page_number": 1, "blocks": []}
    ann = add_annotation(
        data,
        "A",
        {
            "target": {"start": 0, "end": 1},
            "type": "term",
            "content": {"label": "x", "description": "", "references": []},
            "status": "accepted",
            "reviewed_at": None,
        },
    )
    assert ann["reviewed_at"]
    draft = add_annotation(data, "A", {"target": {"start": 1, "end": 2}, "type": "term"})
    assert draft["status"] == "draft" and draft["reviewed_at"] is None
    ann["reviewed_at"] = "2000-01-01T00:00:00"
    update_annotation(data, "A", ann["id"], {"dictionary": {"headword": "x"}})
    assert ann["reviewed_at"] > "2026"
    # LLM 단계 생성(annotator를 직접 준다)은 사람의 확정 시각을 바꾸지 않는다
    ann["reviewed_at"] = "2000-01-01T00:00:00"
    update_annotation(
        data, "A", ann["id"], {"dictionary": {"headword": "x"}, "annotator": {"type": "llm"}}
    )
    assert ann["reviewed_at"] == "2000-01-01T00:00:00"
    # 화면의 저장은 annotator를 human으로 함께 보낸다 — 그것도 사람이 고친 것이다
    update_annotation(
        data, "A", ann["id"], {"dictionary": {"headword": "x"}, "annotator": {"type": "human"}}
    )
    assert ann["reviewed_at"] > "2026"
    update_annotation(data, "A", draft["id"], {"status": "accepted"})
    assert draft["reviewed_at"]


def test_reuse_follows_category_and_skips_kept_dictionary(tmp_path):
    """가져온 범주가 다르면 유형도 따라가고, 확정·사전 있는 주석으로 갈 항목은 세지 않는다."""
    interp = _library(tmp_path)
    a = _ann("嗣後", status="draft", meaning="LLM 뜻")
    a["dictionary"]["category"] = "Person"
    a["type"] = "person"
    b = _ann("嗣後", status="draft", meaning="LLM 뜻 2")
    a["id"], b["id"] = "ann_0000a1", "ann_0000b2"
    mine = {"headword": "嗣後", "dictionary_meaning": "사람 것"}
    kept = dict(b, status="accepted", dictionary=mine)
    used = reuse_shared_terms(interp, "vol1", 3, "B", [a, b], existing=[kept])
    assert used == 1
    # 검토(reviewed)만 한 사전도 사람이 본 것이다 — 다른 기사의 풀이로 바꾸지 않는다
    c = _ann("嗣後", status="draft", meaning="LLM 뜻 3")
    c["id"] = "ann_0000b2"
    seen = [dict(kept, status="reviewed")]
    assert reuse_shared_terms(interp, "vol1", 3, "B", [c], existing=seen) == 0
    assert c["dictionary"]["dictionary_meaning"] == "LLM 뜻 3"
    assert a["dictionary"]["category"] == "Concept" and a["type"] == "term"
    assert b["dictionary"]["dictionary_meaning"] == "LLM 뜻 2"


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

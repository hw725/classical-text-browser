"""사전형 주석 v2 — 범주·범위·해설(D-019 덧붙임 2026-09-12).

1. normalize_dictionary — 정해진 범주·범위만 남기고, 별칭·대소문자는 맞추며, 지어낸 값은 null.
2. type_for — 주석 type은 범주에서(모델이 적었으면 그것).
3. _build_annotation_from_raw — 세 칸이 든 항목이 annotation_page 스키마를 통과한다.
   옛 항목(세 칸 없음)도.
4. 프롬프트 셋이 범주·scope·sense_note를 말한다.
"""

import json
from pathlib import Path

import jsonschema

from core.annotation_dict_llm import (
    CATEGORIES,
    TYPE_FOR_CATEGORY,
    _build_annotation_from_raw,
    _load_prompt,
    normalize_dictionary,
    type_for,
)

SCHEMA = json.loads(
    (Path(__file__).parent.parent / "schemas" / "interp" / "annotation_page.schema.json").read_text(
        encoding="utf-8"
    )
)


def _page(ann: dict) -> dict:
    return {
        "part_id": "main",
        "page_number": 1,
        "schema_version": "2.0",
        "blocks": [{"block_id": "p01_b01", "annotations": [ann]}],
    }


def test_normalize_keeps_only_known_categories_and_scopes():
    d = normalize_dictionary(
        {"headword": "王戎", "dictionary_meaning": "…", "category": "person", "scope": "General"}
    )
    assert d["category"] == "Person" and d["scope"] == "general"
    d = normalize_dictionary({"headword": "x", "dictionary_meaning": "…", "category": "artwork"})
    assert d["category"] == "ArtWork" and d["scope"] is None and d["sense_note"] is None
    d = normalize_dictionary(
        {
            "headword": "x",
            "dictionary_meaning": "…",
            "category": "Deity",
            "scope": "sentence",
            "sense_note": " 해설 ",
        }
    )
    assert d["category"] is None and d["scope"] is None and d["sense_note"] == "해설"
    assert normalize_dictionary(None) is None
    assert set(TYPE_FOR_CATEGORY) == set(CATEGORIES)


def test_type_comes_from_category_unless_model_said():
    assert type_for(None, "Person") == "person"
    assert type_for(None, "Record") == "book_title"
    assert type_for(None, "Grammar") == "grammar"
    assert type_for(None, "Food") == "term"
    assert type_for(None, None) == "term"
    assert type_for("allusion", "Person") == "allusion"
    # 모델이 type에 범주 이름을 적어 왔으면(실측) 유형으로 맞춘다 — 화면의 색·필터는 유형을 본다
    assert type_for("Place", "Place") == "place"
    assert type_for("Concept", None) == "term"
    assert type_for("Deity", "Person") == "person"


def test_built_annotation_with_new_fields_passes_schema():
    raw = {
        "target": {"start": 0, "end": 1},
        "content": {"label": "왕융(王戎)", "description": "죽림칠현"},
        "dictionary": {
            "headword": "王戎",
            "headword_reading": "왕융",
            "category": "Person",
            "scope": "general",
            "dictionary_meaning": "서진의 관료.",
            "sense_note": "「戎」은 《융》으로 읽는다.",
            "contextual_meaning": None,
            "source_references": [{"title": "晉書", "section": "列傳"}],
            "related_terms": ["竹林七賢"],
            "notes": None,
        },
    }
    ann = _build_annotation_from_raw(raw, 20, "m", "d1", "from_original", "王戎…", None)
    assert ann["type"] == "person"
    assert ann["dictionary"]["category"] == "Person" and ann["dictionary"]["sense_note"]
    jsonschema.validate(_page(ann), SCHEMA)
    # 옛 모양(세 칸 없음)도 스키마를 통과하고 type은 term으로 내려간다
    old = {
        "target": {"start": 2, "end": 3},
        "content": {"label": "x", "description": ""},
        "dictionary": {"headword": "山陽", "dictionary_meaning": "지명."},
    }
    ann2 = _build_annotation_from_raw(old, 20, "m", "d1", "from_original", "王戎…", None)
    assert ann2["type"] == "term" and ann2["dictionary"]["category"] is None
    jsonschema.validate(_page(ann2), SCHEMA)


def test_prompts_mention_categories_scope_and_note():
    for stage in ("stage1", "stage2", "stage3"):
        p = _load_prompt(stage)
        text = p["system"] + p["user_template"]
        assert "Grammar" in text and "this_text_unit" in text and "sense_note" in text, stage
        assert p["version"].startswith("2"), stage


def test_truncated_json_keeps_completed_items():
    """답이 max_tokens에 잘려 JSON이 닫히지 않아도 완성된 항목은 건진다(2026-09-12 실측 0건)."""
    from core.annotation_dict_llm import _parse_llm_annotations

    good = (
        '{"target": {"start": 1, "end": 3}, "dictionary": '
        '{"headword": "唐高宗", "dictionary_meaning": "황제."}}'
    )
    cut = '{"target": {"start": 5, "end": 7}, "dictionary": {"headword": "雍王", "dictionary_mea'
    text = "```json" + chr(10) + '{"annotations": [' + good + ", " + cut
    items = _parse_llm_annotations(text)
    assert len(items) == 1 and items[0]["dictionary"]["headword"] == "唐高宗"
    # 온전한 답은 전처럼 전부
    whole = '{"annotations": [' + good + ", " + good + "]}"
    assert len(_parse_llm_annotations(whole)) == 2
    assert _parse_llm_annotations("아무 JSON도 없음") == []


def test_merge_keeps_human_touched_dictionary():
    """사람이 보았거나 손댄 주석의 사전은 사전 생성을 다시 돌려도 그대로다 — 확정만이 아니다."""
    from core.annotation_dict_llm import human_touched, merge_annotations

    def ann(ann_id, status, annotator, meaning="사람이 고친 뜻"):
        return {
            "id": ann_id,
            "type": "term",
            "content": {"label": "書", "description": "사람이 쓴 설명", "references": []},
            "dictionary": {"headword": "書", "dictionary_meaning": meaning} if meaning else None,
            "annotator": annotator,
            "status": status,
            "generation_history": [],
        }

    llm_made = {"type": "llm", "model": "m", "draft_id": "draft_1"}
    edited = {"type": "llm", "model": "m", "draft_id": None}  # 고치면 초안 id가 떼어진다
    human = {"type": "human", "model": None, "draft_id": None}
    existing = [
        ann("a_accepted", "accepted", llm_made),
        ann("a_reviewed", "reviewed", llm_made),
        ann("a_edited_draft", "draft", edited),
        ann("a_human_draft", "draft", human),
        ann("a_reviewed_empty", "reviewed", llm_made, meaning=None),
        ann("a_untouched", "draft", llm_made),
    ]
    assert [human_touched(a) for a in existing] == [True, True, True, True, True, False]

    def llm(ann_id):
        new = ann(ann_id, "draft", {"type": "llm", "model": "m2", "draft_id": "draft_2"})
        new["dictionary"]["dictionary_meaning"] = "LLM이 다시 쓴 뜻"
        new["content"]["description"] = "LLM이 다시 쓴 설명"
        new["generation_history"] = [{"stage": "from_both"}]
        return new

    out = {a["id"]: a for a in merge_annotations(existing, [llm(a["id"]) for a in existing], "s")}
    for kept in ("a_accepted", "a_reviewed", "a_edited_draft", "a_human_draft"):
        assert out[kept]["dictionary"]["dictionary_meaning"] == "사람이 고친 뜻", kept
        assert out[kept]["content"]["description"] == "사람이 쓴 설명", kept
        assert out[kept]["generation_history"], kept  # 제안은 이력에 남는다
    # 사전 칸이 비어 있던 것은 채우되 설명·상태는 그대로
    assert out["a_reviewed_empty"]["dictionary"]["dictionary_meaning"] == "LLM이 다시 쓴 뜻"
    assert out["a_reviewed_empty"]["content"]["description"] == "사람이 쓴 설명"
    assert out["a_reviewed_empty"]["status"] == "reviewed"
    # 손대지 않은 LLM 초안만 새 결과로 바뀐다
    assert out["a_untouched"]["dictionary"]["dictionary_meaning"] == "LLM이 다시 쓴 뜻"

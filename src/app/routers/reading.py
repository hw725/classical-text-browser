"""독서(reading) 관련 API 라우터.

Phase 11-1 / 11-2 엔드포인트를 포함한다.
- L5 표점(句讀) CRUD + 프리셋
- L5 현토(懸吐) CRUD
- L6 번역(Translation) CRUD
- 페이지 비고(Notes) 조회/저장
- LLM 표점·번역 생성

모든 경로에서 서고 경로는 get_library_path()로 참조한다.
"""

import logging
from pathlib import Path

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from app._state import (
    _call_llm_text,
    _call_llm_text_stream,
    get_external_punctuation_url,
    get_library_path,
    require_repo_path,
)
from core.hyeonto import (
    add_annotation,
    load_hyeonto,
    remove_annotation,
    render_hyeonto_text,
    save_hyeonto,
)
from core.interpretation import (
    get_layer_content,
    get_page_notes,
    git_commit_interpretation,
    save_page_notes,
)
from core.punctuation import (
    add_mark,
    load_punctuation,
    remove_mark,
    render_punctuated_text,
    save_punctuation,
    split_sentences,
)
from core.translation import (
    add_translation,
    get_translation_status,
    load_translations,
    remove_translation,
    save_translations,
    update_translation,
)
from core.translation_llm import commit_translation_draft

logger = logging.getLogger(__name__)

router = APIRouter(tags=["reading"])

_EXTERNAL_PUNCTUATION_ATTRIBUTION = {
    "model": "Korean Classical Chinese Punctuation Prediction Model v2.5",
    "source": "yachagye/korean-classical-chinese-punctuation",
    "source_url": "https://github.com/yachagye/korean-classical-chinese-punctuation",
    "author": "Junghyun Yang (양정현)",
    "license": "CC BY-NC-SA 4.0",
    "license_url": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    "citation": (
        "Yang, J. (2025). Development and Application of a Deep Learning-Based "
        "Model for Automated Punctuation Inference in Korean Classical Chinese. "
        "The Korean Journal of History (Yoksahak Yongu), 100, 267-297. "
        "https://doi.org/10.37924/JSSW.100.9"
    ),
    "doi": "10.37924/JSSW.100.9",
    "use_terms": "Attribution and paper citation required; non-commercial share-alike use.",
}


# ───────────────────────────────────────────────────
# Pydantic 요청 모델
# ───────────────────────────────────────────────────


class PunctuationSaveRequest(BaseModel):
    """표점 저장 요청."""

    block_id: str
    marks: list


class MarkAddRequest(BaseModel):
    """개별 표점 추가 요청."""

    target: dict
    before: str | None = None
    after: str | None = None


class HyeontoSaveRequest(BaseModel):
    """현토 저장 요청."""

    block_id: str
    annotations: list


class AnnotationAddRequest(BaseModel):
    """개별 현토 추가 요청."""

    target: dict
    position: str = "after"
    text: str
    category: str | None = None


class TranslationAddRequest(BaseModel):
    """수동 번역 입력 요청."""

    source: dict
    source_text: str
    translation: str
    target_language: str = "ko"
    hyeonto_text: str | None = None


class TranslationUpdateRequest(BaseModel):
    """번역 수정 요청."""

    translation: str | None = None
    status: str | None = None


class TranslationCommitRequest(BaseModel):
    """Draft 확정 요청."""

    modifications: dict | None = None


class NotesSaveRequest(BaseModel):
    """비고 저장 요청 모델."""

    entries: list[dict]


class AiPunctuationRequest(BaseModel):
    """AI 표점 요청."""

    text: str  # 표점할 원문 텍스트
    force_provider: str | None = None
    force_model: str | None = None


class AiTranslationRequest(BaseModel):
    """AI 번역 요청."""

    text: str  # 번역할 원문 텍스트
    force_provider: str | None = None
    force_model: str | None = None
    # 확정 용어 풀이를 찾을 자리(D-131) — 주면 그 단위의 L7 사전형 주석을 프롬프트에 싣는다.
    # 없으면 예전처럼 원문만 보낸다.
    interp_id: str | None = None
    part_id: str | None = None
    page: int | None = None
    block_id: str | None = None
    # 번역 탭 《참조 사전 → 적용》이 만든 문맥(다른 문헌에서 들여온 사전의 매칭 항목). 화면이
    # 적어 두기만 하고 보내지 않아 「적용」이 아무 효과가 없었다(B-018).
    reference_context: str | None = None
    # True면 모델을 부르지 않고 《무엇이 실릴지》만 돌려준다(D-169) — 번역 탭이 단위를 열 때 묻는다.
    dry_run: bool = False


def _translation_terms(body: AiTranslationRequest) -> dict:
    """이 요청에 실릴 용어 풀이 — 이 단위의 주석 사전 + 같은 문헌 다른 단위의 일반 풀이(D-169).

    자리(해석 저장소·쪽·단위)가 없으면 빈 것을 돌려준다. 고르는 규칙은 core.translation_terms.
    """
    empty = {"confirmed": [], "drafts": [], "shared": []}
    if not (body.interp_id and body.block_id and body.page):
        return empty
    try:
        from core.translation_terms import collect_translation_terms

        interp_path = require_repo_path("interpretations", body.interp_id)
        return collect_translation_terms(
            interp_path, body.part_id or "main", int(body.page), body.block_id, body.text
        )
    except Exception:  # noqa: BLE001 — 용어 풀이를 못 읽어도 번역은 된다
        return empty


def _translation_input(body: AiTranslationRequest) -> str:
    """번역에 보낼 글 — 확정 용어 풀이가 있으면 원문 앞에 붙인다(D-131).

    왜: 번역이 용어 풀이와 따로 놀면 같은 말이 노트 안에서 두 뜻으로 옮겨진다. 사용자가 쓰던 번역
    지침(《검토된 용어사전을 근거로, 그 정의와 문형 해석을 우선》)을 앱의 번역에도 적용한다.
    원문에 나오는 표제어만 싣는다 — 단위 전체의 주석을 다 실으면 모델이 없는 말을 끌어온다.
    """
    # 참조 사전(다른 문헌의 사전) — 확정 풀이보다 뒤, 《참고만》 등급으로 싣는다(B-018).
    # 길이는 잘라 둔다: 사람이 고른 항목이지만 수백 개를 고르면 원문보다 길어진다.
    ref = (body.reference_context or "").strip()[:4000]
    ref_part = (
        ["[참조 사전 — 다른 문헌의 풀이, 참고만 할 것]\n" + ref.removeprefix("[참고 사전]").strip()]
        if ref
        else []
    )
    from core.translation_terms import format_term_rows

    terms = _translation_terms(body)
    # 확정(reviewed·accepted)과 검토 전(draft)을 나눈다 — 사용자 지침은 《검토 완료된 용어사전》을
    # 우선하라는 것이다. 초안까지 《확정》이라 부르면 검토 전 풀이가 번역을 끌고 간다(Codex 지적).
    confirmed, drafts, shared = terms["confirmed"], terms["drafts"], terms["shared"]
    if not (confirmed or drafts or shared or ref_part):
        return body.text
    parts = []
    if confirmed:
        parts.append(
            "[확정 용어 풀이 — 번역은 이 풀이를 우선 따를 것]\n" + format_term_rows(confirmed)
        )
    if shared:
        # 한 단계 낮춘다 — 《일반 용법》이라는 표시(scope)는 LLM이 채운 값이라 틀릴 수 있다(D-169)
        parts.append(
            "[같은 문헌의 다른 기사에서 확정한 일반 풀이 — 이 문맥과 맞으면 따를 것]\n"
            + format_term_rows(shared)
        )
    if drafts:
        parts.append(
            "[검토 전 용어 풀이 — 참고만 할 것, 원문과 맞지 않으면 따르지 말 것]\n"
            + format_term_rows(drafts)
        )
    parts += ref_part
    return "\n\n".join(parts) + "\n\n[원문]\n" + body.text


# ───────────────────────────────────────────────────
# 표점 프리셋
# ───────────────────────────────────────────────────


@router.get("/api/punctuation-presets")
async def api_punctuation_presets():
    """표점 부호 프리셋 목록을 반환한다."""
    # __file__ = src/app/routers/reading.py → 4단계 올라가야 프로젝트 루트
    # 왜 .parent가 4개인가: routers/ → app/ → src/ → 프로젝트루트
    presets_path = (
        Path(__file__).resolve().parent.parent.parent.parent
        / "resources"
        / "punctuation_presets.json"
    )
    if not presets_path.exists():
        return {"presets": [], "custom": []}
    import json as _json

    with open(presets_path, encoding="utf-8") as f:
        return _json.load(f)


# ───────────────────────────────────────────────────
# Phase 11-1: L5 표점(句讀) API
# ───────────────────────────────────────────────────


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/punctuation")
async def api_get_punctuation(
    interp_id: str,
    page_num: int,
    block_id: str = Query(...),
    part_id: str = Query("main", description="권 식별자"),
):
    """표점 조회.

    목적: 특정 블록의 L5 표점 데이터를 반환한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소 '{interp_id}'를 찾을 수 없습니다."},
            status_code=404,
        )

    data = load_punctuation(interp_path, part_id, page_num, block_id)
    return data


@router.put("/api/interpretations/{interp_id}/pages/{page_num}/punctuation")
async def api_save_punctuation(
    interp_id: str,
    page_num: int,
    body: PunctuationSaveRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """표점 저장 (전체 덮어쓰기).

    목적: 블록의 표점 데이터를 저장한다. 스키마 검증 후 파일 기록.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소 '{interp_id}'를 찾을 수 없습니다."},
            status_code=404,
        )

    data = {"block_id": body.block_id, "marks": body.marks}

    try:
        file_path = save_punctuation(interp_path, part_id, page_num, data)
        # git commit
        try:
            git_commit_interpretation(interp_path, f"feat: L5 표점 저장 — page {page_num}")
        except Exception:
            pass  # git 실패는 저장 성공에 영향 없음
        return {"success": True, "file_path": str(file_path.relative_to(_library_path))}
    except Exception as e:
        return JSONResponse({"error": f"표점 저장 실패: {e}"}, status_code=400)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/punctuation/{block_id}/marks")
async def api_add_mark(
    interp_id: str,
    page_num: int,
    block_id: str,
    body: MarkAddRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """개별 표점 추가."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_punctuation(interp_path, part_id, page_num, block_id)
    mark = {"target": body.target, "before": body.before, "after": body.after}
    result = add_mark(data, mark)

    try:
        save_punctuation(interp_path, part_id, page_num, data)
        return JSONResponse(result, status_code=201)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@router.delete(
    "/api/interpretations/{interp_id}/pages/{page_num}/punctuation/{block_id}/marks/{mark_id}"
)
async def api_delete_mark(
    interp_id: str,
    page_num: int,
    block_id: str,
    mark_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """개별 표점 삭제."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_punctuation(interp_path, part_id, page_num, block_id)
    removed = remove_mark(data, mark_id)

    if not removed:
        return JSONResponse({"error": f"표점 '{mark_id}'를 찾을 수 없습니다."}, status_code=404)

    save_punctuation(interp_path, part_id, page_num, data)
    return JSONResponse(status_code=204, content=None)


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/punctuation/{block_id}/preview")
async def api_punctuation_preview(
    interp_id: str,
    page_num: int,
    block_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """합성 텍스트 미리보기.

    L4 원문에 표점을 적용한 결과 + 문장 분리를 반환.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    # 표점 로드
    punct_data = load_punctuation(interp_path, part_id, page_num, block_id)

    # L4 원문 로드 (해석 저장소의 L5_reading에서)
    layer_result = get_layer_content(interp_path, "L5_reading", "main_text", part_id, page_num)
    original_text = ""
    if layer_result.get("exists") and isinstance(layer_result.get("content"), str):
        original_text = layer_result["content"]

    rendered = render_punctuated_text(original_text, punct_data.get("marks", []))
    sentences = split_sentences(original_text, punct_data.get("marks", []))

    return {
        "original_text": original_text,
        "rendered": rendered,
        "sentences": sentences,
    }


# ───────────────────────────────────────────────────
# Phase 11-1: L5 현토(懸吐) API
# ───────────────────────────────────────────────────


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/hyeonto")
async def api_get_hyeonto(
    interp_id: str,
    page_num: int,
    block_id: str = Query(...),
    part_id: str = Query("main", description="권 식별자"),
):
    """현토 조회."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소 '{interp_id}'를 찾을 수 없습니다."},
            status_code=404,
        )

    data = load_hyeonto(interp_path, part_id, page_num, block_id)
    return data


@router.put("/api/interpretations/{interp_id}/pages/{page_num}/hyeonto")
async def api_save_hyeonto(
    interp_id: str,
    page_num: int,
    body: HyeontoSaveRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """현토 저장 (전체 덮어쓰기)."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소 '{interp_id}'를 찾을 수 없습니다."},
            status_code=404,
        )

    data = {"block_id": body.block_id, "annotations": body.annotations}

    try:
        file_path = save_hyeonto(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(interp_path, f"feat: L5 현토 저장 — page {page_num}")
        except Exception:
            pass
        return {"success": True, "file_path": str(file_path.relative_to(_library_path))}
    except Exception as e:
        return JSONResponse({"error": f"현토 저장 실패: {e}"}, status_code=400)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/hyeonto/{block_id}/annotations")
async def api_add_annotation(
    interp_id: str,
    page_num: int,
    block_id: str,
    body: AnnotationAddRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """개별 현토 추가."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_hyeonto(interp_path, part_id, page_num, block_id)
    annotation = {
        "target": body.target,
        "position": body.position,
        "text": body.text,
        "category": body.category,
    }
    result = add_annotation(data, annotation)

    try:
        save_hyeonto(interp_path, part_id, page_num, data)
        return JSONResponse(result, status_code=201)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@router.delete(
    "/api/interpretations/{interp_id}/pages/{page_num}/hyeonto/{block_id}/annotations/{ann_id}"
)
async def api_delete_annotation(
    interp_id: str,
    page_num: int,
    block_id: str,
    ann_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """개별 현토 삭제."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_hyeonto(interp_path, part_id, page_num, block_id)
    removed = remove_annotation(data, ann_id)

    if not removed:
        return JSONResponse({"error": f"현토 '{ann_id}'를 찾을 수 없습니다."}, status_code=404)

    save_hyeonto(interp_path, part_id, page_num, data)
    return JSONResponse(status_code=204, content=None)


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/hyeonto/{block_id}/preview")
async def api_hyeonto_preview(
    interp_id: str,
    page_num: int,
    block_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """현토 합성 텍스트 미리보기.

    표점이 있으면 함께 적용한 결과를 반환.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    # L4 원문 로드
    layer_result = get_layer_content(interp_path, "L5_reading", "main_text", part_id, page_num)
    original_text = ""
    if layer_result.get("exists") and isinstance(layer_result.get("content"), str):
        original_text = layer_result["content"]

    # 현토 로드
    ht_data = load_hyeonto(interp_path, part_id, page_num, block_id)
    rendered = render_hyeonto_text(original_text, ht_data.get("annotations", []))

    # 표점도 함께 적용한 결과
    punct_data = load_punctuation(interp_path, part_id, page_num, block_id)
    # 표점 + 현토 합성: 먼저 현토 적용 후 표점 적용
    combined = render_punctuated_text(rendered, punct_data.get("marks", []))

    return {
        "original_text": original_text,
        "rendered_hyeonto": rendered,
        "rendered_combined": combined,
    }


# ───────────────────────────────────────────────────
# Phase 11-2: L6 번역(Translation) API
# ───────────────────────────────────────────────────


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/translation")
async def api_get_translations(
    interp_id: str,
    page_num: int,
    part_id: str = Query("main", description="권 식별자"),
):
    """번역 조회.

    목적: 특정 페이지의 L6 번역 데이터를 반환한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소 '{interp_id}'를 찾을 수 없습니다."},
            status_code=404,
        )

    data = load_translations(interp_path, part_id, page_num)
    return data


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/translation/status")
async def api_translation_status(
    interp_id: str, page_num: int, part_id: str = Query("main", description="권 식별자")
):
    """번역 상태 요약.

    목적: 페이지의 번역 진행 상황을 한눈에 파악.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    data = load_translations(interp_path, part_id, page_num)
    return get_translation_status(data)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/translation")
async def api_add_translation(
    interp_id: str,
    page_num: int,
    body: TranslationAddRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """수동 번역 입력.

    목적: 사용자가 직접 번역을 입력한다. translator.type = "human", status = "accepted".
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_translations(interp_path, part_id, page_num)

    entry = {
        "source": body.source,
        "source_text": body.source_text,
        "hyeonto_text": body.hyeonto_text,
        "target_language": body.target_language,
        "translation": body.translation,
        "translator": {"type": "human", "model": None, "draft_id": None},
        "status": "accepted",
        "reviewed_by": None,
        "reviewed_at": None,
    }
    result = add_translation(data, entry)

    try:
        save_translations(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(interp_path, f"feat: L6 번역 추가 — page {page_num}")
        except Exception:
            pass
        return JSONResponse(result, status_code=201)
    except Exception as e:
        return JSONResponse({"error": f"번역 저장 실패: {e}"}, status_code=400)


@router.put("/api/interpretations/{interp_id}/pages/{page_num}/translation/{translation_id}")
async def api_update_translation(
    interp_id: str,
    page_num: int,
    translation_id: str,
    body: TranslationUpdateRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """번역 수정."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_translations(interp_path, part_id, page_num)
    updates = {}
    if body.translation is not None:
        updates["translation"] = body.translation
    if body.status is not None:
        updates["status"] = body.status

    result = update_translation(data, translation_id, updates)
    if result is None:
        return JSONResponse(
            {"error": f"번역 '{translation_id}'를 찾을 수 없습니다."},
            status_code=404,
        )

    try:
        save_translations(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(interp_path, f"feat: L6 번역 수정 — page {page_num}")
        except Exception:
            pass
        return result
    except Exception as e:
        return JSONResponse({"error": f"번역 저장 실패: {e}"}, status_code=400)


@router.post(
    "/api/interpretations/{interp_id}/pages/{page_num}/translation/{translation_id}/commit"
)
async def api_commit_translation(
    interp_id: str,
    page_num: int,
    translation_id: str,
    body: TranslationCommitRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """Draft 확정.

    목적: 연구자가 Draft를 검토 후 확정. status → "accepted".
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_translations(interp_path, part_id, page_num)
    result = commit_translation_draft(data, translation_id, body.modifications)

    if result is None:
        return JSONResponse(
            {"error": f"번역 '{translation_id}'를 찾을 수 없습니다."},
            status_code=404,
        )

    try:
        save_translations(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(interp_path, f"feat: L6 번역 확정 — page {page_num}")
        except Exception:
            pass
        return result
    except Exception as e:
        return JSONResponse({"error": f"번역 저장 실패: {e}"}, status_code=400)


@router.delete("/api/interpretations/{interp_id}/pages/{page_num}/translation/{translation_id}")
async def api_delete_translation(
    interp_id: str,
    page_num: int,
    translation_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """번역 삭제."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_translations(interp_path, part_id, page_num)
    removed = remove_translation(data, translation_id)

    if not removed:
        return JSONResponse(
            {"error": f"번역 '{translation_id}'를 찾을 수 없습니다."},
            status_code=404,
        )

    save_translations(interp_path, part_id, page_num, data)
    return JSONResponse(status_code=204, content=None)


# ───────────────────────────────────────────────────
# 페이지 비고(Notes) API
# ───────────────────────────────────────────────────


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/notes")
async def api_get_notes(
    interp_id: str,
    page_num: int,
    part_id: str = Query("main", description="권 식별자"),
):
    """페이지 비고(메모)를 조회한다.

    목적: 연구자가 작성한 자유 메모를 불러온다.
          아직 어디로 편입될지 미확정인 내용(임시 메모, 질문 등)을 보관한다.
    입력:
        interp_id — 해석 저장소 ID.
        page_num — 페이지 번호.
        part_id — 권 식별자 (기본 "main").
    출력: {part_id, page, entries, exists}.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소를 찾을 수 없습니다: {interp_id}"},
            status_code=404,
        )

    return get_page_notes(interp_path, part_id, page_num)


@router.put("/api/interpretations/{interp_id}/pages/{page_num}/notes")
async def api_save_notes(
    interp_id: str,
    page_num: int,
    body: NotesSaveRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """페이지 비고(메모)를 저장한다.

    목적: 연구자가 작성한 자유 메모를 _notes/ 디렉토리에 저장하고 자동 커밋한다.
    입력:
        interp_id — 해석 저장소 ID.
        page_num — 페이지 번호.
        body — {entries: [{text, created_at, updated_at}, ...]}.
        part_id — 권 식별자 (기본 "main").
    출력: {status, file_path, count}.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소를 찾을 수 없습니다: {interp_id}"},
            status_code=404,
        )

    try:
        result = save_page_notes(interp_path, part_id, page_num, body.entries)
        # 자동 git commit
        try:
            git_commit_interpretation(
                interp_path,
                f"docs: 비고 저장 — page {page_num}",
            )
        except Exception:
            pass
        return result
    except Exception as e:
        return JSONResponse({"error": f"비고 저장 실패: {e}"}, status_code=400)


# ───────────────────────────────────────────────────
# LLM 표점/번역 헬퍼 함수
# ───────────────────────────────────────────────────


def _normalize_punct_marks(raw_marks: list) -> list:
    """LLM이 반환한 marks를 {start, end, before, after} 형식으로 정규화.

    왜 이렇게 하는가:
        LLM은 프롬프트와 다른 형식으로 응답할 수 있다.
        구형식 {after_char_index, mark}이든 신형식 {start, end, before, after}이든
        클라이언트가 일관되게 처리할 수 있도록 표준화한다.

    방어 처리:
        LLM이 marks 배열에 dict가 아닌 항목(문자열, 정수 등)을
        포함할 수 있으므로, dict가 아닌 항목은 무시한다.
    """
    import logging as _log

    _logger = _log.getLogger(__name__)
    normalized = []
    for m in raw_marks:
        # dict가 아닌 항목 방어 (LLM이 ["。","，"] 등 반환 시)
        if not isinstance(m, dict):
            _logger.warning(f"_normalize_punct_marks: dict가 아닌 mark 항목 무시: {m!r}")
            continue
        if "after_char_index" in m:
            # 구형식: {after_char_index: int, mark: str}
            # → after_char_index번째 글자 뒤에 mark를 삽입
            idx = m["after_char_index"]
            if not isinstance(idx, int):
                try:
                    idx = int(idx)
                except (ValueError, TypeError):
                    continue
            normalized.append(
                {
                    "start": idx,
                    "end": idx,
                    "before": None,
                    "after": m.get("mark"),
                }
            )
        else:
            # 신형식: 이미 {start, end, before, after}
            start = m.get("start", 0)
            end = m.get("end", start)
            # 인덱스가 문자열로 올 수 있다 ("3" → 3)
            try:
                start = int(start) if start is not None else 0
                end = int(end) if end is not None else start
            except (ValueError, TypeError):
                continue
            normalized.append(
                {
                    "start": start,
                    "end": end,
                    "before": m.get("before"),
                    "after": m.get("after"),
                }
            )
    return normalized


def _extract_marks_from_punctuated(original: str, punctuated: str) -> list:
    """표점이 삽입된 텍스트에서 marks를 역추출한다.

    왜 이렇게 하는가:
        LLM이 {"marks": [...]} 형식 대신 표점문(예: "표점문", "result")을
        반환하는 경우가 빈번하다. 원문과 표점문을 비교하여 삽입된 부호의
        위치를 자동 추출하면 어떤 형식이든 처리할 수 있다.

    알고리즘:
        원문 글자를 기준으로 표점문을 순서대로 대조한다.
        원문에 없는 글자가 나오면 표점 부호로 간주하고,
        직전 원문 글자의 after에 축적한다.
    """
    import re as _re

    # 원문·표점문 모두 공백 제거
    orig = _re.sub(r"\s+", "", original)
    punct = _re.sub(r"\s+", "", punctuated)

    marks = []
    oi = 0  # 원문 인덱스
    pending_after = ""  # 직전 글자 뒤에 붙일 부호 축적

    for ch in punct:
        if oi < len(orig) and ch == orig[oi]:
            # 원문 글자 — 축적된 부호가 있으면 직전 글자의 after로 기록
            if pending_after and oi > 0:
                marks.append(
                    {
                        "start": oi - 1,
                        "end": oi - 1,
                        "before": None,
                        "after": pending_after,
                    }
                )
                pending_after = ""
            oi += 1
        else:
            # 원문에 없는 글자 → 표점 부호
            pending_after += ch

    # 마지막 글자 뒤에 남은 부호 처리
    if pending_after and oi > 0:
        marks.append(
            {
                "start": oi - 1,
                "end": oi - 1,
                "before": None,
                "after": pending_after,
            }
        )

    return marks


# ───────────────────────────────────────────────────
# LLM 표점·번역 API
# ───────────────────────────────────────────────────


@router.get("/api/llm/punctuation/external/health")
async def api_external_punctuation_health():
    """외부 표점 서비스(SikuRoBERTa)의 연결/준비 상태를 확인한다.

    목적: 표점 편집기가 실행 전에 서비스 상태를 보여줄 수 있게 한다.
          Docker 컨테이너 기동에 시간이 걸리고, 모델 가중치는 첫 표점 호출
          때 로드되므로, 사용자가 "왜 안 되지"라고 오해하기 쉽다.
    출력: {
        "configured": 외부 서비스 URL이 설정되어 있는가,
        "reachable": /health 응답이 오는가 (컨테이너 기동 여부),
        "ready": 엔진이 모델 파일을 갖고 있는가 (로드 완료 의미는 아님 —
                 실제 가중치 로드는 첫 표점 호출 때 일어난다),
        "engine": 엔진 이름 (연결된 경우)
    }
    왜 서버가 대리 호출하는가: 브라우저에서 :8765로 직접 부르면 CORS에 걸린다.
    """
    ext_url = get_external_punctuation_url()
    if not ext_url:
        return {"configured": False, "reachable": False, "ready": False, "engine": None}
    try:
        import httpx as _httpx_h

        async with _httpx_h.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{ext_url.rstrip('/')}/health")
        resp.raise_for_status()
        h = resp.json()
        return {
            "configured": True,
            "reachable": True,
            "ready": bool(h.get("ready")),
            "engine": h.get("engine"),
        }
    except Exception:
        # 컨테이너 미기동/기동 중 — 오류가 아니라 상태이므로 200으로 알린다
        return {"configured": True, "reachable": False, "ready": False, "engine": None}


@router.post("/api/llm/punctuation/external/start")
async def api_external_punctuation_start():
    """꺼져 있는 외부 표점 서비스(이 PC의 Docker 컨테이너)를 켠다.

    목적: 서버를 켤 때마다 표점 컨테이너를 띄우지 않고(시작이 느려지고 GPU 메모리를 잡는다),
          표점 탭에서 외부 표점을 부를 때 화면이 이 라우트로 켠다(사용자 요청 2026-12-01).
    출력: {"ok": True} — 켜기를 시작했다(준비는 health로 지켜본다), 또는
          {"ok": False, "error": "..."} (400) — 켤 수 없는 이유.
    """
    from starlette.concurrency import run_in_threadpool

    from core.punct_service import can_start_locally, start_local_service

    app_root = Path(__file__).resolve().parents[3]
    ok, why = can_start_locally(get_external_punctuation_url(), app_root)
    if not ok:
        return JSONResponse({"ok": False, "error": why}, status_code=400)
    result = await run_in_threadpool(start_local_service, app_root)
    if not result.get("ok"):
        return JSONResponse(result, status_code=500)
    return result


@router.post("/api/llm/punctuation")
async def api_llm_punctuation(body: AiPunctuationRequest):
    """AI 표점 생성.

    입력: 원문 텍스트
    출력: 표점이 삽입된 텍스트 + marks 배열

    LLM 응답 형식 대응:
        1. {"marks": [...]} → 그대로 사용 (정규화)
        2. {"표점문": "..."} 또는 {"result": "..."} 등 → 원문 대조로 marks 역추출
    """
    import logging as _logging
    import re as _re

    _logger = _logging.getLogger(__name__)

    # 공백/줄바꿈 제거 — Ollama·OpenAI가 줄바꿈 포함 텍스트에서 빈 응답을 반환하는 문제 방지
    clean_text = _re.sub(r"\s+", "", body.text)
    if not clean_text:
        return JSONResponse(
            {"error": "표점할 텍스트가 비어 있습니다 (공백만 포함)."},
            status_code=400,
        )

    _logger.info(f"AI 표점 요청: {len(clean_text)}자, provider={body.force_provider or 'auto'}")

    # ── 외부 표점 서비스 분기 (force_provider == "external") ──
    # SikuRoBERTa 등 별도 마이크로서비스로 위임. LLM 라우터를 거치지 않는다.
    # 응답 형식은 마이크로서비스 측에서 본체의 marks 스키마와 호환되게 맞춰 보낸다.
    if (body.force_provider or "").lower() == "external":
        ext_url = get_external_punctuation_url()
        if not ext_url:
            return JSONResponse(
                {"error": "외부 표점 서비스가 비활성화되어 있습니다 (EXTERNAL_PUNCT_URL=off)."},
                status_code=503,
            )
        try:
            import httpx as _httpx_ext

            # 300초 타임아웃. 왜 이렇게 긴가:
            #   서비스의 모델 가중치는 첫 /punctuate 호출 때 lazy 로드된다
            #   (punctuation-service/engine.py). CPU에서 torch+ckpt 로드가
            #   수 분 걸릴 수 있어, 60초면 첫 호출이 애매한 502로 죽는다.
            #   프론트가 경과 시간 진행 표시를 하므로 긴 대기가 침묵이 아니다.
            async with _httpx_ext.AsyncClient(timeout=300.0) as client:
                resp = await client.post(
                    f"{ext_url.rstrip('/')}/punctuate",
                    json={"text": clean_text},
                )
            resp.raise_for_status()
            ext = resp.json()
            marks = _normalize_punct_marks(ext.get("marks") or [])
            _logger.info(f"외부 표점 완료: marks {len(marks)}개 (engine={ext.get('engine')})")
            return {
                "marks": marks,
                "punctuated": ext.get("punctuated", ""),
                "provider": "external",
                "engine": ext.get("engine"),
                "attribution": ext.get("attribution") or _EXTERNAL_PUNCTUATION_ATTRIBUTION,
            }
        except Exception as e:
            _logger.error(f"외부 표점 실패: {e}", exc_info=True)
            return JSONResponse(
                {"error": f"외부 표점 서비스 호출 실패: {e}"},
                status_code=502,
            )

    try:
        result = await _call_llm_text(
            "punctuation",
            clean_text,
            force_provider=body.force_provider,
            force_model=body.force_model,
        )
        # ── marks 형식 정규화 ──
        if "marks" in result and isinstance(result["marks"], list):
            result["marks"] = _normalize_punct_marks(result["marks"])
            _logger.info(f"AI 표점 완료: marks {len(result['marks'])}개 (직접 반환)")
        else:
            # marks가 없으면 표점문에서 역추출 시도
            # LLM이 {"표점문": "..."}, {"result": "..."}, {"punctuated": "..."} 등
            # 다양한 키로 표점문을 반환할 수 있다.
            punct_text = None
            for key in ("표점문", "punctuated", "result", "text", "output"):
                val = result.get(key)
                # 표점문은 원문보다 길어야 함 (부호가 삽입되었으므로).
                # 같은 길이일 수도 있으므로 >= 조건 사용.
                if isinstance(val, str) and len(val) >= len(clean_text):
                    punct_text = val
                    _logger.info(f"AI 표점: marks 없음, '{key}' 키에서 표점문 역추출 시도")
                    break
            if punct_text:
                result["marks"] = _extract_marks_from_punctuated(clean_text, punct_text)
                _logger.info(f"AI 표점 완료: marks {len(result['marks'])}개 (표점문 역추출)")
            else:
                _logger.warning(f"AI 표점: marks도 표점문도 없음. 응답 키: {list(result.keys())}")
                result["marks"] = []
        return result
    except Exception as e:
        _logger.error(f"AI 표점 실패: {e}", exc_info=True)
        # 타임아웃 에러는 사용자에게 더 친절한 메시지 제공
        import httpx as _httpx

        if isinstance(e, (_httpx.ReadTimeout, _httpx.ConnectTimeout, _httpx.TimeoutException)):
            error_msg = (
                f"LLM 응답 시간 초과 ({body.force_provider or 'auto'}). "
                f"텍스트가 길면 다른 프로바이더를 시도하거나, Ollama 서버 상태를 확인하세요."
            )
        else:
            error_msg = str(e)
        return JSONResponse({"error": error_msg}, status_code=500)


@router.post("/api/llm/translation")
async def api_llm_translation(body: AiTranslationRequest):
    """AI 번역.

    입력: 원문 텍스트
    출력: 한국어 번역 + 참고사항. dry_run이면 모델을 부르지 않고 실릴 용어 풀이만(D-169).
    """
    if body.dry_run:
        return {"dry_run": True, "terms": _translation_terms(body)}
    try:
        result = await _call_llm_text(
            "translation",
            _translation_input(body),
            force_provider=body.force_provider,
            force_model=body.force_model,
        )
        return result
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# ───────────────────────────────────────────────────
# SSE 스트리밍 LLM 표점·번역 API
# ───────────────────────────────────────────────────
#
# 기존 /api/llm/punctuation, /api/llm/translation을 수정하지 않고
# /stream 접미사 엔드포인트를 추가한다.
# 프론트엔드는 먼저 /stream을 시도하고, 스트림이 열리기 전에 실패할 때만 기존 엔드포인트로 폴백한다
# (열린 뒤의 실패는 다시 부르지 않는다 — fetchWithSSE, 2026-10-11).


@router.post("/api/llm/punctuation/stream")
async def api_llm_punctuation_stream(body: AiPunctuationRequest):
    """AI 표점 SSE 스트리밍.

    기존 api_llm_punctuation과 동일한 결과를 반환하되,
    LLM 응답 대기 중 progress 이벤트를 실시간으로 전달한다.

    SSE 이벤트:
        progress: {"type":"progress","elapsed_sec":N,...}
        complete: {"type":"complete","result":{marks:[...],...}}
        error:    {"type":"error","error":"메시지"}
    """
    import asyncio
    import json as _json
    import re as _re

    # 공백/줄바꿈 제거
    clean_text = _re.sub(r"\s+", "", body.text)
    if not clean_text:
        return JSONResponse(
            {"error": "표점할 텍스트가 비어 있습니다 (공백만 포함)."},
            status_code=400,
        )

    queue: asyncio.Queue = asyncio.Queue()

    async def _run_llm():
        """LLM 호출 후 marks 정규화를 수행하여 queue에 넣는다."""
        await _call_llm_text_stream(
            "punctuation",
            clean_text,
            queue,
            force_provider=body.force_provider,
            force_model=body.force_model,
        )

    async def _event_generator():
        """SSE 이벤트 생성기. complete 이벤트에서 marks 정규화를 적용."""
        task = asyncio.create_task(_run_llm())
        try:
            while True:
                data = await queue.get()
                event_type = data.get("type", "progress")

                # complete 이벤트일 때 marks 정규화 적용
                if event_type == "complete" and "result" in data:
                    result = data["result"]
                    if "marks" in result and isinstance(result["marks"], list):
                        result["marks"] = _normalize_punct_marks(result["marks"])
                    else:
                        # marks가 없으면 표점문에서 역추출 시도
                        punct_text = None
                        for key in ("표점문", "punctuated", "result", "text", "output"):
                            val = result.get(key)
                            if isinstance(val, str) and len(val) >= len(clean_text):
                                punct_text = val
                                break
                        if punct_text:
                            result["marks"] = _extract_marks_from_punctuated(clean_text, punct_text)
                        else:
                            result["marks"] = []

                yield f"data: {_json.dumps(data, ensure_ascii=False)}\n\n"
                if event_type in ("complete", "error"):
                    break
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/llm/translation/stream")
async def api_llm_translation_stream(body: AiTranslationRequest):
    """AI 번역 SSE 스트리밍.

    기존 api_llm_translation과 동일한 결과를 반환하되,
    LLM 응답 대기 중 progress 이벤트를 실시간으로 전달한다.
    """
    import asyncio
    import json as _json

    queue: asyncio.Queue = asyncio.Queue()

    async def _run_llm():
        await _call_llm_text_stream(
            "translation",
            _translation_input(body),
            queue,
            force_provider=body.force_provider,
            force_model=body.force_model,
        )

    async def _event_generator():
        task = asyncio.create_task(_run_llm())
        try:
            while True:
                data = await queue.get()
                event_type = data.get("type", "progress")
                yield f"data: {_json.dumps(data, ensure_ascii=False)}\n\n"
                if event_type in ("complete", "error"):
                    break
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )

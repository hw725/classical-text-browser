"""주석(Annotation) 라우터.

L7 주석 CRUD, 사전형 주석 생성/내보내기/가져오기, 참조 사전 관리,
인용 마크(Citation Mark) CRUD/내보내기, AI 주석 태깅 API를 모아둔다.

왜 분리하는가:
    server.py가 너무 길어져 유지보수가 어렵다.
    주석 관련 기능은 독립적이므로 별도 라우터로 분리한다.
"""

import asyncio
import json
import logging
import os
from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from app._state import (
    _call_llm_text,
    _call_llm_text_stream,
    _get_llm_router,
    get_library_path,
    require_repo_path,
)
from core.annotation import (
    add_annotation as add_ann,
)
from core.annotation import (
    check_translation_changed,
    get_annotation_summary,
    get_annotations_by_type,
    load_annotations,
    save_annotations,
)
from core.annotation import (
    remove_annotation as remove_ann,
)
from core.annotation import (
    update_annotation as update_ann,
)
from core.annotation_dict_io import (
    export_dictionary,
    import_dictionary,
    save_export,
)
from core.annotation_dict_llm import (
    generate_stage1_from_original,
    generate_stage2_from_translation,
    generate_stage3_from_both,
    merge_annotations,
    type_for,
)
from core.annotation_dict_match import (
    list_reference_dicts,
    match_page_blocks,
    register_reference_dict,
    remove_reference_dict,
)
from core.annotation_llm import commit_all_drafts, commit_annotation_draft
from core.annotation_types import (
    PROTECTED_TYPE_IDS,
    add_custom_type,
    load_annotation_types,
    remove_type,
    restore_preset_type,
)
from core.citation_mark import (
    add_citation_mark,
    export_citations,
    list_all_citation_marks,
    load_citation_marks,
    remove_citation_mark,
    resolve_citation_context,
    save_citation_marks,
    update_citation_mark,
)
from core.entity import list_entities
from core.interpretation import git_commit_interpretation
from core.safe_path import check_part_id as _safe_part
from core.safe_path import check_repo_id as _safe_repo
from core.safe_path import relative_to_root
from core.translation import load_translations
from core.translation_terms import reuse_shared_terms

logger = logging.getLogger(__name__)

router = APIRouter(tags=["annotation"])

# 사전형 주석 일괄 생성에서 한 번에 받을 쪽 수 상한. 쪽마다 LLM을 부르므로 목록이 끝없이 길면
# 요청 하나가 몇 시간·많은 비용을 쓴다. 기본 2000쪽은 이 앱이 다루는 가장 큰 권(수백 쪽)을 넉넉히
# 넘는다 — 더 필요하면 환경변수 CTB_DICT_BATCH_MAX_PAGES로 올린다.
_DICT_BATCH_MAX_PAGES_DEFAULT = 2000


def _dict_batch_max_pages() -> int:
    """일괄 생성 쪽 수 상한(환경변수 CTB_DICT_BATCH_MAX_PAGES, 기본 2000)."""
    try:
        raw = os.environ.get("CTB_DICT_BATCH_MAX_PAGES")
        return max(1, int(raw or _DICT_BATCH_MAX_PAGES_DEFAULT))
    except ValueError:
        return _DICT_BATCH_MAX_PAGES_DEFAULT


# 응답 뒤에 도는 커밋 태스크의 참조. asyncio는 태스크를 약하게만 쥐어 참조가 없으면 도중에
# 거둘 수 있고, 예외도 아무도 보지 않아 《커밋이 조용히 빠짐》이 기록에도 남지 않았다(2026-11-29
# 감사).
_background_tasks: set = set()


def _spawn_logged(coro, what: str) -> None:
    """코루틴을 배경 태스크로 띄우고, 끝날 때 예외가 있으면 서버 기록에 남긴다.

    입력: coro — 돌릴 코루틴, what — 기록에 남길 작업 이름(한국어).
    """
    task = asyncio.get_running_loop().create_task(coro)
    _background_tasks.add(task)

    def _done(t) -> None:
        _background_tasks.discard(t)
        if t.cancelled():
            return
        exc = t.exception()
        if exc is not None:
            logger.warning("배경 작업 실패(%s): %s", what, exc, exc_info=exc)

    task.add_done_callback(_done)


# ── Pydantic 모델 ─────────────────────────────────


class AnnotationAddRequest(BaseModel):
    """수동 주석 추가 요청."""

    target: dict
    type: str
    content: dict


class AnnotationUpdateRequest(BaseModel):
    """주석 수정 요청."""

    target: dict | None = None
    type: str | None = None
    content: dict | None = None
    dictionary: dict | None = None
    current_stage: str | None = None
    generation_history: list[dict] | None = None
    source_text_snapshot: str | None = None
    translation_snapshot: str | None = None
    annotator: dict | None = None
    status: str | None = None


class AnnotationCommitRequest(BaseModel):
    """주석 Draft 확정 요청."""

    modifications: dict | None = None


class CustomTypeRequest(BaseModel):
    """사용자 정의 주석 유형 추가 요청."""

    id: str
    label: str
    color: str
    icon: str = "🏷️"


class DictStageRequest(BaseModel):
    """사전형 주석 단계별 생성 요청."""

    block_id: str
    force_provider: str | None = None
    force_model: str | None = None


class DictBatchRequest(BaseModel):
    """사전형 주석 일괄 생성 요청 (Stage 3 직행)."""

    pages: list[int] | None = None  # None이면 전체 페이지
    force_provider: str | None = None
    force_model: str | None = None


class DictImportRequest(BaseModel):
    """사전 가져오기 요청."""

    dictionary_data: dict
    merge_strategy: str = "merge"
    target_page: int = 1


class RefDictRegisterRequest(BaseModel):
    """참조 사전 등록 요청."""

    dictionary_data: dict
    filename: str | None = None


class RefDictMatchRequest(BaseModel):
    """참조 사전 매칭 요청."""

    blocks: list[dict]
    ref_filenames: list[str] | None = None


class CitationMarkAddRequest(BaseModel):
    """인용 마크 추가 요청."""

    block_id: str
    start: int
    end: int
    marked_from: str  # "original" | "translation"
    source_text_snapshot: str
    label: str | None = None
    tags: list[str] = []


class CitationMarkUpdateRequest(BaseModel):
    """인용 마크 수정 요청."""

    label: str | None = None
    tags: list[str] | None = None
    citation_override: dict | None = None
    status: str | None = None
    marked_from: str | None = None


class CitationExportRequest(BaseModel):
    """인용 내보내기 요청.

    export_options:
        bracket_replace_single — 「」 → 〈〉 치환 여부.
        bracket_replace_double — 『』 → 《》 치환 여부.
        wrap_double_quotes — 원문을 \u201c\u201d로 감쌀지 여부.
        field_order — 인용 필드 순서 배열.
    """

    mark_ids: list[str]
    include_translation: bool = True
    export_options: dict | None = None


class AiAnnotationRequest(BaseModel):
    """AI 주석 태깅 요청."""

    text: str  # 태깅할 원문 텍스트
    force_provider: str | None = None
    force_model: str | None = None


def _source_document(interp_path: Path) -> tuple[str | None, str | None]:
    """해석 저장소가 가리키는 원본 문헌의 (id, 제목). 모르면 (None, None).

    해석 저장소의 메타는 manifest.json(source_document_id)이다. 예전에는 없는 파일
    interpretation.json을 읽어 사전 내보내기의 문헌 id·제목이 늘 해석 저장소 id였다(B-022).
    """
    meta = {}
    mf = interp_path / "manifest.json"
    if mf.exists():
        try:
            meta = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
    doc_id = meta.get("source_document_id")
    if not doc_id:
        return None, None
    title = None
    doc_manifest = interp_path.parent.parent / "documents" / _safe_repo(doc_id) / "manifest.json"
    if doc_manifest.exists():
        try:
            title = json.loads(doc_manifest.read_text(encoding="utf-8")).get("title")
        except (OSError, ValueError):
            title = None
    return doc_id, title


def _pages_with_source_text(interp_path: Path, part_id: str) -> list[int]:
    """원본 문헌의 L4 확정본이 있는 쪽 번호(오름차순).

    L4는 원본 저장소 documents/{doc}/L4_text/pages/{part}_page_NNN.txt에 산다. 예전에는
    해석 저장소 안의 L4_text/main_text를 찾아 언제나 비어, 일괄 사전 생성이 L6 번역이 있는
    쪽만 보았다(B-022).
    """
    doc_id, _title = _source_document(interp_path)
    if not doc_id:
        return []
    pages_dir = interp_path.parent.parent / "documents" / _safe_repo(doc_id) / "L4_text" / "pages"
    out = set()
    for f in pages_dir.glob(f"{_safe_part(part_id)}_page_*.txt"):
        try:
            out.add(int(f.stem.rsplit("_", 1)[1]))
        except ValueError:
            continue
    return sorted(out)


def _load_page_blocks(interp_path: Path, page_num: int, part_id: str = "main") -> list[dict]:
    """이 쪽에서 시작하거나 걸친 편성 단위를 [{block_id, original_text}]로 돌려준다.

    단위는 원본 저장소의 경계 목록에서 만든 읽기 보기다(D-092·D-097). L5~L7 파일의 block_id도
    단위 id라(B-003) 여기서 내는 block_id가 주석 파일과 맞물린다. 예전에는 해석 저장소의
    없는 L4 파일을 읽어 언제나 FileNotFoundError였다(B-022). 단위가 없으면 같은 예외를 낸다 —
    부르는 쪽의 폴백(L6 번역의 원문)을 그대로 쓰게.
    """
    try:
        units = list_entities(interp_path, "unit")
    except Exception:  # noqa: BLE001 — 단위를 못 읽으면 《없음》과 같이 다룬다
        units = []
    blocks = []
    for u in units:
        refs = u.get("source_refs") or ([u["source_ref"]] if u.get("source_ref") else [])
        for ref in refs:
            if not isinstance(ref, dict) or ref.get("page") != page_num:
                continue
            if ref.get("part_id") not in (None, part_id):
                continue
            blocks.append({"block_id": u.get("id"), "original_text": u.get("original_text") or ""})
            break
    if not blocks:
        raise FileNotFoundError(f"{page_num}쪽에 편성 단위가 없습니다.")
    return blocks


def _load_page_block_ids(interp_path: Path, page_num: int, part_id: str = "main") -> list[str]:
    """Resolve block IDs from L4 first, then L6 translation as fallback."""
    try:
        page_blocks = _load_page_blocks(interp_path, page_num, part_id)
        block_ids = [b.get("block_id") for b in page_blocks if b.get("block_id")]
        if block_ids:
            return block_ids
    except FileNotFoundError:
        pass

    tr_data = load_translations(interp_path, part_id, page_num)
    block_ids: list[str] = []
    seen: set[str] = set()
    for tr in tr_data.get("translations", []):
        block_id = tr.get("source", {}).get("block_id")
        if not block_id or block_id in seen:
            continue
        seen.add(block_id)
        block_ids.append(block_id)

    if block_ids:
        return block_ids

    # Last fallback: derive from unit entities for this page.
    try:
        units = list_entities(interp_path, "unit")
    except Exception:
        units = []
    for tb in units:
        refs = tb.get("source_refs") or []
        if not refs and tb.get("source_ref"):
            refs = [tb.get("source_ref")]
        matched = False
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            if ref.get("page") != page_num:
                continue
            layout_block_id = ref.get("layout_block_id")
            candidate = layout_block_id or tb.get("id")
            if candidate and candidate not in seen:
                seen.add(candidate)
                block_ids.append(candidate)
                matched = True
        if not refs and tb.get("id") and tb.get("id") not in seen and tb.get("page") == page_num:
            # Optional compatibility for non-standard page field.
            seen.add(tb.get("id"))
            block_ids.append(tb.get("id"))
        if matched:
            continue
    return block_ids


def _load_original_block_text(
    interp_path: Path,
    page_num: int,
    block_id: str,
    part_id: str = "main",
) -> str:
    """지정 블록의 원문 텍스트를 반환한다."""
    try:
        blocks = _load_page_blocks(interp_path, page_num, part_id)
        for block in blocks:
            if block.get("block_id") != block_id:
                continue
            text = (
                block.get("corrected_text") or block.get("original_text") or block.get("text") or ""
            )
            if text and text.strip():
                return text.strip()
            break
    except FileNotFoundError:
        # Fallback: translation source_text often preserves the original segment.
        pass

    tr_data = load_translations(interp_path, part_id, page_num)
    source_items = [
        tr
        for tr in tr_data.get("translations", [])
        if tr.get("source", {}).get("block_id") == block_id and tr.get("source_text")
    ]
    if source_items:
        source_items.sort(key=lambda tr: tr.get("source", {}).get("start", 0))
        source_text = "\n".join(
            str(tr.get("source_text", "")).strip() for tr in source_items if tr.get("source_text")
        ).strip()
        if source_text:
            return source_text

    # Fallback: unit entities may carry original text even without L4 files.
    try:
        units = list_entities(interp_path, "unit")
    except Exception:
        units = []

    for tb in units:
        tb_text = (
            str(tb.get("original_text", "")).strip() or str(tb.get("normalized_text", "")).strip()
        )
        if not tb_text:
            continue

        if tb.get("id") == block_id:
            return tb_text

        refs = tb.get("source_refs") or []
        if not refs and tb.get("source_ref"):
            refs = [tb.get("source_ref")]
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            if ref.get("layout_block_id") != block_id:
                continue
            ref_page = ref.get("page")
            if isinstance(ref_page, int) and ref_page != page_num:
                continue
            return tb_text

    raise FileNotFoundError(
        f"원문 블록을 찾을 수 없거나 텍스트가 비어 있습니다: page={page_num}, block_id={block_id}"
    )


def _load_translation_block_text(
    interp_path: Path,
    page_num: int,
    block_id: str,
    part_id: str = "main",
) -> str:
    """지정 블록의 번역 텍스트를 합쳐 반환한다."""
    tr_data = load_translations(interp_path, part_id, page_num)
    items = [
        tr
        for tr in tr_data.get("translations", [])
        if tr.get("source", {}).get("block_id") == block_id and tr.get("translation")
    ]

    if not items:
        # Fallback: map unit id -> layout_block_id(s) in source_refs.
        try:
            units = list_entities(interp_path, "unit")
        except Exception:
            units = []
        mapped_ids: set[str] = set()
        for tb in units:
            if tb.get("id") != block_id:
                continue
            refs = tb.get("source_refs") or []
            if not refs and tb.get("source_ref"):
                refs = [tb.get("source_ref")]
            for ref in refs:
                if not isinstance(ref, dict):
                    continue
                ref_page = ref.get("page")
                if isinstance(ref_page, int) and ref_page != page_num:
                    continue
                layout_block_id = ref.get("layout_block_id")
                if layout_block_id:
                    mapped_ids.add(layout_block_id)
            break

        if mapped_ids:
            items = [
                tr
                for tr in tr_data.get("translations", [])
                if tr.get("source", {}).get("block_id") in mapped_ids and tr.get("translation")
            ]

    if not items:
        raise FileNotFoundError(
            f"번역 블록을 찾을 수 없습니다: page={page_num}, block_id={block_id}"
        )

    items.sort(key=lambda tr: tr.get("source", {}).get("start", 0))
    text = "\n".join(
        str(tr.get("translation", "")).strip() for tr in items if tr.get("translation")
    )
    if not text.strip():
        raise FileNotFoundError(
            f"번역 텍스트가 비어 있습니다: page={page_num}, block_id={block_id}"
        )
    return text


def _get_block_annotations(data: dict, block_id: str) -> list[dict]:
    """annotation_page 데이터에서 특정 블록의 주석 목록을 반환한다."""
    for block in data.get("blocks", []):
        if block.get("block_id") == block_id:
            return list(block.get("annotations", []))
    return []


def _set_block_annotations(data: dict, block_id: str, annotations: list[dict]) -> None:
    """annotation_page 데이터의 특정 블록 주석 목록을 교체한다."""
    for block in data.get("blocks", []):
        if block.get("block_id") == block_id:
            block["annotations"] = annotations
            return
    data.setdefault("blocks", []).append({"block_id": block_id, "annotations": annotations})


def _merge_generated_into_page(
    interp_path: Path,
    part_id: str,
    page_num: int,
    block_id: str,
    generated: list[dict],
    stage: str,
) -> list[dict]:
    """LLM 결과를 **지금** 파일 상태 위에 병합해 저장한다. LLM을 기다린 뒤에 부른다.

    입력: generated — 병합 전 LLM 항목(L7 형식). stage — from_original·from_translation·from_both.
    출력: 그 블록의 병합된 주석 목록(저장된 것과 같다).

    왜 다시 읽는가(Codex 교차검증 2026-09-16 ①):
        생성 라우트는 쪽 파일을 읽고 → LLM을 수 초~수십 초 기다리고 → 저장한다. 기다리는 동안
        사람이 같은 쪽에 넣은 주석은 《아까 읽은》 데이터에 없으므로, 그것을 저장하면 조용히
        사라진다. 저장 직전에 파일을 다시 읽어 지금 목록 위에 병합하면 잃지 않는다.

    잠금은 두지 않는다 — 두 안을 견줬다:
        (가) 쪽 파일마다 asyncio.Lock. (나) 다시 읽기만.
        라우트는 전부 `async def`이고 이 함수 안에 `await`가 없어, 단일 이벤트 루프에서는
        《다시 읽기 → 병합 → 저장》 사이에 다른 요청이 끼어들 수 없다. 그래서 (나)로 충분하고
        더 단순하다. 이 함수 안에 await를 넣게 되면 그때 (가)로 올린다.
    """
    # 다른 기사에서 이미 확정한 일반 풀이가 있는 말은 그 풀이를 쓴다(D-169 덧붙임)
    fresh = load_annotations(interp_path, part_id, page_num)
    current = _get_block_annotations(fresh, block_id)
    reuse_shared_terms(interp_path, part_id, page_num, block_id, generated, current)
    merged = merge_annotations(current, generated, stage)
    _set_block_annotations(fresh, block_id, merged)
    save_annotations(interp_path, part_id, page_num, fresh)
    return merged


def _resolve_stage_block_id(
    request: Request,
    body: DictStageRequest | None,
    interp_path: Path,
    page_num: int,
    part_id: str = "main",
) -> str:
    """사전 단계 API의 block_id를 유연하게 해석한다.

    우선순위:
      1) JSON body.block_id
      2) query ?block_id=
      3) 헤더 X-Block-Id
      4) 그 쪽의 첫 편성 단위(_load_page_blocks)
    """
    if body and body.block_id:
        return body.block_id

    query_block_id = request.query_params.get("block_id")
    if query_block_id:
        return query_block_id

    header_block_id = request.headers.get("x-block-id")
    if header_block_id:
        return header_block_id

    page_blocks = _load_page_blocks(interp_path, page_num, part_id)
    for block in page_blocks:
        candidate = block.get("block_id")
        if candidate:
            return candidate

    raise FileNotFoundError(f"페이지 {page_num}에서 block_id를 찾을 수 없습니다.")


# ──────────────────────────────────────────────────────────
# L7 주석 CRUD API
# ──────────────────────────────────────────────────────────


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/annotations")
async def api_get_annotations(
    interp_id: str,
    page_num: int,
    type: str | None = None,
    part_id: str = Query("main", description="권 식별자"),
):
    """주석 조회.

    목적: 특정 페이지의 L7 주석 데이터를 반환한다.
    쿼리 파라미터: type — 특정 유형만 필터링 (선택).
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

    data = load_annotations(interp_path, part_id, page_num)

    if type:
        filtered = get_annotations_by_type(data, type)
        return {
            "part_id": part_id,
            "page_number": page_num,
            "filtered_type": type,
            "results": filtered,
        }

    return data


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/annotations/summary")
async def api_annotation_summary(
    interp_id: str,
    page_num: int,
    part_id: str = Query("main", description="권 식별자"),
):
    """주석 상태 요약.

    목적: 페이지의 주석 현황을 한눈에 파악.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    data = load_annotations(interp_path, part_id, page_num)
    return get_annotation_summary(data)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/annotations/__add/{block_id}")
async def api_add_annotation(
    interp_id: str,
    page_num: int,
    block_id: str,
    body: AnnotationAddRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """수동 주석 추가.

    목적: 사용자가 직접 주석을 입력한다. annotator.type = "human", status = "accepted".
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_annotations(interp_path, part_id, page_num)

    annotation = {
        "target": body.target,
        "type": body.type,
        "content": body.content,
        "annotator": {"type": "human", "model": None, "draft_id": None},
        "status": "accepted",
        "reviewed_by": None,
        "reviewed_at": None,
    }
    result = add_ann(data, block_id, annotation)

    try:
        save_annotations(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(interp_path, f"feat: L7 주석 추가 — page {page_num}")
        except Exception:
            pass
        return JSONResponse(result, status_code=201)
    except Exception as e:
        return JSONResponse({"error": f"주석 저장 실패: {e}"}, status_code=400)


@router.put("/api/interpretations/{interp_id}/pages/{page_num}/annotations/{block_id}/{ann_id}")
async def api_update_annotation(
    interp_id: str,
    page_num: int,
    block_id: str,
    ann_id: str,
    body: AnnotationUpdateRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """주석 수정."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_annotations(interp_path, part_id, page_num)
    updates = {}
    if body.target is not None:
        updates["target"] = body.target
    if body.type is not None:
        updates["type"] = body.type
    if body.content is not None:
        updates["content"] = body.content
    if body.dictionary is not None:
        updates["dictionary"] = body.dictionary
    if body.current_stage is not None:
        updates["current_stage"] = body.current_stage
    if body.generation_history is not None:
        updates["generation_history"] = body.generation_history
    if body.source_text_snapshot is not None:
        updates["source_text_snapshot"] = body.source_text_snapshot
    if body.translation_snapshot is not None:
        updates["translation_snapshot"] = body.translation_snapshot
    if body.annotator is not None:
        updates["annotator"] = body.annotator
    if body.status is not None:
        updates["status"] = body.status

    # 범주가 바뀌면 유형도 따라간다(Codex 교차검증 2026-09-16 ⑧). 유형은 범주에서 정하기로
    # 했으므로(D-019 덧붙임) dictionary만 바꾸면 화면 색·필터가 옛 유형을 본다. 범주가
    # 그대로면 사람이 고른 유형(allusion 등)을 건드리지 않는다.
    if body.dictionary is not None and body.type is None:
        old_ann = next(
            (a for a in _get_block_annotations(data, block_id) if a.get("id") == ann_id), None
        )
        old_cat = ((old_ann or {}).get("dictionary") or {}).get("category")
        new_cat = body.dictionary.get("category")
        if new_cat and new_cat != old_cat:
            updates["type"] = type_for(None, new_cat)

    result = update_ann(data, block_id, ann_id, updates)
    if result is None:
        return JSONResponse({"error": f"주석 '{ann_id}'를 찾을 수 없습니다."}, status_code=404)

    try:
        save_annotations(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(interp_path, f"feat: L7 주석 수정 — page {page_num}")
        except Exception:
            pass
        return result
    except Exception as e:
        return JSONResponse({"error": f"주석 저장 실패: {e}"}, status_code=400)


@router.delete("/api/interpretations/{interp_id}/pages/{page_num}/annotations/{block_id}/{ann_id}")
async def api_delete_annotation(
    interp_id: str,
    page_num: int,
    block_id: str,
    ann_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """주석 삭제."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_annotations(interp_path, part_id, page_num)
    removed = remove_ann(data, block_id, ann_id)

    if not removed:
        return JSONResponse({"error": f"주석 '{ann_id}'를 찾을 수 없습니다."}, status_code=404)

    save_annotations(interp_path, part_id, page_num, data)
    # 추가·수정처럼 삭제도 이력에 남긴다 — 되돌릴 길이 git뿐이다(B-022)
    try:
        git_commit_interpretation(interp_path, f"feat: L7 주석 삭제 — page {page_num}")
    except Exception:  # noqa: BLE001 — 커밋 실패가 삭제 자체를 되돌리지는 않는다
        logger.warning("주석 삭제 커밋 실패: %s page %s", interp_id, page_num)
    return Response(status_code=204)


@router.post(
    "/api/interpretations/{interp_id}/pages/{page_num}/annotations/{block_id}/{ann_id}/commit"
)
async def api_commit_annotation(
    interp_id: str,
    page_num: int,
    block_id: str,
    ann_id: str,
    body: AnnotationCommitRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """주석 Draft 개별 확정.

    목적: 연구자가 Draft를 검토 후 확정. status → "accepted".
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_annotations(interp_path, part_id, page_num)
    result = commit_annotation_draft(data, block_id, ann_id, body.modifications)

    if result is None:
        return JSONResponse({"error": f"주석 '{ann_id}'를 찾을 수 없습니다."}, status_code=404)

    try:
        save_annotations(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(interp_path, f"feat: L7 주석 확정 — page {page_num}")
        except Exception:
            pass
        return result
    except Exception as e:
        return JSONResponse({"error": f"주석 저장 실패: {e}"}, status_code=400)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/annotations/commit-all")
async def api_commit_all_annotations(
    interp_id: str,
    page_num: int,
    part_id: str = Query("main", description="권 식별자"),
):
    """주석 Draft 일괄 확정.

    목적: 페이지의 모든 draft 주석을 한번에 accepted로 변경.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)

    data = load_annotations(interp_path, part_id, page_num)
    count = commit_all_drafts(data)

    if count == 0:
        return {"message": "확정할 draft 주석이 없습니다.", "committed": 0}

    try:
        save_annotations(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(interp_path, f"feat: L7 주석 일괄 확정 — page {page_num}")
        except Exception:
            pass
        return {"message": f"{count}개 주석을 확정했습니다.", "committed": count}
    except Exception as e:
        return JSONResponse({"error": f"주석 저장 실패: {e}"}, status_code=400)


# --- 주석 유형 관리 API ---


@router.get("/api/annotation-types")
async def api_get_annotation_types():
    """주석 유형 목록.

    목적: 기본 프리셋 + 사용자 정의 유형을 반환한다.
    """
    _library_path = get_library_path()
    work_path = _library_path if _library_path else None
    data = load_annotation_types(work_path)
    return data


@router.post("/api/annotation-types")
async def api_add_annotation_type(body: CustomTypeRequest):
    """사용자 정의 주석 유형 추가."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    try:
        type_def = {"id": body.id, "label": body.label, "color": body.color, "icon": body.icon}
        result = add_custom_type(_library_path, type_def)
        return JSONResponse(result, status_code=201)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@router.delete("/api/annotation-types/{type_id}")
async def api_delete_annotation_type(type_id: str):
    """주석 유형 삭제.

    보호 유형(person, place, book_title)은 삭제할 수 없다.
    커스텀 유형은 완전 삭제, 프리셋 유형은 숨김 처리한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    if type_id in PROTECTED_TYPE_IDS:
        return JSONResponse(
            {"error": f"'{type_id}'은(는) 보호 유형이므로 삭제할 수 없습니다."},
            status_code=403,
        )

    removed = remove_type(_library_path, type_id)
    if not removed:
        return JSONResponse(
            {"error": f"유형 '{type_id}'를 찾을 수 없거나 이미 삭제되었습니다."},
            status_code=404,
        )

    return Response(status_code=204)


@router.post("/api/annotation-types/{type_id}/restore")
async def api_restore_annotation_type(type_id: str):
    """숨긴 프리셋 유형을 복원한다."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    restored = restore_preset_type(_library_path, type_id)
    if not restored:
        return JSONResponse(
            {"error": f"'{type_id}'은(는) 숨겨진 상태가 아닙니다."},
            status_code=404,
        )

    return {"restored": type_id}


# ──────────────────────────────────────────────────────────
# 사전형 주석 API (L7 Dictionary Annotation)
# ──────────────────────────────────────────────────────────


# ── 단계별 사전 생성 ──


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/annotations/generate-stage1")
async def api_dict_generate_stage1(
    interp_id: str,
    page_num: int,
    request: Request,
    body: DictStageRequest | None = None,
    part_id: str = Query("main", description="권 식별자"),
):
    """1단계 사전 생성: 원문에서 사전 항목 추출.

    목적: L4 원문을 분석하여 표제어, 독음, 사전적 의미, 출전을 생성한다.
    전제 조건: L4 원문이 존재해야 한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    try:
        llm_router = _get_llm_router()
        # 사용자가 고른 공급자·모델은 **호출 인자로** 넘긴다.
        # 예전에는 라우터 객체에 속성으로 대입했는데 LlmRouter에는 그런 속성이
        # 없어 조용히 무시됐다 — 화면에서 《Claude로 돌려라》를 골라도 기본
        # 폴백 순서대로 돌았고, 오류도 나지 않아 알 길이 없었다(D-069).
        force_provider = body.force_provider if body else None
        force_model = body.force_model if body else None

        block_id = _resolve_stage_block_id(request, body, interp_path, page_num, part_id)

        ann_data = load_annotations(interp_path, part_id, page_num)
        existing_annotations = _get_block_annotations(ann_data, block_id)
        original_text = _load_original_block_text(interp_path, page_num, block_id, part_id)

        generated = await generate_stage1_from_original(
            original_text=original_text,
            block_id=block_id,
            router=llm_router,
            existing_annotations=existing_annotations,
            force_provider=force_provider,
            force_model=force_model,
        )

        # 기존 주석(수동 태깅 등)과 병합하여 저장한다 — 아까 읽은 ann_data가 아니라
        # **지금** 파일 위에. LLM을 기다리는 동안 들어온 수동 주석을 지키기 위해서다.
        _merge_generated_into_page(
            interp_path, part_id, page_num, block_id, generated, "from_original"
        )

        return {
            "page_number": page_num,
            "block_id": block_id,
            "stage": "from_original",
            "annotations": generated,
            "diagnostics": getattr(generated, "diagnostics", None),
        }
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": f"1단계 사전 생성 실패: {e}"}, status_code=500)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/annotations/generate-stage2")
async def api_dict_generate_stage2(
    interp_id: str,
    page_num: int,
    request: Request,
    body: DictStageRequest | None = None,
    part_id: str = Query("main", description="권 식별자"),
):
    """2단계 사전 생성: 번역으로 보강.

    목적: 1단계 결과에 L6 번역의 문맥적 의미를 보강한다.
    전제 조건: 1단계 완료 + L6 번역이 존재해야 한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    try:
        llm_router = _get_llm_router()
        # 사용자가 고른 공급자·모델은 **호출 인자로** 넘긴다.
        # 예전에는 라우터 객체에 속성으로 대입했는데 LlmRouter에는 그런 속성이
        # 없어 조용히 무시됐다 — 화면에서 《Claude로 돌려라》를 골라도 기본
        # 폴백 순서대로 돌았고, 오류도 나지 않아 알 길이 없었다(D-069).
        force_provider = body.force_provider if body else None
        force_model = body.force_model if body else None

        block_id = _resolve_stage_block_id(request, body, interp_path, page_num, part_id)

        ann_data = load_annotations(interp_path, part_id, page_num)
        existing_annotations = _get_block_annotations(ann_data, block_id)
        original_text = _load_original_block_text(interp_path, page_num, block_id, part_id)
        translation_text = _load_translation_block_text(interp_path, page_num, block_id, part_id)

        generated = await generate_stage2_from_translation(
            original_text=original_text,
            translation_text=translation_text,
            block_id=block_id,
            router=llm_router,
            existing_annotations=existing_annotations,
            force_provider=force_provider,
            force_model=force_model,
            merge=False,  # 병합은 《지금》 파일 위에 — 아래 헬퍼가 한다
        )

        merged = _merge_generated_into_page(
            interp_path, part_id, page_num, block_id, generated, "from_translation"
        )

        return {
            "page_number": page_num,
            "block_id": block_id,
            "stage": "from_translation",
            "annotations": merged,
            "diagnostics": getattr(generated, "diagnostics", None),
        }
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": f"2단계 사전 생성 실패: {e}"}, status_code=500)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/annotations/generate-stage3")
async def api_dict_generate_stage3(
    interp_id: str,
    page_num: int,
    request: Request,
    body: DictStageRequest | None = None,
    part_id: str = Query("main", description="권 식별자"),
):
    """3단계 사전 생성: 원문+번역 최종 통합.

    목적: 원문과 번역을 종합하여 사전 항목을 최종 정리한다.
    전제 조건: 원문 + 번역이 모두 존재. 1→2단계 완료 또는 일괄 생성 모드.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    try:
        llm_router = _get_llm_router()
        # 사용자가 고른 공급자·모델은 **호출 인자로** 넘긴다.
        # 예전에는 라우터 객체에 속성으로 대입했는데 LlmRouter에는 그런 속성이
        # 없어 조용히 무시됐다 — 화면에서 《Claude로 돌려라》를 골라도 기본
        # 폴백 순서대로 돌았고, 오류도 나지 않아 알 길이 없었다(D-069).
        force_provider = body.force_provider if body else None
        force_model = body.force_model if body else None

        block_id = _resolve_stage_block_id(request, body, interp_path, page_num, part_id)

        ann_data = load_annotations(interp_path, part_id, page_num)
        existing_annotations = _get_block_annotations(ann_data, block_id)
        original_text = _load_original_block_text(interp_path, page_num, block_id, part_id)
        translation_text = _load_translation_block_text(interp_path, page_num, block_id, part_id)

        generated = await generate_stage3_from_both(
            original_text=original_text,
            translation_text=translation_text,
            block_id=block_id,
            router=llm_router,
            existing_annotations=existing_annotations,
            force_provider=force_provider,
            force_model=force_model,
            merge=False,  # 병합은 《지금》 파일 위에 — 아래 헬퍼가 한다
        )

        merged = _merge_generated_into_page(
            interp_path, part_id, page_num, block_id, generated, "from_both"
        )

        return {
            "page_number": page_num,
            "block_id": block_id,
            "stage": "from_both",
            "annotations": merged,
            "diagnostics": getattr(generated, "diagnostics", None),
        }
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": f"3단계 사전 생성 실패: {e}"}, status_code=500)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/annotations/{block_id}")
async def api_add_annotation_legacy_path(
    interp_id: str,
    page_num: int,
    block_id: str,
    body: AnnotationAddRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """Legacy add route kept after static routes to avoid path shadowing."""
    return await api_add_annotation(interp_id, page_num, block_id, body, part_id=part_id)


@router.post("/api/interpretations/{interp_id}/annotations/generate-batch")
async def api_dict_generate_batch(
    interp_id: str,
    body: DictBatchRequest | None = None,
    part_id: str = Query("main", description="권 식별자"),
):
    """일괄 사전 생성 (Stage 3 직행).

    목적: 완성된 원문+번역 쌍에서 모든 페이지의 사전을 한번에 생성한다.
    용도: 이미 완성된 작업에서 사전을 추출하여 다른 문헌 참조 사전으로 활용.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    try:
        llm_router = _get_llm_router()
        # 사용자가 고른 공급자·모델은 **호출 인자로** 넘긴다.
        # 예전에는 라우터 객체에 속성으로 대입했는데 LlmRouter에는 그런 속성이
        # 없어 조용히 무시됐다 — 화면에서 《Claude로 돌려라》를 골라도 기본
        # 폴백 순서대로 돌았고, 오류도 나지 않아 알 길이 없었다(D-069).
        force_provider = body.force_provider if body else None
        force_model = body.force_model if body else None

        if not _pages_with_source_text(interp_path, part_id) and (
            not (interp_path / "L6_translation" / "main_text").exists()
        ):
            return JSONResponse(
                {"error": "사전 생성 가능한 입력 데이터가 없습니다. (L4/L6 없음)"},
                status_code=404,
            )

        # 대상 페이지 결정
        if body and body.pages:
            limit = _dict_batch_max_pages()
            if len(body.pages) > limit:
                return JSONResponse(
                    {
                        "error": f"한 번에 {limit}쪽까지만 생성할 수 있습니다"
                        f"(요청 {len(body.pages)}쪽). "
                        "범위를 나눠 보내거나 환경변수 CTB_DICT_BATCH_MAX_PAGES로 상한을 올리세요."
                    },
                    status_code=400,
                )
            if any(int(n) < 1 for n in body.pages):
                return JSONResponse({"error": "쪽 번호는 1 이상이어야 합니다."}, status_code=400)
            pages = sorted(set(body.pages))  # 같은 쪽을 두 번 부르지 않는다
        else:
            # L4는 원본 문헌의 것이다(B-022)
            pages_from_l4: set[int] = set(_pages_with_source_text(interp_path, part_id))

            pages_from_l6: set[int] = set()
            tr_dir = interp_path / "L6_translation" / "main_text"
            if tr_dir.exists():
                for f in tr_dir.glob(f"{_safe_part(part_id)}_page_*_translation.json"):
                    try:
                        pages_from_l6.add(int(f.stem.split("_page_")[1].split("_")[0]))
                    except Exception:
                        continue

            pages = sorted(pages_from_l4 | pages_from_l6)
            if not pages:
                return JSONResponse(
                    {"error": "사전 생성 가능한 페이지가 없습니다. (L4/L6 데이터 없음)"},
                    status_code=404,
                )

        # 각 페이지별 블록에 대해 Stage 3 실행
        total_results = {
            "pages_processed": 0,
            "total_annotations": 0,
            "reused_terms": 0,  # 다른 기사의 확정 풀이를 그대로 쓴 수(D-169 덧붙임)
            "errors": [],
        }

        for page_num in pages:
            try:
                ann_data = load_annotations(interp_path, part_id, page_num)
                block_ids = _load_page_block_ids(interp_path, page_num, part_id)
                if not block_ids:
                    total_results["errors"].append(
                        {"page": page_num, "error": "L4 블록이 없습니다."}
                    )
                    continue

                # 블록마다 LLM을 기다린 뒤 **한 번에** 저장한다. 저장은 아까 읽은 ann_data가
                # 아니라 지금 파일 위에 병합한다 — 기다리는 동안 들어온 수동 주석을 지킨다(①).
                page_results: dict[str, list[dict]] = {}
                for block_id in block_ids:
                    try:
                        original_text = _load_original_block_text(
                            interp_path, page_num, block_id, part_id
                        )
                        translation_text = _load_translation_block_text(
                            interp_path, page_num, block_id, part_id
                        )
                        existing_annotations = _get_block_annotations(ann_data, block_id)

                        generated = await generate_stage3_from_both(
                            original_text=original_text,
                            translation_text=translation_text,
                            block_id=block_id,
                            router=llm_router,
                            existing_annotations=existing_annotations,
                            force_provider=force_provider,
                            force_model=force_model,
                            merge=False,
                        )
                        page_results[block_id] = generated
                    except Exception as block_error:
                        total_results["errors"].append(
                            {
                                "page": page_num,
                                "block_id": block_id,
                                "error": str(block_error),
                            }
                        )

                fresh = load_annotations(interp_path, part_id, page_num)
                for block_id, generated in page_results.items():
                    total_results["reused_terms"] += reuse_shared_terms(
                        interp_path,
                        part_id,
                        page_num,
                        block_id,
                        generated,
                        _get_block_annotations(fresh, block_id),
                    )
                    merged = merge_annotations(
                        _get_block_annotations(fresh, block_id), generated, "from_both"
                    )
                    _set_block_annotations(fresh, block_id, merged)
                    total_results["total_annotations"] += len(merged)
                save_annotations(interp_path, part_id, page_num, fresh)

                total_results["pages_processed"] += 1
            except Exception as e:
                total_results["errors"].append({"page": page_num, "error": str(e)})

        return total_results
    except Exception as e:
        return JSONResponse({"error": f"일괄 사전 생성 실패: {e}"}, status_code=500)


# ── 사전 내보내기/가져오기 ──


@router.get("/api/interpretations/{interp_id}/export/dictionary")
async def api_export_dictionary(
    interp_id: str,
    page_start: int | None = None,
    page_end: int | None = None,
):
    """사전 내보내기.

    목적: 해석의 L7 사전형 주석을 독립 사전 JSON으로 추출한다.
    쿼리 파라미터: page_start, page_end — 페이지 범위 (선택).
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    # 원본 문헌의 id·제목 — 해석 저장소 manifest의 source_document_id에서(B-022)
    src_id, src_title = _source_document(interp_path)
    doc_id = src_id or interp_id
    doc_title = src_title or doc_id

    page_range = None
    if page_start is not None and page_end is not None:
        page_range = (page_start, page_end)

    result = export_dictionary(
        interp_path=interp_path,
        doc_id=doc_id,
        doc_title=doc_title,
        interp_id=interp_id,
        page_range=page_range,
    )

    return result


@router.post("/api/interpretations/{interp_id}/export/dictionary/save")
async def api_save_export(interp_id: str):
    """사전 내보내기 파일 저장.

    목적: 내보내기 결과를 해석 저장소의 exports/ 디렉토리에 저장한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    # 원본 문헌의 id·제목 — 해석 저장소 manifest의 source_document_id에서(B-022)
    src_id, src_title = _source_document(interp_path)
    doc_id = src_id or interp_id
    doc_title = src_title or doc_id

    dictionary_data = export_dictionary(interp_path, doc_id, doc_title, interp_id)
    saved_path = save_export(interp_path, dictionary_data)

    return {
        # 해석 저장소 기준 상대 경로(절대 경로를 응답에 싣지 않는다)
        "saved_path": relative_to_root(saved_path, interp_path),
        "total_entries": dictionary_data["statistics"]["total_entries"],
    }


@router.post("/api/interpretations/{interp_id}/import/dictionary")
async def api_import_dictionary(interp_id: str, body: DictImportRequest):
    """사전 가져오기.

    목적: 다른 문헌에서 내보낸 사전을 현재 해석에 병합한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    result = import_dictionary(
        interp_path=interp_path,
        dictionary_data=body.dictionary_data,
        target_page=body.target_page,
        merge_strategy=body.merge_strategy,
    )

    return result


# ── 참조 사전 관리 ──


@router.get("/api/interpretations/{interp_id}/reference-dicts")
async def api_list_reference_dicts(interp_id: str):
    """참조 사전 목록 조회.

    목적: 등록된 참조 사전 파일 목록을 반환한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    dicts = list_reference_dicts(interp_path)
    return {"reference_dicts": dicts}


@router.post("/api/interpretations/{interp_id}/reference-dicts")
async def api_register_reference_dict(interp_id: str, body: RefDictRegisterRequest):
    """참조 사전 등록.

    목적: 내보내기된 사전 파일을 참조 사전으로 등록한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    saved_path = register_reference_dict(interp_path, body.dictionary_data, body.filename)
    return {"saved_path": relative_to_root(saved_path, interp_path), "filename": saved_path.name}


@router.delete("/api/interpretations/{interp_id}/reference-dicts/{filename}")
async def api_remove_reference_dict(interp_id: str, filename: str):
    """참조 사전 삭제."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    removed = remove_reference_dict(interp_path, filename)
    if not removed:
        return JSONResponse(
            {"error": f"참조 사전 '{filename}'을 찾을 수 없습니다."},
            status_code=404,
        )

    return Response(status_code=204)


@router.post("/api/interpretations/{interp_id}/reference-dicts/match")
async def api_match_reference_dicts(interp_id: str, body: RefDictMatchRequest):
    """참조 사전 매칭.

    목적: 원문 블록에서 참조 사전의 표제어를 자동 매칭한다.
    입력: blocks — [{block_id, text}, ...], ref_filenames — 사용할 참조 사전 (선택).
    출력: 매칭 결과 리스트.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    matches = match_page_blocks(interp_path, body.blocks, body.ref_filenames)

    return {"matches": matches}


# ── 번역↔주석 연동 ──


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/annotations/translation-changed")
async def api_check_translation_changed(
    interp_id: str,
    page_num: int,
    part_id: str = Query("main", description="권 식별자"),
):
    """번역 변경 감지.

    목적: 주석의 translation_snapshot과 현재 번역을 비교하여 변경 여부를 반환한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse({"error": f"해석 '{interp_id}'를 찾을 수 없습니다."}, status_code=404)

    ann_data = load_annotations(interp_path, part_id, page_num)

    from core.translation import load_translations

    tr_data = load_translations(interp_path, part_id, page_num)

    changed = check_translation_changed(ann_data, tr_data)
    return {"translation_changed": len(changed) > 0, "changed_annotations": changed}


# ──────────────────────────────────────
# 인용 마크 (Citation Mark) API
# ──────────────────────────────────────


@router.get("/api/interpretations/{interp_id}/pages/{page_num}/citation-marks")
async def api_get_citation_marks(
    interp_id: str,
    page_num: int,
    part_id: str = Query("main", description="권 식별자"),
):
    """페이지의 인용 마크 목록을 반환한다.

    목적: 인용 편집기에서 해당 페이지의 마크 목록을 표시.
    입력:
        interp_id — 해석 저장소 ID.
        page_num — 페이지 번호.
        part_id — 권 식별자.
    출력: {part_id, page_number, marks: [...]}.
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

    return load_citation_marks(interp_path, part_id, page_num)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/citation-marks")
async def api_add_citation_mark(
    interp_id: str,
    page_num: int,
    body: CitationMarkAddRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """인용 마크를 추가한다.

    목적: 연구자가 원문 또는 번역에서 텍스트를 드래그하여 인용 마크를 생성.
    입력:
        body — {block_id, start, end, marked_from, source_text_snapshot, label?, tags?}.
    출력: 추가된 인용 마크.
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

    data = load_citation_marks(interp_path, part_id, page_num)
    mark = {
        "source": {
            "block_id": body.block_id,
            "start": body.start,
            "end": body.end,
        },
        "marked_from": body.marked_from,
        "source_text_snapshot": body.source_text_snapshot,
        "label": body.label,
        "tags": body.tags,
    }

    try:
        added = add_citation_mark(data, mark)
        save_citation_marks(interp_path, part_id, page_num, data)
        # git commit을 별도 스레드에서 실행하여 이벤트 루프 블로킹 방지
        _spawn_logged(
            asyncio.to_thread(
                git_commit_interpretation,
                interp_path,
                f"feat: 인용 마크 추가 — page {page_num}, {body.block_id}",
            ),
            "인용 마크 커밋",
        )
        return added
    except Exception as e:
        return JSONResponse({"error": f"인용 마크 추가 실패: {e}"}, status_code=400)


@router.put("/api/interpretations/{interp_id}/pages/{page_num}/citation-marks/{mark_id}")
async def api_update_citation_mark(
    interp_id: str,
    page_num: int,
    mark_id: str,
    body: CitationMarkUpdateRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """인용 마크를 수정한다.

    목적: 라벨, 태그, citation_override, 상태 등을 수정.
    입력:
        mark_id — 인용 마크 ID.
        body — 수정할 필드.
    출력: 수정된 인용 마크.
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

    data = load_citation_marks(interp_path, part_id, page_num)

    # body에서 None이 아닌 필드만 업데이트
    updates = {}
    if body.label is not None:
        updates["label"] = body.label
    if body.tags is not None:
        updates["tags"] = body.tags
    if body.citation_override is not None:
        updates["citation_override"] = body.citation_override
    if body.status is not None:
        updates["status"] = body.status
    if body.marked_from is not None:
        updates["marked_from"] = body.marked_from

    updated = update_citation_mark(data, mark_id, updates)
    if updated is None:
        return JSONResponse(
            {"error": f"인용 마크를 찾을 수 없습니다: {mark_id}"},
            status_code=404,
        )

    try:
        save_citation_marks(interp_path, part_id, page_num, data)
        _spawn_logged(
            asyncio.to_thread(
                git_commit_interpretation, interp_path, f"fix: 인용 마크 수정 — {mark_id}"
            ),
            "인용 마크 커밋",
        )
        return updated
    except Exception as e:
        return JSONResponse({"error": f"인용 마크 수정 실패: {e}"}, status_code=400)


@router.delete("/api/interpretations/{interp_id}/pages/{page_num}/citation-marks/{mark_id}")
async def api_delete_citation_mark(
    interp_id: str,
    page_num: int,
    mark_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """인용 마크를 삭제한다.

    목적: 더 이상 인용하지 않을 마크를 삭제.
    입력: mark_id — 인용 마크 ID.
    출력: {status: "deleted"}.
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

    data = load_citation_marks(interp_path, part_id, page_num)
    removed = remove_citation_mark(data, mark_id)

    if not removed:
        return JSONResponse(
            {"error": f"인용 마크를 찾을 수 없습니다: {mark_id}"},
            status_code=404,
        )

    try:
        save_citation_marks(interp_path, part_id, page_num, data)
        _spawn_logged(
            asyncio.to_thread(
                git_commit_interpretation, interp_path, f"fix: 인용 마크 삭제 — {mark_id}"
            ),
            "인용 마크 커밋",
        )
        return {"status": "deleted", "mark_id": mark_id}
    except Exception as e:
        return JSONResponse({"error": f"인용 마크 삭제 실패: {e}"}, status_code=400)


@router.get("/api/interpretations/{interp_id}/citation-marks/all")
async def api_list_all_citation_marks(
    interp_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """전체 페이지의 인용 마크를 통합 수집하여 반환한다.

    목적: 인용 패널의 "전체 보기" 모드.
    입력: interp_id, part_id.
    출력: [{page_number, id, source, ...}, ...].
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

    return list_all_citation_marks(interp_path, part_id)


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/citation-marks/{mark_id}/resolve")
async def api_resolve_citation_mark(
    interp_id: str,
    page_num: int,
    mark_id: str,
    part_id: str = Query("main", description="권 식별자"),
):
    """인용 마크 1개의 통합 컨텍스트(L4+L5+L6+L7+서지정보)를 조회한다.

    목적: 연구자가 인용 마크를 클릭했을 때 원문+표점본+번역+주석을 통합 표시.
    입력: interp_id, page_num, mark_id.
    출력: {mark, original_text, punctuated_text, translations, annotations,
         bibliography, text_changed}.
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

    # 인용 마크 찾기
    data = load_citation_marks(interp_path, part_id, page_num)
    mark = None
    for m in data.get("marks", []):
        if m["id"] == mark_id:
            mark = m
            break

    if mark is None:
        return JSONResponse(
            {"error": f"인용 마크를 찾을 수 없습니다: {mark_id}"},
            status_code=404,
        )

    # 문서 ID 조회 (해석 매니페스트에서)
    manifest_path = interp_path / "manifest.json"
    if not manifest_path.exists():
        return JSONResponse(
            {"error": "해석 매니페스트를 찾을 수 없습니다."},
            status_code=404,
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc_id = manifest.get("source_document_id", "")

    try:
        context = resolve_citation_context(
            library_path=_library_path,
            doc_id=doc_id,
            interp_path=interp_path,
            part_id=part_id,
            page_num=page_num,
            mark=mark,
        )
        return context
    except Exception as e:
        return JSONResponse({"error": f"인용 컨텍스트 조회 실패: {e}"}, status_code=500)


@router.post("/api/interpretations/{interp_id}/citation-marks/export")
async def api_export_citations(
    interp_id: str,
    body: CitationExportRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """선택한 인용 마크들을 학술 인용 형식으로 변환한다.

    목적: 연구자가 선택한 마크들을 논문에 붙여넣을 수 있는 형식으로 내보내기.
    입력:
        body — {mark_ids: [...], include_translation: bool}.
    출력: {citations: "formatted text", count: N}.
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

    # 문서 ID 조회
    manifest_path = interp_path / "manifest.json"
    if not manifest_path.exists():
        return JSONResponse(
            {"error": "해석 매니페스트를 찾을 수 없습니다."},
            status_code=404,
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc_id = manifest.get("source_document_id", "")

    # 전체 마크에서 선택된 것 찾기
    all_marks = list_all_citation_marks(interp_path, part_id)
    mark_map = {m["id"]: m for m in all_marks}

    contexts = []
    skipped = 0
    for mid in body.mark_ids:
        if mid not in mark_map:
            logger.warning("인용 내보내기: mark_id '%s'를 찾을 수 없음 (skip)", mid)
            skipped += 1
            continue
        mark = mark_map[mid]
        page_num = mark.get("page_number", 1)
        try:
            ctx = resolve_citation_context(
                library_path=_library_path,
                doc_id=doc_id,
                interp_path=interp_path,
                part_id=part_id,
                page_num=page_num,
                mark=mark,
            )
            contexts.append(ctx)
        except Exception as e:
            logger.warning(
                "인용 내보내기: mark '%s' (page %s) resolve 실패: %s",
                mid,
                page_num,
                e,
            )
            skipped += 1
            continue

    citations_text = export_citations(
        contexts,
        include_translation=body.include_translation,
        export_options=body.export_options,
    )

    # 인용은 논문에 그대로 옮겨지는 산출물이다 — 데이터 버전을 각인한다 (D-128 1항).
    # 머리에 한 줄로 붙이는 이유: 연구자가 붙여넣는 텍스트 안에 남아야 나중에
    # 「이 인용이 어느 시점 교정본에서 나왔는가」를 되짚을 수 있다.
    from core.corpus_version import corpus_snapshot, stamp_comment

    snapshot = corpus_snapshot(
        _library_path,
        document_ids=[doc_id] if doc_id else [],
        interpretation_ids=[interp_id],
    )
    stamped_text = (stamp_comment(snapshot) + "\n\n" + citations_text) if citations_text else ""
    return {
        "citations": stamped_text,
        "citations_body": citations_text,
        "count": len(contexts),
        "skipped": skipped,
        "corpus_version": snapshot,
    }


# ──────────────────────────────────────────────────────────
# AI 주석 태깅 (LLM Annotation)
# ──────────────────────────────────────────────────────────


@router.post("/api/llm/annotation")
async def api_llm_annotation(body: AiAnnotationRequest):
    """AI 주석 태깅.

    입력: 원문 텍스트
    출력: 태깅된 주석 배열 (인명, 지명, 관직, 전고 등)
    """
    try:
        result = await _call_llm_text(
            "annotation",
            body.text,
            force_provider=body.force_provider,
            force_model=body.force_model,
        )
        return result
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# ──────────────────────────────────────────────────────────
# SSE 스트리밍 AI 주석 + 일괄 저장
# ──────────────────────────────────────────────────────────
#
# 기존 /api/llm/annotation을 수정하지 않고 /stream 엔드포인트를 추가.
# 주석 일괄 저장도 N건 순차 POST → 1건 batch POST로 최적화.


@router.post("/api/llm/annotation/stream")
async def api_llm_annotation_stream(body: AiAnnotationRequest):
    """AI 주석 태깅 SSE 스트리밍.

    기존 api_llm_annotation과 동일한 결과를 반환하되,
    LLM 응답 대기 중 progress 이벤트를 실시간으로 전달한다.
    """
    import asyncio
    import json as _json

    queue: asyncio.Queue = asyncio.Queue()

    async def _run_llm():
        await _call_llm_text_stream(
            "annotation",
            body.text,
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


class AnnotationBatchSaveRequest(BaseModel):
    """주석 일괄 저장 요청.

    왜 필요한가:
        AI 태깅 후 N개 주석을 개별 POST로 저장하면 N번의 왕복이 필요하다.
        이 엔드포인트는 1회 POST로 N개를 저장한다.
    """

    annotations: list[dict]


@router.post("/api/interpretations/{interp_id}/pages/{page_num}/annotations/{block_id}/batch")
async def api_batch_save_annotations(
    interp_id: str,
    page_num: int,
    block_id: str,
    body: AnnotationBatchSaveRequest,
    part_id: str = Query("main", description="권 식별자"),
):
    """주석 일괄 저장. N건을 1 POST로 처리.

    입력: annotations — [{target, type, content}, ...] 배열.
    출력: {saved: N, errors: [...]}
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

    data = load_annotations(interp_path, part_id, page_num)

    saved = 0
    errors = []
    for i, ann in enumerate(body.annotations):
        try:
            annotation = {
                "target": ann.get("target", {}),
                "type": ann.get("type", "term"),
                "content": ann.get("content", {}),
                "annotator": ann.get(
                    "annotator",
                    {
                        "type": "llm",
                        "model": None,
                        "draft_id": None,
                    },
                ),
                "status": ann.get("status", "draft"),
                "reviewed_by": None,
                "reviewed_at": None,
            }
            add_ann(data, block_id, annotation)
            saved += 1
        except Exception as e:
            errors.append({"index": i, "error": str(e)})

    try:
        save_annotations(interp_path, part_id, page_num, data)
        try:
            git_commit_interpretation(
                interp_path, f"feat: L7 주석 일괄 저장 — page {page_num} ({saved}건)"
            )
        except Exception:
            pass
        return {"saved": saved, "errors": errors}
    except Exception as e:
        return JSONResponse({"error": f"주석 저장 실패: {e}"}, status_code=400)

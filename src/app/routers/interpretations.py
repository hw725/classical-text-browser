"""해석 저장소(interpretations) API 라우터.

- 해석 저장소 CRUD, 의존 변경 확인, 층 내용 조회/저장, git 이력/커밋
- 코어 스키마 엔티티 CRUD(단위·Tag·Concept·Agent·Relation), Tag 승격, 개념 병합(D-128 2항)·
  커넥톰 대조
편성(경계 넣기·쪼개기·리셋)은 원본 저장소의 것이라 composition.py에 있다(D-097). Work 엔티티는
D-099에서 없앴다.

모든 경로에서 서고 경로는 get_library_path()로 참조한다.
"""

import logging

from fastapi import APIRouter, BackgroundTasks, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app._state import _resolve_repo_path, get_library_path, require_repo_path
from core.entity import (
    create_entity,
    create_unit_from_source,
    get_entity,
    list_entities,
    list_entities_for_page,
    merge_concepts,
    promote_tag_to_concept,
    update_entity,
)
from core.interpretation import (
    acknowledge_changes,
    check_dependency,
    create_interpretation,
    get_interp_git_log,
    get_interpretation_info,
    get_layer_content,
    get_layer_content_at_commit,
    git_commit_interpretation,
    save_layer_content,
    update_base,
)
from core.library import (
    list_interpretations,
    trash_interpretation,
)
from core.safe_path import check_repo_id as _safe_repo

logger = logging.getLogger(__name__)

router = APIRouter(tags=["interpretations"])


# =========================================
#   Pydantic 모델 (요청 본문)
# =========================================


class CreateInterpretationRequest(BaseModel):
    """해석 저장소 생성 요청 본문."""

    interp_id: str
    source_document_id: str
    interpreter_type: str
    interpreter_name: str | None = None
    title: str | None = None


class LayerContentSaveRequest(BaseModel):
    """층 내용 저장 요청 본문."""

    content: str | dict
    part_id: str


class AcknowledgeRequest(BaseModel):
    """변경 인지 요청 본문."""

    file_paths: list[str] | None = None


class ManualCommitRequest(BaseModel):
    """수동 커밋 요청 본문."""

    message: str = "batch: 배치 작업 커밋"


class EntityCreateRequest(BaseModel):
    """엔티티 생성 요청 본문."""

    entity_type: str  # unit, tag, concept, agent, relation (work는 D-099에서 없앴다)
    data: dict  # 스키마에 맞는 엔티티 데이터


class EntityUpdateRequest(BaseModel):
    """엔티티 수정 요청 본문."""

    updates: dict  # 갱신할 필드 딕셔너리


class UnitFromSourceRequest(BaseModel):
    """단위 생성 요청 (source_ref 자동 채움)."""

    document_id: str
    part_id: str
    page_num: int
    layout_block_id: str | None = None
    original_text: str
    # work_id는 v1.3(D-099)에서 없앴다 — Work 엔티티 자체가 사라졌다. 옛 화면이 보내도 무시한다.
    work_id: str | None = None
    sequence_index: int


class PromoteTagRequest(BaseModel):
    """Tag -> Concept 승격 요청."""

    label: str | None = None
    scope_document: str | None = None
    description: str | None = None


class MergeConceptsRequest(BaseModel):
    """Concept 병합 요청 (D-128 2항).

    source_ids — 흡수되는 개념들. target_id — 남는 개념. note — 사유.
    """

    source_ids: list[str]
    target_id: str
    note: str | None = None


class CompositionSourceRef(BaseModel):
    """편성용 소스 참조 하나."""

    document_id: str
    page: int
    layout_block_id: str | None = None
    char_range: list[int] | None = None  # [start, end) or null
    # 권(part). 없으면 요청 본문의 part_id로 채운다 (D-085 — 내용 트리에서 쪽으로 이동할 때 필요).
    part_id: str | None = None


class ComposeUnitRequest(BaseModel):
    """편성 탭에서 단위를 생성하는 요청.

    여러 LayoutBlock을 합치거나 하나를 쪼개서 단위를 만든다.
    source_refs 배열 순서대로 텍스트를 이어붙인다.
    """

    work_id: str | None = None  # 남은 칸(D-099에서 무시한다)
    sequence_index: int
    original_text: str
    part_id: str
    source_refs: list[CompositionSourceRef]


# =========================================
#   Phase 7: 해석 저장소 API
# =========================================


@router.post("/api/interpretations")
async def api_create_interpretation(body: CreateInterpretationRequest):
    """해석 저장소를 생성한다.

    목적: 원본 문헌을 기반으로 새 해석 저장소를 만든다.
    입력:
        body — {interp_id, source_document_id, interpreter_type, interpreter_name, title}.
    출력: 생성된 해석 저장소의 manifest 정보.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    try:
        interp_path = create_interpretation(
            _library_path,
            interp_id=body.interp_id,
            source_document_id=body.source_document_id,
            interpreter_type=body.interpreter_type,
            interpreter_name=body.interpreter_name,
            title=body.title,
        )
        info = get_interpretation_info(interp_path)
        return {"status": "created", "interpretation": info}
    except (ValueError, FileExistsError, FileNotFoundError) as e:
        status = 400 if isinstance(e, (ValueError, FileExistsError)) else 404
        return JSONResponse({"error": str(e)}, status_code=status)


@router.get("/api/interpretations")
async def api_interpretations():
    """해석 저장소 목록을 반환한다."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)
    return list_interpretations(_library_path)


@router.delete("/api/interpretations/{interp_id}")
async def api_delete_interpretation(interp_id: str):
    """해석 저장소를 휴지통(.trash/interpretations/)으로 이동한다.

    목적: 해석 저장소 폴더를 영구 삭제하지 않고 서고 내 .trash/로 옮긴다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)
    try:
        result = trash_interpretation(_library_path, interp_id)
        return result
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except PermissionError as e:
        # 잠금으로 못 옮김 — 원인·해결이 든 안내를 그대로(원본은 그대로 있다)
        return JSONResponse({"error": str(e)}, status_code=409)


@router.get("/api/interpretations/{interp_id}")
async def api_interpretation(interp_id: str):
    """특정 해석 저장소의 상세 정보를 반환한다."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    try:
        return get_interpretation_info(interp_path)
    except FileNotFoundError:
        return JSONResponse(
            {"error": f"해석 저장소를 찾을 수 없습니다: {interp_id}"},
            status_code=404,
        )


@router.get("/api/interpretations/{interp_id}/dependency")
async def api_check_dependency(interp_id: str):
    """해석 저장소의 의존 변경을 확인한다.

    목적: 원본 저장소가 변경되었는지 확인하여 경고 배너를 표시하기 위해 사용한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    try:
        return check_dependency(_library_path, interp_id)
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)


@router.post("/api/interpretations/{interp_id}/dependency/acknowledge")
async def api_acknowledge_changes(interp_id: str, body: AcknowledgeRequest):
    """변경된 파일을 '인지함' 상태로 전환한다.

    목적: 연구자가 원본 변경을 확인했지만 해석은 유효하다고 판단할 때 사용한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    try:
        return acknowledge_changes(_library_path, interp_id, body.file_paths)
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)


@router.post("/api/interpretations/{interp_id}/dependency/update-base")
async def api_update_base(interp_id: str):
    """기반 커밋을 현재 원본 HEAD로 갱신한다.

    목적: 원본 변경을 모두 반영하고 새 기반에서 작업을 계속한다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    try:
        return update_base(_library_path, interp_id)
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)


@router.get("/api/interpretations/{interp_id}/layers/{layer}/{sub_type}/pages/{page_num}")
async def api_layer_content(
    interp_id: str,
    layer: str,
    sub_type: str,
    page_num: int,
    part_id: str = Query(..., description="권 식별자 (예: vol1)"),
):
    """해석 층의 내용을 반환한다.

    목적: 해석 뷰어에서 특정 층/서브타입/페이지의 내용을 로드하기 위해 사용한다.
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
        return get_layer_content(interp_path, layer, sub_type, part_id, page_num)
    except FileNotFoundError:
        return JSONResponse(
            {"error": f"레이어 내용을 찾을 수 없습니다: {layer}/{sub_type} page {page_num}"},
            status_code=404,
        )
    except Exception as e:
        return JSONResponse(
            {"error": f"레이어 조회 중 오류: {e}"},
            status_code=500,
        )


@router.get(
    "/api/interpretations/{interp_id}/commits/{commit_hash}"
    "/layers/{layer}/{sub_type}/pages/{page_num}"
)
async def api_layer_content_at_commit(
    interp_id: str,
    commit_hash: str,
    layer: str,
    sub_type: str,
    page_num: int,
    part_id: str = Query(..., description="권 식별자 (예: vol1)"),
):
    """특정 커밋 시점의 해석 층 내용을 반환한다.

    목적: 버전 간 비교에서 과거 커밋의 층 내용을 로드한다.
    왜 기존 api_layer_content()를 수정하지 않는가:
        기존 엔드포인트는 항상 HEAD(현재 파일)를 읽는다.
        커밋 해시를 받는 별도 URL로 분리하여 기존 동작에 영향을 주지 않는다.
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
        return get_layer_content_at_commit(
            interp_path, commit_hash, layer, sub_type, part_id, page_num
        )
    except Exception as e:
        return JSONResponse(
            {"error": f"커밋 시점 레이어 조회 중 오류: {e}"},
            status_code=500,
        )


@router.put("/api/interpretations/{interp_id}/layers/{layer}/{sub_type}/pages/{page_num}")
async def api_save_layer_content(
    interp_id: str,
    layer: str,
    sub_type: str,
    page_num: int,
    body: LayerContentSaveRequest,
):
    """해석 층의 내용을 저장하고 자동 git commit한다.

    목적: 해석 뷰어에서 편집한 내용을 저장하고 버전 이력을 남긴다.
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
        save_result = save_layer_content(
            interp_path,
            layer,
            sub_type,
            body.part_id,
            page_num,
            body.content,
        )
    except Exception as e:
        return JSONResponse({"error": f"저장 실패: {e}"}, status_code=400)

    # 자동 git commit
    layer_label = {
        "L5_reading": "구두점",
        "L6_translation": "번역",
        "L7_annotation": "주석",
    }.get(layer, layer)
    commit_msg = f"{layer}: page {page_num:03d} {layer_label} 편집 ({sub_type})"
    git_result = git_commit_interpretation(interp_path, commit_msg)
    save_result["git"] = git_result

    return save_result


@router.get("/api/interpretations/{interp_id}/git/log")
async def api_interp_git_log(
    interp_id: str,
    max_count: int = Query(50, description="최대 커밋 수"),
):
    """해석 저장소의 git 커밋 이력을 반환한다."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소를 찾을 수 없습니다: {interp_id}"},
            status_code=404,
        )

    return {"commits": get_interp_git_log(interp_path, max_count=max_count)}


@router.post("/api/interpretations/{interp_id}/git/commit")
async def api_interp_manual_commit(interp_id: str, body: ManualCommitRequest, bg: BackgroundTasks):
    """해석 저장소에 수동으로 git commit을 생성한다 (백그라운드).

    목적: 배치 작업(쪼개기, 리셋 등)에서 no_commit=true로 여러 변경을
          모은 뒤, 마지막에 한 번만 커밋한다. 커밋은 백그라운드에서 실행되어
          API가 즉시 응답한다.
    입력: message — 커밋 메시지 (기본값: "batch: 배치 작업 커밋")
    출력: {committed: "background", message}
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

    bg.add_task(git_commit_interpretation, interp_path, body.message)
    return {"committed": "background", "message": body.message}


# =========================================
#   Phase 8: 코어 스키마 엔티티 API
# =========================================


@router.post("/api/interpretations/{interp_id}/entities")
async def api_create_entity(interp_id: str, body: EntityCreateRequest):
    """코어 스키마 엔티티를 생성한다.

    목적: 단위·Tag·Concept·Agent·Relation 엔티티를 해석 저장소에 추가한다.
    입력: entity_type + data (JSON 스키마 형식).
    출력: {"status": "created", "entity_type": ..., "id": ..., "file_path": ...}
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
        result = create_entity(interp_path, body.entity_type, body.data)
    except (ValueError, FileExistsError) as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": f"엔티티 생성 실패: {e}"}, status_code=400)

    # 자동 git commit
    commit_msg = f"feat: {body.entity_type} 엔티티 생성 — {result['id'][:8]}"
    result["git"] = git_commit_interpretation(interp_path, commit_msg)

    return result


@router.get("/api/interpretations/{interp_id}/entities/page/{page_num}")
async def api_entities_for_page(
    interp_id: str,
    page_num: int,
    document_id: str = Query(..., description="원본 문헌 ID"),
):
    """현재 페이지와 관련된 엔티티를 모두 반환한다.

    목적: 하단 패널 "엔티티" 탭에서 현재 페이지에 연결된 엔티티를 표시한다.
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
        return list_entities_for_page(interp_path, document_id, page_num)
    except Exception as e:
        return JSONResponse({"error": f"엔티티 조회 실패: {e}"}, status_code=400)


@router.get("/api/interpretations/{interp_id}/entities/{entity_type}")
async def api_list_entities(
    interp_id: str,
    entity_type: str,
    status: str | None = Query(None, description="상태 필터"),
    block_id: str | None = Query(None, description="단위 ID 필터"),
    page: int | None = Query(None, description="페이지 번호 필터 (source_ref.page)"),
    document_id: str | None = Query(None, description="문헌 ID 필터 (source_ref.document_id)"),
    scope: str | None = Query(
        None,
        description=(
            "Concept 범위 주소 (scope_document). 그 문헌의 개념 + 전역 개념만 돌려준다 "
            "— 다른 문헌의 개념은 순위가 낮아지는 것이 아니라 아예 나오지 않는다 (D-128 6항)."
        ),
    ),
):
    """특정 유형의 엔티티 목록을 반환한다.

    `scope`는 다른 필터와 성격이 다르다 (D-128 6항). 동등 비교가 아니라 《주소》이므로
    전역 개념(scope_document 없음)은 어느 문헌을 물어도 함께 나오고, 다른 문헌의
    개념은 나오지 않는다. 이것은 **내보내는 쪽** 규칙이다 — 승격 출처를 모으는 쪽은
    구획으로 막지 않는다(core/promotion.py::gather_sources — 단 지금은 해석 저장소 하나,
    곧 문헌 하나 범위에서만 모은다. backlog B-040).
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

    filters = {}
    if status:
        filters["status"] = status
    if block_id:
        filters["block_id"] = block_id
    if scope is not None:
        # 빈 문자열은 《전역만》이라는 뜻이다 — None(필터 없음)과 구분해야 한다.
        filters["scope_document"] = scope or None

    try:
        entities = list_entities(interp_path, entity_type, filters or None)

        # page/document_id 필터 (source_ref, source_refs 기반)
        if page is not None or document_id is not None:
            filtered = []
            for ent in entities:
                refs = ent.get("source_refs") or []
                ref = ent.get("source_ref")
                match = False
                # source_refs 배열 검사
                for r in refs:
                    page_ok = page is None or r.get("page") == page
                    doc_ok = document_id is None or r.get("document_id") == document_id
                    if page_ok and doc_ok:
                        match = True
                        break
                # source_ref 단일 검사 (하위 호환)
                if not match and ref:
                    page_ok = page is None or ref.get("page") == page
                    doc_ok = document_id is None or ref.get("document_id") == document_id
                    if page_ok and doc_ok:
                        match = True
                if match:
                    filtered.append(ent)
            entities = filtered

        return {"entity_type": entity_type, "count": len(entities), "entities": entities}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@router.get("/api/interpretations/{interp_id}/entities/{entity_type}/{entity_id}")
async def api_get_entity(interp_id: str, entity_type: str, entity_id: str):
    """단일 엔티티를 조회한다."""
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
        return get_entity(interp_path, entity_type, entity_id)
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@router.put("/api/interpretations/{interp_id}/entities/{entity_type}/{entity_id}")
async def api_update_entity(
    interp_id: str,
    entity_type: str,
    entity_id: str,
    body: EntityUpdateRequest,
    bg: BackgroundTasks,
    no_commit: bool = Query(False, description="True이면 git commit을 건너뛴다 (배치 작업용)"),
):
    """엔티티를 수정한다 (상태 전이 포함).

    목적: 엔티티 필드를 갱신한다. 삭제는 불가능하며 상태 전이만 허용된다.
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
        result = update_entity(interp_path, entity_type, entity_id, body.updates)
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": f"엔티티 수정 중 오류: {e}"}, status_code=500)

    # git commit — 백그라운드로 실행하여 API 즉시 응답
    if not no_commit:
        commit_msg = f"fix: {entity_type} 엔티티 수정 — {entity_id[:8]}"
        bg.add_task(git_commit_interpretation, interp_path, commit_msg)
        result["git"] = "background"
    else:
        result["git"] = {"committed": False, "reason": "no_commit=true"}

    return result


@router.post("/api/interpretations/{interp_id}/entities/unit/from-source")
async def api_create_unit_from_source(
    interp_id: str,
    body: UnitFromSourceRequest,
):
    """L4 확정 텍스트에서 단위를 생성한다 (source_ref 자동 채움).

    목적: 연구자가 현재 보고 있는 페이지/블록에서 단위를 만들면,
          source_ref가 자동으로 채워진다.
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
        result = create_unit_from_source(
            interp_path,
            _library_path,
            body.document_id,
            body.part_id,
            body.page_num,
            body.layout_block_id,
            body.original_text,
            body.sequence_index,
        )
    except Exception as e:
        return JSONResponse({"error": f"단위 생성 실패: {e}"}, status_code=400)

    # 자동 git commit
    block_info = body.layout_block_id or ""
    commit_msg = f"feat: 단위 생성 — page {body.page_num:03d} {block_info}"
    result["git"] = git_commit_interpretation(interp_path, commit_msg)

    return result


@router.post("/api/interpretations/{interp_id}/entities/unit/compose")
async def api_compose_unit(
    interp_id: str,
    body: ComposeUnitRequest,
    bg: BackgroundTasks,
    no_commit: bool = Query(False, description="True이면 git commit을 건너뛴다 (배치 작업용)"),
):
    """편성 탭에서 단위를 생성한다 (source_refs 배열 지원).

    목적: 여러 LayoutBlock을 합치거나, 하나의 LayoutBlock을 쪼개서
          단위를 만든다. source_refs로 출처를 정확히 추적한다.
    입력:
        sequence_index — 작품 내 순서.
        original_text — 편성된 텍스트 (교정 적용 후).
        part_id — 파트 ID.
        source_refs — 출처 참조 배열 (순서대로 이어붙인 것).
        no_commit — True이면 git commit을 건너뛴다 (쪼개기 등 배치 작업 시).
    출력: {"status": "created", "id": ..., "unit": {...}}
    """
    import uuid as _uuid

    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    if not interp_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소를 찾을 수 없습니다: {interp_id}"},
            status_code=404,
        )

    # source_refs에 commit 해시 자동 채움
    import git as _git

    refs_with_commit = []
    for ref in body.source_refs:
        # ID 형식이 안 맞는 ref는 커밋 해시만 비운 채 계속 진행한다
        # (이 루프는 best-effort 보강이므로 요청 전체를 거절하지 않는다).
        doc_path = _resolve_repo_path("documents", ref.document_id)
        commit_hash = None
        if doc_path is not None:
            try:
                repo = _git.Repo(doc_path)
                commit_hash = repo.head.commit.hexsha
            except Exception:
                pass
        refs_with_commit.append(
            {
                "document_id": ref.document_id,
                "page": ref.page,
                "layout_block_id": ref.layout_block_id,
                "part_id": ref.part_id or body.part_id,
                "char_range": ref.char_range,
                "layer": "L4",
                "commit": commit_hash,
            }
        )

    # 하위 호환: 첫 번째 ref를 source_ref로도 저장
    first_ref = refs_with_commit[0] if refs_with_commit else None
    source_ref_compat = None
    if first_ref:
        source_ref_compat = {k: v for k, v in first_ref.items() if k != "char_range"}

    unit_data = {
        "id": str(_uuid.uuid4()),
        "sequence_index": body.sequence_index,
        "original_text": body.original_text,
        "normalized_text": None,
        "source_ref": source_ref_compat,
        "source_refs": refs_with_commit,
        "status": "draft",
        "notes": None,
        "metadata": {"part_id": body.part_id},
    }

    try:
        result = create_entity(interp_path, "unit", unit_data)
    except Exception as e:
        return JSONResponse({"error": f"단위 생성 실패: {e}"}, status_code=400)

    # git commit — 백그라운드로 실행하여 API 즉시 응답
    if not no_commit:
        block_ids = [r.layout_block_id or "?" for r in body.source_refs]
        commit_msg = f"feat: 단위 편성 — {'+'.join(block_ids)}"
        bg.add_task(git_commit_interpretation, interp_path, commit_msg)
        result["git"] = "background"
    else:
        result["git"] = {"committed": False, "reason": "no_commit=true"}
    result["unit"] = unit_data

    return result


@router.post("/api/interpretations/{interp_id}/entities/tags/{tag_id}/promote")
async def api_promote_tag(
    interp_id: str,
    tag_id: str,
    body: PromoteTagRequest,
):
    """Tag를 Concept으로 승격한다.

    목적: 연구자가 확인한 Tag를 의미 엔티티(Concept)로 격상한다.
          core-schema-v1.3.md 섹션 7: Promotion Flow.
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
        result = promote_tag_to_concept(
            interp_path,
            tag_id,
            label=body.label,
            scope_document=body.scope_document,
            description=body.description,
        )
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": f"Tag 승격 실패: {e}"}, status_code=400)

    # 자동 git commit
    label = result.get("concept", {}).get("label", "")
    commit_msg = f"feat: Tag → Concept 승격 — {label}"
    result["git"] = git_commit_interpretation(interp_path, commit_msg)

    return result


@router.get("/api/interpretations/{interp_id}/connectome-comparison")
async def api_connectome_comparison(
    interp_id: str,
    live: bool = Query(
        False,
        description=(
            "기준값을 neuPrint에 직접 물어 새로 뽑는다. "
            "neuprint-python(extra `connectome`)과 토큰이 있어야 하고, "
            "배포본에는 둘 다 없으므로 400으로 답한다."
        ),
    ),
):
    """이 해석 저장소의 관계 분포를 커넥톰 연합 구조와 나란히 놓는다 (D-128 후속).

    목적: D-128의 규약대로 만들고 나면 「그래서 이 서고가 그런 모양인가」가 남는다.
          관계를 수천 개 쌓았는데 전부 무게 1이고 부호가 없다면, 규약은 지켰지만
          그 규약이 가정한 구조는 아직 생기지 않은 것이다.
    출력: {"reference": {...}, "library": {...}, "rows": [...], "notes": [...], "live": bool}

    **판정하지 않는다.** 「연합 구조와 82% 닮았다」 같은 점수를 내놓으면 그 숫자를
    올리는 것이 목표가 된다 — 커넥톰은 참고 좌표이지 목표가 아니다. 숫자를 나란히
    보여 주고 해석은 연구자가 한다.

    `live=false`(기본)는 **의존성이 없다** — 기록된 기준값(D-128, 2026-09-21 재측정
    확인)으로 대조하므로 배포본에서도 돈다. `live=true`만 게이트 뒤에 있다.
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

    from core.connectome import compare, is_live_available, measure_reference

    reference = None
    if live:
        ok, reason = is_live_available()
        if not ok:
            # 판독 계획이 CPU 환경에서 하는 것과 같은 모양 — 400에 《왜》를 담는다.
            return JSONResponse(
                {"error": reason, "live_only": True},
                status_code=400,
            )
        try:
            reference = measure_reference()
        except Exception as e:  # noqa: BLE001 — 네트워크·질의 실패를 한국어로 바꾼다
            return JSONResponse(
                {
                    "error": f"커넥톰 재측정에 실패했습니다: {e}\n"
                    "→ 해결: 네트워크와 토큰을 확인하세요. 읽기 전용 질의입니다."
                },
                status_code=502,
            )

    relations = list_entities(interp_path, "relation")
    result = compare(relations, reference=reference)
    result["live"] = bool(reference)
    return result


@router.post("/api/interpretations/{interp_id}/entities/concepts/merge")
async def api_merge_concepts(interp_id: str, body: MergeConceptsRequest):
    """Concept 여럿을 하나로 합친다 — 구 ID는 장부에 남는다 (D-128 2항).

    목적: 같은 것을 가리키던 개념 둘 이상을 하나로 모은다.
    입력: body — {source_ids: [...], target_id: "...", note: "..."}.
    출력: {status, target_id, merged, skipped, resolved, git}.

    무엇을 지우지 않는가: 흡수된 개념의 파일은 그대로 남고 상태만 deprecated로
    내려간다(operation-rules 2.4). 구 → 신 매핑은 core_entities/id_map.json에
    적히므로, 그 옛 id를 인용한 과거 참조는 끊기지 않고 새 id로 안내된다.

    왜 화면에서 부를 수 있어야 하는가: 장부는 병합이 일어날 때만 쌓인다.
    병합을 코어 함수로만 둘 수 있다고 보았으나, 그러면 연구자가 실제로 병합할
    길이 없어 장부가 영영 비어 있게 된다 — 규약이 코드에만 있고 쓰이지 않는 것과
    같다.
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

    if not body.source_ids:
        return JSONResponse(
            {"error": "합칠 개념이 없습니다.\n→ 해결: source_ids에 하나 이상 지정하세요."},
            status_code=400,
        )

    try:
        result = merge_concepts(
            interp_path,
            body.source_ids,
            body.target_id,
            note=body.note,
        )
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"Concept 병합 실패: {e}"}, status_code=400)

    commit_msg = (
        f"feat: Concept 병합 — {len(result['merged'])}건 → {body.target_id[:8]} (D-128 2항)"
    )
    result["git"] = git_commit_interpretation(interp_path, commit_msg)
    return result


# ── 빈 해석 저장소 정리 ────────────────────────────────
#
# 왜 필요한가:
#   문헌을 만들면 기본 해석 저장소가 함께 생긴다(D-054). 표점·번역·주석의
#   전제 조건이기 때문이다. 그런데 텍스트만 뽑는 작업(추출 모드)에서는
#   L5-L7을 아예 쓰지 않으므로 그 저장소가 빈 채로 목록에 쌓인다.
#
# 왜 《비었을 때만》인가:
#   모드 전환은 표시를 바꾸는 일이지 데이터를 지우는 일이 아니다.
#   실수로 눌렀다고 번역·주석이 사라지면 안 된다. 내용이 하나라도 있으면
#   건드리지 않고 그 사실을 알린다.
#
# 왜 삭제가 아니라 휴지통인가:
#   판단이 틀렸을 때 되돌릴 수 있어야 한다. 기존 휴지통 기능
#   (trash_interpretation + /api/trash/.../restore)을 그대로 쓴다.


def _interpretation_content_files(interp_path) -> list[str]:
    """해석 저장소에 실제 작업 내용이 있는지 훑어 파일 목록을 돌려준다.

    입력: interp_path — 해석 저장소 경로.
    출력: 내용 파일의 상대 경로 목록 (비어 있으면 빈 리스트).

    무엇을 《내용》으로 보는가: L5~L8 층과 core_entities(태그·개념·관계)·citation_marks(인용 표시)·
    _notes(쪽 비고) 아래의 파일이다. 뒤의 셋은 저장소를 만들 때 생기지 않으므로 파일이 있으면
    사람이 한 작업이다 — 전에는 L5~L8만 세어 엔티티·인용 작업이 든 저장소도 《비었다》로
    휴지통에 갔다(2026-10-11 재확인).
    manifest.json·dependency.json·.git·.gitignore는 생성 시 만들어지는
    골격이므로 《작업이 있다》는 근거가 되지 못한다.
    """
    from pathlib import Path as _Path

    interp_path = _Path(interp_path)
    found: list[str] = []
    for layer in (
        "L5_reading", "L6_translation", "L7_annotation", "L8_external",
        "core_entities", "citation_marks", "_notes",
    ):
        layer_dir = interp_path / layer
        if not layer_dir.exists():
            continue
        for f in layer_dir.rglob("*"):
            if f.is_file() and f.name != ".gitkeep":
                found.append(str(f.relative_to(interp_path).as_posix()))
    return found


@router.get("/api/interpretations/{interp_id}/emptiness")
def api_interpretation_emptiness(interp_id: str):
    """해석 저장소가 비어 있는지 확인한다.

    목적: 정리해도 되는지 판단할 근거를 준다.
    출력: {interp_id, is_empty, content_files, content_count}
    """
    interp_path = require_repo_path("interpretations", interp_id)
    if not (interp_path / "manifest.json").exists():
        return JSONResponse(
            {"error": f"해석 저장소를 찾을 수 없습니다: {interp_id}"}, status_code=404
        )
    files = _interpretation_content_files(interp_path)
    return {
        "interp_id": interp_id,
        "is_empty": not files,
        "content_files": files[:20],
        "content_count": len(files),
    }


@router.post("/api/documents/{doc_id}/interpretations/discard-empty")
def api_discard_empty_interpretations(doc_id: str):
    """이 문헌에 딸린 **비어 있는** 해석 저장소를 휴지통으로 옮긴다.

    목적: 텍스트 추출만 할 문헌에서 쓰지 않는 저장소를 치운다.
    출력: {discarded: [...], kept: [{interp_id, content_count}], ...}

    내용이 있는 저장소는 절대 건드리지 않고 kept에 담아 이유와 함께 돌려준다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    from core.library import trash_interpretation

    discarded: list[str] = []
    kept: list[dict] = []
    errors: list[str] = []

    for interp in list_interpretations(_library_path):
        interp_id = interp.get("interpretation_id")
        # 이 문헌을 원본으로 삼는 해석 저장소만 대상으로 한다.
        if interp.get("source_document_id") != doc_id:
            continue

        interp_path = _library_path / "interpretations" / _safe_repo(interp_id)
        files = _interpretation_content_files(interp_path)
        if files:
            kept.append({"interp_id": interp_id, "content_count": len(files)})
            continue
        try:
            trash_interpretation(_library_path, interp_id)
            discarded.append(interp_id)
        except Exception as e:  # noqa: BLE001 — 하나 실패해도 나머지는 진행
            errors.append(f"{interp_id}: {e}")

    return {
        "document_id": doc_id,
        "discarded": discarded,
        "kept": kept,
        "errors": errors,
        "note": (
            "휴지통으로 옮겼습니다. 되돌리려면 서고 폴더의 .trash/interpretations/ 안의 폴더를 "
            "interpretations/로 옮기고 앞의 시각 접두사를 지우세요(복원 화면은 아직 없습니다)."
            if discarded
            else "정리할 빈 해석 저장소가 없습니다."
        ),
    }

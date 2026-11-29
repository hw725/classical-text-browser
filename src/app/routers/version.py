"""버전 관리 라우터.

Git 그래프, 커밋 미리보기, 되돌리기, JSON 스냅샷 내보내기/가져오기,
해석 저장소 폴더 가져오기 등 버전·이력 관련 API를 모아둔다.

왜 분리하는가:
    server.py가 너무 길어져 유지보수가 어렵다.
    버전 관리 기능은 독립적이므로 별도 라우터로 분리한다.

API 엔드포인트:
    GET  /api/interpretations/{interp_id}/git-graph
    GET  /api/repos/{repo_type}/{repo_id}/commits/{commit_hash}/files
    GET  /api/repos/{repo_type}/{repo_id}/commits/{commit_hash}/files/{file_path:path}
    POST /api/repos/{repo_type}/{repo_id}/revert
    GET  /api/interpretations/{interp_id}/export/json
    POST /api/import/json
    POST /api/import/interpretation-folder
"""

import io
import json
import logging
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from app._state import _resolve_repo_path, get_library_path, require_repo_path
from core.document import write_json_atomic
from core.git_graph import (
    get_commit_file_content,
    get_commit_file_list,
    get_git_graph_data,
    revert_to_commit,
)
from core.interpretation import _append_based_on_trailer
from core.repo_id import REPO_ID_RULE_TEXT, is_valid_repo_id
from core.safe_path import inside as _inside
from core.snapshot import build_snapshot, create_work_from_snapshot, detect_imported_layers
from core.snapshot_validator import validate_snapshot

logger = logging.getLogger(__name__)

router = APIRouter(tags=["version"])


# ── Pydantic 모델 ─────────────────────────────────


class RevertRequest(BaseModel):
    """되돌리기 요청 바디."""

    target_hash: str
    message: str | None = None


# ──────────────────────────────────────
# Phase 12-2: 사다리형 이분 그래프 API
# ──────────────────────────────────────


@router.get("/api/interpretations/{interp_id}/git-graph")
async def api_git_graph(
    interp_id: str,
    original_branch: str = Query("auto", description="원본 저장소 브랜치"),
    interp_branch: str = Query("auto", description="해석 저장소 브랜치"),
    limit: int = Query(50, ge=1, le=200, description="각 저장소별 최대 커밋 수"),
    offset: int = Query(0, ge=0, description="페이지네이션 오프셋"),
    pushed_only: bool = Query(False, description="push된 커밋만 반환"),
):
    """사다리형 이분 그래프 데이터를 반환한다.

    목적: 원본 저장소(L1~L4)와 해석 저장소(L5~L7)의 커밋을
        나란히 보여주는 그래프 데이터를 생성한다.
    입력:
        interp_id — 해석 저장소 ID.
        original_branch — 원본 저장소 브랜치 이름.
        interp_branch — 해석 저장소 브랜치 이름.
        limit — 각 저장소별 최대 커밋 수.
        offset — 페이지네이션 오프셋.
    출력: {original, interpretation, links, pagination} 데이터.

    왜 이렇게 하는가:
        해석 저장소의 manifest.json에서 source_document_id를 읽어
        원본 저장소 경로를 자동으로 결정한다.
        사용자가 doc_id를 별도로 지정할 필요가 없다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    manifest_path = interp_path / "manifest.json"

    if not manifest_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소를 찾을 수 없습니다: {interp_id}"},
            status_code=404,
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc_id = manifest.get("source_document_id", "")

    if not doc_id:
        return JSONResponse(
            {"error": "해석 저장소의 manifest에 source_document_id가 없습니다."},
            status_code=400,
        )

    data = get_git_graph_data(
        library_path=_library_path,
        doc_id=doc_id,
        interp_id=interp_id,
        original_branch=original_branch,
        interp_branch=interp_branch,
        limit=limit,
        offset=offset,
        pushed_only=pushed_only,
    )

    return data


# ──────────────────────────────────────
# Phase 12-2: 버전 미리보기 + 되돌리기 API
# ──────────────────────────────────────


@router.get("/api/repos/{repo_type}/{repo_id}/commits/{commit_hash}/files")
async def api_commit_files(repo_type: str, repo_id: str, commit_hash: str):
    """특정 저장 시점의 파일 목록을 반환한다.

    목적: 연구자가 과거 시점에 어떤 파일이 있었는지 확인한다.
    입력:
        repo_type — "documents" 또는 "interpretations".
        repo_id — 문헌 ID 또는 해석 저장소 ID.
        commit_hash — 대상 커밋 해시.
    출력: {commit_hash, short_hash, message, timestamp, files: [{path, size}]}.
    """
    repo_path = _resolve_repo_path(repo_type, repo_id)
    if repo_path is None:
        return JSONResponse(
            {"error": "서고가 설정되지 않았거나, 저장소 유형이 올바르지 않습니다."},
            status_code=400,
        )

    if not repo_path.exists():
        return JSONResponse(
            {"error": f"저장소를 찾을 수 없습니다: {repo_id}"},
            status_code=404,
        )

    result = get_commit_file_list(repo_path, commit_hash)
    if "error" in result:
        return JSONResponse(result, status_code=404)
    return result


@router.get("/api/repos/{repo_type}/{repo_id}/commits/{commit_hash}/files/{file_path:path}")
async def api_commit_file_content(repo_type: str, repo_id: str, commit_hash: str, file_path: str):
    """특정 저장 시점의 파일 내용을 반환한다.

    목적: 연구자가 과거 시점의 특정 파일 내용을 읽기 전용으로 확인한다.
    입력:
        repo_type — "documents" 또는 "interpretations".
        repo_id — 문헌 ID 또는 해석 저장소 ID.
        commit_hash — 대상 커밋 해시.
        file_path — 저장소 내 상대 파일 경로.
    출력: {commit_hash, file_path, content, is_binary}.
    """
    repo_path = _resolve_repo_path(repo_type, repo_id)
    if repo_path is None:
        return JSONResponse(
            {"error": "서고가 설정되지 않았거나, 저장소 유형이 올바르지 않습니다."},
            status_code=400,
        )

    if not repo_path.exists():
        return JSONResponse(
            {"error": f"저장소를 찾을 수 없습니다: {repo_id}"},
            status_code=404,
        )

    result = get_commit_file_content(repo_path, commit_hash, file_path)
    if "error" in result and "content" not in result:
        return JSONResponse(result, status_code=404)
    return result


@router.post("/api/repos/{repo_type}/{repo_id}/revert")
async def api_revert_to_commit(repo_type: str, repo_id: str, body: RevertRequest):
    """특정 저장 시점으로 되돌리는 새 커밋을 생성한다.

    목적: 연구자가 "이 버전으로 되돌리기"를 클릭했을 때,
        해당 시점의 파일 상태로 복원하고 새 커밋으로 기록한다.
        기존 이력은 모두 보존된다.
    입력:
        repo_type — "documents" 또는 "interpretations".
        repo_id — 문헌 ID 또는 해석 저장소 ID.
        body.target_hash — 복원할 커밋 해시.
        body.message — 커밋 메시지 (선택).
    출력: {reverted, new_commit_hash, message, target_hash}.
    """
    repo_path = _resolve_repo_path(repo_type, repo_id)
    if repo_path is None:
        return JSONResponse(
            {"error": "서고가 설정되지 않았거나, 저장소 유형이 올바르지 않습니다."},
            status_code=400,
        )

    if not repo_path.exists():
        return JSONResponse(
            {"error": f"저장소를 찾을 수 없습니다: {repo_id}"},
            status_code=404,
        )

    # 커밋 메시지 결정
    commit_message = body.message

    # 해석 저장소인 경우 Based-On-Original trailer를 추가한다
    if repo_type == "interpretations":
        short_hash = body.target_hash[:7]
        if commit_message is None:
            commit_message = f"revert: {short_hash} 시점으로 되돌리기"
        commit_message = _append_based_on_trailer(repo_path, commit_message)

    result = revert_to_commit(repo_path, body.target_hash, commit_message)
    if "error" in result:
        return JSONResponse(result, status_code=400)
    return result


# ──────────────────────────────────────
# Phase 12-3: JSON 스냅샷 API
# ──────────────────────────────────────


@router.get("/api/interpretations/{interp_id}/export/json")
async def api_export_json(interp_id: str):
    """해석 저장소 + 원본 전체를 JSON 스냅샷으로 내보낸다.

    목적: 백업, 공유, 다른 환경 이동용 단일 JSON 파일 생성.
    입력: interp_id — 해석 저장소 ID (manifest에서 원본 문헌 자동 결정).
    출력: JSON 파일 다운로드 (Content-Disposition: attachment).

    왜 이렇게 하는가:
        Git 히스토리 없이 현재 HEAD 상태만 직렬화하면
        파일 크기가 작고 복원 시 충돌이 없다.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    interp_path = require_repo_path("interpretations", interp_id)
    manifest_path = interp_path / "manifest.json"

    if not manifest_path.exists():
        return JSONResponse(
            {"error": f"해석 저장소를 찾을 수 없습니다: {interp_id}"},
            status_code=404,
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc_id = manifest.get("source_document_id", "")

    if not doc_id:
        return JSONResponse(
            {"error": "manifest에 source_document_id가 없습니다."},
            status_code=400,
        )

    snapshot = build_snapshot(_library_path, doc_id, interp_id)

    # JSON 파일 다운로드
    from core.snapshot import source_info

    title = source_info(snapshot).get("title") or interp_id
    date_str = datetime.now().strftime("%Y%m%d")
    filename = f"{title}_{date_str}.json"

    # HTTP 헤더는 **latin-1**로 인코딩된다(starlette `init_headers`). 제목을 그대로
    # 넣으면 한글·한자에서 `UnicodeEncodeError: 'latin-1' codec can't encode` 로
    # **500이 난다** — 이 저장소의 문헌은 제목이 거의 다 한글이라 이 내보내기는
    # 사실상 늘 실패했다(2026-09-22 실측: 「E2E 표본」에서 재현).
    #
    # RFC 5987: ASCII 로 줄인 `filename=` 을 두어 옛 브라우저를 지키고,
    # 실제 이름은 `filename*=UTF-8''<percent-encoded>` 로 준다. 요즘 브라우저는
    # 뒤쪽을 쓰므로 한글 파일명이 그대로 내려온다.
    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii").strip() or (
        f"interpretation_{date_str}.json"
    )
    quoted = urllib.parse.quote(filename, safe="")
    return StreamingResponse(
        io.BytesIO(json.dumps(snapshot, ensure_ascii=False, indent=2).encode("utf-8")),
        media_type="application/json",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{quoted}'
            )
        },
    )


@router.post("/api/import/json")
async def api_import_json(request: Request):
    """JSON 스냅샷에서 새 문헌 + 해석 저장소를 만든다.

    목적: 다른 환경에서 export한 스냅샷을 현재 서고에 import.
    입력: Request body에 JSON 직접 전송 (Content-Type: application/json).
    출력: {status, doc_id, interp_id, title, layers_imported, warnings}.

    왜 이렇게 하는가:
        늘 새 id(원래 id + 시각)로 만들어 기존 데이터에 영향을 주지 않는다.
        같은 스냅샷을 여러 번 들여도 각각 독립된 문헌·해석 저장소가 된다.
        (함수 이름 create_work_from_snapshot의 《work》는 Work 엔티티(D-099에서 없앰)와
        무관한 옛 이름이다.)
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    try:
        body = await request.body()
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return JSONResponse(
            {"error": f"JSON 파싱 실패: {e}"},
            status_code=400,
        )

    # 검증
    errors, warnings = validate_snapshot(data)
    if errors:
        return JSONResponse(
            {
                "status": "error",
                "message": "스냅샷 검증 실패",
                "errors": errors,
                "warnings": warnings,
            },
            status_code=422,
        )

    # 새 문헌 + 해석 저장소 생성
    result = create_work_from_snapshot(_library_path, data)

    return {
        "status": "success",
        "doc_id": result["doc_id"],
        "interp_id": result["interp_id"],
        "title": result["title"],
        "layers_imported": detect_imported_layers(data),
        "warnings": result["warnings"] + warnings,
    }


@router.post("/api/import/interpretation-folder")
async def api_import_interpretation_folder(files: list[UploadFile] = File(...)):
    """기존 해석 저장소 폴더를 현재 서고로 가져온다.

    목적:
        JSON 스냅샷을 새로 만들지 않고, 기존 해석 저장소 디렉토리 자체를
        업로드하여 interpretations/ 하위에 등록한다.

    입력:
        multipart/form-data의 files[] (디렉토리 업로드 결과).
        파일 경로는 filename(webkitRelativePath)로 전달된다.
        같은 id의 저장소가 이미 있으면 파일을 건드리지 않고 등록만 한다(덮어쓰기 없음).

    출력:
        {status, interp_id, source_document_id, file_count, skipped_count}.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    if not files:
        return JSONResponse(
            {"error": "업로드된 파일이 없습니다. 해석 저장소 폴더를 선택하세요."},
            status_code=400,
        )

    normalized_files: list[tuple[UploadFile, str]] = []
    for uploaded in files:
        raw_name = (uploaded.filename or "").replace("\\", "/").strip().strip("/")
        if not raw_name:
            continue
        normalized_files.append((uploaded, raw_name))

    if not normalized_files:
        return JSONResponse(
            {"error": "유효한 파일 경로를 찾지 못했습니다."},
            status_code=400,
        )

    # 폴더 루트 접두사(예: interp_xxx/) 추정
    root_candidates = {name.split("/", 1)[0] for _, name in normalized_files if "/" in name}
    root_prefix = next(iter(root_candidates)) if len(root_candidates) == 1 else ""

    manifest_file: UploadFile | None = None
    for uploaded, name in normalized_files:
        if name.endswith("/manifest.json") or name == "manifest.json":
            manifest_file = uploaded
            break

    if manifest_file is None:
        return JSONResponse(
            {"error": "manifest.json이 없습니다. 해석 저장소 루트 폴더를 선택하세요."},
            status_code=400,
        )

    try:
        manifest_raw = (await manifest_file.read()).decode("utf-8")
        manifest = json.loads(manifest_raw)
    except UnicodeDecodeError:
        return JSONResponse(
            {"error": "manifest.json 인코딩이 UTF-8이 아닙니다."},
            status_code=400,
        )
    except json.JSONDecodeError as e:
        return JSONResponse(
            {"error": f"manifest.json 파싱 실패: {e}"},
            status_code=400,
        )

    interp_id = manifest.get("interpretation_id")
    source_document_id = manifest.get("source_document_id")

    if not isinstance(interp_id, str) or not interp_id:
        return JSONResponse(
            {"error": "manifest.json의 interpretation_id가 누락되었습니다."},
            status_code=400,
        )
    # 규칙 정본: core/repo_id.py
    if not is_valid_repo_id(interp_id):
        return JSONResponse(
            {
                "error": (
                    f"해석 저장소 ID 형식이 올바르지 않습니다: '{interp_id}'\n"
                    f"→ 해결: {REPO_ID_RULE_TEXT}."
                )
            },
            status_code=400,
        )

    if not isinstance(source_document_id, str) or not source_document_id:
        return JSONResponse(
            {"error": "manifest.json의 source_document_id가 누락되었습니다."},
            status_code=400,
        )

    # require_repo_path가 ID 형식(경로 탈출)까지 검증한다 — 규칙 정본: core/repo_id.py
    source_manifest = require_repo_path("documents", source_document_id) / "manifest.json"
    if not source_manifest.exists():
        return JSONResponse(
            {
                "error": (
                    f"원본 문헌을 찾을 수 없습니다: {source_document_id}\n"
                    "→ 해결: 같은 서고에 해당 문헌을 먼저 준비한 뒤 다시 시도하세요."
                )
            },
            status_code=404,
        )

    target_interp_path = require_repo_path("interpretations", interp_id)

    # ── 이미 존재하면: 파일 건드리지 않고 등록만 확인하고 끝 ──
    if target_interp_path.exists():
        _register_interp_in_library(
            _library_path,
            interp_id,
            source_document_id,
            manifest.get("title"),
        )
        return {
            "status": "success",
            "interp_id": interp_id,
            "source_document_id": source_document_id,
            "file_count": 0,
            "skipped_count": 0,
            "message": "이미 존재하는 해석 저장소를 불러왔습니다.",
        }

    # ── 새로 가져오기: 임시 자리에 다 쓴 뒤 제자리로 옮긴다(B-089, 2026-11-29) ──
    # 왜: 예전에는 제자리(interpretations/{id})에 바로 쓰다가 도중에 거부되면 그 폴더를 통째로
    # 지웠다 — 잠긴 파일이 있으면 반쯤 쓴 폴더가 남았고, 성공해도 《되돌릴 수 없이 지우는》
    # 코드였다.
    # 이제 서고 안 `.ctb-import-tmp/`에 다 쓰고 이름 바꾸기(같은 디스크라 한 번에 된다)로 제자리에
    # 놓는다.
    # 실패하면 쓴 것은 지우지 않고 서고 휴지통(.trash/interpretations/)으로 옮긴다.
    written_count = 0
    skipped_count = 0
    staging = _new_import_staging(_library_path, interp_id)

    try:
        for uploaded, original_name in normalized_files:
            rel_name = original_name
            if root_prefix and rel_name.startswith(root_prefix + "/"):
                rel_name = rel_name[len(root_prefix) + 1 :]

            if not rel_name:
                continue

            posix_path = PurePosixPath(rel_name)
            # 드라이브 문자(`D:`)·NTFS 스트림(`a.json:x`)은 PurePosixPath가 절대 경로로 보지 않지만
            # Windows에서 joinpath하면 서고 밖(D 드라이브)을 가리킨다(2026-11-29 감사) — 콜론도
            # 거부한다.
            if (
                posix_path.is_absolute()
                or ".." in posix_path.parts
                or any(":" in part for part in posix_path.parts)
            ):
                raise ValueError(f"잘못된 파일 경로가 포함되어 있습니다: {original_name}")

            # 안전 규칙: .git 메타데이터는 가져오지 않는다.
            if ".git" in posix_path.parts:
                skipped_count += 1
                continue

            content = await uploaded.read()
            # 마지막 방어선 — 합친 경로가 새 저장소 폴더 밖이면 거부(core.safe_path.inside)
            target_file = _inside(staging, *posix_path.parts)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(content)
            written_count += 1

        # manifest는 파싱 성공본으로 최종 저장 (손상 업로드 방지)
        target_manifest = staging / "manifest.json"
        write_json_atomic(target_manifest, manifest)  # 원자적 저장(D-069)

        # dependency.json이 없는 구버전/부분 폴더를 위해 최소값 생성
        dependency_path = staging / "dependency.json"
        if not dependency_path.exists():
            fallback_dependency = {
                "interpretation_id": interp_id,
                "interpreter": manifest.get("interpreter", {"type": "human", "name": None}),
                "source": {
                    "document_id": source_document_id,
                    "remote": None,
                    "base_commit": "no_git",
                },
                "tracked_files": [],
                "last_checked": datetime.now(timezone.utc).isoformat(),
                "dependency_status": "current",
            }
            write_json_atomic(dependency_path, fallback_dependency)

        # .gitignore 자동 보강
        gitignore_path = staging / ".gitignore"
        if not gitignore_path.exists():
            gitignore_path.write_text(
                (
                    "# 안전 규칙: 저장소 내부 Git 메타데이터는 절대 추적하지 않는다.\n"
                    ".git\n"
                    ".git/\n"
                    "**/.git\n"
                    "**/.git/**\n"
                    "\n"
                    "# 임시/캐시 파일\n"
                    "__pycache__/\n"
                    "*.py[cod]\n"
                    "*.tmp\n"
                    "*.temp\n"
                    "\n"
                    "# 에디터/OS 잡파일\n"
                    ".DS_Store\n"
                    "Thumbs.db\n"
                    ".vscode/\n"
                    ".idea/\n"
                ),
                encoding="utf-8",
            )

        # 다 썼다 — 제자리로 한 번에 옮긴다. 그 사이 같은 id가 생겼으면(다른 탭의 가져오기) 덮지
        # 않는다.
        if target_interp_path.exists():
            raise FileExistsError(
                f"가져오는 동안 같은 id의 해석 저장소가 생겼습니다: {interp_id} "
                "— 덮어쓰지 않았습니다."
            )
        target_interp_path.parent.mkdir(parents=True, exist_ok=True)
        _rename_dir(staging, target_interp_path)

    except ValueError as e:
        trash_name = _discard_import_staging(_library_path, staging, interp_id)
        return JSONResponse(
            {"error": str(e), "trashed_as": trash_name}, status_code=400
        )
    except Exception as e:  # noqa: BLE001 — 무엇이 실패해도 쓴 것은 휴지통으로, 사유는 응답으로
        trash_name = _discard_import_staging(_library_path, staging, interp_id)
        return JSONResponse(
            {"error": f"해석 저장소 폴더 가져오기 실패: {e}", "trashed_as": trash_name},
            status_code=500,
        )

    # Git 저장소가 없으면 초기화하고 커밋한다 — 제자리로 옮긴 **뒤에** 한다(Windows에서 GitPython이
    # 잡은 .git 핸들이 폴더 이름 바꾸기를 막지 않게). 새 저장소라 git 템플릿(LFS 등)·전역 훅이
    # 붙는다
    # — 끄고 커밋한다(D-149). 커밋이 실패해도 가져온 파일은 그대로 두고 **응답의 `git` 칸과 화면
    # 머리
    # (X-CTB-Commit-Blocked)로 알린다**(B-089 — 예전에는 경고 기록만 남기고 성공으로 보였다).
    git_result = _init_and_commit_imported(target_interp_path, interp_id)

    _register_interp_in_library(
        _library_path,
        interp_id,
        source_document_id,
        manifest.get("title"),
    )

    return {
        "status": "success",
        "interp_id": interp_id,
        "source_document_id": source_document_id,
        "file_count": written_count,
        "skipped_count": skipped_count,
        "git": git_result,
    }


# ── 헬퍼 함수 ─────────────────────────────────

# 해석 폴더 가져오기가 다 쓰기 전까지 머무는 자리(서고 안 — 제자리와 같은 디스크라 이름 바꾸기 한
# 번에
# 옮겨진다). 목록·건강 검사·백업 복원은 documents/·interpretations/만 보므로 여기는 보이지 않는다.
IMPORT_STAGING_DIRNAME = ".ctb-import-tmp"


def _new_import_staging(library_path: Path, interp_id: str) -> Path:
    """가져오기 한 번의 임시 폴더를 만든다. 출력: 빈 새 폴더(이름이 겹치지 않는다)."""
    import tempfile

    root = library_path / IMPORT_STAGING_DIRNAME
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{interp_id}-", dir=root))


def _rename_dir(src: Path, dest: Path) -> None:
    """폴더 이름 바꾸기 — 휴지통 보내기와 같은 재시도(core.library._rename_with_retry)."""
    from core.library import _rename_with_retry

    _rename_with_retry(src, dest, f"'{dest.name}'을(를) 제자리로 옮기지", "임시 자리에")


def _discard_import_staging(library_path: Path, staging: Path, interp_id: str) -> str | None:
    """실패한 가져오기의 임시 폴더를 서고 휴지통(.trash/interpretations/)으로 옮긴다 — 지우지
    않는다.

    출력: 휴지통 안 이름(`<UTC 시각>_<id>`, 휴지통 화면에서 되돌리기·비우기를 할 수 있다) 또는 None
          (옮기지 못해 임시 자리에 그대로 두었다 — 경고 기록을 남긴다).
    왜 휴지통인가: 반쯤 올라온 것이라도 사용자의 파일이다. 사람이 보고 버리게 한다.
    """
    if not staging.exists():
        return None
    try:
        if not any(staging.iterdir()):
            staging.rmdir()  # 아무것도 쓰지 않은 빈 폴더 — 잃을 것이 없다
            return None
    except OSError:
        pass
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    trash_dir = library_path / ".trash" / "interpretations"
    try:
        trash_dir.mkdir(parents=True, exist_ok=True)
        name, n = f"{stamp}_{interp_id}", 1
        while (trash_dir / name).exists():
            n += 1
            name = f"{stamp}_{interp_id}-{n}"
        _rename_dir(staging, trash_dir / name)
        return name
    except OSError as e:
        logger.warning("가져오기 실패분을 휴지통으로 옮기지 못해 %s에 둡니다: %s", staging, e)
        return None


def _init_and_commit_imported(repo_path: Path, interp_id: str) -> dict:
    """가져온 해석 저장소를 git으로 초기화하고 커밋한다. 출력: 커밋 결과(응답의 `git` 칸).

    {committed: True, hash, short_hash, message} 또는 {committed: False, reason, error, detail}.
    실패면 화면 머리(X-CTB-Commit-Blocked)에도 싣는다 — 훅이 막은 경우는 commit_index가 이미 실었다.
    """
    from core.git_commit_guard import (
        blocked_result,
        commit_index,
        disable_repo_hooks,
        failed_result,
        record_uncommitted,
        repo_lock,
    )

    message = f"feat: 해석 저장소 폴더 가져오기 — {interp_id}"
    try:
        import git

        if (repo_path / ".git").exists():
            # 올린 폴더의 .git은 건너뛰므로 여기 오지 않는다 — 와도 남의 이력을 덮지 않는다
            return {"committed": False, "reason": "already_repo", "message": message}
        with repo_lock(repo_path):
            repo = git.Repo.init(repo_path)
            disable_repo_hooks(repo)
            repo.git.add("-A")
            commit, hook_error = commit_index(repo, message)
            repo.close()
    except Exception as e:  # noqa: BLE001 — git 이 없어도 가져오기 자체는 유효(예전 동작)
        logger.warning("해석 폴더 가져오기 git 초기화 실패: %s", e)
        record_uncommitted(message)
        return failed_result(message, str(e))
    if commit is None:
        logger.warning("해석 폴더 가져오기 커밋이 훅에 막힘: %s", hook_error)
        return blocked_result(message, hook_error)
    return {
        "committed": True,
        "hash": commit.hexsha,
        "short_hash": commit.hexsha[:7],
        "message": message,
    }


def _register_interp_in_library(
    library_path: Path,
    interp_id: str,
    source_document_id: str,
    title: str | None,
):
    """library_manifest.json에 해석 저장소 항목을 등록한다 (이미 있으면 무시)."""
    manifest_path = library_path / "library_manifest.json"
    try:
        if manifest_path.exists():
            lib_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        else:
            lib_manifest = {"documents": [], "interpretations": []}

        interps = lib_manifest.setdefault("interpretations", [])
        if not any(x.get("interpretation_id") == interp_id for x in interps):
            interps.append(
                {
                    "interpretation_id": interp_id,
                    "source_document_id": source_document_id,
                    "title": title,
                    "path": f"interpretations/{interp_id}",
                }
            )
            # 서고 manifest — 빈 파일이 되면 서고가 통째로 안 열린다(D-069)
            write_json_atomic(manifest_path, lib_manifest)
    except Exception:
        pass

"""서고 관리 라우터.

서고 전환, 생성, 최근 목록, 설정, 백업/복원, Git 동기화,
휴지통 조회/복원 등 서고 수준 API를 모아둔다.

왜 분리하는가:
    server.py가 너무 길어져 유지보수가 어렵다.
    서고 관리 기능은 독립적이므로 별도 라우터로 분리한다.
"""

import asyncio
import logging
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from app._state import _resolve_repo_path, configure_library, get_library_path
from core.library import (
    check_git_health,
    get_library_info,
    list_trash,
    repair_git_contamination,
    restore_from_trash,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

# 정적 파일 디렉토리 — routers/ 는 app/ 아래이므로 한 단계 더 올라간다
_static_dir = Path(__file__).parent.parent / "static"


# ── Pydantic 모델 ─────────────────────────────────


class SwitchLibraryRequest(BaseModel):
    """서고 전환 요청."""

    path: str


class InitLibraryRequest(BaseModel):
    """새 서고 생성 요청."""

    path: str


class BackupPathRequest(BaseModel):
    """백업 경로 설정 요청."""

    path: str  # 백업 폴더 경로


class RestoreRequest(BaseModel):
    """복원 요청."""

    backup_path: str  # 백업 폴더 경로
    restore_path: str  # 복원할 대상 경로


class SetRemoteRequest(BaseModel):
    """원격 저장소 URL 설정 요청."""

    repo_type: str  # "documents" 또는 "interpretations"
    repo_id: str  # 저장소 ID
    remote_url: str  # 원격 URL


class GitPushPullRequest(BaseModel):
    """Git push/pull 요청."""

    repo_type: str  # "documents" 또는 "interpretations"
    repo_id: str
    action: str  # "push" 또는 "pull"


# ── 헬퍼 ──────────────────────────────────────────

_tk_executor = ThreadPoolExecutor(max_workers=1)


def _open_folder_dialog():
    """네이티브 폴더 선택 대화상자를 연다 (동기식).

    왜 tkinter인가:
        이 앱은 로컬 전용이므로 네이티브 대화상자가 가장 직관적이다.
        tkinter는 Python 표준 라이브러리라 추가 설치가 필요 없다.
    """
    from tkinter import Tk
    from tkinter.filedialog import askdirectory

    root = Tk()
    root.withdraw()
    # 대화상자를 브라우저 위에 표시
    root.attributes("-topmost", True)
    path = askdirectory(title="서고 폴더를 선택하세요")
    root.destroy()
    return path


def _get_git_remote(repo_dir: Path) -> str | None:
    """Git 저장소의 origin remote URL을 반환한다."""
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return None


# ── 라우트 ─────────────────────────────────────────


@router.get("/")
async def index():
    """메인 워크스페이스 페이지를 반환한다.

    캐시를 막는 이유: 이 HTML은 각 JS·CSS의 버전 쿼리(`?v=...`)를 담고 있다.
    HTML이 캐시되면 버전을 올려도 브라우저가 옛 목록을 계속 써서
    고친 코드가 반영되지 않는다. 로컬 앱이라 매번 받아도 부담이 없다.
    """
    return FileResponse(
        str(_static_dir / "index.html"),
        headers={"Cache-Control": "no-cache, must-revalidate"},
    )


@router.get("/api/library")
async def api_library():
    """서고 정보를 반환한다."""
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse(
            {"error": "서고가 설정되지 않았습니다."},
            status_code=409,
        )
    try:
        return get_library_info(_library_path)
    except FileNotFoundError:
        return JSONResponse(
            {"error": f"서고를 찾을 수 없습니다: {_library_path}"},
            status_code=404,
        )


@router.post("/api/library/switch")
async def api_switch_library(body: SwitchLibraryRequest):
    """서고를 전환한다.

    목적: 런타임에 서고 경로를 변경한다.
    입력: { "path": "/abs/path/to/library" }
    출력: { "ok": true, "library_path": "..." }
    에러: 경로가 유효한 서고가 아니면 400.
    """
    from pathlib import Path as _Path

    target = _Path(body.path).resolve()

    if not target.exists():
        return JSONResponse(
            {"error": f"경로가 존재하지 않습니다: {target}"},
            status_code=400,
        )
    if not (target / "library_manifest.json").exists():
        return JSONResponse(
            {"error": f"유효한 서고가 아닙니다 (library_manifest.json 없음): {target}"},
            status_code=400,
        )

    configure_library(str(target))
    return {"ok": True, "library_path": str(get_library_path())}


@router.post("/api/library/init")
async def api_init_library(body: InitLibraryRequest):
    """새 서고를 생성하고 전환한다.

    목적: GUI에서 새 서고를 만들 수 있게 한다.
    입력: { "path": "/abs/path/to/new_library" }
    출력: { "ok": true, "library_path": "..." }
    에러: 이미 서고가 있으면 409.
    """
    from pathlib import Path as _Path

    from core.library import init_library

    target = _Path(body.path).resolve()

    try:
        init_library(target)
    except FileExistsError:
        return JSONResponse(
            {"error": f"이 경로에 이미 서고가 존재합니다: {target}"},
            status_code=409,
        )
    except Exception as e:
        return JSONResponse(
            {"error": f"서고 생성 실패: {e}"},
            status_code=500,
        )

    configure_library(str(target))
    return {"ok": True, "library_path": str(get_library_path())}


@router.post("/api/library/quick-start")
async def api_quick_start_library():
    """기본 위치에 서고를 자동으로 만들거나 재사용하고 즉시 전환한다.

    목적: 첫 실행 온보딩 — 사용자가 경로를 고르지 않아도 드래그 앤 드롭
          즉시 작업을 시작할 수 있게 한다. 위치는 나중에 설정에서 바꿀 수 있다.
    위치: ~/Documents/고전서지서고 (Documents가 없으면 홈 바로 아래).
    출력: { "ok": true, "library_path": "...", "created": true|false }
        created=false면 같은 위치의 기존 기본 서고를 재사용한 것이다.
    """
    from core.library import init_library

    docs_dir = Path.home() / "Documents"
    base_dir = docs_dir if docs_dir.is_dir() else Path.home()
    target = (base_dir / "고전서지서고").resolve()

    created = False
    if not (target / "library_manifest.json").exists():
        try:
            init_library(target)
            created = True
        except Exception as e:  # noqa: BLE001
            logger.exception("기본 서고 생성 실패")
            return JSONResponse(
                {
                    "error": (
                        f"기본 서고를 만들지 못했습니다: {e}\n"
                        f"→ 해결: 설정에서 서고 폴더를 직접 선택해 주세요. (시도한 위치: {target})"
                    )
                },
                status_code=500,
            )

    configure_library(str(target))
    return {
        "ok": True,
        "library_path": str(get_library_path()),
        "created": created,
    }


@router.get("/api/library/recent")
async def api_recent_libraries():
    """최근 사용한 서고 목록을 반환한다.

    출력: { "libraries": [{path, name, last_used}, ...] }
    """
    from core.app_config import get_recent_libraries

    _library_path = get_library_path()
    return {
        "libraries": get_recent_libraries(),
        "current": str(_library_path) if _library_path else None,
    }


@router.post("/api/library/browse")
async def api_browse_folder():
    """네이티브 폴더 선택 대화상자를 열고 선택된 경로를 반환한다.

    목적: 사용자가 경로를 직접 타이핑하지 않고 폴더를 선택할 수 있게 한다.
    출력: { "path": "..." } 또는 취소 시 { "cancelled": true }
    """
    loop = asyncio.get_event_loop()
    path = await loop.run_in_executor(_tk_executor, _open_folder_dialog)
    if not path:
        return {"cancelled": True}
    return {"path": path}


@router.get("/api/library/git-health")
async def api_git_health():
    """서고 내 Git 저장소의 .git 오염 상태를 검사한다.

    목적: 수동으로 .git/ 파일 오염 여부를 점검하고 수리할 수 있다.
    출력: { contaminated: [...], repaired: [...] }
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse(
            {"error": "서고가 설정되지 않았습니다."},
            status_code=409,
        )

    contaminated = check_git_health(_library_path)
    repaired = []

    for item in contaminated:
        result = repair_git_contamination(item["repo_path"])
        repaired.append(
            {
                "repo_id": item["repo_id"],
                "repo_type": item["repo_type"],
                "contaminated_files": len(item["contaminated_files"]),
                "repaired": result["repaired"],
                "method": result["method"],
                "error": result["error"],
            }
        )

    return {
        "contaminated_count": len(contaminated),
        "repaired": repaired,
    }


@router.get("/api/settings")
async def api_get_settings():
    """현재 서고 설정 정보를 반환한다.

    서고 경로, 원본/해석 저장소의 원격 URL을 포함한다.
    """
    _library_path = get_library_path()

    info = {
        "library_path": str(_library_path) if _library_path else None,
        "documents": [],
        "interpretations": [],
    }

    if _library_path is None:
        return info

    # 원본 저장소의 원격 URL 수집
    doc_dir = _library_path / "documents"
    if doc_dir.exists():
        for d in sorted(doc_dir.iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            remote_url = _get_git_remote(d)
            info["documents"].append(
                {
                    "id": d.name,
                    "path": str(d),
                    "remote_url": remote_url,
                }
            )

    # 해석 저장소의 원격 URL 수집
    interp_dir = _library_path / "interpretations"
    if interp_dir.exists():
        for d in sorted(interp_dir.iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            remote_url = _get_git_remote(d)
            info["interpretations"].append(
                {
                    "id": d.name,
                    "path": str(d),
                    "remote_url": remote_url,
                }
            )

    # 백업 경로 및 백업 정보 포함
    from core.app_config import get_backup_path
    from core.backup import get_backup_info

    bp = get_backup_path()
    info["backup_path"] = bp
    _lib = get_library_path()
    info["backup_info"] = get_backup_info(bp, Path(_lib).name if _lib else None) if bp else None

    return info


# ── 백업/복원 API ─────────────────────────────────────


@router.post("/api/settings/backup-path")
async def api_set_backup_path(body: BackupPathRequest):
    """백업 폴더 경로를 설정한다.

    구글 드라이브 동기화 폴더를 지정하면 자동으로 클라우드에 동기화된다.
    """
    from core.app_config import set_backup_path

    bp = Path(body.path)
    if not bp.exists():
        return JSONResponse(
            {"error": f"폴더가 존재하지 않습니다: {body.path}"},
            status_code=400,
        )
    if not bp.is_dir():
        return JSONResponse(
            {"error": f"폴더가 아닙니다: {body.path}"},
            status_code=400,
        )
    set_backup_path(body.path)
    return {"backup_path": str(bp.resolve())}


@router.post("/api/library/backup")
async def api_backup_library():
    """서고를 백업 경로에 복사한다.

    .git/ 디렉토리는 제외하고 폴더 그대로 복사한다.
    백업 경로가 미설정이면 에러를 반환한다.
    """
    from core.app_config import get_backup_path
    from core.backup import backup_library

    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse(
            {"error": "서고가 설정되지 않았습니다."},
            status_code=409,
        )

    bp = get_backup_path()
    if not bp:
        return JSONResponse(
            {"error": "백업 경로가 설정되지 않았습니다.\n→ 설정에서 백업 폴더를 먼저 지정하세요."},
            status_code=400,
        )

    result = backup_library(_library_path, bp)
    if not result["success"]:
        return JSONResponse(
            {"error": f"백업 실패: {result['error']}"},
            status_code=500,
        )

    return result


@router.post("/api/library/restore")
async def api_restore_library(body: RestoreRequest):
    """백업에서 서고를 복원한다.

    새 경로에 서고를 복원하고 git 저장소를 재초기화한다.
    """
    from core.backup import restore_from_backup

    result = restore_from_backup(body.backup_path, body.restore_path)
    if not result["success"]:
        return JSONResponse(
            {"error": f"복원 실패: {result['error']}"},
            status_code=500,
        )

    return result


@router.post("/api/settings/remote")
async def api_set_remote(body: SetRemoteRequest):
    """원본/해석 저장소의 원격 URL을 설정한다."""
    repo_dir = _resolve_repo_path(body.repo_type, body.repo_id)
    if repo_dir is None:
        return JSONResponse(
            {"error": "저장소 유형 또는 ID가 올바르지 않습니다."},
            status_code=400,
        )
    if not repo_dir.exists():
        return JSONResponse(
            {"error": f"저장소를 찾을 수 없습니다: {body.repo_type}/{body.repo_id}"},
            status_code=404,
        )

    git_dir = repo_dir / ".git"
    if not git_dir.exists():
        return JSONResponse(
            {"error": f"Git 저장소가 아닙니다: {body.repo_type}/{body.repo_id}"},
            status_code=400,
        )

    # 원격 주소 검사(2026-11-29 감사): `-`로 시작하면 git이 옵션으로 읽고, `ext::`·`fd::`는 git이
    # 명령을 실행하는 전송이며, UNC(`\\서버\공유`)는 존재 확인만으로 NTLM 인증이 나간다.
    from core.safe_path import is_unc_path

    url = (body.remote_url or "").strip()
    bad_scheme = url.lower().startswith(("ext::", "fd::"))
    if not url or url.startswith("-") or bad_scheme or is_unc_path(url):
        return JSONResponse(
            {
                "error": "원격 주소로 쓸 수 없는 값입니다 — https://… 또는 git@호스트:경로 꼴의 "
                "주소를 넣으세요(네트워크 공유 경로·명령 전송 주소는 받지 않습니다)."
            },
            status_code=400,
        )

    try:
        # 기존 origin 제거 (있으면)
        subprocess.run(
            ["git", "remote", "remove", "origin"],
            cwd=str(repo_dir),
            capture_output=True,
        )
        # 새 origin 추가 — `--` 뒤에 두어 값이 옵션으로 읽히지 않게 한다
        result = subprocess.run(
            ["git", "remote", "add", "--", "origin", url],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            return JSONResponse(
                {"error": f"원격 설정 실패: {result.stderr}"},
                status_code=500,
            )
        return {"status": "ok", "remote_url": body.remote_url}
    except Exception as e:
        return JSONResponse({"error": f"원격 설정 실패: {e}"}, status_code=500)


@router.post("/api/settings/git-sync")
async def api_git_sync(body: GitPushPullRequest):
    """원본/해석 저장소를 원격에 push 또는 pull한다."""
    repo_dir = _resolve_repo_path(body.repo_type, body.repo_id)
    if repo_dir is None:
        return JSONResponse(
            {"error": "저장소 유형 또는 ID가 올바르지 않습니다."},
            status_code=400,
        )
    if not repo_dir.exists():
        return JSONResponse(
            {"error": f"저장소를 찾을 수 없습니다: {body.repo_type}/{body.repo_id}"},
            status_code=404,
        )

    if body.action not in ("push", "pull"):
        return JSONResponse({"error": "action은 push 또는 pull이어야 합니다."}, status_code=400)

    # Push 전 안전검사: 작업트리에 .git 내부 파일이 추적되면
    # 저장소 메타데이터까지 원격에 밀려 대용량/비정상 push가 발생한다.
    # 이 경우 branch(main/master) 문제가 아니라 저장소 상태 문제이므로 즉시 차단한다.
    if body.action == "push":
        try:
            ls_files = subprocess.run(
                ["git", "ls-files"],
                cwd=str(repo_dir),
                capture_output=True,
                text=True,
                timeout=20,
            )
            tracked = ls_files.stdout.splitlines() if ls_files.returncode == 0 else []
            tracked_git_internal = [
                p for p in tracked if p.startswith(".git/") or p.startswith("./.git/")
            ]

            if tracked_git_internal:
                sample = "\n".join(tracked_git_internal[:5])
                return JSONResponse(
                    {
                        "error": "push 차단: 저장소 내부 .git 파일이 추적되고 있습니다.",
                        "detail": f"추적 예시:\n{sample}",
                        "hint": (
                            "branch(main/master) 문제가 아닙니다. "
                            "해당 저장소에서 `git rm -r --cached .git` 후 "
                            "커밋하고 다시 push 하세요. "
                            "필요하면 저장소를 새로 초기화하는 것이 가장 안전합니다."
                        ),
                    },
                    status_code=400,
                )
        except Exception:
            # 안전검사 실패는 치명 오류로 보지 않고 기존 흐름을 유지한다.
            pass

    def _run_git_sync(cmd: list[str], timeout_sec: int = 180):
        """git 명령을 실행하고 (성공여부, stdout, stderr, returncode)를 반환한다."""
        proc = subprocess.run(
            cmd,
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        return proc.returncode == 0, proc.stdout.strip(), proc.stderr.strip(), proc.returncode

    try:
        # 현재 브랜치 이름
        branch_result = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
        )
        branch = branch_result.stdout.strip() or "master"

        if body.action == "push":
            success, out, err, code = _run_git_sync(
                ["git", "push", "-u", "origin", branch],
                timeout_sec=180,
            )

            # Windows/HTTPS에서 자주 발생하는 RPC/HTTP 500 계열 오류는
            # HTTP/1.1 강제 + postBuffer 확장으로 1회 재시도한다.
            retry_used = False
            retry_reason = ""
            rpc_http_500 = (
                ("RPC failed" in err)
                or ("The requested URL returned error: 500" in err)
                or ("send-pack: unexpected disconnect while reading sideband packet" in err)
                or ("the remote end hung up unexpectedly" in err)
            )

            if (not success) and rpc_http_500:
                retry_used = True
                retry_reason = "원격 HTTP 500/RPC 실패 감지"
                success, out, err, code = _run_git_sync(
                    [
                        "git",
                        "-c",
                        "http.version=HTTP/1.1",
                        "-c",
                        "http.postBuffer=524288000",
                        "push",
                        "-u",
                        "origin",
                        branch,
                    ],
                    timeout_sec=300,
                )

            if not success:
                hint = (
                    "원격 서버(또는 네트워크)에서 연결을 끊었습니다. "
                    "잠시 후 재시도하거나, 원격 URL/권한(PAT)과 저장소 용량 제한을 확인하세요."
                )
                return JSONResponse(
                    {
                        "error": f"push 실패 (exit={code})",
                        "detail": err or out or "알 수 없는 git 오류",
                        "hint": hint,
                        "retried": retry_used,
                        "retry_reason": retry_reason,
                    },
                    status_code=500,
                )

            return {
                "status": "ok",
                "action": body.action,
                "output": out or "성공",
                "retried": retry_used,
                "retry_reason": retry_reason,
            }
        else:
            success, out, err, code = _run_git_sync(
                ["git", "pull", "origin", branch],
                timeout_sec=180,
            )
            if not success:
                return JSONResponse(
                    {
                        "error": f"pull 실패 (exit={code})",
                        "detail": err or out or "알 수 없는 git 오류",
                        "hint": "원격 URL/브랜치/인증 상태를 확인하세요.",
                    },
                    status_code=500,
                )
            return {
                "status": "ok",
                "action": body.action,
                "output": out or "성공",
            }
    except subprocess.TimeoutExpired:
        return JSONResponse(
            {
                "error": "git 동기화 타임아웃",
                "detail": "명령 실행 시간이 제한을 초과했습니다.",
                "hint": "네트워크 상태를 확인하고 다시 시도하세요.",
            },
            status_code=500,
        )
    except Exception as e:
        return JSONResponse(
            {
                "error": f"{body.action} 실패",
                "detail": str(e),
                "hint": "로컬 git 설정과 원격 접근 권한을 확인하세요.",
            },
            status_code=500,
        )


# ── 휴지통 API ─────────────────────────────────────


@router.get("/api/trash")
async def api_trash():
    """휴지통 목록을 반환한다.

    목적: .trash/ 폴더 안의 삭제된 문헌·해석 저장소 목록을 조회한다.
    출력: {"documents": [...], "interpretations": [...]}
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)
    return list_trash(_library_path)


@router.post("/api/trash/{trash_type}/{trash_name}/restore")
async def api_restore_from_trash(trash_type: str, trash_name: str):
    """휴지통에서 문헌 또는 해석 저장소를 복원한다.

    목적: .trash/에 있는 항목을 원래 위치로 되돌린다.
    입력:
        trash_type -- "documents" 또는 "interpretations".
        trash_name -- 휴지통 내 폴더명 (예: "20260220T153000_kameda_monggu").
    출력: {"status": "restored", "original_id": "..."}.
    """
    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)

    if trash_type not in ("documents", "interpretations"):
        return JSONResponse(
            {
                "error": (
                    f"올바르지 않은 유형: {trash_type}. "
                    "'documents' 또는 'interpretations'만 가능합니다."
                )
            },
            status_code=400,
        )

    try:
        original_id = restore_from_trash(_library_path, trash_type, trash_name)
        return {"status": "restored", "original_id": original_id}
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except FileExistsError as e:
        return JSONResponse({"error": str(e)}, status_code=409)
    except PermissionError as e:
        return JSONResponse({"error": str(e)}, status_code=409)


@router.get("/api/documents/{doc_id}/validation")
async def api_validate_repos(doc_id: str, interpretation_id: str | None = Query(None)):
    """서고 파일이 제 스키마를 지키는가 — 「검증 결과」 패널 (D-101).

    목적: 스키마를 《적어 두기만 한 것》에서 《언제든 확인할 수 있는 것》으로. 문헌(과 있으면
          해석) 저장소의 JSON을 훑어 파일마다 정해진 스키마로 검증하고, 어긋난 곳을
          《파일 · 위치 · 무엇이 틀렸나》로 돌려준다.
    입력: doc_id, (선택) interpretation_id.
    출력: core.validation.validate_repos() 참조.
    """
    from core.validation import validate_repos

    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)
    doc_path = _resolve_repo_path("documents", doc_id)
    if doc_path is None or not doc_path.exists():
        return JSONResponse({"error": f"문헌을 찾을 수 없습니다: {doc_id}"}, status_code=404)
    interp_path = None
    if interpretation_id:
        interp_path = _resolve_repo_path("interpretations", interpretation_id)
    try:
        result = validate_repos(doc_path, interp_path)
    except Exception as e:  # noqa: BLE001 — 검증이 실패해도 화면은 살아 있어야 한다
        return JSONResponse({"error": f"검증 실패: {e}"}, status_code=400)
    result["document_id"] = doc_id
    result["interpretation_id"] = interpretation_id
    return result


class LlmKeysRequest(BaseModel):
    """LLM 연결 설정 저장 요청 (D-102).

    provider별 값. 빈 문자열이면 그 줄을 지운다. **키 값은 응답에도 로그에도 나가지 않는다** —
    기본 모델 셋(D-143, `core.env_settings.PLAIN_KEYS`)만 비밀이 아니라 응답에 값이 실린다.
    """

    anthropic: str | None = None
    openai: str | None = None
    gemini: str | None = None
    ollama_url: str | None = None
    perplexity: str | None = None  # 판정 모델 — Perplexity Decisions (D-134)
    typesafe: str | None = None  # 판정 모델 — TypeSafe Jev (D-134)
    # 판정 모델 — OpenRouter 경유 Jev·Perplexity decider (D-136·D-139)
    openrouter: str | None = None
    cloudflare: str | None = None  # 판정 모델 — Cloudflare clef 토큰 (D-135)
    cloudflare_account: str | None = None  # 같은 것의 계정 id(주소에 들어간다)
    # 자동(폴백 순서) 기본 모델 (D-143) — 비밀이 아니라 응답에 값이 그대로 실린다
    ollama_text_model: str | None = None
    openai_oauth_model: str | None = None
    openai_oauth_effort: str | None = None
    # OpenAI 호환 공급자(llm/providers/openai_compat_provider.py). 키(openrouter)는 위의 것을 쓴다.
    # 주소는 http·https만, userinfo·쿼리 거부(core.env_settings.validate_base_url)
    openrouter_model: str | None = None
    lmstudio_url: str | None = None
    lmstudio_model: str | None = None
    openai_compat: str | None = None  # OPENAI_COMPAT_API_KEY — 값은 응답에 싣지 않는다
    openai_compat_url: str | None = None
    openai_compat_model: str | None = None
    # 「자동」 순서 — 쉼표로 나눈 프로바이더 id. 빈 문자열이면 지워서 앱에 든 순서로
    llm_auto_order: str | None = None
    # 자사 전용·Claude CLI의 기본 모델(2026-11-29) — 비밀이 아니라 응답에 값이 실린다
    anthropic_model: str | None = None
    openai_model: str | None = None
    gemini_model: str | None = None
    claude_cli_model: str | None = None


@router.get("/api/settings/decision-models")
async def api_decision_models(check: bool = Query(False), catalog: bool = Query(True)):
    """판정 모델(D-134·D-142)의 고름과 연결 상태 — 설정 화면 《판정 모델》 칸이 그린다.

    판정 모델은 LLM 라우터에 들지 않아(계약이 《프롬프트 → 글》이 아니다) `/api/llm/accounts`에
    나오지 않는다. 그래서 따로 둔다. 키 값은 돌려주지 않는다 — 《있는가》만.

    D-142(사용자 결정 2026-10-17): 판정은 OpenRouter 하나로 부르고, 모델은 OpenRouter decisions
    목록에서 셋(텍스트·텍스트 폴백·이미지)을 고른다. 다른 플랫폼은 `platforms`에
    《추가 예정》(status "planned")으로만 싣는다 — 그 키가 서고 .env에 있어도 쓰지 않는다.

    입력: check=true면 고른 텍스트 모델을 실제로 한 번 부른다(질문 하나, 입력 수십 토큰 —
          $0.000002 남짓). 키가 맞는지는 불러 봐야 안다: 형식만 맞고 크레딧이 없는 키가 흔하다.
          catalog=false면 OpenRouter 목록을 받지 않는다(드롭다운처럼 고름만 필요한 곳).
    출력: {"models": [{id, display_name, role, has_key, env_name, signup_url, steps,
                       status, detail?}],   # 지금은 OpenRouter 한 줄
           "platforms": [{id, label, status: "active"|"planned"}],
           "selection": {text, text_fallback, image}, "defaults": {…},
           "catalog": [{id, name, inputs, usd_per_m}] | None, "catalog_source": "live"|"builtin",
           "image_available": bool, "image_model": str,
           "default_image_provider": "decision" | None}
    """
    from core.env_settings import MANAGED_KEYS
    from llm.decision_models import (
        DEFAULTS,
        PLATFORMS,
        fetch_catalog,
        load_selection,
        make_decision_client,
    )
    from llm.jev import JevCallFailed

    library_path = get_library_path()
    selection = load_selection()
    client = make_decision_client(
        selection["text"], library_root=library_path, max_calls=1, retries=0, timeout=20.0
    )
    row = {
        "id": "openrouter",
        "display_name": "OpenRouter",
        "role": "판정 모델 전부 — 편성 「판정 모델로 고르기」(텍스트 모델·폴백 모델)와 "
        "「말로 지시」 ① 자동 스캔의 《무슨 글인가》(이미지 모델). 모델은 아래에서 고릅니다",
        "signup_url": "https://openrouter.ai/settings/keys",
        "steps": [
            "OpenRouter에 로그인하고 크레딧을 충전합니다",
            "Settings ▸ API Keys에서 키를 만듭니다",
            "아래 칸에 붙여 넣고 《저장》 → 《연결 확인》",
        ],
        "has_key": client.has_key,
        "env_name": MANAGED_KEYS["openrouter"],
        "status": "needs_key" if not client.has_key else "unchecked",
    }
    if check and client.has_key:
        probe = {"ok": {"type": "noul", "instructions": "이 글은 인사말인가?"}}
        try:
            await asyncio.to_thread(client.ask, "안녕하세요.", probe, purpose="connection_check")
            row["status"] = "ready"
        except JevCallFailed as e:
            row["status"] = "error"
            hint = {
                401: "키가 틀렸거나 지워졌습니다",
                402: "크레딧이 없습니다",
                403: "이 키로는 판정 API를 쓸 수 없습니다",
                404: f"고른 텍스트 모델({selection['text']})을 OpenRouter가 찾지 못합니다"
                " — 목록에서 다른 모델을 고르세요",
                429: "요청 한도를 넘었습니다",
            }
            row["detail"] = hint.get(e.status or 0) or f"{e} {e.status or ''}".strip()
    out: dict = {
        "models": [row],
        "platforms": PLATFORMS,
        "selection": selection,
        "defaults": DEFAULTS,
        "catalog": None,
        "catalog_source": None,
        # 자동 스캔 《종류 판정 모델》의 판정 모델 옵션 — 키가 있으면 고를 수 있고 처음 채울 때
        # 미리 고른다(D-135의 clef 기본 자리를 이어받는다). 조건은 여기 한 곳에서만 낸다 —
        # 화면이 키 조건을 다시 짜면 서버와 어긋난다
        "image_available": bool(client.has_key),
        "image_model": selection["image"],
        "default_image_provider": "decision" if client.has_key else None,
    }
    if catalog:
        cat = await asyncio.to_thread(fetch_catalog)
        out["catalog"] = cat["models"]
        out["catalog_source"] = cat["source"]
    return out


class DecisionModelsRequest(BaseModel):
    """판정 모델 고름 저장 요청 (D-142). None인 칸은 그대로 둔다.

    text_fallback의 빈 문자열은 《폴백 없음》이다.
    """

    text: str | None = None
    text_fallback: str | None = None
    image: str | None = None


@router.post("/api/settings/decision-models")
async def api_set_decision_models(body: DecisionModelsRequest):
    """판정 모델 셋(텍스트·텍스트 폴백·이미지)을 앱 설정에 저장한다 (D-142).

    앱 설정(`config.json`)에 둔다 — 비밀이 아니고, 서고를 바꿔도 같은 모델을 쓰게.
    모델 id는 OpenRouter id 모양만 본다(목록에 없어도 받는다 — 목록보다 새 모델일 수 있다).
    출력: {"selection": {…}} 또는 400 {"error"}.
    """
    from llm.decision_models import save_selection

    try:
        selection = save_selection(body.model_dump())
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except OSError as e:
        return JSONResponse({"error": f"설정을 저장하지 못했습니다: {e}"}, status_code=400)
    return {"selection": selection}


@router.get("/api/settings/llm-keys")
async def api_get_llm_keys():
    """서고 .env에 어떤 키가 들어 있는가 — **값이 아니라 《있는가》만** (D-102).

    출력: {"path", "exists", "keys": {provider: {set, hint, env_name, value?}}}
    hint는 끝 네 글자뿐이다(《…abcd》). 사람이 《내가 넣은 그 키가 맞다》를 알아볼 만큼만.
    value는 기본 모델 셋(D-143)에만 있다 — 모델 이름은 비밀이 아니고, 보여야 고를 수 있다.
    """
    from core.env_settings import read_status

    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)
    return read_status(_library_path)


@router.post("/api/settings/llm-keys")
async def api_set_llm_keys(body: LlmKeysRequest):
    """LLM 키·주소를 서고 .env에 저장한다 (D-102).

    왜 서고에 쓰는가: 앱을 새 판으로 갈아도 키가 남고(서고는 앱 폴더 밖), 서고마다 다른
    계정을 쓸 수 있다. 프로젝트 루트 .env는 건드리지 않는다.
    저장 뒤 LLM 라우터 캐시를 비워 다음 호출부터 새 설정으로 돈다.
    """
    from core.env_settings import write_values

    _library_path = get_library_path()
    if _library_path is None:
        return JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        return JSONResponse({"error": "저장할 값이 없습니다."}, status_code=400)
    try:
        status = write_values(_library_path, updates)
    except (OSError, ValueError) as e:
        return JSONResponse({"error": f"설정을 저장하지 못했습니다: {e}"}, status_code=400)

    import app._state as _st

    _st._llm_router = None  # 다음 호출부터 새 .env로 다시 만든다
    # 《자동》 결과 캐시는 모델 이름 대신 'auto'로 열쇠를 삼는다 — 기본 모델을 바꾼 뒤 10분 동안
    # 같은 글을 다시 돌리면 옛 모델의 답이 그대로 나온다. 비운다(D-143 릴리스 리뷰).
    _st._llm_result_cache.clear()
    # 이미 만든 OCR 엔진(LLM 비전)은 옛 라우터를 쥐고 있다 — 새 라우터로 바꿔 끼우지 않으면
    # 저장한 기본 모델·추론 강도·키가 OCR에만 반영되지 않는다(D-143 릴리스 리뷰).
    registry = _st._ocr_registry
    llm_engine = registry._engines.get("llm_vision") if registry is not None else None
    if llm_engine is not None:
        llm_engine.set_router(_st._get_llm_router())
    return status


@router.get("/api/settings/ollama")
async def api_detect_ollama(base_url: str | None = Query(None)):
    """Ollama가 도는지, 어떤 모델이 있는지 (D-102). 사람에게 묻지 않고 직접 확인한다.

    base_url은 **이 PC 주소(루프백)만** 받는다(core.url_guard.check_loopback_url) — 요청이 준 주소로
    서버가 접속하므로, 검사가 없으면 이 서버를 시켜 내부망(공유기·169.254.169.254 등)을 두드릴 수
    있었다(2026-11-29 감사). 주지 않으면 설정된 주소를 쓴다(그 값은 설정 파일에서 온다).
    """
    from core.env_settings import detect_ollama

    if base_url:
        from core.url_guard import UnsafeUrlError, check_loopback_url

        try:
            base_url = check_loopback_url(base_url, "Ollama 주소")
        except UnsafeUrlError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
    return await asyncio.to_thread(detect_ollama, base_url)


@router.get("/api/app/update-check")
async def api_update_check():
    """새 판이 나왔는가 (D-103). 네트워크가 없어도 화면이 막히지 않게 error만 담아 돌려준다."""
    from core.updater import check, is_git_checkout

    result = await asyncio.to_thread(check)
    result["can_self_update"] = is_git_checkout()
    return result


@router.post("/api/app/update")
async def api_apply_update():
    """새 판을 받아 의존까지 맞춘다 (D-103).

    안전장치: 작업 트리가 더러우면 받지 않는다(고친 코드를 덮어쓰지 않는다).
    서고는 앱 폴더 밖이라 건드리지 않는다. 받은 뒤에는 서버를 껐다 켜야 한다.
    """
    from core.updater import apply_update

    result = await asyncio.to_thread(apply_update)  # git·uv 대기 — 이벤트 루프 밖에서
    return JSONResponse(result, status_code=200 if result["ok"] else 400)


# ── 엔진 추가 설치 (D-106) ────────────────────────────────────────────


@router.get("/api/app/extras")
async def api_extras_status():
    """무엇이 깔렸고 지금 도는 설치가 있는가 (D-106). 화면이 2초마다 묻는다."""
    from core.extras import status

    # 자식 프로세스 probe·git·네트워크 대기는 이벤트 루프 밖에서 — 설정 화면이 서버를 멈추지 않게
    return await asyncio.to_thread(status)


@router.post("/api/app/extras/{name}/install")
async def api_extras_install(name: str):
    """엔진 묶음(extras)을 서버가 대신 깐다 — 사용자는 터미널을 쓰지 않는다 (D-106).

    성공하면 엔진 등록 캐시를 비워 다음 /api/ocr/engines가 새로 깔린 엔진을 짚게 한다.
    """
    import app._state as _st
    from core.extras import start_install

    def _forget_engines():
        _st._ocr_registry = None
        _st._ocr_pipeline = None

    # 준비(설치 여부 probe = 자식 프로세스)도 이벤트 루프 밖에서
    result = await asyncio.to_thread(start_install, name, _forget_engines)
    if not result.get("ok"):
        return JSONResponse(result, status_code=400)
    return result


# ── OpenAI OAuth 프록시 (D-107) ──────────────────────────────────────


@router.get("/api/settings/oauth")
async def api_oauth_status():
    """ChatGPT 구독 프록시가 떠 있는가·로그인 주소가 있는가 (D-107)."""
    from core.oauth_proxy import status

    return await asyncio.to_thread(status)


@router.post("/api/settings/oauth/start")
async def api_oauth_start():
    """프록시를 앱이 띄운다 — 로그를 열어 주소를 찾게 하지 않는다 (D-107).

    프록시가 뜨면 LLM 라우터 캐시를 비워 다음 목록 조회가 새 포트를 찾게 한다.
    """
    import app._state as _st
    from core.oauth_proxy import start

    result = await asyncio.to_thread(start)
    if result.get("error"):
        return JSONResponse(result, status_code=400)
    _st._llm_router = None
    return result


@router.post("/api/settings/ollama/signin")
async def api_ollama_signin():
    """`ollama signin`을 앱이 대신 띄우고 로그인 주소를 준다 — 《로그인 필요》에서 끝내지 않는다."""
    import app._state as _st
    from core.ollama_signin import start

    result = await asyncio.to_thread(start, 4.0, _ollama_host())
    if not result.get("ok"):
        return JSONResponse(result, status_code=400)
    _st._llm_router = None  # 로그인 뒤 상태를 새로 보게
    return result


def _ollama_host() -> str | None:
    """앱이 실제로 쓰는 Ollama 서버(host:port) — ollama CLI(signin·pull)에 같은 서버를 알려 준다."""
    from urllib.parse import urlparse

    from app._state import _get_llm_router

    try:
        p = _get_llm_router()._get_provider("ollama")
        u = urlparse(p._url)
        return u.netloc or None
    except Exception:  # noqa: BLE001 — 못 알아내면 CLI 기본대로
        return None


@router.post("/api/settings/ollama/pull")
async def api_ollama_pull(body: dict):
    """비전 모델이 없으면 앱이 `ollama pull`을 대신 돌린다.

    model 없이 부르면 진행 상태만 준다(라우트는 POST 하나뿐).
    """
    import app._state as _st
    from core.ollama_signin import pull, pull_status

    model = (body or {}).get("model")
    if not model:
        return pull_status()

    def _after(ok: bool):
        # **끝난 뒤**에 비운다 — 시작 시점에 비우면 받는 동안 읽은 옛 목록이 완료 후에도 남는다.
        from llm.providers.ollama import OllamaProvider

        OllamaProvider._SHARED.clear()
        _st._llm_router = None

    result = await asyncio.to_thread(pull, str(model), _ollama_host(), _after)
    if result.get("error"):
        return JSONResponse(result, status_code=400)
    return result


@router.get("/api/settings/ollama/catalog")
async def api_ollama_catalog():
    """받을 수 있는 비전 모델 후보와 이 PC에 깔린 것 (D-114). 기본은 클라우드 모델.

    사람이 골라서 받는다 — 로그인하지 않을 PC는 로컬 모델이 필요하고, 그 반대도 있다.
    """
    # 프로바이더가 실제 쓰는 주소로 본다 — 기본 주소만 보면 다른 포트·원격 서버의 설치 목록과
    # 어긋난다
    from app._state import _get_llm_router
    from core.env_settings import detect_ollama
    from llm.ollama_catalog import catalog

    try:
        base_url = _get_llm_router()._get_provider("ollama")._url
    except Exception:  # noqa: BLE001 — 못 알아내면 기본 주소
        base_url = None

    def _build() -> dict:
        info = detect_ollama(base_url)  # /api/tags — 2초(detect_ollama 기본) 안에 못 닿으면 빈 목록
        out = catalog(set(info.get("models") or []))
        out["reachable"] = bool(info.get("reachable"))
        return out

    # ollama.com 읽기(최대 5초)는 이벤트 루프 밖에서 — 설정 화면이 서버를 멈추지 않게
    return await asyncio.to_thread(_build)

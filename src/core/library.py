"""서고(Library) 관리 모듈.

서고는 여러 문헌(원본 저장소)과 해석 저장소를 관리하는 최상위 디렉토리다.
platform-v7.md 섹션 10.3의 구조를 따른다:

    library/
    ├── library_manifest.json     # 서고 메타데이터
    ├── collections/              # 컬렉션
    ├── documents/                # 원본 저장소들
    ├── interpretations/          # 해석 저장소들
    ├── resources/                # 공유 리소스
    └── .library_config.json      # 서고 설정
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from core.safe_path import check_not_unc
from core.safe_path import check_repo_id as _safe_repo
from core.safe_path import check_segment as _check_segment
from core.safe_path import inside as _inside


def init_library(path: str | Path) -> Path:
    """서고 디렉토리 구조를 생성한다.

    목적: 빈 서고를 만들어 문헌을 등록할 준비를 한다.
    입력: path — 서고를 생성할 경로 (문자열 또는 Path).
    출력: 생성된 서고의 Path.

    Raises:
        FileExistsError: 해당 경로에 이미 서고(library_manifest.json)가 있을 때.
            → 해결: 다른 경로를 지정하거나 기존 서고를 사용하세요.
    """
    # UNC는 resolve만으로 SMB 접속(NTLM 인증)이 나간다 — 먼저 거부한다(core.safe_path.check_not_unc)
    check_not_unc(path, "서고 경로")
    library_path = Path(path).resolve()

    if (library_path / "library_manifest.json").exists():
        raise FileExistsError(
            f"서고가 이미 존재합니다: {library_path}\n"
            "→ 해결: 다른 경로를 지정하거나 기존 서고를 사용하세요."
        )

    # v7 §10.3 서고 디렉토리 구조
    dirs = [
        "documents",
        "interpretations",
        "collections",
        "resources",
        "resources/ocr_profiles",
        "resources/prompts",
    ]
    for d in dirs:
        (library_path / d).mkdir(parents=True, exist_ok=True)

    # library_manifest.json — 서고의 전체 지도 역할
    manifest = {
        "name": library_path.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "documents": [],
        "interpretations": [],
    }

    _write_json(library_path / "library_manifest.json", manifest)

    return library_path


def get_library_info(path: str | Path) -> dict:
    """library_manifest.json을 읽어 반환한다.

    목적: 서고의 메타데이터와 등록된 문헌 목록을 조회한다.
    입력: path — 서고 경로.
    출력: library_manifest.json의 내용 (dict).

    Raises:
        FileNotFoundError: 서고를 찾을 수 없을 때.
    """
    library_path = Path(path).resolve()
    manifest_path = library_path / "library_manifest.json"

    if not manifest_path.exists():
        raise FileNotFoundError(
            f"서고를 찾을 수 없습니다: {library_path}\n"
            "→ 해결: 'init-library' 명령으로 서고를 먼저 생성하세요."
        )

    return json.loads(manifest_path.read_text(encoding="utf-8"))


def list_documents(path: str | Path) -> list[dict]:
    """서고의 문헌 목록을 반환한다.

    목적: documents/ 안의 모든 문헌 manifest.json을 읽어 목록으로 반환한다.
    입력: path — 서고 경로.
    출력: 문헌 정보 dict의 리스트. 각 항목은 manifest.json 내용.
    """
    library_path = Path(path).resolve()
    docs_dir = library_path / "documents"

    if not docs_dir.exists():
        return []

    documents = []
    for doc_dir in sorted(docs_dir.iterdir()):
        if not doc_dir.is_dir():
            continue
        manifest_path = doc_dir / "manifest.json"
        if manifest_path.exists():
            doc_info = json.loads(manifest_path.read_text(encoding="utf-8"))
            documents.append(doc_info)

    return documents


def list_interpretations(path: str | Path) -> list[dict]:
    """서고의 해석 저장소 목록을 반환한다.

    목적: interpretations/ 안의 모든 해석 저장소 manifest.json을 읽어 목록으로 반환한다.
    입력: path — 서고 경로.
    출력: 해석 저장소 정보 dict의 리스트. 각 항목은 manifest.json 내용.
    """
    library_path = Path(path).resolve()
    interp_dir = library_path / "interpretations"

    if not interp_dir.exists():
        return []

    interpretations = []
    for d in sorted(interp_dir.iterdir()):
        if not d.is_dir():
            continue
        manifest_path = d / "manifest.json"
        if manifest_path.exists():
            info = json.loads(manifest_path.read_text(encoding="utf-8"))
            interpretations.append(info)

    return interpretations


def trash_document(library_path: str | Path, doc_id: str) -> dict:
    """문헌을 휴지통(.trash/documents/)으로 이동한다.

    목적: 문헌 폴더를 영구 삭제하지 않고 서고 내 휴지통으로 옮긴다.
          나중에 restore_from_trash()로 복원할 수 있다.
    입력: library_path — 서고 경로, doc_id — 삭제할 문헌 ID.
    출력: {"trash_name": str, "related_interpretations": list} — 이동된 휴지통 이름과
          이 문헌을 참조하는 해석 저장소 목록.

    Raises:
        FileNotFoundError: 문헌이 존재하지 않을 때.
        PermissionError: 다른 프로그램이 폴더를 잡고 있어 옮기지 못했을 때(원본은 그대로).
    """
    library_path = Path(library_path).resolve()
    doc_dir = library_path / "documents" / _safe_repo(doc_id)

    if not doc_dir.exists():
        raise FileNotFoundError(f"문헌을 찾을 수 없습니다: {doc_id}\n→ 해결: 문헌 ID를 확인하세요.")

    # 이 문헌을 참조하는 해석 저장소 목록 수집 (프론트에서 경고 표시용)
    related = _find_related_interpretations(library_path, doc_id)

    # 휴지통 폴더 생성 + 이동
    trash_name = _move_to_trash(library_path, "documents", doc_id)
    _drop_from_manifest(library_path, "documents", "document_id", doc_id)

    return {"trash_name": trash_name, "related_interpretations": related}


def trash_interpretation(library_path: str | Path, interp_id: str) -> dict:
    """해석 저장소를 휴지통(.trash/interpretations/)으로 이동한다.

    목적: 해석 저장소 폴더를 영구 삭제하지 않고 서고 내 휴지통으로 옮긴다.
    입력: library_path — 서고 경로, interp_id — 삭제할 해석 저장소 ID.
    출력: {"trash_name": str} — 이동된 휴지통 이름.

    Raises:
        FileNotFoundError: 해석 저장소가 존재하지 않을 때.
        PermissionError: 다른 프로그램이 폴더를 잡고 있어 옮기지 못했을 때(원본은 그대로).
    """
    library_path = Path(library_path).resolve()
    interp_dir = library_path / "interpretations" / _safe_repo(interp_id)

    if not interp_dir.exists():
        raise FileNotFoundError(
            f"해석 저장소를 찾을 수 없습니다: {interp_id}\n→ 해결: 해석 저장소 ID를 확인하세요."
        )

    trash_name = _move_to_trash(library_path, "interpretations", interp_id)
    _drop_from_manifest(library_path, "interpretations", "interpretation_id", interp_id)

    return {"trash_name": trash_name}


def _drop_from_manifest(library_path: Path, key: str, id_field: str, item_id: str) -> None:
    """library_manifest.json의 목록에서 그 항목을 뺀다(휴지통으로 보낼 때).

    입력: 서고, 목록 이름(documents·interpretations), id 칸 이름, id.
    왜: 목록 화면은 폴더를 훑으므로 남아도 보이지 않지만, 같은 id로 다시 만들면 항목이 둘이
    됐다(2026-10-11 전수). 매니페스트를 못 읽으면 건드리지 않는다 — 휴지통 이동은 이미 끝났다.
    """
    manifest_path = library_path / "library_manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    items = manifest.get(key)
    if not isinstance(items, list):
        return
    kept = [it for it in items if not (isinstance(it, dict) and it.get(id_field) == item_id)]
    if len(kept) != len(items):
        manifest[key] = kept
        _write_json(manifest_path, manifest)


def list_trash(library_path: str | Path) -> dict:
    """휴지통 내용을 반환한다.

    목적: .trash/ 폴더 안의 문헌과 해석 저장소 목록을 조회한다.
    입력: library_path — 서고 경로.
    출력: {"documents": [...], "interpretations": [...]} — 각 항목은
          {"trash_name", "original_id", "trashed_at", "title"} 형태.
    """
    library_path = Path(library_path).resolve()
    trash_dir = library_path / ".trash"

    result = {"documents": [], "interpretations": []}

    for category in ("documents", "interpretations"):
        cat_dir = trash_dir / category
        if not cat_dir.exists():
            continue
        for d in sorted(cat_dir.iterdir()):
            if not d.is_dir():
                continue
            info = _parse_trash_entry(d)
            if info:
                result[category].append(info)

    return result


def restore_from_trash(library_path: str | Path, trash_type: str, trash_name: str) -> str:
    """휴지통에서 문헌 또는 해석 저장소를 복원한다.

    목적: .trash/에 있는 항목을 원래 위치(documents/ 또는 interpretations/)로 되돌린다.
    입력: library_path — 서고 경로,
          trash_type — "documents" 또는 "interpretations",
          trash_name — 휴지통 내 폴더명 (예: "20260220T153000_monggu").
    출력: 복원된 원래 ID (str).

    Raises:
        FileNotFoundError: 휴지통에 해당 항목이 없을 때.
        FileExistsError: 복원 대상 위치에 이미 같은 ID의 항목이 있을 때.
        PermissionError: 다른 프로그램이 폴더를 잡고 있어 옮기지 못했을 때(휴지통에 그대로).
    """
    library_path = Path(library_path).resolve()
    # 종류는 둘 중 하나, 휴지통 이름은 폴더 한 칸이어야 한다 — `..\\`가 든 이름이 서고 밖 폴더를
    # 서고 안으로 끌어오거나, 원래 id 칸이 서고 밖을 가리키지 않게(2026-11-29 감사, core.safe_path).
    if trash_type not in ("documents", "interpretations"):
        raise ValueError(
            f"휴지통 종류는 documents·interpretations 중 하나여야 합니다: {trash_type!r}"
        )
    _check_segment(trash_name, "휴지통 이름")
    trash_path = _inside(library_path / ".trash" / trash_type, trash_name)

    if not trash_path.exists():
        raise FileNotFoundError(
            f"휴지통에서 찾을 수 없습니다: {trash_type}/{trash_name}\n"
            "→ 해결: 휴지통 목록을 확인하세요."
        )

    # 타임스탬프 접두사 제거 → 원래 ID 추출
    # 형식: "20260220T153000_원래id" → 첫 번째 '_' 이후 전부가 원래 ID
    parts = trash_name.split("_", 1)
    if len(parts) < 2:
        raise ValueError(
            f"휴지통 폴더명 형식이 올바르지 않습니다: {trash_name}\n"
            "→ 예상 형식: 20260220T153000_original_id"
        )
    original_id = _safe_repo(parts[1], "휴지통 항목의 원래 id")

    restore_target = library_path / trash_type / original_id
    if restore_target.exists():
        raise FileExistsError(
            f"복원 위치에 이미 같은 ID가 있습니다: {trash_type}/{original_id}\n"
            "→ 해결: 기존 항목을 먼저 삭제하거나 이름을 변경하세요."
        )

    # 휴지통으로 보낼 때와 같은 까닭·같은 재시도로 이름 바꾸기만 한다(_move_to_trash 주석 참조) —
    # 잠금으로 안 되면 《복사 후 지우기》로 넘어가지 않고 그대로 실패를 알린다
    _close_git_handles(trash_path)
    _rename_with_retry(
        trash_path, restore_target, f"'{original_id}'을(를) 휴지통에서 되돌리지", "휴지통에"
    )
    _readd_to_manifest(library_path, trash_type, original_id, restore_target)
    return original_id


def _readd_to_manifest(library_path: Path, trash_type: str, item_id: str, item_dir: Path) -> None:
    """복원한 항목을 library_manifest.json 목록에 다시 적는다(휴지통으로 보낼 때 뺐으므로).

    입력: 서고, documents·interpretations, id, 복원된 폴더.
    왜: 보낼 때 목록에서 빼고(_drop_from_manifest) 되돌릴 때 다시 넣지 않으면 서고 정보(CLI info)와
    폴더가 어긋났다(2026-10-11 재확인). 제목은 그 항목의 manifest.json에서 읽는다. 매니페스트를
    못 읽으면 건드리지 않는다 — 복원은 이미 끝났다.
    """
    manifest_path = library_path / "library_manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    try:
        own = json.loads((item_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        own = {}
    if trash_type == "documents":
        key, id_field = "documents", "document_id"
        entry = {"document_id": item_id, "title": own.get("title"), "path": f"documents/{item_id}"}
    else:
        key, id_field = "interpretations", "interpretation_id"
        entry = {
            "interpretation_id": item_id,
            "source_document_id": own.get("source_document_id"),
            "title": own.get("title"),
            "path": f"interpretations/{item_id}",
        }
    items = [
        it for it in manifest.get(key, [])
        if not (isinstance(it, dict) and it.get(id_field) == item_id)
    ]
    items.append(entry)
    manifest[key] = items
    _write_json(manifest_path, manifest)


# ──────────────────────────
#   내부 유틸리티
# ──────────────────────────


def _close_git_handles(repo_path: Path) -> None:
    """GitPython이 열어둔 .git 파일 핸들을 해제한다.

    왜 필요한가:
        GitPython의 Repo 객체가 .git/objects/pack 등을 열어두면
        Windows에서 폴더 이름 바꾸기(os.rename)가 PermissionError를 던진다.
        gc.collect()로 참조가 끊긴 Repo 객체를 정리하고,
        혹시 남아있는 git.cmd 프로세스도 clear_cache()로 닫는다.
    """
    import gc

    gc.collect()
    try:
        import git

        git.cmd.Git.clear_cache()
    except Exception:
        pass


def _move_to_trash(library_path: Path, category: str, item_id: str) -> str:
    """항목을 .trash/{category}/ 로 이동한다. (내부 유틸리티)

    왜 서고 내부 .trash/ 폴더를 사용하는가:
        OS 휴지통(Recycle Bin)은 플랫폼마다 다르고 프로그래밍 접근이 복잡하다.
        서고 내부 .trash/ 폴더를 사용하면 OS 독립적이고 복원도 간단하다.

    반환: 휴지통 내 폴더명 (타임스탬프_원래ID).
    """
    source = library_path / category / item_id
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    trash_name = f"{timestamp}_{item_id}"

    trash_dir = library_path / ".trash" / category
    trash_dir.mkdir(parents=True, exist_ok=True)

    dest = trash_dir / trash_name

    # Git 핸들 해제 (Windows에서 .git/objects 파일 잠김 방지)
    _close_git_handles(source)

    # 이름 바꾸기(os.rename)만 쓴다 — 휴지통은 서고 안이라 같은 디스크다.
    # 예전에는 shutil.move였다. rename이 잠금으로 실패하면 shutil.move는
    # 《통째로 복사 → 원본 지우기》로 넘어가는데, 원본 지우기가 잠긴 .git 파일에서 도중에 멈추면
    # 사본은 완전하고 원본은 반쯤 지워진 상태가 된다. 코드는 그 《완전한 사본》을 부분 이동으로
    # 보고 지웠고, 2차 시도는 남은 원본 조각만 옮겨 문헌 일부가 사라졌다(2026-10-11 전수).
    # rename은 되거나 안 되거나 둘 중 하나다.
    _rename_with_retry(source, dest, f"'{item_id}'을(를) 휴지통으로 옮기지", "원본은 그대로")
    return trash_name


def _rename_with_retry(source: Path, dest: Path, what: str, where_left: str) -> None:
    """폴더 이름 바꾸기를 몇 번 다시 해 본다. 끝내 안 되면 원인·해결이 든 PermissionError.

    입력: source·dest, 안내문 앞부분(《'x'을(를) 휴지통으로 옮기지》), 실패 때 남은 자리 설명.
    왜: Windows에서는 탐색기·동기화 프로그램이 잠깐 파일을 잡아 rename이 실패한다. 읽기 전용
    파일도 막는다. 휴지통으로 보낼 때·되돌릴 때 같은 방식을 쓴다(되돌리기만 한 번 시도로
    끝나 500이 나던 것, 2026-10-11 재확인).
    """
    import stat

    last_err: OSError | None = None
    for attempt in range(4):
        try:
            os.rename(source, dest)
            return
        except OSError as e:
            last_err = e
            if attempt == 0:
                # 읽기 전용 파일이 rename을 막는 경우가 있다 — 풀고 다시
                for root, _dirs, files in os.walk(str(source)):
                    for f in files:
                        try:
                            os.chmod(os.path.join(root, f), stat.S_IWRITE | stat.S_IREAD)
                        except OSError:
                            pass
            time.sleep(0.3 * (attempt + 1))  # 다른 프로그램이 파일을 놓을 시간을 준다
    raise PermissionError(
        f"{what} 못했습니다 — 다른 프로그램이 그 폴더의 파일을 쓰고 있습니다. "
        f"{where_left} 있습니다.\n"
        "→ 해결: 그 폴더를 연 탐색기·편집기·동기화 프로그램을 닫고 다시 시도하세요. "
        f"(원인: {last_err})"
    )


def _find_related_interpretations(library_path: Path, doc_id: str) -> list[str]:
    """특정 문헌을 참조하는 해석 저장소 ID 목록을 반환한다. (내부 유틸리티)

    왜 이 함수가 필요한가:
        문헌 삭제 시 이 문헌을 source_document_id로 참조하는 해석 저장소가 있으면
        프론트엔드에서 사용자에게 경고를 표시해야 한다.
    """
    interp_dir = library_path / "interpretations"
    if not interp_dir.exists():
        return []

    related = []
    for d in interp_dir.iterdir():
        if not d.is_dir():
            continue
        manifest_path = d / "manifest.json"
        if not manifest_path.exists():
            continue
        try:
            info = json.loads(manifest_path.read_text(encoding="utf-8"))
            if info.get("source_document_id") == doc_id:
                related.append(info.get("interpretation_id", d.name))
        except (json.JSONDecodeError, OSError):
            continue

    return related


def _parse_trash_entry(trash_folder: Path) -> dict | None:
    """휴지통 폴더 하나를 파싱하여 정보를 반환한다. (내부 유틸리티)

    폴더명 형식: "20260220T153000_원래id"
    manifest.json이 있으면 title도 읽어온다.
    """
    name = trash_folder.name
    parts = name.split("_", 1)
    if len(parts) < 2:
        return None

    timestamp_str, original_id = parts

    # manifest.json에서 제목 읽기 (있으면)
    title = original_id
    manifest_path = trash_folder / "manifest.json"
    if manifest_path.exists():
        try:
            info = json.loads(manifest_path.read_text(encoding="utf-8"))
            title = info.get("title", original_id)
        except (json.JSONDecodeError, OSError):
            pass

    # 타임스탬프 파싱
    try:
        trashed_at = (
            datetime.strptime(timestamp_str, "%Y%m%dT%H%M%S")
            .replace(tzinfo=timezone.utc)
            .isoformat()
        )
    except ValueError:
        trashed_at = None

    return {
        "trash_name": name,
        "original_id": original_id,
        "title": title,
        "trashed_at": trashed_at,
    }


def _write_json(path: Path, data: dict) -> None:
    """JSON을 원자적으로 저장한다. 정본은 core.document.write_json_atomic이다.

    왜 위임하는가: 같은 함수가 다섯 모듈에 복제돼 있었다. 한 곳만 안전하게
    고치면 나머지 넷은 그대로 위험한 채 남는다.
    """
    from .document import write_json_atomic

    write_json_atomic(path, data)


# ──────────────────────────────────────────────────────────
# Git 건강 검사 — .git 내부 파일 오염 탐지 및 수리
# ──────────────────────────────────────────────────────────


def check_git_health(library_path: str | Path) -> list[dict]:
    """서고 내 모든 git 저장소에서 .git/ 파일 오염 여부를 검사한다.

    목적: repo.index.add(["."])로 인해 .git/ 내부 파일이 인덱스에
          추가된 저장소를 찾아낸다. push 차단의 근본 원인.
    입력: library_path — 서고 루트 경로.
    출력: 오염된 저장소 목록. 각 항목은:
          {repo_id, repo_type, repo_path, contaminated_files: [str]}
          오염이 없으면 빈 리스트.
    """
    import git as gitmodule

    library_path = Path(library_path).resolve()
    results = []

    for repo_type in ("documents", "interpretations"):
        type_dir = library_path / repo_type
        if not type_dir.is_dir():
            continue

        for entry in type_dir.iterdir():
            if not entry.is_dir():
                continue
            git_dir = entry / ".git"
            if not git_dir.exists():
                continue

            try:
                repo = gitmodule.Repo(entry)
                # git ls-files로 추적 중인 파일 목록 가져오기
                tracked = repo.git.ls_files().splitlines()
                contaminated = [f for f in tracked if f.startswith(".git/") or f == ".git"]
                if contaminated:
                    results.append(
                        {
                            "repo_id": entry.name,
                            "repo_type": repo_type,
                            "repo_path": str(entry),
                            "contaminated_files": contaminated,
                        }
                    )
            except (gitmodule.InvalidGitRepositoryError, Exception):
                continue

    return results


def repair_git_contamination(repo_path: str | Path) -> dict:
    """오염된 저장소에서 .git/ 내부 파일을 인덱스에서 제거하고 커밋한다.

    목적: .git/ 파일이 추적 중인 저장소를 수리한다.
          git rm --cached 로 인덱스에서만 제거 (실제 .git/ 파일은 건드리지 않음).
    입력: repo_path — 수리할 저장소 경로.
    출력: {repaired: bool, method: str, files_removed: int, error: str | None}
    """
    import git as gitmodule

    repo_path = Path(repo_path).resolve()
    result = {"repaired": False, "method": "", "files_removed": 0, "error": None}

    try:
        repo = gitmodule.Repo(repo_path)
        tracked = repo.git.ls_files().splitlines()
        contaminated = [f for f in tracked if f.startswith(".git/") or f == ".git"]

        if not contaminated:
            result["method"] = "no_contamination"
            return result

        # 방법 1: git rm --cached 로 인덱스에서 제거 시도
        try:
            for f in contaminated:
                repo.git.execute(["git", "rm", "--cached", "--", f])
            result["method"] = "git_rm_cached"
        except gitmodule.GitCommandError:
            # 방법 2: update-index --force-remove
            try:
                for f in contaminated:
                    repo.git.execute(["git", "update-index", "--force-remove", "--", f])
                result["method"] = "update_index"
            except gitmodule.GitCommandError as e:
                result["error"] = str(e)
                return result

        # .gitignore에 .git 패턴이 없으면 추가 (재발 방지)
        gitignore_path = repo_path / ".gitignore"
        gitignore_content = ""
        if gitignore_path.exists():
            gitignore_content = gitignore_path.read_text(encoding="utf-8")
        if ".git" not in gitignore_content.splitlines():
            with open(gitignore_path, "a", encoding="utf-8") as f:
                if gitignore_content and not gitignore_content.endswith("\n"):
                    f.write("\n")
                f.write("# .git 내부 파일 추적 방지\n.git\n.git/\n")

        # 변경사항 커밋
        repo.git.add("-A")
        from core.git_commit_guard import commit_index, disable_repo_hooks

        disable_repo_hooks(repo)
        try:
            commit, hook_error = commit_index(repo, "fix: .git 내부 파일 추적 제거 (자동 수리)")
        except gitmodule.GitCommandError:
            commit, hook_error = True, None  # 변경사항이 없으면 무시
        if commit is None:
            # 인덱스에서는 이미 뺐지만 이력에 남지 않았다 — 고쳐진 것으로 알리지 않는다
            result["error"] = f"git 훅이 수리 커밋을 막았습니다: {hook_error}"
            return result

        result["repaired"] = True
        result["files_removed"] = len(contaminated)

    except Exception as e:
        result["error"] = str(e)

    return result

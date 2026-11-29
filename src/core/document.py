"""문헌(Document) 관리 모듈.

각 문헌은 원본 저장소(1~4층)에 해당하는 독립 git 저장소다.
platform-v7.md 섹션 10.1의 구조를 따른다:

    {doc_id}/
    ├── manifest.json          # 문헌 메타데이터 + parts + completeness
    ├── bibliography.json      # 서지정보 (처음엔 거의 비어 있음)
    ├── L1_source/             # 1층: 원본 이미지/PDF (불변)
    ├── L2_ocr/                # 2층: OCR 결과
    ├── L3_layout/             # 3층: 레이아웃 분석
    └── L4_text/               # 4층: 교정 텍스트
        ├── pages/
        ├── corrections/
        └── alignment/
"""

import difflib
import json
import logging
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import git

from core.git_commit_guard import blocked_result, commit_index, disable_repo_hooks, repo_lock
from core.repo_id import REPO_ID_PATTERN
from core.safe_path import check_part_id as _safe_part
from core.safe_path import check_repo_id as _safe_repo

# 문헌 ID 패턴 — 단일 진실원은 core/repo_id.py (기존 이름은 하위 호환 별칭)
_DOC_ID_PATTERN = REPO_ID_PATTERN


def add_document(
    library_path: str | Path,
    title: str,
    doc_id: str,
    files: list[str | Path] | None = None,
) -> Path:
    """문헌을 서고에 등록한다.

    목적: 원본 저장소 디렉토리 구조를 생성하고, 파일을 복사하고, git init 한다.
    입력:
        library_path — 서고 경로.
        title — 문헌 제목 (예: "蒙求").
        doc_id — 문헌 ID. 영문 소문자+숫자+밑줄 (예: "monggu").
        files — L1_source에 복사할 파일 경로 목록. None이면 빈 문헌.
    출력: 생성된 문헌 디렉토리의 Path.

    Raises:
        FileExistsError: 같은 doc_id의 문헌이 이미 존재할 때.
        ValueError: doc_id 형식이 올바르지 않을 때.
        FileNotFoundError: 지정된 파일이 없을 때.
    """
    library_path = Path(library_path).resolve()
    doc_path = library_path / "documents" / _safe_repo(doc_id)

    # doc_id 형식 검증
    if not _DOC_ID_PATTERN.match(doc_id):
        raise ValueError(
            f"문헌 ID 형식이 올바르지 않습니다: '{doc_id}'\n"
            "→ 해결: 영문 소문자로 시작하고, 소문자·숫자·밑줄만 사용하세요. (예: monggu, test_01)"
        )

    if doc_path.exists():
        raise FileExistsError(
            f"문헌이 이미 존재합니다: {doc_path}\n→ 해결: 다른 doc_id를 사용하세요."
        )

    # --- 디렉토리 구조 생성 (v7 §10.1) ---
    doc_path.mkdir(parents=True)
    (doc_path / "L1_source").mkdir()
    (doc_path / "L2_ocr").mkdir()
    (doc_path / "L3_layout").mkdir()
    l4 = doc_path / "L4_text"
    (l4 / "pages").mkdir(parents=True)
    (l4 / "corrections").mkdir()
    (l4 / "alignment").mkdir()

    # --- 파일 복사 → parts 구성 ---
    parts = []
    if files:
        for file_path in files:
            file_path = Path(file_path)
            if not file_path.exists():
                raise FileNotFoundError(
                    f"파일을 찾을 수 없습니다: {file_path}\n→ 해결: 파일 경로를 확인하세요."
                )
            dest = doc_path / "L1_source" / file_path.name
            try:
                shutil.copy2(file_path, dest)
            except PermissionError as e:
                raise ValueError(
                    f"파일 복사 권한이 없습니다: {file_path} → {dest}\n"
                    f"→ 원인: {e}\n"
                    "→ 해결: 파일 및 대상 폴더의 읽기/쓰기 권한을 확인하세요."
                ) from e
            except OSError as e:
                raise ValueError(
                    f"파일 복사 중 오류가 발생했습니다: {file_path} → {dest}\n"
                    f"→ 원인: {e}\n"
                    "→ 해결: 디스크 공간, 파일 경로 길이, 네트워크 드라이브 연결 상태를 확인하세요."
                ) from e
            part_id = f"vol{len(parts) + 1}"
            parts.append(
                {
                    "part_id": part_id,
                    "label": file_path.stem,
                    "file": f"L1_source/{file_path.name}",
                    "page_count": None,
                }
            )

    # --- manifest.json (manifest.schema.json 준수) ---
    manifest = {
        "document_id": doc_id,
        "title": title,
        "title_ko": None,
        "parts": parts,
        "completeness_status": "file_only",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "notes": None,
    }
    _write_json(doc_path / "manifest.json", manifest)

    # --- bibliography.json (초기: 제목만 채움, 나머지 null) ---
    bibliography = {"title": title}
    _write_json(doc_path / "bibliography.json", bibliography)

    # --- git init + .gitattributes ---
    # 정책: git-lfs를 사용하지 않는다. 항상 일반 binary로 추적한다.
    # 왜 LFS를 끄는가:
    #   사용자 환경(Windows + git + git-lfs 일부 조합)에서 .gitattributes에
    #   `*.pdf filter=lfs ...` 룰이 있으면 `git add` 시 LFS clean filter가 working
    #   tree의 PDF 파일을 NULL 바이트로 손상시키는 사례가 재현되었다 (660KB 정도의
    #   PDF가 전부 0x00 바이트로 채워진 채 디스크에 남음 → PDF.js "Invalid PDF
    #   structure"). 이미지(우리가 만든 PDF)는 작은 차이로 재현되지 않을 뿐이라
    #   이론적으로 동등 위험이다.
    #   v7 §5.1은 LFS를 권장하지만, 비개발자 연구자의 디스크 안전이 더 우선이다.
    #   git-lfs가 PATH에 있어도 이 문서 폴더에서는 LFS clean을 트리거하지 않는다.
    gitignore_content = (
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
    )
    (doc_path / ".gitignore").write_text(gitignore_content, encoding="utf-8")

    gitattributes_content = (
        "# git-lfs는 사용하지 않음 — 일반 binary로 안전하게 추적\n"
        "# (사용자 환경에서 LFS clean filter가 PDF working tree를 손상시키는 사례 회피)\n"
        "*.pdf binary\n"
        "*.jpg binary\n"
        "*.jpeg binary\n"
        "*.png binary\n"
        "*.tif binary\n"
        "*.tiff binary\n"
    )
    (doc_path / ".gitattributes").write_text(gitattributes_content, encoding="utf-8")

    repo = git.Repo.init(doc_path)

    # git hooks 비활성화 — system git template에 git-lfs 등이 설치된 환경에서
    # 새 repo의 .git/hooks/에 LFS hook이 복사되어, git-lfs 명령이 PATH에 없으면
    # post-commit 등이 실패해 commit 자체가 GitCommandError로 raise된다.
    # 우리는 이 문서 폴더의 git을 단순 버전 관리에만 쓰므로 모든 hook을 끈다.
    # 빈 디렉터리를 hooksPath로 지정하면 git이 hook을 찾지 못해 그냥 통과한다.
    # (사용자 전역 core.hooksPath의 훅도 같은 이유로 끈다 — core/git_commit_guard.py)
    disable_repo_hooks(repo)

    # 이 repo에서 git-lfs filter를 명시적으로 비활성화 — .gitattributes에 LFS 룰을
    # 안 넣었어도 system git config의 filter.lfs가 살아 있으면 어떤 git 동작에서
    # working tree를 만질 수 있다. `git lfs uninstall --local`은 .git/config에서
    # LFS filter 항목들을 제거한다(설치 안 됐으면 무해).
    import subprocess as _sp

    try:
        _sp.run(
            ["git", "-C", str(doc_path), "lfs", "uninstall", "--local"],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (FileNotFoundError, OSError):
        # git-lfs 명령이 없는 환경 — 무시. 어차피 LFS filter도 없을 것.
        pass

    # repo.git.add()는 실제 git 바이너리를 호출 — .git/ 내부를 추가하지 않음
    # (repo.index.add(["."])는 GitPython 저수준 API라 .git/도 추가해버림)
    repo.git.add("-A")
    # 위에서 훅을 껐으므로 막히지 않는 것이 정상이다. 그래도 사용자가 정한 훅이 막으면 알린다.
    _commit, _hook_error = commit_index(repo, f"feat: 문헌 등록 — {title}")
    if _commit is None:
        logging.getLogger(__name__).warning(
            "문헌 등록 커밋이 훅에 막힘(%s): %s", doc_id, _hook_error
        )

    # --- 서고 매니페스트 업데이트 ---
    _update_library_manifest(library_path, doc_id, title)

    return doc_path


def get_document_info(doc_path: str | Path) -> dict:
    """manifest.json을 읽어 반환한다.

    목적: 문헌의 메타데이터를 조회한다.
    입력: doc_path — 문헌 디렉토리 경로.
    출력: manifest.json의 내용 (dict).
    """
    doc_path = Path(doc_path).resolve()
    manifest_path = doc_path / "manifest.json"

    if not manifest_path.exists():
        raise FileNotFoundError(
            f"문헌을 찾을 수 없습니다: {manifest_path}\n→ 해결: 올바른 문헌 경로를 지정하세요."
        )

    return json.loads(manifest_path.read_text(encoding="utf-8"))


def list_pages(doc_path: str | Path) -> list[dict]:
    """L1_source/ 내의 파일(페이지) 목록을 반환한다.
    L1_source에 개별 페이지 파일이 없으면 L4_text/pages/의 .txt 파일을 폴백으로 사용한다.

    목적: 문헌의 원본 파일 목록을 조회한다.
         HWP 전용 문헌은 L1_source에 .hwpx 파일 하나만 있어서
         개별 페이지를 열거할 수 없으므로, L4_text/pages/의 텍스트 파일을 사용한다.
    입력: doc_path — 문헌 디렉토리 경로.
    출력: 파일 정보 dict의 리스트 (filename, size, suffix).
    """
    doc_path = Path(doc_path).resolve()
    source_dir = doc_path / "L1_source"

    pages = []
    if source_dir.exists():
        for f in sorted(source_dir.iterdir()):
            if f.is_file() and not f.name.startswith("."):
                pages.append(
                    {
                        "filename": f.name,
                        "size": f.stat().st_size,
                        "suffix": f.suffix,
                    }
                )

    # L1_source에 개별 페이지 파일(이미지/PDF 다수)이 아니라
    # HWP 등 단일 파일만 있으면, L4_text/pages/의 .txt를 폴백으로 사용한다.
    # 왜: HWP 가져오기 후 사이드바에 페이지 목록이 뜨려면 페이지 파일이 필요하다.
    page_suffixes = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}
    has_page_files = any(p["suffix"].lower() in page_suffixes for p in pages)

    if not has_page_files:
        l4_dir = doc_path / "L4_text" / "pages"
        if l4_dir.exists():
            l4_pages = []
            for f in sorted(l4_dir.iterdir()):
                if f.is_file() and f.suffix == ".txt" and not f.name.startswith("."):
                    l4_pages.append(
                        {
                            "filename": f.name,
                            "size": f.stat().st_size,
                            "suffix": f.suffix,
                            "source": "L4_text",  # L4에서 온 것임을 표시
                        }
                    )
            if l4_pages:
                return l4_pages

    return pages


def get_pdf_path(doc_path: str | Path, part_id: str) -> Path:
    """manifest의 parts에서 part_id에 해당하는 PDF 파일 경로를 반환한다.

    목적: PDF 뷰어에 파일을 서빙하기 위해 실제 파일 경로를 조립한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자 (예: "vol1").
    출력: PDF 파일의 절대 Path.
    왜 이렇게 하는가: manifest.json의 parts[].file은 상대 경로이므로,
                      doc_path와 합쳐서 절대 경로를 만들어야 한다.

    Raises:
        FileNotFoundError: 문헌 또는 해당 part_id를 찾을 수 없을 때.
    """
    doc_path = Path(doc_path).resolve()
    manifest = get_document_info(doc_path)

    for part in manifest.get("parts", []):
        if part["part_id"] == part_id:
            pdf_path = doc_path / part["file"]
            if not pdf_path.exists():
                raise FileNotFoundError(
                    f"PDF 파일을 찾을 수 없습니다: {pdf_path}\n"
                    "→ 해결: L1_source/ 디렉토리에 파일이 있는지 확인하세요."
                )
            return pdf_path

    available = [p["part_id"] for p in manifest.get("parts", [])]
    raise FileNotFoundError(
        f"권을 찾을 수 없습니다: part_id='{part_id}'\n→ 사용 가능한 part_id: {available}"
    )


def _text_file_path(doc_path: Path, part_id: str, page_num: int) -> Path:
    """텍스트 파일 경로를 조립한다. (내부 유틸리티)

    컨벤션: L4_text/pages/{part_id}_page_{NNN}.txt (NNN = 3자리 zero-padded)
    왜 이렇게 하는가: 다권본에서 각 권의 각 페이지를 고유하게 식별하기 위해
                      part_id + 페이지 번호를 결합한다.
    """
    filename = f"{_safe_part(part_id)}_page_{page_num:03d}.txt"
    return doc_path / "L4_text" / "pages" / filename


ROTATIONS = (0, 90, 180, 270)


def part_rotation(doc_path: str | Path, part_id: str | None) -> int:
    """이 권의 저장된 회전(시계 방향 도). 없거나 manifest가 없으면 0.

    입력: 문헌 경로, 권 id(None이면 첫 권). 출력: 0·90·180·270.
    목적: OCR·썸네일·내보내기·화면이 같은 값을 한 곳에서 읽는다(D-123).
    """
    try:
        manifest = get_document_info(doc_path)
    except FileNotFoundError:
        return 0
    parts = manifest.get("parts") or []
    for part in parts:
        if part_id is None or part.get("part_id") == part_id:
            rot = int(part.get("rotation") or 0)
            return rot if rot in ROTATIONS else 0
    return 0


def part_rotation_ranges(doc_path: str | Path, part_id: str | None) -> list[dict]:
    """권 안에서 회전이 다른 쪽 범위 목록 (D-126). [{"from", "to", "rotation"}] — 없으면 [].

    책 중간에 접은 그림·가로 표처럼 권의 회전과 다른 구간이 있다. 범위는 1부터 세고 양 끝을
    포함한다.
    """
    try:
        manifest = get_document_info(doc_path)
    except FileNotFoundError:
        return []
    for part in manifest.get("parts") or []:
        if part_id is None or part.get("part_id") == part_id:
            out = []
            for r in part.get("rotation_ranges") or []:
                try:
                    a, b, rot = int(r["from"]), int(r["to"]), int(r.get("rotation") or 0)
                except (KeyError, TypeError, ValueError):
                    continue
                if a <= b and rot in ROTATIONS:
                    out.append({"from": a, "to": b, "rotation": rot})
            return sorted(out, key=lambda r: r["from"])
    return []


def page_rotation(doc_path: str | Path, part_id: str | None, page_number: int) -> int:
    """이 쪽의 회전 — 범위(D-126)에 들면 그 값, 아니면 권의 회전(D-123). 출력: 0·90·180·270.

    쪽 이미지를 여는 곳·도장을 찍는 곳·도장을 견주는 곳이 **모두 이것**을 읽어야 한다.
    part_rotation을 읽으면 범위 구간에서만 좌표계가 어긋난다.
    """
    for r in part_rotation_ranges(doc_path, part_id):
        if r["from"] <= int(page_number) <= r["to"]:
            return r["rotation"]
    return part_rotation(doc_path, part_id)


def _merge_rotation_ranges(
    ranges: list[dict], a: int, b: int, rotation: int, base: int
) -> list[dict]:
    """[a, b]에 rotation을 놓고 나머지 범위를 잘라 붙인다. 권의 회전과 같은 조각은 없앤다.

    입력: 지금 범위 목록, 새 범위 양 끝(포함), 새 회전, 권의 회전.
    출력: 정리된 목록(인접·같은 값은 합침).
    """
    pieces: list[dict] = []
    for r in ranges:
        if r["to"] < a or r["from"] > b:
            pieces.append(dict(r))
            continue
        if r["from"] < a:
            pieces.append({"from": r["from"], "to": a - 1, "rotation": r["rotation"]})
        if r["to"] > b:
            pieces.append({"from": b + 1, "to": r["to"], "rotation": r["rotation"]})
    if rotation != base:
        pieces.append({"from": a, "to": b, "rotation": rotation})
    pieces = [p for p in pieces if p["rotation"] != base]
    pieces.sort(key=lambda r: r["from"])
    merged: list[dict] = []
    for p in pieces:
        if merged and merged[-1]["rotation"] == p["rotation"] and merged[-1]["to"] + 1 >= p["from"]:
            merged[-1]["to"] = max(merged[-1]["to"], p["to"])
        else:
            merged.append(p)
    return merged


def set_part_rotation(
    doc_path: str | Path,
    part_id: str,
    rotation: int,
    pages: tuple[int, int] | None = None,
) -> dict:
    """권의 회전을 manifest에 적는다(스키마 검증 뒤 원자적 쓰기). 출력: 바뀐 part dict.

    pages가 None이면 권 전체의 회전을 바꾸고 쪽 범위는 지운다(《전체》가 곧 새 기준이다).
    pages=(a, b)면 그 범위만 rotation으로 두고 권의 회전은 그대로다(D-126) — 범위가 권의 회전과
    같으면 범위 목록에서 빠진다.

    왜 지우지 않는가: 회전을 바꾸면 그 권의 L2·L3 좌표계가 어긋나지만, 지우는 것은
    사람이 정한다 — 이 함수는 적기만 하고 라우트가 《다시 OCR해야 할 쪽 수》를 알린다.
    """
    import jsonschema

    if rotation not in ROTATIONS:
        raise ValueError(f"회전은 0·90·180·270 중 하나여야 합니다: {rotation}")
    doc_path = Path(doc_path).resolve()
    manifest = get_document_info(doc_path)
    target = None
    for part in manifest.get("parts") or []:
        if part.get("part_id") == part_id:
            target = part
            break
    if target is None:
        raise FileNotFoundError(f"권을 찾을 수 없습니다: {part_id}")
    if pages is None:
        target["rotation"] = int(rotation)
        target.pop("rotation_ranges", None)
    else:
        a, b = int(pages[0]), int(pages[1])
        if a < 1 or b < a:
            raise ValueError(f"쪽 범위가 잘못되었습니다: {a}~{b} (1부터, 끝은 시작 이상)")
        count = target.get("page_count")
        if count and b > int(count):
            raise ValueError(f"쪽 범위가 권을 벗어납니다: {a}~{b} (이 권은 {count}쪽)")
        base = int(target.get("rotation") or 0)
        merged = _merge_rotation_ranges(
            part_rotation_ranges(doc_path, part_id), a, b, int(rotation), base
        )
        if merged:
            target["rotation_ranges"] = merged
        else:
            target.pop("rotation_ranges", None)
    schema_path = Path(__file__).resolve().parent.parent.parent / "schemas" / "source_repo"
    schema = json.loads((schema_path / "manifest.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(manifest, schema)
    write_json_atomic(doc_path / "manifest.json", manifest)
    return target


def get_page_text(doc_path: str | Path, part_id: str, page_num: int) -> dict:
    """특정 페이지의 텍스트를 읽어 반환한다.

    목적: L4_text/pages/ 에서 해당 페이지의 텍스트 파일을 읽는다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_num — 페이지 번호 (1부터 시작).
    출력: dict with document_id, part_id, page, text, file_path, exists.
    왜 이렇게 하는가: 텍스트가 아직 입력되지 않은 페이지도 있을 수 있으므로,
                      파일이 없으면 빈 문자열과 exists=false를 반환한다.
    """
    doc_path = Path(doc_path).resolve()
    manifest = get_document_info(doc_path)
    text_path = _text_file_path(doc_path, part_id, page_num)

    # doc_path 기준 상대 경로 (Windows/Unix 호환 슬래시)
    relative_path = text_path.relative_to(doc_path).as_posix()

    if text_path.exists():
        text = text_path.read_text(encoding="utf-8")
        return {
            "document_id": manifest["document_id"],
            "part_id": part_id,
            "page": page_num,
            "text": text,
            "file_path": relative_path,
            "exists": True,
        }

    return {
        "document_id": manifest["document_id"],
        "part_id": part_id,
        "page": page_num,
        "text": "",
        "file_path": relative_path,
        "exists": False,
    }


def save_page_text(
    doc_path: str | Path,
    part_id: str,
    page_num: int,
    text: str,
) -> dict:
    """특정 페이지의 텍스트를 저장한다.

    목적: L4_text/pages/ 에 텍스트 파일을 기록한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_num — 페이지 번호.
        text — 저장할 텍스트 내용.
    출력: dict with status, file_path, size.
    왜 이렇게 하는가: 사용자가 우측 에디터에서 텍스트를 입력하면,
                      이 함수가 호출되어 L4_text/pages/에 파일로 저장된다.
                      UTF-8 인코딩, LF 줄바꿈으로 통일한다.
    """
    doc_path = Path(doc_path).resolve()
    text_path = _text_file_path(doc_path, part_id, page_num)

    # L4_text/pages/ 디렉토리가 없으면 생성
    text_path.parent.mkdir(parents=True, exist_ok=True)

    # LF 줄바꿈으로 통일 (Windows CRLF → LF)
    normalized_text = text.replace("\r\n", "\n")
    old_text = text_path.read_text(encoding="utf-8") if text_path.exists() else None

    # 이 쪽에 교정 기록이 있으면 새 글 위로 옮겨 붙인다 (D-133, 2026-10-02 사고).
    # 확정본을 다시 쓰는 길(OCR 채우기·텍스트레이어 가져오기·LLM 교정 적용·일괄 교정·
    # 열람 탭 저장)은 모두 이 함수를 지나는데, 예전에는 교정 파일을 그대로 두었다.
    # 교정은 《옛 글의 몇 번째 글자》를 가리키므로 글이 바뀌면 조용히 안 먹거나,
    # 저장된 교정본(corrected_text)이 새 글을 통째로 가렸다.
    #
    # **글을 쓰기 전에** 계산한다. 교정 파일이 깨져 있으면 옮기지 못한 채로 알리고 글은 쓴다 —
    # 쓰고 나서 실패하면 글만 바뀌고 교정은 옛 자리에 남은 채 일괄 작업이 권 중간에 멈춘다
    # (2026-10-02 검토 지적).
    plan = None
    rebase_error = None
    if old_text is not None and old_text != normalized_text:
        try:
            plan = _plan_corrections_rebase(doc_path, part_id, page_num, old_text, normalized_text)
        except Exception as e:  # noqa: BLE001 — 교정 파일 문제로 확정본 쓰기를 막지 않는다
            rebase_error = f"{type(e).__name__}: {e}"
            logging.getLogger(__name__).warning(
                "교정 기록을 새 글 위로 옮기지 못했습니다(%s %s쪽): %s", part_id, page_num, e
            )

    # newline="" — Windows에서 write_text가 LF를 CRLF로 바꿔 쓰지 않게 한다
    with open(text_path, "w", encoding="utf-8", newline="") as f:
        f.write(normalized_text)

    rebased = None
    if plan is not None:
        try:
            save_page_corrections(doc_path, part_id, page_num, plan["data"])
            rebased = plan["summary"]
        except Exception as e:  # noqa: BLE001
            rebase_error = f"{type(e).__name__}: {e}"
            logging.getLogger(__name__).warning("옮긴 교정 기록을 쓰지 못했습니다: %s", e)

    relative_path = text_path.relative_to(doc_path).as_posix()
    result = {
        "status": "saved",
        "file_path": relative_path,
        "size": len(normalized_text.encode("utf-8")),
    }
    if rebased:
        result["corrections_rebased"] = rebased
        # 새 글과 맞춰 보지 못해 기록으로 옮긴 사람 교정이 있으면 따로 알린다 — 화면은 이것을
        # 경고로 띄운다(notifyCorrectionsRebase). 조용히 옮기면 사람은 교정이 사라졌다고 여긴다.
        if rebased.get("unmerged"):
            result["corrections_unmerged"] = {
                "count": rebased["unmerged"],
                "similarity": rebased.get("similarity"),
            }
    if rebase_error:
        result["corrections_rebase_error"] = rebase_error
    return result


def rebase_notice(page: int, save_result: dict) -> dict | None:
    """save_page_text 응답에서 사람에게 알릴 《교정 옮김》 소식만 꺼낸다(여러 쪽을 쓰는 길용).

    출력: {"page", "rebased"?, "unmerged"?, "error"?} 또는 None(알릴 것 없음).
    왜: 일괄 교정·텍스트레이어 가져오기처럼 쪽마다 save_page_text를 부르는 길은 쪽별 응답을 버렸다.
    그러면 화면이 《교정을 옮겼다/못 옮겼다》를 알릴 수 없다 — 사람이 모르면 고친 것이 닿지 않는다.
    화면은 응답의 `corrections_notices` 목록을 notifyCorrectionsRebase로 띄운다.
    """
    out: dict = {"page": page}
    reb = save_result.get("corrections_rebased")
    if reb and (reb.get("kept") or reb.get("history")):
        out["rebased"] = reb
    if save_result.get("corrections_unmerged"):
        out["unmerged"] = save_result["corrections_unmerged"]
    if save_result.get("corrections_rebase_error"):
        out["error"] = save_result["corrections_rebase_error"]
    return out if len(out) > 1 else None


def _hunks(a: str, b: str) -> list[tuple[int, int, str]]:
    """diff(a → b)의 바뀐 구간들. 출력: [(a 시작, a 끝, b의 글)] — a 좌표, 겹치지 않고 순서대로."""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [(i1, i2, b[j1:j2]) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal"]


def _hunks_conflict(x: tuple, y: tuple) -> bool:
    """두 구간(옛 글 좌표)이 같은 자리를 건드리는가. 입력: (시작, 끝, 새 글, …) 둘.

    범위끼리 겹치거나, 같은 자리에 둘 다 넣거나, 한쪽이 넣은 자리가 다른 쪽 범위 **안**이면 겹친다.
    넣은 자리가 **바꾸기** 범위의 경계(앞·뒤)이면 겹치지 않는다 — 이웃한 고침은 둘 다 산다.
    넣은 자리가 **지우기** 범위의 경계이면 겹친다(2026-10-05 검토 지적). 넣은 글은 이웃 글자에
    붙어 뜻을 갖는데, 그 이웃이 지워졌으면 어디에 붙일지 알 수 없다. 예전에는 옛 `…\\nIJKL` 끝에
    사람이 넣은 `M`이, 기계가 `ABCD`로 줄인 글의 끝에 붙어 `ABCDM`이 됐다(IJKL 줄의 M이 ABCD 줄로).
    바꾸기는 그 자리에 새 글이 있어 붙을 이웃이 남는다.
    """
    (a1, b1), (a2, b2) = x[:2], y[:2]
    if a1 == b1 and a2 == b2:
        return a1 == a2
    if a1 == b1:
        if len(y) > 2 and y[2] == "":
            return a2 <= a1 <= b2
        return a2 < a1 < b2
    if a2 == b2:
        if len(x) > 2 and x[2] == "":
            return a1 <= a2 <= b1
        return a1 < a2 < b1
    return max(a1, a2) < min(b1, b2)


# ── 사람 판이 이기지 않는 두 경우 (2026-10-05 검토 지적) ──
#
# 《겹치면 사람 판》은 사람이 고친 만큼을 지키려는 규칙이다. 그런데 옛 글과 새 글이 거의 다르면
# 겹친 묶음이 쪽 전체가 되어, 한 글자 고침을 지키려고 **옛 글 전체를 되살렸다**(옛 `ABCDEFGH`,
# 사람 `ABXDEFGH`, 새 OCR `PQRSTUVW` → `ABXDEFGH`). 확정본 파일은 새 OCR인데 교정본이 옛 글로
# 되돌려, 열람 탭과 교정 탭·내보내기가 다른 글을 보였고 새 OCR은 아무 말 없이 버려졌다.
# 그런 자리에서는 병합하지 않는다 — 새 글을 쓰고, 사람 교정은 **기록**(char_index 없는 교정 항목,
# D-133의 《기록》과 같은 보존 수단)으로 옮기고, 응답의 `corrections_unmerged`로 알린다.
#
# (1) 쪽 단위 — 옛 글과 새 글이 《같은 글의 두 판》으로 맞춰지지 않으면 자리 좌표가 뜻이 없다.
#     잣대: 공통 글자 수(SequenceMatcher 일치 블록 합) / 짧은 쪽 길이. 짧은 쪽으로 나누는 것은
#     기계가 글을 늘리거나 줄이기만 한 경우(뒤에 줄이 붙음·잘린 꼬리 제거)를
#     《다른 글》로 보지 않기 위해서다.
#     값 0.35의 근거(2026-10-05 실측, 실제 서고 doc_2026 읽기 전용):
#     같은 책의 **서로 다른 쪽** 342쌍
#     (앞 600자)이 p95 0.13·최대 0.33. 그 위로 여유를 두었다. 같은 쪽을 배치가 바뀐 채 다시 OCR한
#     30쌍은 0.09~0.53이었다 — 그중 0.35 미만은 기록으로, 그 이상은 아래 (2)가 묶음마다 거른다.
# (2) 묶음 단위 — 겹친 묶음에서 사람 판을 쓰면 기계가 그 묶음에서 바꾼 것을 버린다. 버리는 양이
#     사람이 바꾼 양의 2배+2글자를 넘으면 사람 판을 쓰지 않는다(그 묶음의 사람 고침은 기록으로).
#     위 30쌍에 한 글자 고침을 심어 보니(150회) 옛 판의 병합이 새 글에 없는 옛 글을 8~672자
#     되살렸다(줄 순서가 바뀐 쪽에서 같은 줄이 두 번 나온다). D-133의 겹침 예(사람 2자·기계 3자,
#     `AbCdE`/`AXYZE`)와 《같은 자리를 서로 다르게 읽음》(2자·2자)은 사람 판으로 남는다.
#     2배+2는 《기계가 사람 고침 둘레를 몇 글자 더 읽어 바꾼 것》까지는 사람 판이 덮는 여유다.
_UNMERGE_SIMILARITY = 0.35
_HUMAN_WINS_FACTOR = 2
_HUMAN_WINS_SLACK = 2


def _alignment_similarity(a: str, b: str) -> float:
    """두 글이 같은 글의 두 판으로 맞춰지는 정도. 출력: 공통 글자 수 / 짧은 쪽 길이(0~1)."""
    if not a or not b:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    common = sum(m.size for m in sm.get_matching_blocks())
    return common / min(len(a), len(b))


def _hunk_size(h: tuple) -> int:
    """구간이 바꾼 글자 수 — 지운 것과 넣은 것 중 큰 쪽."""
    return max(h[1] - h[0], len(h[2]))


def _three_way(base: str, human: str, machine: str) -> str:
    """`_three_way_detail`의 합친 글만. 규칙은 그 함수에."""
    return _three_way_detail(base, human, machine)[0]


def _three_way_detail(
    base: str, human: str, machine: str
) -> tuple[str, list[tuple[int, int, str]], float]:
    """옛 글(base)에서 사람 판(human)과 기계 판(machine)을 합친다 — 글자 단위 3-way 병합.

    규칙:
        - 한쪽만 고친 자리는 그 고침을 쓴다(사람이 안 건드린 자리의 기계 고침이 들어온다).
        - 둘이 같은 자리를 건드렸으면 그 자리 묶음 전체를 **사람 판**으로 쓴다 — 사람이 그 안에서
          손대지 않은 옛 글자도 사람 판에 있는 그대로 남는다(예전 구현은 넓힌 범위를 사람이 바꾼
          조각으로만 채워 그 글자를 지웠다, 2026-10-02 검토 지적).
        - 둘이 똑같이 고쳤으면 한 번만 쓴다(같은 글자를 둘 다 넣으면 두 번 들어가던 것).
        - 같은 자리에 **서로 다른 글을 넣기만** 했으면 겹친 것이 아니다 — 둘 다 넣는다. 기계 글이
          앞, 사람 글이 뒤다(사람이 넣은 글은 뒤따르는 원문 글자에 붙는다). 예: 기계가 쪽 맨 앞에
          《序》 줄을 더하고 사람이 첫 글자 앞에 《文化甲戌》을 넣었으면 《序\\n文化甲戌春…》.
        - 옛 글이 **비어 있으면** 사람 판이 통째로 이긴다 — 빈 쪽을 사람이 옮겨 적은 뒤 OCR이 채우면
          두 글이 겹쳐 붙으면 안 된다.
        - 같은 자리 넣기에서 한쪽이 다른 쪽의 **앞 조각이나 뒤 조각**이면 긴 쪽 하나만 넣는다
          (사람 `之`·기계 `之也` → `之也`, 예전에는 `之也之`). 《둘 다 넣는다》의 뜻이 합집합이므로,
          짧은 쪽이 긴 쪽에 그대로 들어 있으면 긴 쪽이 합집합이다. 사람 판을 고르지 않는 것은
          넣기끼리는 서로를 지우지 않기 때문이다(겹친 바꾸기와 다르다). 가운데 조각은 따로 넣은
          글일 수 있어 두지 않는다.
        - 옛 글과 새 글이 맞춰지지 않거나, 겹친 묶음에서 사람 판이 기계 고침을 너무 많이 버리면
          병합하지 않는다 — 위 《사람 판이 이기지 않는 두 경우》 참조.

    출력: (합친 글, 병합하지 못한 사람 구간 [(옛 시작, 옛 끝, 사람 글)], 쪽 맞춤 정도).
    """
    if not base:
        return (human if human else machine), [], 1.0
    hs = [(a, b, r, "h") for a, b, r in _hunks(base, human)]
    if not hs:
        return machine, [], 1.0
    similarity = _alignment_similarity(base, machine)
    if similarity < _UNMERGE_SIMILARITY:
        return machine, [(a, b, r) for a, b, r, _ in hs], similarity
    dropped: list[tuple[int, int, str]] = []
    ms = [(a, b, r, "m") for a, b, r in _hunks(base, machine)]
    allh = sorted(hs + ms, key=lambda t: (t[0], t[1]))
    out: list[str] = []
    pos = 0
    i = 0
    while i < len(allh):
        cluster = [allh[i]]
        lo, hi = allh[i][0], allh[i][1]
        j = i + 1
        while j < len(allh) and any(_hunks_conflict(allh[j], c) for c in cluster):
            cluster.append(allh[j])
            lo, hi = min(lo, allh[j][0]), max(hi, allh[j][1])
            j += 1
        out.append(base[pos:lo])

        def version(src: str, lo=lo, hi=hi, cluster=cluster) -> str:
            seg, p = [], lo
            for a, b, r, s in cluster:
                if s != src:
                    continue
                seg.append(base[p:a])
                seg.append(r)
                p = b
            seg.append(base[p:hi])
            return "".join(seg)

        srcs = {c[3] for c in cluster}
        if srcs == {"m"}:
            out.append(version("m"))
        elif srcs == {"h"}:
            out.append(version("h"))
        else:
            hv, mv = version("h"), version("m")
            if hv == mv:
                out.append(hv)  # 같은 고침 — 한 번만
            elif all(c[0] == c[1] for c in cluster):
                # 같은 자리에 넣기만 했다 — 둘 다(기계 앞, 사람 뒤).
                # 한쪽이 다른 쪽의 앞·뒤 조각이면 긴 쪽만
                if mv.startswith(hv) or mv.endswith(hv):
                    out.append(mv)
                elif hv.startswith(mv) or hv.endswith(mv):
                    out.append(hv)
                else:
                    out.append(mv + hv)
            else:
                h_size = sum(_hunk_size(c) for c in cluster if c[3] == "h")
                m_size = sum(_hunk_size(c) for c in cluster if c[3] == "m")
                if m_size <= _HUMAN_WINS_FACTOR * h_size + _HUMAN_WINS_SLACK:
                    out.append(hv)  # 겹치면 사람 판
                else:
                    # 사람 판이 기계가 새로 읽은 글을 너무 많이 버린다
                    # — 기계 판, 사람 고침은 기록으로
                    out.append(mv)
                    dropped.extend((c[0], c[1], c[2]) for c in cluster if c[3] == "h")
        pos = hi
        i = j
    out.append(base[pos:])
    return "".join(out), dropped, similarity


def _plan_corrections_rebase(
    doc_path: Path, part_id: str, page_num: int, old_base: str, new_base: str
) -> dict | None:
    """확정본이 옛 글 → 새 글로 바뀔 때, 사람 교정을 새 글 위로 옮긴 교정 파일 내용을
    만든다(쓰지 않는다).

    출력: {"data": 새 교정 파일 내용, "summary": {kept, history}} 또는 None(옮길 것이 없다).

    방법: 사람이 본 교정본(저장된 corrected_text, 없으면 교정 적용) = 사람 판,
    새 확정본 = 기계 판으로 `_three_way` 병합 → 새 교정본. 교정 목록은
    diff(새 확정본 → 새 교정본)로 다시 만들고, 옛 교정의 유형·비고는 **자리와
    교정문이 맞는** 옛 항목에서 옮겨 온다(교정문만 보면 지우기 《》가 모두 첫
    항목의 유형을 물려받는다).
    옛 글에 맞지 않는 항목(일괄 교정의 《이미 본문에 반영함》 기록, 낡은 항목)은
    지우지 않고 **기록으로** 남긴다 — char_index를 비워 다시 적용되지 않게 한다
    (새 글의 엉뚱한 자리에 우연히 맞아 두 번 적용되는 것을 막는다).
    블록·행 좌표 교정(옛 형식)은 자리를 옮길 수 없어 그대로 둔다.
    """
    corr_path = _corrections_file_path(doc_path, part_id, page_num)
    if not corr_path.exists():
        return None
    data = json.loads(corr_path.read_text(encoding="utf-8"))
    corrections = data.get("corrections") or []
    stored = data.get("corrected_text")
    flat = [c for c in corrections if c.get("block_id") is None and c.get("line") is None]
    others = [c for c in corrections if not (c.get("block_id") is None and c.get("line") is None)]
    if not flat and stored is None:
        return None

    def applies(c: dict) -> bool:
        i, o = c.get("char_index"), c.get("original_ocr") or ""
        return i is not None and old_base[i : i + len(o)] == o

    live = [c for c in flat if applies(c)]
    history = [{**c, "char_index": None} for c in flat if not applies(c)]

    human = stored if stored is not None else _apply_corrections_to_text(old_base, live)
    new_human, dropped, similarity = _three_way_detail(old_base, human, new_base)

    # 병합하지 못한 사람 구간 → 기록(char_index 없음). 지우지도, 새 글에 억지로 붙이지도 않는다.
    # 같은 구간을 가리키는 옛 항목이 있으면 그 유형·비고·교정자를 그대로 옮기고, 비고 앞에
    # 《언제·왜·옛 글 어디였나》를 붙인다 — 확정본이 바뀌어 옛 글은 사라지므로
    # 앞뒤 글자가 유일한 자리 단서다.
    dropped_live: set[int] = set()
    unmerged: list[dict] = []
    today = datetime.now().date().isoformat()
    for a, b, r in dropped:
        orig = old_base[a:b]
        k = next(
            (
                k
                for k, c in enumerate(live)
                if k not in dropped_live
                and c["char_index"] == a
                and (c.get("original_ocr") or "") == orig
                and (c.get("corrected") or "") == r
            ),
            None,
        )
        if k is not None:
            dropped_live.add(k)
            src = live[k]
        else:
            src = {
                "page": page_num, "block_id": None, "line": None, "type": "ocr_error",
                "original_ocr": orig, "corrected": r, "corrected_by": "human",
                "confidence": None, "note": None,
            }  # fmt: skip

        def ctx(s: str) -> str:
            return s.replace("\n", "↵")

        why = (
            f"[{today}] 확정본이 다시 쓰일 때 새 글에서 같은 자리를 찾지 못해 기록으로 옮김 — "
            f"옛 확정본 {a}번째 글자, 앞뒤 《{ctx(old_base[max(0, a - 6) : a])}|"
            f"{ctx(orig)}|{ctx(old_base[b : b + 6])}》"
        )
        note = f"{why} / {src['note']}" if src.get("note") else why
        unmerged.append({**src, "char_index": None, "note": note})

    # 옛 자리 → 새 자리 (메타데이터를 옮길 짝 찾기용)
    base_ops = difflib.SequenceMatcher(None, old_base, new_base, autojunk=False).get_opcodes()

    def moved(pos: int) -> int:
        for tag, i1, i2, j1, j2 in base_ops:
            if i1 <= pos < i2 or (pos == i2 == i1):
                return j1 + (pos - i1 if tag == "equal" else 0)
        return len(new_base) if pos >= len(old_base) else pos

    auto = _diff_to_corrections(new_base, new_human, page_num)
    used: set[int] = set(dropped_live)  # 기록으로 간 항목은 새 자리의 짝이 될 수 없다
    merged = []
    for a in auto:
        match = None
        for k, c in enumerate(live):
            if k in used or (c.get("corrected") or "") != a["corrected"]:
                continue
            if abs(moved(c["char_index"]) - a["char_index"]) <= 2:
                match = k
                break
        if match is not None:
            used.add(match)
            merged.append(
                {**live[match], "char_index": a["char_index"], "original_ocr": a["original_ocr"]}
            )
        else:
            merged.append(a)

    data = {k: v for k, v in data.items() if not k.startswith("_")}
    data["corrections"] = merged + history + unmerged + others
    # 사람 고침이 하나도 새 글에 남지 않았으면 교정본을 따로 들고 있을 까닭이 없다(새 확정본과 같다)
    data["corrected_text"] = new_human if stored is not None and new_human != new_base else None
    summary = {"kept": len(merged), "history": len(history) + len(unmerged)}
    if unmerged:
        summary["unmerged"] = len(unmerged)
        summary["similarity"] = round(similarity, 2)
    return {"data": data, "summary": summary}


def _layout_file_path(doc_path: Path, part_id: str, page_num: int) -> Path:
    """L3 레이아웃 파일 경로를 조립한다. (내부 유틸리티)

    컨벤션: L3_layout/{part_id}_page_{NNN}.json (NNN = 3자리 zero-padded)
    왜 이렇게 하는가: L4_text와 동일한 네이밍 규칙을 사용하여 일관성을 유지한다.
    """
    filename = f"{_safe_part(part_id)}_page_{page_num:03d}.json"
    return doc_path / "L3_layout" / filename


def get_page_layout(doc_path: str | Path, part_id: str, page_num: int) -> dict:
    """특정 페이지의 레이아웃(LayoutBlock 목록)을 읽어 반환한다.

    목적: L3_layout/ 에서 해당 페이지의 레이아웃 JSON 파일을 읽는다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_num — 페이지 번호 (1부터 시작).
    출력: layout_page.schema.json 형식의 dict.
          파일이 없으면 빈 blocks 배열과 exists=false를 반환한다.
    왜 이렇게 하는가: 레이아웃이 아직 작성되지 않은 페이지도 있으므로,
                      파일이 없으면 기본 구조를 반환한다.
    """
    doc_path = Path(doc_path).resolve()
    manifest = get_document_info(doc_path)
    layout_path = _layout_file_path(doc_path, part_id, page_num)

    relative_path = layout_path.relative_to(doc_path).as_posix()

    if layout_path.exists():
        data = json.loads(layout_path.read_text(encoding="utf-8"))
        data["_meta"] = {
            "document_id": manifest["document_id"],
            "file_path": relative_path,
            "exists": True,
        }
        return data

    # 파일이 없으면 빈 레이아웃 반환
    return {
        "part_id": part_id,
        "page_number": page_num,
        "image_width": None,
        "image_height": None,
        "analysis_method": None,
        "blocks": [],
        "_meta": {
            "document_id": manifest["document_id"],
            "file_path": relative_path,
            "exists": False,
        },
    }


def save_page_layout(
    doc_path: str | Path,
    part_id: str,
    page_num: int,
    layout_data: dict,
) -> dict:
    """특정 페이지의 레이아웃을 저장한다.

    목적: L3_layout/ 에 레이아웃 JSON 파일을 기록한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_num — 페이지 번호.
        layout_data — layout_page.schema.json 형식의 dict.
    출력: dict with status, file_path, block_count.
    왜 이렇게 하는가: 레이아웃 편집기에서 사용자가 LayoutBlock을 그리고 저장하면,
                      이 함수가 호출되어 L3_layout/에 JSON으로 기록된다.
                      저장 전에 jsonschema로 검증하여, 잘못된 데이터가 저장되지 않도록 한다.

    Raises:
        jsonschema.ValidationError: 스키마 검증 실패 시.
    """
    import jsonschema

    doc_path = Path(doc_path).resolve()
    # 이 좌표계가 어느 회전에서 만들어졌는지 도장을 찍는다(D-123·D-126 쪽 범위). 화면은 권의
    # 회전을 몰라도 된다
    layout_data["rotation"] = page_rotation(doc_path, part_id, page_num)
    layout_path = _layout_file_path(doc_path, part_id, page_num)

    # L3_layout/ 디렉토리가 없으면 생성
    layout_path.parent.mkdir(parents=True, exist_ok=True)

    # 스키마 검증
    schema_path = (
        Path(__file__).resolve().parent.parent.parent
        / "schemas"
        / "source_repo"
        / "layout_page.schema.json"
    )
    if schema_path.exists():
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        # _meta 필드는 내부용이므로 검증 전에 제거
        validate_data = {k: v for k, v in layout_data.items() if not k.startswith("_")}
        jsonschema.validate(instance=validate_data, schema=schema)

    # _meta 필드 제거 후 저장
    save_data = {k: v for k, v in layout_data.items() if not k.startswith("_")}
    _write_json(layout_path, save_data)

    relative_path = layout_path.relative_to(doc_path).as_posix()
    return {
        "status": "saved",
        "file_path": relative_path,
        "block_count": len(save_data.get("blocks", [])),
    }


def get_bibliography(doc_path: str | Path) -> dict:
    """문헌의 서지정보(bibliography.json)를 읽어 반환한다.

    목적: 문헌의 서지정보를 조회한다.
    입력: doc_path — 문헌 디렉토리 경로.
    출력: bibliography.json의 내용 (dict). 파일이 없으면 기본 구조 반환.
    왜 이렇게 하는가: 서지정보는 처음에는 거의 비어 있을 수 있고,
                      나중에 파서나 수동 입력으로 채워진다.
    """
    doc_path = Path(doc_path).resolve()
    bib_path = doc_path / "bibliography.json"

    if bib_path.exists():
        return json.loads(bib_path.read_text(encoding="utf-8"))

    # 파일이 없으면 manifest에서 제목만 가져와 기본 구조 반환
    manifest = get_document_info(doc_path)
    return {"title": manifest.get("title")}


def save_bibliography(doc_path: str | Path, bibliography: dict) -> dict:
    """문헌의 서지정보를 저장한다.

    목적: bibliography.json을 갱신한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        bibliography — bibliography.schema.json 형식의 dict.
    출력: {status: "saved", file_path}.
    왜 이렇게 하는가: 파서가 외부 소스에서 가져온 서지정보를 저장하거나,
                      사용자가 수동으로 편집한 내용을 저장할 때 사용한다.
                      저장 전에 jsonschema로 검증하여 잘못된 데이터를 방지한다.
    """
    import jsonschema

    doc_path = Path(doc_path).resolve()
    bib_path = doc_path / "bibliography.json"

    # 검증 전 정리: 값이 전부 null인 하위 객체는 null로 축약.
    # 예: {"call_number": null, "category": null} → null
    # 왜: LLM 파서가 빈 필드를 null로 채워서 반환하는데,
    #      additionalProperties 객체에 null만 있으면 의미 없고 스키마 검증도 번거로움.
    def _collapse_null_only_dicts(obj):
        if not isinstance(obj, dict):
            return obj
        cleaned = {}
        for k, v in obj.items():
            if isinstance(v, dict):
                # 재귀 정리
                v = _collapse_null_only_dicts(v)
                # 모든 값이 None이면 dict 자체를 None으로
                if v and all(val is None for val in v.values()):
                    v = None
            cleaned[k] = v
        return cleaned

    bibliography = _collapse_null_only_dicts(bibliography)

    # 스키마 검증
    schema_path = (
        Path(__file__).resolve().parent.parent.parent
        / "schemas"
        / "source_repo"
        / "bibliography.schema.json"
    )
    if schema_path.exists():
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.validate(instance=bibliography, schema=schema)

    _write_json(bib_path, bibliography)

    relative_path = bib_path.relative_to(doc_path).as_posix()
    return {
        "status": "saved",
        "file_path": relative_path,
    }


def _corrections_file_path(doc_path: Path, part_id: str, page_num: int) -> Path:
    """교정 파일 경로를 조립한다. (내부 유틸리티)

    컨벤션: L4_text/corrections/{part_id}_page_{NNN}_corrections.json
    왜 이렇게 하는가: 교정 데이터를 텍스트 파일과 분리하여 저장하면,
                      텍스트 원본과 교정 기록을 독립적으로 관리할 수 있다.
                      네이밍 규칙은 L4_text/pages, L3_layout과 동일하게 유지한다.
    """
    filename = f"{_safe_part(part_id)}_page_{page_num:03d}_corrections.json"
    return doc_path / "L4_text" / "corrections" / filename


def get_page_corrections(doc_path: str | Path, part_id: str, page_num: int) -> dict:
    """특정 페이지의 교정 기록을 읽어 반환한다.

    목적: L4_text/corrections/ 에서 해당 페이지의 교정 JSON 파일을 읽는다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_num — 페이지 번호 (1부터 시작).
    출력: corrections.schema.json 형식의 dict + _meta.
          파일이 없으면 빈 corrections 배열과 exists=false를 반환한다.
    왜 이렇게 하는가: 교정이 아직 진행되지 않은 페이지도 있으므로,
                      파일이 없으면 기본 구조를 반환한다.
    """
    doc_path = Path(doc_path).resolve()
    manifest = get_document_info(doc_path)
    corr_path = _corrections_file_path(doc_path, part_id, page_num)

    relative_path = corr_path.relative_to(doc_path).as_posix()

    if corr_path.exists():
        data = json.loads(corr_path.read_text(encoding="utf-8"))
        data["_meta"] = {
            "document_id": manifest["document_id"],
            "file_path": relative_path,
            "exists": True,
        }
        return data

    # 파일이 없으면 빈 교정 반환
    return {
        "part_id": part_id,
        "corrections": [],
        "_meta": {
            "document_id": manifest["document_id"],
            "file_path": relative_path,
            "exists": False,
        },
    }


def get_corrected_text(doc_path: str | Path, part_id: str, page_num: int) -> dict:
    """교정이 적용된 텍스트를 반환한다.

    목적: L4_text/pages/의 원본 텍스트에 L4_text/corrections/의 교정 기록을
          적용하여, "교정된 텍스트"를 생성한다. 편성(composition) 단계에서
          단위를 만들 때 이 텍스트를 사용한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_num — 페이지 번호 (1부터 시작).
    출력:
        {
            "document_id": str,
            "part_id": str,
            "page": int,
            "original_text": str,      — 교정 전 원본
            "corrected_text": str,     — 교정 적용 후 텍스트
            "correction_count": int,   — 적용된 교정 건수
            "blocks": [                — 블록별 교정 텍스트 (L3 있을 때)
                {
                    "block_id": str,
                    "original_text": str,
                    "corrected_text": str,
                    "corrections_applied": int,
                },
                ...
            ]
        }

    왜 이렇게 하는가:
        교정 에디터는 원본을 건드리지 않고 교정 기록만 저장한다.
        표점·현토 등 후속 작업에서는 "교정된 텍스트"가 필요하므로,
        이 함수가 원본 + 교정 기록을 합쳐 교정된 텍스트를 생성한다.
    """
    doc_path = Path(doc_path).resolve()
    manifest = get_document_info(doc_path)

    # 원본 텍스트 로드
    text_result = get_page_text(doc_path, part_id, page_num)
    original_text = text_result["text"]

    # 교정 기록 로드
    corr_result = get_page_corrections(doc_path, part_id, page_num)
    corrections = corr_result.get("corrections", [])

    # L3 레이아웃 로드 (블록별 분리를 위해)
    layout_result = get_page_layout(doc_path, part_id, page_num)
    blocks_meta = layout_result.get("blocks", [])

    # 전체 텍스트에 교정 적용
    # 우선순위: stored corrected_text > corrections 적용으로 계산
    # 왜 이렇게 하는가:
    #   자유편집 모드에서는 corrected_text가 직접 저장된다.
    #   이 경우 corrections를 다시 적용할 필요 없이 바로 사용한다.
    #   stored corrected_text가 없으면 기존 방식으로 폴백한다.
    stored_corrected = corr_result.get("corrected_text")
    if stored_corrected is not None:
        corrected_text = stored_corrected
    else:
        corrected_text = _apply_corrections_to_text(original_text, corrections)

    # 블록별 교정 텍스트 생성
    # 전략: 페이지 전체 기준 교정(block_id=null)은 전체 텍스트에 적용 후 분리,
    #        블록 지정 교정(block_id 있음)은 블록별로 따로 적용.
    # 왜 이렇게 하는가: block_id=null 교정의 char_index는 페이지 전체 기준이고,
    #   block_id 지정 교정의 char_index는 블록 내부 기준이므로 분리 처리해야 한다.
    page_corrs = [c for c in corrections if c.get("block_id") is None]
    block_specific_corrs = [c for c in corrections if c.get("block_id") is not None]

    # 1단계: 페이지 전체 기준 교정을 전체 텍스트에 적용 후 블록 분리
    page_corrected = _apply_corrections_to_text(original_text, page_corrs)
    orig_block_texts = _split_text_by_blocks(original_text, blocks_meta)
    corr_block_texts = _split_text_by_blocks(page_corrected, blocks_meta)

    result_blocks = []
    for i, bt in enumerate(orig_block_texts):
        # 페이지 교정이 적용된 블록 텍스트
        corr_bt = corr_block_texts[i] if i < len(corr_block_texts) else bt
        # 2단계: 블록 지정 교정을 추가 적용 (block-local char_index)
        this_block_corrs = [c for c in block_specific_corrs if c.get("block_id") == bt["block_id"]]
        final_text = _apply_corrections_to_text(corr_bt["text"], this_block_corrs, block_local=True)
        result_blocks.append(
            {
                "block_id": bt["block_id"],
                "block_type": bt.get("block_type", "main_text"),
                "original_text": bt["text"],
                "corrected_text": final_text,
                "corrections_applied": len(this_block_corrs)
                + (1 if bt["text"] != corr_bt["text"] else 0),
            }
        )

    return {
        "document_id": manifest["document_id"],
        "part_id": part_id,
        "page": page_num,
        "original_text": original_text,
        "corrected_text": corrected_text,
        "correction_count": len(corrections),
        "blocks": result_blocks,
    }


def _apply_corrections_to_text(
    text: str, corrections: list[dict], block_local: bool = False
) -> str:
    """텍스트에 교정 기록을 적용한다. (내부 유틸리티)

    왜 이렇게 하는가:
        교정 기록의 line/char_index를 사용하여 원본 텍스트의 해당 위치를
        찾아 교정문으로 치환한다. 교정 기록이 없으면 원본 그대로 반환.

    block_local이 True이면 line/char_index가 블록 내부 기준이라고 간주한다.
    """
    if not corrections:
        return text

    lines = text.split("\n")

    # 교정을 역순으로 적용 (뒤에서부터 치환해야 인덱스가 밀리지 않음)
    # line + char_index 기준으로 정렬 후 역순.
    #
    # 같은 자리의 순서 (2026-10-05 검토 지적): 넣기(원문 "")는 《그 자리 글자 앞》에 들어가고
    # 바꾸기는 《그 자리 글자》를 바꾼다 — 둘 다 옛 글 좌표라 둘 다 먹어야 한다. 예전에는
    # [넣기, 바꾸기] 순서면 넣기를 먼저 해 그 자리에 넣은 글이 와서 바꾸기가 원문 확인에 실패해
    # 건너뛰어졌다(ABCDEF → ABXCDEF). 화면(글자 교정 보기 _renderCharsIntoElement)은 둘 다 그려
    # ABXYDEF였다. 화면이 맞다 — 그래서 뒤에서부터 적용할 때 같은 자리는 바꾸기를 먼저 한다.
    # 같은 자리 넣기 여럿은 화면처럼 목록 순서대로 보이게 뒤의 것부터 넣고, 같은 자리 바꾸기
    # 여럿은 화면처럼 앞의 것이 이기게 앞의 것부터 한다.
    # 화면의 글 만들기(_applyCorrectionsLocally)도 같다.
    def _order(item: tuple[int, dict]) -> tuple:
        pos, c = item
        is_range = 1 if (c.get("original_ocr") or "") else 0
        return (
            c.get("line") or 0,
            c.get("char_index") or 0,
            is_range,
            -pos if is_range else pos,
        )

    sorted_corrs = [c for _, c in sorted(enumerate(corrections), key=_order, reverse=True)]

    for corr in sorted_corrs:
        line_num = corr.get("line")
        char_idx = corr.get("char_index")
        original_ocr = corr.get("original_ocr", "")
        corrected = corr.get("corrected", "")

        if char_idx is None:
            continue

        if line_num is not None:
            # 줄+글자 좌표 방식
            if line_num < 0 or line_num >= len(lines):
                continue
            line = lines[line_num]
            end_idx = char_idx + len(original_ocr)
            if end_idx <= len(line) and line[char_idx:end_idx] == original_ocr:
                lines[line_num] = line[:char_idx] + corrected + line[end_idx:]
        else:
            # line=null → char_index가 페이지 전체 기준 평면 인덱스
            # 줄바꿈 포함 전체 텍스트에서 직접 치환
            full = "\n".join(lines)
            end_idx = char_idx + len(original_ocr)
            if end_idx <= len(full) and full[char_idx:end_idx] == original_ocr:
                full = full[:char_idx] + corrected + full[end_idx:]
                lines = full.split("\n")

    return "\n".join(lines)


def _diff_to_corrections(original: str, corrected: str, page_num: int | None = None) -> list[dict]:
    """원본과 교정 텍스트의 diff에서 corrections 레코드를 자동 생성한다.

    왜 이렇게 하는가:
        자유 편집 모드에서 사용자가 텍스트를 직접 수정하면,
        원본과 비교하여 어디가 바뀌었는지 자동으로 파악해야 한다.
        difflib.SequenceMatcher로 글자 단위 diff를 수행하고,
        각 변경을 char_index 기반 correction 레코드로 변환한다.

    입력:
        original: OCR 원본 텍스트
        corrected: 사용자가 편집한 텍스트
        page_num: 페이지 번호 (None이면 생략)

    출력:
        corrections.schema.json 형식의 correction 딕셔너리 리스트.
        char_index는 항상 원본 텍스트 기준.
    """
    if original == corrected:
        return []

    sm = difflib.SequenceMatcher(None, original, corrected, autojunk=False)
    corrections = []

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue

        # tag: replace, delete, insert
        # i1:i2 = 원본에서 변경된 범위
        # j1:j2 = 교정에서 대응하는 범위
        corrections.append(
            {
                "page": page_num,
                "block_id": None,
                "line": None,
                "char_index": i1,
                "type": "ocr_error",
                "original_ocr": original[i1:i2],  # delete: 삭제된 글자, insert: ""
                "corrected": corrected[j1:j2],  # delete: "", insert: 추가된 글자
                "corrected_by": "human_freetext",
                "confidence": None,
                "note": None,
            }
        )

    return corrections


def _merge_corrections(
    auto_corrections: list[dict],
    existing_corrections: list[dict],
) -> list[dict]:
    """diff 자동 생성 corrections와 기존 수동 corrections를 병합한다.

    왜 이렇게 하는가:
        자유 편집으로 저장하면 diff에서 새 corrections가 생성되는데,
        기존에 사용자가 수동으로 지정한 메타데이터(유형, 비고, 이문 등)를
        잃어버리면 안 된다.
        같은 위치+원본글자의 기존 교정이 있으면 메타데이터를 보존한다.

    입력:
        auto_corrections: _diff_to_corrections()가 생성한 레코드
        existing_corrections: 기존 corrections.json에 있던 레코드

    출력:
        병합된 corrections 리스트.
        - 같은 (char_index, original_ocr)이면 기존 메타데이터 우선
        - diff에만 있으면 auto correction 그대로
        - diff에 없으면 제거 (사용자가 되돌렸다는 의미)
    """
    # 기존 corrections를 (char_index, original_ocr)로 인덱싱
    # block_id=null, line=null인 것만 대상 (자유편집은 페이지 전체 기준)
    existing_map: dict[tuple, dict] = {}
    preserved: list[dict] = []  # block_id가 있는 기존 corrections (자유편집 대상 밖)

    for c in existing_corrections:
        if c.get("block_id") is not None:
            # block_id 지정 corrections는 자유편집과 무관하므로 그대로 보존
            preserved.append(c)
            continue
        key = (c.get("char_index"), c.get("original_ocr", ""))
        existing_map[key] = c

    merged = []
    for auto in auto_corrections:
        key = (auto.get("char_index"), auto.get("original_ocr", ""))
        existing = existing_map.get(key)

        if existing:
            # 기존 메타데이터 보존, corrected만 auto에서 가져옴
            merged_item = {**existing, "corrected": auto["corrected"]}
            merged.append(merged_item)
        else:
            merged.append(auto)

    # block_id 지정 corrections 복원
    merged.extend(preserved)

    return merged


def _split_text_by_blocks(text: str, blocks_meta: list[dict]) -> list[dict]:
    """텍스트를 L3 블록 기준으로 분리한다. (내부 유틸리티)

    왜 이렇게 하는가:
        L4 텍스트는 페이지 단위로 저장되지만, 편성 에디터에서는
        블록 단위로 표시해야 한다. 텍스트에 [本文], [注釈] 마커가 있으면
        이를 기준으로 분리하고, 없으면 전체를 하나의 블록으로 취급한다.

    현재 L4 텍스트의 구조:
        - 마커가 없으면: 전체 텍스트가 첫 번째 블록
        - [本文] / [注釈] 마커가 있으면: 마커 기준으로 분리
    """
    import re

    # 블록이 없으면 전체를 하나의 기본 블록으로
    if not blocks_meta:
        default_block_id = f"p{1:02d}_b01"
        return [
            {
                "block_id": default_block_id,
                "block_type": "main_text",
                "text": text,
            }
        ]

    # [本文] / [注釈] 마커로 분리 시도
    marker_pattern = re.compile(r"\[(本文|注釈)\]")
    markers = list(marker_pattern.finditer(text))

    if not markers:
        # 마커가 없으면: 블록 메타 순서대로 전체 텍스트를 첫 블록에 배정
        result = []
        for i, bm in enumerate(blocks_meta):
            result.append(
                {
                    "block_id": bm.get("block_id", f"b{i + 1:02d}"),
                    "block_type": bm.get("block_type", "main_text"),
                    "text": text if i == 0 else "",
                }
            )
        return result

    # 마커 기반 분리
    result = []
    segments = []
    last_idx = 0
    last_type = "main_text"

    for m in markers:
        if m.start() > last_idx:
            seg_text = text[last_idx : m.start()].strip()
            if seg_text:
                segments.append({"type": last_type, "text": seg_text})
        last_type = "main_text" if m.group(1) == "本文" else "annotation"
        last_idx = m.end()

    # 마지막 세그먼트
    if last_idx < len(text):
        seg_text = text[last_idx:].strip()
        if seg_text:
            segments.append({"type": last_type, "text": seg_text})

    # 세그먼트와 블록 메타를 매칭
    for i, seg in enumerate(segments):
        if i < len(blocks_meta):
            block_id = blocks_meta[i].get("block_id", f"b{i + 1:02d}")
            block_type = blocks_meta[i].get("block_type", seg["type"])
        else:
            block_id = f"extra_b{i + 1:02d}"
            block_type = seg["type"]

        result.append(
            {
                "block_id": block_id,
                "block_type": block_type,
                "text": seg["text"],
            }
        )

    return result


def save_page_corrections(
    doc_path: str | Path,
    part_id: str,
    page_num: int,
    corrections_data: dict,
) -> dict:
    """특정 페이지의 교정 기록을 저장한다.

    목적: L4_text/corrections/ 에 교정 JSON 파일을 기록한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_num — 페이지 번호.
        corrections_data — corrections.schema.json 형식의 dict.
    출력: dict with status, file_path, correction_count.
    왜 이렇게 하는가: 교정 편집기에서 사용자가 글자 교정을 완료하면,
                      이 함수가 호출되어 교정 기록이 JSON으로 저장된다.
                      저장 전에 jsonschema로 검증하여, 잘못된 데이터가 저장되지 않도록 한다.

    Raises:
        jsonschema.ValidationError: 스키마 검증 실패 시.
    """
    import jsonschema

    doc_path = Path(doc_path).resolve()
    corr_path = _corrections_file_path(doc_path, part_id, page_num)

    # L4_text/corrections/ 디렉토리가 없으면 생성
    corr_path.parent.mkdir(parents=True, exist_ok=True)

    # 스키마 검증
    schema_path = (
        Path(__file__).resolve().parent.parent.parent
        / "schemas"
        / "source_repo"
        / "corrections.schema.json"
    )
    if schema_path.exists():
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        # _meta 필드는 내부용이므로 검증 전에 제거
        validate_data = {k: v for k, v in corrections_data.items() if not k.startswith("_")}
        jsonschema.validate(instance=validate_data, schema=schema)

    # _meta 필드 제거 후 저장
    save_data = {k: v for k, v in corrections_data.items() if not k.startswith("_")}
    _write_json(corr_path, save_data)

    relative_path = corr_path.relative_to(doc_path).as_posix()
    return {
        "status": "saved",
        "file_path": relative_path,
        "correction_count": len(save_data.get("corrections", [])),
    }


def git_commit_document(
    doc_path: str | Path,
    message: str,
    add_paths: list[str] | None = None,
) -> dict:
    """문헌 저장소에 git commit을 생성한다.

    목적: 교정 저장 시 자동으로 커밋하여 버전 이력을 남긴다.
    입력:
        doc_path — 문헌 디렉토리 경로 (git 저장소).
        message — 커밋 메시지.
    출력: {committed: True/False, hash, message}.
    왜 이렇게 하는가: 매 교정 저장마다 커밋하면, 모든 변경 이력이
                      git log에 남아 언제든 이전 상태로 돌아갈 수 있다.
                      변경사항이 없으면 빈 커밋을 만들지 않는다.
    같은 저장소의 커밋은 저장소 잠금으로 차례로 돈다(git_commit_guard.repo_lock, B-089).
    """
    doc_path = Path(doc_path).resolve()
    with repo_lock(doc_path):
        return _commit_document_locked(doc_path, message, add_paths)


def _commit_document_locked(doc_path: Path, message: str, add_paths: list[str] | None) -> dict:
    """git_commit_document의 본체 — 저장소 잠금을 잡은 채로만 부른다."""
    try:
        repo = git.Repo(doc_path)
    except git.InvalidGitRepositoryError:
        # git 저장소가 아직 없으면 자동 초기화한다.
        # 왜: add_document()로 정식 등록하지 않은 문헌(더미 등)도
        #      교정 저장 시 자연스럽게 git 이력을 시작할 수 있게 한다.
        repo = git.Repo.init(doc_path)

    # 로컬 hooksPath 가 없는 저장소(옛 저장소·위에서 막 만든 저장소)는 훅을 끈다.
    disable_repo_hooks(repo)

    # 변경사항이 없으면 커밋 스킵
    if not repo.is_dirty(untracked_files=True):
        return {"committed": False, "message": "변경사항 없음"}

    if add_paths:
        staged_paths = []
        for rel_path in add_paths:
            if not rel_path:
                continue
            abs_path = (doc_path / rel_path).resolve()
            if abs_path.exists():
                staged_paths.append(rel_path)

        if staged_paths:
            repo.index.add(staged_paths)
        else:
            # repo.git.add()는 git 바이너리 호출 — .git/ 내부 추가 방지
            repo.git.add("-A")
    else:
        repo.git.add("-A")

    # 훅이 커밋을 막으면 커밋은 생기지 않는다(pre-commit·commit-msg). 예전에는 이것을
    # post-commit 실패로 보고 이전 커밋을 《커밋됨》으로 돌려줬다(2026-11-11 결함).
    # 로컬 hooksPath 가 없는 옛 저장소는 여기서 훅을 끄고, 그래도 막히면 실패로 알린다.
    commit, hook_error = commit_index(repo, message)
    if commit is None:
        return blocked_result(message, hook_error)

    return {
        "committed": True,
        "hash": commit.hexsha,
        "short_hash": commit.hexsha[:7],
        "message": message,
    }


def get_git_log(
    doc_path: str | Path,
    max_count: int = 50,
    pushed_only: bool = False,
) -> dict:
    """문헌 저장소의 git 커밋 이력을 반환한다.

    목적: Git 이력 사이드바에 표시할 커밋 목록을 가져온다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        max_count — 최대 커밋 수 (기본 50).
        pushed_only — True이면 push 시점의 마일스톤만 요약 표시한다.
    출력:
        pushed_only=False: {"mode": "full", "commits": [{hash, ...}, ...]}
        pushed_only=True:
            {"mode": "milestones",
             "commits": [{hash, ..., commits_squashed, summary}, ...]}
    왜 이렇게 하는가: 연구자가 자신의 교정 이력을 확인하고,
                      특정 시점의 상태를 찾아볼 수 있게 한다.
    왜 milestones가 필요한가: 교정 저장마다 자동 커밋이 생겨
                              커밋 수가 과도해진다. push 시점만 보면
                              지하철 급행처럼 의미 있는 작업 단위만 파악 가능.
    """
    doc_path = Path(doc_path).resolve()

    try:
        repo = git.Repo(doc_path)
    except git.InvalidGitRepositoryError:
        return {"mode": "full", "commits": []}

    if pushed_only:
        milestones = _get_push_milestones(repo, max_count)
        return {"mode": "milestones", "commits": milestones}

    commits = []
    try:
        for c in repo.iter_commits(max_count=max_count):
            commits.append(
                {
                    "hash": c.hexsha,
                    "short_hash": c.hexsha[:7],
                    "message": c.message.strip(),
                    "author": str(c.author),
                    "date": c.committed_datetime.isoformat(),
                }
            )
    except (ValueError, Exception) as e:
        import logging

        logging.warning(f"Git 로그 읽기 중 오류 (읽은 커밋 {len(commits)}건): {e}")

    return {"mode": "full", "commits": commits}


def _get_push_milestones(repo: git.Repo, max_count: int = 50) -> list[dict]:
    """push 실행 시점의 커밋만 추출하여 요약 반환한다 (급행 정거장 뷰).

    목적: reflog에서 'push' 이벤트를 찾아 해당 시점의 HEAD 커밋을 마일스톤으로 삼는다.
    왜 reflog인가: git push를 실행하면 원격 추적 브랜치의 reflog에
                   "update by push" 엔트리가 남는다. 이를 역추적하면
                   사용자가 의미 있다고 판단하여 push한 시점을 알 수 있다.
    출력: [{hash, short_hash, message, author, date,
            commits_squashed (이전 push 이후 커밋 수), summary}, ...]
    """
    from datetime import datetime, timezone

    remote_ref = _find_remote_tracking_ref(repo)
    if not remote_ref:
        return []

    # reflog에서 push 시점 추출
    # 주의: GitPython은 키워드 인자를 위치 인자 앞에 배치하므로
    #        repo.git.reflog("show", ref, format=...) 형태는 인자 순서 오류를 일으킨다.
    #        repo.git.execute()로 직접 명령을 구성한다.
    try:
        raw = repo.git.execute(["git", "reflog", "show", remote_ref, "--format=%H|%at|%gs"])
    except git.GitCommandError:
        return []

    if not raw.strip():
        return []

    # push 엔트리만 필터 (최신순)
    push_points = []
    for line in raw.strip().split("\n"):
        parts = line.split("|", 2)
        if len(parts) < 3:
            continue
        h, ts_str, subject = parts
        if "push" in subject.lower():
            push_points.append((h, int(ts_str)))

    if not push_points:
        return []

    milestones = []
    for i, (h, push_ts) in enumerate(push_points[:max_count]):
        try:
            commit = repo.commit(h)
        except (git.BadName, ValueError):
            continue

        # 이전 push 이후 ~ 이번 push까지의 커밋 수 계산
        if i + 1 < len(push_points):
            prev_h = push_points[i + 1][0]
            range_spec = f"{prev_h}..{h}"
        else:
            # 최초 push → 해당 커밋까지 전체
            range_spec = h

        squashed = 0
        summary_parts = []
        try:
            squashed = int(repo.git.rev_list("--count", range_spec))
            # 범위 내 커밋 메시지에서 레이어별 요약 생성
            messages = (
                repo.git.log(
                    range_spec,
                    format="%s",
                    max_count=100,
                )
                .strip()
                .split("\n")
            )
            layer_counts = {}
            for msg in messages:
                if not msg:
                    continue
                # "L4: page 001 교정 — ..." 패턴에서 레이어 추출
                if ":" in msg and msg.split(":")[0].startswith("L"):
                    layer = msg.split(":")[0]
                    layer_counts[layer] = layer_counts.get(layer, 0) + 1
            if layer_counts:
                summary_parts = [f"{k} {v}건" for k, v in sorted(layer_counts.items())]
        except git.GitCommandError:
            pass

        push_dt = datetime.fromtimestamp(push_ts, tz=timezone.utc)
        summary = (
            ", ".join(summary_parts) if summary_parts else (commit.message.strip().split("\n")[0])
        )

        milestones.append(
            {
                "hash": h,
                "short_hash": h[:7],
                "message": commit.message.strip(),
                "author": str(commit.author),
                "date": commit.committed_datetime.isoformat(),
                "push_date": push_dt.isoformat(),
                "commits_squashed": squashed,
                "summary": summary,
            }
        )

    return milestones


def _find_remote_tracking_ref(repo: git.Repo) -> str | None:
    """현재 브랜치의 원격 추적 참조를 찾는다.

    목적: push milestone 추출에 사용할 원격 브랜치 참조를 결정한다.
    출력: 'origin/main' 같은 문자열, 또는 원격이 없으면 None.
    """
    try:
        tracking = repo.active_branch.tracking_branch()
        if tracking:
            return tracking.name
    except (TypeError, ValueError):
        pass

    # tracking branch가 없으면 origin/<활성브랜치> 시도
    try:
        branch_name = repo.active_branch.name
        for remote in repo.remotes:
            ref_name = f"{remote.name}/{branch_name}"
            try:
                repo.commit(ref_name)
                return ref_name
            except (git.BadName, ValueError):
                continue
    except (TypeError, ValueError):
        pass

    return None


def get_git_diff(doc_path: str | Path, commit_hash: str) -> dict:
    """특정 커밋과 그 부모 커밋 사이의 diff를 반환한다.

    목적: 특정 교정 커밋에서 무엇이 변경되었는지 확인한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        commit_hash — 대상 커밋 해시 (full 또는 short).
    출력: {commit_hash, message, diffs: [{file, change_type, diff_text}, ...]}.
    왜 이렇게 하는가: 연구자가 교정 전후를 비교하여,
                      어떤 글자가 어떻게 변경되었는지 확인할 수 있다.
    """
    doc_path = Path(doc_path).resolve()

    try:
        repo = git.Repo(doc_path)
        commit = repo.commit(commit_hash)
    except (git.InvalidGitRepositoryError, git.BadName, ValueError):
        return {"error": f"커밋을 찾을 수 없습니다: {commit_hash}"}

    result = {
        "commit_hash": commit.hexsha,
        "short_hash": commit.hexsha[:7],
        "message": commit.message.strip(),
        "author": str(commit.author),
        "date": commit.committed_datetime.isoformat(),
        "diffs": [],
    }

    # 부모가 없으면 (최초 커밋) 빈 트리와 비교
    if commit.parents:
        parent = commit.parents[0]
        diffs = parent.diff(commit, create_patch=True)
    else:
        diffs = commit.diff(git.NULL_TREE, create_patch=True)

    for d in diffs:
        diff_entry = {
            "file": d.b_path or d.a_path,
            "change_type": d.change_type,
        }
        # diff 텍스트 (패치 내용)
        try:
            diff_entry["diff_text"] = d.diff.decode("utf-8", errors="replace")
        except Exception:
            diff_entry["diff_text"] = "(바이너리 파일)"

        result["diffs"].append(diff_entry)

    return result


def _update_library_manifest(library_path: Path, doc_id: str, title: str) -> None:
    """서고 매니페스트에 문헌을 적는다 — 같은 id가 있으면 바꿔 끼운다. (내부 유틸리티)"""
    manifest_path = library_path / "library_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = {"documents": []}

    # 같은 id가 이미 있으면(휴지통으로 보낸 뒤 같은 id로 다시 만든 경우) 바꿔 끼운다 —
    # 덧붙이기만 하면 항목이 둘이 됐다(2026-10-11 전수)
    manifest["documents"] = [
        d for d in manifest.get("documents", []) if d.get("document_id") != doc_id
    ]
    manifest["documents"].append(
        {
            "document_id": doc_id,
            "title": title,
            "path": f"documents/{doc_id}",
        }
    )

    _write_json(manifest_path, manifest)


def write_json_atomic(path: Path, data) -> None:
    """JSON을 **원자적으로** 저장한다. 임시 파일에 다 쓴 뒤 갈아 끼운다.

    입력: path — 최종 경로. data — JSON으로 직렬화할 값.

    왜 이렇게까지 하는가 — `Path.write_text()`는 **먼저 파일을 0바이트로 자르고**
    쓴다. 그 사이에 정전·강제종료·디스크 부족이 나면 `manifest.json`이 빈 파일로
    남고, 그 문헌은 **통째로 열리지 않는다.** 서고 안에서 되돌릴 수 없는 손실이
    나는 자리가 여기다.

    `os.replace`는 같은 볼륨 안에서 원자적이라, 도중에 실패해도 예전 내용이
    그대로 남는다. 임시 파일을 같은 디렉터리에 두는 것이 그 조건이다.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())  # 내용이 실제 디스크에 닿은 뒤에 갈아 끼운다
        os.replace(tmp, path)
    except Exception:
        # 임시 파일을 남기지 않는다 — 서고에 정체불명 파일이 쌓이면 안 된다.
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _write_json(path: Path, data: dict) -> None:
    """JSON 파일을 UTF-8로 저장한다. (내부 유틸리티)"""
    write_json_atomic(path, data)


def _formatting_file_path(doc_path: Path, part_id: str, page_num: int) -> Path:
    """서식 메타데이터(대두 등) 파일 경로를 조립한다. (내부 유틸리티)

    컨벤션: L4_text/pages/{part_id}_page_{NNN}_formatting.json
    왜 이렇게 하는가: 대두 등 서식 정보를 L4 txt 파일과 분리하여 저장하면,
                      기존 파이프라인에 전혀 영향 없이 서식 메타데이터를 관리할 수 있다.
    """
    filename = f"{_safe_part(part_id)}_page_{page_num:03d}_formatting.json"
    return doc_path / "L4_text" / "pages" / filename


def _hwp_clean_file_path(doc_path: Path, part_id: str, page_num: int) -> Path:
    """HWP 정리 데이터(표점·현토) 사이드카 파일 경로를 조립한다. (내부 유틸리티)

    컨벤션: L4_text/pages/{part_id}_page_{NNN}_hwp_clean.json
    왜 이렇게 하는가: HWP에서 분리한 표점·현토 데이터를 L4 옆에 보관해 두면,
                      나중에 L5(해석 저장소)로 가져갈 때 원본 데이터로 사용할 수 있다.
    """
    filename = f"{_safe_part(part_id)}_page_{page_num:03d}_hwp_clean.json"
    return doc_path / "L4_text" / "pages" / filename


def _ocr_file_path(doc_path: Path, part_id: str, page_num: int) -> Path:
    """L2 OCR 결과 파일 경로를 조립한다. (내부 유틸리티)

    컨벤션: L2_ocr/{part_id}_page_{NNN}.json
    """
    filename = f"{_safe_part(part_id)}_page_{page_num:03d}.json"
    return doc_path / "L2_ocr" / filename


# --- HWP 가져오기 ---


def import_hwp_text_to_document(
    library_path: str | Path,
    doc_id: str,
    hwp_file: str | Path,
    page_mapping: list[dict] | None = None,
    strip_punctuation: bool = True,
    strip_hyeonto: bool = True,
) -> dict:
    """시나리오 1: 기존 문서에 HWP 텍스트를 페이지별로 L4에 가져온다.

    목적: PDF 스캔이 이미 있는 문서에 HWP 타이핑본의 텍스트를 투입한다.
          표점·현토를 분리하여 순수 원문만 L4에 저장하고,
          분리된 데이터는 사이드카 JSON으로 보관한다.
    입력:
        library_path — 서고 경로.
        doc_id — 기존 문헌 ID.
        hwp_file — HWP/HWPX 파일 경로.
        page_mapping — HWP 섹션 ↔ PDF 페이지 매핑.
            None이면 순서대로 1:1 자동 매핑.
            형식: [{"section_index": 0, "page_num": 1, "part_id": "vol1"}, ...]
        strip_punctuation — True이면 표점을 제거하고 별도 저장.
        strip_hyeonto — True이면 현토를 제거하고 별도 저장.
    출력:
        {
            "document_id": str,
            "mode": "import_to_existing",
            "pages_saved": int,
            "text_pages": [{page_num, part_id, text_length, has_punct, has_hyeonto}],
            "cleaned_stats": {had_punctuation, had_hyeonto, punct_count, hyeonto_count},
            "corrections_notices": [{page, rebased?, unmerged?, error?}],
        }

    처리 흐름:
        1. HWP 텍스트 추출 → 섹션/단락별 분할
        2. page_mapping으로 HWP 섹션 ↔ PDF 페이지 매핑 (1단계)
        3. 표점·현토 분리 (strip_punctuation, strip_hyeonto)
        4. L4_text/pages/{part_id}_page_{NNN}.txt에 저장
        5. 서식 메타데이터(대두)는 _formatting.json에 저장
        6. 표점·현토 데이터는 _hwp_clean.json에 저장
        7. completeness_status 업데이트
        8. git commit

    Raises:
        FileNotFoundError: 문헌이 존재하지 않을 때.
        FileNotFoundError: HWP 파일이 없을 때.
        ValueError: HWP 파일 형식이 지원되지 않을 때.
    """
    from hwp.reader import get_reader
    from hwp.text_cleaner import clean_hwp_text

    library_path = Path(library_path).resolve()
    hwp_file = Path(hwp_file)
    doc_path = library_path / "documents" / _safe_repo(doc_id)

    # 문서 존재 확인
    if not doc_path.exists():
        raise FileNotFoundError(
            f"문헌이 존재하지 않습니다: {doc_id}\n"
            "→ 해결: 먼저 문헌을 생성하세요. 또는 HWP만으로 새 문헌을 만들려면 "
            "create_document_from_hwp()를 사용하세요."
        )

    # HWP 텍스트 추출
    reader = get_reader(hwp_file)

    # HWPX이면 섹션별 추출, HWP이면 전체 텍스트를 줄바꿈 기준으로 분할
    if hasattr(reader, "extract_sections"):
        sections = reader.extract_sections()
        section_texts = [s["text"] for s in sections]
    else:
        full_text = reader.extract_text()
        # 빈 줄 2개 이상을 페이지 구분자로 사용
        section_texts = [t.strip() for t in re.split(r"\n{2,}", full_text) if t.strip()]

    # 매니페스트에서 parts 정보 확인
    manifest = get_document_info(doc_path)
    parts = manifest.get("parts", [])
    if not parts:
        raise ValueError(
            "문헌에 parts(파일)가 정의되어 있지 않습니다.\n"
            "→ 해결: manifest.json의 parts 배열을 확인하세요."
        )

    # 기본 part_id
    default_part_id = parts[0]["part_id"]

    # page_mapping 생성 (없으면 1:1 자동 매핑)
    if page_mapping is None:
        page_mapping = []
        for i, text in enumerate(section_texts):
            page_mapping.append(
                {
                    "section_index": i,
                    "page_num": i + 1,
                    "part_id": default_part_id,
                }
            )

    # 각 페이지에 텍스트 저장
    text_pages = []
    total_punct_count = 0
    total_hyeonto_count = 0
    had_punctuation = False
    had_hyeonto = False
    # 기존 문헌이라 쪽마다 사람 교정이 있을 수 있다 — save_page_text가 옮긴 소식을
    # 모아 돌려준다(D-133)
    notices: list[dict] = []

    for mapping in page_mapping:
        section_idx = mapping["section_index"]
        page_num = mapping["page_num"]
        part_id = mapping.get("part_id", default_part_id)

        if section_idx >= len(section_texts):
            continue  # 매핑이 섹션 수보다 많으면 건너뜀

        raw_text = section_texts[section_idx]

        # 표점·현토 분리
        result = clean_hwp_text(
            raw_text,
            strip_punct=strip_punctuation,
            strip_hyeonto=strip_hyeonto,
        )

        # L4 텍스트 저장
        notice = rebase_notice(
            page_num, save_page_text(doc_path, part_id, page_num, result.clean_text)
        )
        if notice:
            notices.append(notice)

        # 서식 메타데이터(대두) 저장
        if result.taidu_marks:
            fmt_path = _formatting_file_path(doc_path, part_id, page_num)
            fmt_path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(
                fmt_path,
                {
                    "taidu": [
                        {"pos": t["pos"], "raise_chars": t["raise_chars"], "note": t["note"]}
                        for t in result.taidu_marks
                    ],
                },
            )

        # 표점·현토 데이터 사이드카 저장 (나중에 L5로 이전 가능)
        if result.punctuation_marks or result.hyeonto_annotations:
            clean_path = _hwp_clean_file_path(doc_path, part_id, page_num)
            clean_path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(
                clean_path,
                {
                    "source": "hwp_import",
                    "raw_text_length": len(raw_text),
                    "clean_text_length": len(result.clean_text),
                    "punctuation_marks": result.punctuation_marks,
                    "hyeonto_annotations": result.hyeonto_annotations,
                },
            )

        # 통계 수집
        if result.had_punctuation:
            had_punctuation = True
        if result.had_hyeonto:
            had_hyeonto = True
        total_punct_count += len(result.punctuation_marks)
        total_hyeonto_count += len(result.hyeonto_annotations)

        text_pages.append(
            {
                "page_num": page_num,
                "part_id": part_id,
                "text_length": len(result.clean_text),
                "has_punct": result.had_punctuation,
                "has_hyeonto": result.had_hyeonto,
            }
        )

    # page_count 업데이트 — HWP 가져오기 후 사이드바에 페이지 목록이 뜨려면
    # manifest의 parts[].page_count가 설정되어 있어야 한다.
    # part_id별 최대 page_num을 집계하여 반영한다.
    part_page_counts: dict[str, int] = {}
    for tp in text_pages:
        pid = tp["part_id"]
        pn = tp["page_num"]
        part_page_counts[pid] = max(part_page_counts.get(pid, 0), pn)

    for part in manifest.get("parts", []):
        pid = part["part_id"]
        if pid in part_page_counts:
            # 기존 page_count보다 크면 업데이트 (PDF 페이지 수와 다를 수 있음)
            existing = part.get("page_count") or 0
            part["page_count"] = max(existing, part_page_counts[pid])

    # completeness_status 업데이트
    manifest["completeness_status"] = "text_imported"
    _write_json(doc_path / "manifest.json", manifest)

    # git commit
    git_commit_document(doc_path, f"feat: HWP 텍스트 가져오기 — {len(text_pages)}페이지")

    return {
        "document_id": doc_id,
        "mode": "import_to_existing",
        "pages_saved": len(text_pages),
        "text_pages": text_pages,
        "cleaned_stats": {
            "had_punctuation": had_punctuation,
            "had_hyeonto": had_hyeonto,
            "punct_count": total_punct_count,
            "hyeonto_count": total_hyeonto_count,
        },
        # 사람 교정을 새 글로 옮긴·못 옮긴 쪽(D-133) — 화면 HWP 가져오기가 알린다
        "corrections_notices": notices,
    }


def match_hwp_text_to_layout_blocks(
    library_path: str | Path,
    doc_id: str,
    part_id: str,
    page_num: int,
    block_text_mapping: list[dict],
) -> dict:
    """2단계: 페이지 내 텍스트를 LayoutBlock 단위로 매칭한다.

    목적: 1단계(페이지 매핑) 완료 후, 레이아웃 분석(L3)이 있으면
          HWP 텍스트를 LayoutBlock 단위로 분할·매칭한다.
    입력:
        library_path — 서고 경로.
        doc_id — 문헌 ID.
        part_id — 권 식별자.
        page_num — 페이지 번호.
        block_text_mapping — [{layout_block_id, text}].
            각 항목은 해당 LayoutBlock에 대응하는 텍스트.
    출력:
        {
            "matched_blocks": int,
            "ocr_result_saved": str (L2 파일 경로),
        }

    전제: 해당 페이지의 레이아웃 분석(L3)이 완료되어 있어야 함.

    처리 흐름:
        1. block_text_mapping 검증 (LayoutBlock 존재 여부)
        2. L2 OcrResult 형태로 저장 (ocr_engine="hwp_import")
        3. git commit

    Raises:
        FileNotFoundError: 문헌이 존재하지 않을 때.
    """
    library_path = Path(library_path).resolve()
    doc_path = library_path / "documents" / _safe_repo(doc_id)

    if not doc_path.exists():
        raise FileNotFoundError(f"문헌이 존재하지 않습니다: {doc_id}")

    # L3 레이아웃 확인
    layout = get_page_layout(doc_path, part_id, page_num)
    existing_block_ids = {b["block_id"] for b in layout.get("blocks", [])}

    # OcrResult 목록 생성 (ocr_page.schema.json 형식)
    ocr_results = []
    matched = 0

    for mapping in block_text_mapping:
        block_id = mapping.get("layout_block_id")
        text = mapping.get("text", "")

        if not text:
            continue

        # LayoutBlock 존재 여부 확인 (경고만, 에러는 아님)
        if block_id and block_id not in existing_block_ids:
            import logging

            logging.getLogger(__name__).warning(
                "LayoutBlock이 L3에 존재하지 않습니다: %s (page %d)",
                block_id,
                page_num,
            )

        # 텍스트를 줄 단위로 분할하여 OcrLine 형태로 변환
        lines = []
        for line_text in text.split("\n"):
            if line_text.strip():
                lines.append(
                    {
                        "text": line_text,
                        "bbox": None,
                        "characters": None,
                    }
                )

        ocr_results.append(
            {
                "layout_block_id": block_id,
                "lines": lines,
            }
        )
        matched += 1

    # L2 OcrResult 저장
    ocr_page_data = {
        "part_id": part_id,
        "page_number": page_num,
        "ocr_engine": "hwp_import",
        "ocr_config": {
            "engine": "hwp_import",
            "language": None,
            "direction": None,
        },
        "ocr_results": ocr_results,
    }

    ocr_path = _ocr_file_path(doc_path, part_id, page_num)
    ocr_path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(ocr_path, ocr_page_data)

    relative_path = ocr_path.relative_to(doc_path).as_posix()

    # git commit
    git_commit_document(
        doc_path,
        f"feat: HWP 텍스트 LayoutBlock 매칭 — page {page_num}, {matched}블록",
    )

    return {
        "matched_blocks": matched,
        "ocr_result_saved": relative_path,
    }


def create_document_from_hwp(
    library_path: str | Path,
    hwp_file: str | Path,
    doc_id: str,
    title: str | None = None,
    strip_punctuation: bool = True,
    strip_hyeonto: bool = True,
) -> dict:
    """시나리오 2: HWP 파일로 새 문헌을 생성한다.

    목적: PDF 없이 HWP 파일만 있을 때, HWP 자체를 원본으로 새 문헌을 만든다.
          텍스트를 추출하여 페이지별로 L4에 저장하고,
          표점·현토를 분리한 데이터는 사이드카 JSON으로 보관한다.
    입력:
        library_path — 서고 경로.
        hwp_file — HWP/HWPX 파일 경로.
        doc_id — 새 문헌 ID (영문 소문자+숫자+밑줄).
        title — 문헌 제목 (None이면 HWP 메타데이터에서 추출).
        strip_punctuation — True이면 표점을 제거하고 별도 저장.
        strip_hyeonto — True이면 현토를 제거하고 별도 저장.
    출력:
        {
            "doc_path": str,
            "document_id": str,
            "title": str,
            "mode": "create_from_hwp",
            "pages_saved": int,
            "text_pages": [{page_num, text_length, has_punct, has_hyeonto}],
            "cleaned_stats": {...},
            "images_extracted": int,
        }

    처리 흐름:
        1. HWP 파일 → L1_source에 복사 (원본 보존)
        2. 메타데이터 추출 → 제목, 서지정보
        3. 텍스트 추출 → 표점·현토 분리 → L4_text/pages/에 페이지별 저장
        4. 서식 메타데이터(대두) → _formatting.json
        5. 표점·현토 데이터 → _hwp_clean.json 사이드카
        6. 이미지 추출 (있으면) → L1_source에 저장
        7. bibliography.json에 메타데이터
        8. completeness_status = "text_imported"
        9. git commit

    Raises:
        FileExistsError: 같은 doc_id의 문헌이 이미 존재할 때.
        FileNotFoundError: HWP 파일이 없을 때.
        ValueError: HWP 파일 형식이 지원되지 않을 때.
    """
    from hwp.reader import get_reader
    from hwp.text_cleaner import clean_hwp_text

    library_path = Path(library_path).resolve()
    hwp_file = Path(hwp_file)

    if not hwp_file.exists():
        raise FileNotFoundError(
            f"HWP 파일을 찾을 수 없습니다: {hwp_file}\n→ 해결: 파일 경로를 확인하세요."
        )

    # 리더로 메타데이터 추출 (파일 형식도 검증됨)
    reader = get_reader(hwp_file)
    metadata = reader.extract_metadata()
    effective_title = title or metadata.get("title") or hwp_file.stem

    # 1. 문헌 생성 (HWP 파일을 L1_source에 복사)
    doc_path = add_document(
        library_path,
        effective_title,
        doc_id,
        files=[hwp_file],
    )

    # 2. 텍스트 추출
    # 새 리더 — add_document가 파일을 L1에 복사했으므로,
    # 원본 hwp_file은 여전히 유효하다 (복사지가 아닌 원본 사용)
    if hasattr(reader, "extract_sections"):
        sections = reader.extract_sections()
        section_texts = [s["text"] for s in sections]
    else:
        full_text = reader.extract_text()
        section_texts = [t.strip() for t in re.split(r"\n{2,}", full_text) if t.strip()]

    # part_id — HWP 문서는 단권본이므로 vol1
    part_id = "vol1"

    # manifest의 parts에 page_count 업데이트
    manifest = get_document_info(doc_path)

    # 3. 각 페이지에 텍스트 저장
    text_pages = []
    total_punct_count = 0
    total_hyeonto_count = 0
    had_punctuation = False
    had_hyeonto = False

    for i, raw_text in enumerate(section_texts):
        page_num = i + 1

        # 표점·현토 분리
        result = clean_hwp_text(
            raw_text,
            strip_punct=strip_punctuation,
            strip_hyeonto=strip_hyeonto,
        )

        # L4 텍스트 저장
        save_page_text(doc_path, part_id, page_num, result.clean_text)

        # 서식 메타데이터(대두) 저장
        if result.taidu_marks:
            fmt_path = _formatting_file_path(doc_path, part_id, page_num)
            fmt_path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(
                fmt_path,
                {
                    "taidu": [
                        {"pos": t["pos"], "raise_chars": t["raise_chars"], "note": t["note"]}
                        for t in result.taidu_marks
                    ],
                },
            )

        # 표점·현토 데이터 사이드카 저장
        if result.punctuation_marks or result.hyeonto_annotations:
            clean_path = _hwp_clean_file_path(doc_path, part_id, page_num)
            clean_path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(
                clean_path,
                {
                    "source": "hwp_import",
                    "raw_text_length": len(raw_text),
                    "clean_text_length": len(result.clean_text),
                    "punctuation_marks": result.punctuation_marks,
                    "hyeonto_annotations": result.hyeonto_annotations,
                },
            )

        # 통계
        if result.had_punctuation:
            had_punctuation = True
        if result.had_hyeonto:
            had_hyeonto = True
        total_punct_count += len(result.punctuation_marks)
        total_hyeonto_count += len(result.hyeonto_annotations)

        text_pages.append(
            {
                "page_num": page_num,
                "text_length": len(result.clean_text),
                "has_punct": result.had_punctuation,
                "has_hyeonto": result.had_hyeonto,
            }
        )

    # 4. 이미지 추출 (HWPX만 지원)
    images_extracted = 0
    if hasattr(reader, "extract_images"):
        images_dest = doc_path / "L1_source"
        images = reader.extract_images(images_dest)
        images_extracted = len(images)

    # 5. manifest 업데이트
    for part in manifest.get("parts", []):
        if part["part_id"] == part_id:
            part["page_count"] = len(section_texts)
    manifest["completeness_status"] = "text_imported"
    _write_json(doc_path / "manifest.json", manifest)

    # 6. 서지정보 저장
    bib = {"title": effective_title}
    if metadata.get("author"):
        bib["creator"] = {"name": metadata["author"]}
    save_bibliography(doc_path, bib)

    # 7. git commit
    repo = git.Repo(doc_path)
    repo.git.add("-A")  # git 바이너리 호출 — .git/ 내부 추가 방지
    disable_repo_hooks(repo)
    _commit, _hook_error = commit_index(repo, f"feat: HWP에서 문헌 생성 — {effective_title}")
    if _commit is None:
        # 파일은 이미 다 썼으므로 생성은 그대로 진행한다. 다음 저장 때 다시 커밋을 시도한다.
        logging.getLogger(__name__).warning(
            "HWP 문헌 생성 커밋이 훅에 막힘(%s): %s", doc_id, _hook_error
        )

    return {
        # 서고 기준 상대 경로 — 응답에 PC의 절대 경로(사용자 이름·폴더 구조)를 싣지 않는다
        "doc_path": f"documents/{doc_id}",
        "document_id": doc_id,
        "title": effective_title,
        "mode": "create_from_hwp",
        "pages_saved": len(text_pages),
        "text_pages": text_pages,
        "cleaned_stats": {
            "had_punctuation": had_punctuation,
            "had_hyeonto": had_hyeonto,
            "punct_count": total_punct_count,
            "hyeonto_count": total_hyeonto_count,
        },
        "images_extracted": images_extracted,
    }


# --- URL에서 문헌 자동 생성 ---


async def create_document_from_url(
    library_path: str | Path,
    url: str,
    doc_id: str,
    title: str | None = None,
    selected_assets: list[str] | None = None,
    progress_callback=None,
) -> dict:
    """URL에서 서지정보와 이미지를 자동으로 가져와 문헌을 생성한다.

    목적: URL 하나로 서지정보 추출 + 이미지 다운로드 + 문서 폴더 생성을 한번에 수행.
    입력:
        library_path — 서고 경로.
        url — 외부 아카이브 URL.
        doc_id — 문헌 ID (영문 소문자+숫자+밑줄).
        title — 문헌 제목 (None이면 서지정보에서 추출).
        selected_assets — 다운로드할 에셋 ID 목록 (None이면 전체).
        progress_callback — (status_msg, current, total)를 받는 콜백. (선택)
    출력:
        {
            "doc_path": str,
            "document_id": str,
            "title": str,
            "bibliography": dict,
            "parts": list,
            "parser_id": str,
            "asset_count": int,
        }

    처리 흐름:
        1. URL에서 파서 자동 판별
        2. fetch_by_url()로 메타데이터 추출
        3. map_to_bibliography()로 서지정보 변환
        4. list_assets()로 다운로드 가능 에셋 조회
        5. download_asset()로 각 에셋 다운로드 (임시 디렉토리)
        6. add_document(files=[...])로 문헌 생성
        7. save_bibliography()로 서지정보 저장
        8. git commit

    왜 이렇게 하는가:
        기존 워크플로우는 '이미지 먼저 준비 → 문서 생성 → 서지 추가'인데,
        국립공문서관처럼 URL에서 이미지와 서지를 모두 제공하는 경우
        한 번에 처리하는 것이 연구자에게 훨씬 편리하다.
    """
    import tempfile

    from parsers.base import detect_parser_from_url, get_parser

    library_path = Path(library_path).resolve()

    # 1. 파서 판별
    parser_id = detect_parser_from_url(url)
    if parser_id is None:
        raise ValueError(f"이 URL은 자동 인식할 수 없습니다: {url}")

    import parsers as _parsers_mod  # noqa: F401 — 파서 모듈 자동 등록

    fetcher, mapper = get_parser(parser_id)

    # 2. 메타데이터 추출
    if progress_callback:
        progress_callback("서지정보 가져오는 중...", 0, 0)
    raw_data = await fetcher.fetch_by_url(url)

    # 3. 서지정보 매핑
    bibliography = mapper.map_to_bibliography(raw_data)
    effective_title = title or bibliography.get("title") or "제목없음"

    # 4. 에셋 다운로드
    # - 전용 에셋 다운로더가 있는 파서 → list_assets() + download_asset()
    # - 없는 파서지만 selected_assets가 있음 → 폴백 감지 + 범용 다운로더
    downloaded_files: list[Path] = []
    asset_parts_info: list[dict] = []

    if fetcher.supports_asset_download:
        if progress_callback:
            progress_callback("에셋 목록 조회 중...", 0, 0)
        assets = await fetcher.list_assets(raw_data)

        # 선택된 에셋만 필터 (None이면 전체)
        if selected_assets is not None:
            assets = [a for a in assets if a["asset_id"] in selected_assets]

        if assets:
            with tempfile.TemporaryDirectory(prefix="ctp_download_") as tmp_dir:
                tmp_path = Path(tmp_dir)
                for i, asset in enumerate(assets):
                    if progress_callback:
                        progress_callback(
                            f"다운로드 중: {asset['label']} ({i + 1}/{len(assets)})",
                            i + 1,
                            len(assets),
                        )

                    pdf_path = await fetcher.download_asset(
                        asset,
                        tmp_path,
                        progress_callback=(
                            lambda cur, total, _label=asset["label"]: (
                                (
                                    progress_callback(
                                        f"다운로드 중: {_label} p.{cur}/{total}",
                                        cur,
                                        total,
                                    )
                                )
                                if progress_callback
                                else None
                            )
                        ),
                    )
                    downloaded_files.append(pdf_path)
                    asset_parts_info.append(
                        {
                            "label": asset["label"],
                            "page_count": asset.get("page_count"),
                        }
                    )

                # 5. add_document() 호출
                if progress_callback:
                    progress_callback("문헌 폴더 생성 중...", 0, 0)
                doc_path = add_document(
                    library_path,
                    effective_title,
                    doc_id,
                    files=downloaded_files,
                )
            # TemporaryDirectory가 여기서 자동 정리됨
        else:
            doc_path = add_document(library_path, effective_title, doc_id)
    elif selected_assets:
        # 폴백: 전용 다운로더가 없지만 preview에서 에셋이 감지된 경우
        # (NDL/KORCIS 등에서 URL 자체가 PDF일 때)
        from parsers.asset_detector import detect_direct_download, download_generic_asset

        if progress_callback:
            progress_callback("에셋 감지 중...", 0, 0)
        direct = await detect_direct_download(url)

        if direct and direct["asset_id"] in selected_assets:
            with tempfile.TemporaryDirectory(prefix="ctp_download_") as tmp_dir:
                tmp_path = Path(tmp_dir)
                if progress_callback:
                    progress_callback(
                        f"다운로드 중: {direct['label']}",
                        1,
                        1,
                    )
                pdf_path = await download_generic_asset(
                    direct,
                    tmp_path,
                    progress_callback=(
                        lambda cur, total: progress_callback(
                            f"다운로드 중: {direct['label']}",
                            cur,
                            total,
                        )
                    )
                    if progress_callback
                    else None,
                )
                downloaded_files.append(pdf_path)
                asset_parts_info.append(
                    {
                        "label": direct["label"],
                        "page_count": direct.get("page_count"),
                    }
                )

                if progress_callback:
                    progress_callback("문헌 폴더 생성 중...", 0, 0)
                doc_path = add_document(
                    library_path,
                    effective_title,
                    doc_id,
                    files=downloaded_files,
                )
        else:
            doc_path = add_document(library_path, effective_title, doc_id)
    else:
        doc_path = add_document(library_path, effective_title, doc_id)

    # 6~8은 문헌 폴더가 이미 생긴 뒤의 마무리 단계다. 여기서 실패하면
    # 부분 생성물(manifest 미완성·커밋 안 된 문헌)이 남던 것이
    # 2026-07-17 감사에서 확인되었다 (create-from-files와 실패 시맨틱 비등가).
    # 실패 시 폴더를 정리하고 예외를 다시 던져 "실패 = 아무것도 안 남음"을
    # create-from-files와 동일하게 보장한다.
    try:
        # 6. manifest.json의 parts에 페이지 수와 라벨 업데이트
        manifest = get_document_info(doc_path)
        for i, part in enumerate(manifest.get("parts", [])):
            if i < len(asset_parts_info):
                part["page_count"] = asset_parts_info[i].get("page_count")
                part["label"] = asset_parts_info[i]["label"]
        if bibliography:
            manifest["completeness_status"] = "bibliography_added"
        _write_json(doc_path / "manifest.json", manifest)

        # 7. 서지정보 저장
        # 왜 try/except로 감싸는가:
        #   문헌 폴더 + 이미지가 이미 생성된 상태에서 서지정보 검증만 실패하면
        #   전체를 502로 날리는 것은 연구자에게 큰 손실이다.
        #   서지정보 저장이 실패해도 문헌 자체는 생성 완료로 처리하고,
        #   경고를 반환하여 나중에 서지정보를 수동으로 수정할 수 있게 한다.
        bib_warning = None
        try:
            save_bibliography(doc_path, bibliography)
        except Exception as bib_err:
            bib_warning = f"서지정보 저장 실패 (문헌은 생성됨): {bib_err}"
            # 검증 실패한 원본 데이터를 그대로 파일에 저장 (검증 건너뛰기)
            # 왜: 연구자가 나중에 서지 편집 탭에서 수정할 수 있도록 보존한다.
            try:
                _write_json(doc_path / "bibliography.json", bibliography)
            except Exception:
                pass

        # 8. git commit — with 문으로 열어 실패 시에도 .git 핸들이 닫히게 한다
        # (Windows에서 핸들이 열려 있으면 아래 rmtree가 부분 실패한다)
        with git.Repo(doc_path) as repo:
            repo.git.add("-A")  # git 바이너리 호출 — .git/ 내부 추가 방지
            # add_document 가 훅을 껐다. 그래도 막히면 문헌은 그대로 두고 알린다
            # (폴더를 지우지 않는다).
            _commit, _hook_error = commit_index(repo, f"feat: URL에서 문헌 생성 ({parser_id})")
            if _commit is None:
                logging.getLogger(__name__).warning(
                    "URL 문헌 생성 커밋이 훅에 막힘(%s): %s", doc_id, _hook_error
                )
    except Exception:
        # Windows에서 .git 내부 읽기전용 파일 때문에 일부가 남을 수 있으나
        # (ignore_errors), 최선의 정리를 시도한 뒤 원래 예외를 그대로 올린다.
        shutil.rmtree(doc_path, ignore_errors=True)
        raise

    result = {
        # 서고 기준 상대 경로 — 응답에 PC의 절대 경로(사용자 이름·폴더 구조)를 싣지 않는다
        "doc_path": f"documents/{doc_id}",
        "document_id": doc_id,
        "title": effective_title,
        "bibliography": bibliography,
        "parts": manifest.get("parts", []),
        "parser_id": parser_id,
        "asset_count": len(downloaded_files),
    }
    if bib_warning:
        result["warning"] = bib_warning
    return result


# ──────────────────────────────────────────────────────────
# 일괄 교정 (Batch Correction)
# ──────────────────────────────────────────────────────────


def search_char_in_pages(
    doc_path: str | Path,
    part_id: str,
    page_start: int,
    page_end: int,
    target_char: str,
) -> list[dict]:
    """여러 페이지에서 특정 글자를 검색한다.

    목적: 일괄 교정의 미리보기 단계. 교정 대상 글자가 어느 페이지의
          어느 위치에 있는지 찾아서, 이미 교정된 위치는 제외한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_start — 검색 시작 페이지 (1부터).
        page_end — 검색 끝 페이지 (포함).
        target_char — 찾을 글자 (1글자).
    출력:
        페이지별 검색 결과 리스트:
        [
            {
                "page": int,
                "count": int,
                "positions": [
                    {"char_index": int, "context": str},
                    ...
                ]
            },
            ...
        ]
    왜 이렇게 하는가:
        일괄 교정 전 사용자가 매칭 결과를 미리 확인할 수 있도록 한다.
        이미 교정된 위치를 제외해야 같은 글자를 중복 교정하지 않는다.
    """
    doc_path = Path(doc_path).resolve()
    results = []

    for page_num in range(page_start, page_end + 1):
        # 원본 텍스트 로드
        text_result = get_page_text(doc_path, part_id, page_num)
        text = text_result.get("text", "")
        if not text:
            continue

        # 교정 기록(corrections.json)으로 《이미 고친 자리》를 빼지 않는다. 확정본(L4) 본문이
        # 정본이라, 글자가 본문에 남아 있으면 아직 안 고친 것이다. 전에는 기록만 남기고 본문은
        # 안 고쳤으므로(아래 apply_batch_corrections 참조) 기록으로 빼면 《고쳤다고 적혔는데
        # 본문엔 그대로》인 자리를 영영 못 고친다(사용자 보고 2026-09-09).
        positions = []
        for i, ch in enumerate(text):
            if ch == target_char:
                # 컨텍스트: 앞뒤 5글자
                ctx_start = max(0, i - 5)
                ctx_end = min(len(text), i + 6)
                context = text[ctx_start:ctx_end]
                positions.append(
                    {
                        "char_index": i,
                        "context": context,
                    }
                )

        if positions:
            results.append(
                {
                    "page": page_num,
                    "count": len(positions),
                    "positions": positions,
                }
            )

    return results


def apply_batch_corrections(
    doc_path: str | Path,
    part_id: str,
    page_start: int,
    page_end: int,
    original_char: str,
    corrected_char: str,
    correction_type: str = "ocr_error",
    note: str | None = None,
) -> dict:
    """여러 페이지에 걸쳐 같은 글자를 일괄 교정한다.

    목적: 같은 OCR 오류가 여러 페이지에서 반복될 때, 한 번에 모두 교정한다.
    입력:
        doc_path — 문헌 디렉토리 경로.
        part_id — 권 식별자.
        page_start — 교정 시작 페이지.
        page_end — 교정 끝 페이지 (포함).
        original_char — 교정 전 글자.
        corrected_char — 교정 후 글자.
        correction_type — 교정 유형 (기본: 'ocr_error').
        note — 교정 비고.
    출력:
        {
            "total_corrected": int,
            "pages_affected": int,
            "details": [
                {"page": int, "corrected": int},
                ...
            ]
        }
    왜 이렇게 하는가:
        **확정본(L4) 본문을 고친다** — 교정 탭이 보고 편집하는 것이 그 파일이다. 전에는 쪽마다
        corrections.json에 항목만 적고 본문은 그대로 두어, 「실행」을 눌러도 화면에 아무 변화가
        없었다(사용자 보고 2026-09-09 — 《적용이 안 된다》). 기록은 지금도 남긴다(corrected_by
        'human_batch') — 무엇을 언제 고쳤는지의 목록이지, 본문의 정본이 아니다.
    """
    doc_path = Path(doc_path).resolve()
    total = 0
    notices: list[dict] = []  # 쪽마다 《교정 옮김》 소식 — 화면이 알린다(rebase_notice)
    details = []

    for page_num in range(page_start, page_end + 1):
        # 원본 텍스트 로드
        text_result = get_page_text(doc_path, part_id, page_num)
        text = text_result.get("text", "")
        if not text:
            continue

        # 텍스트에서 original_char 검색 → 본문을 바꾸고 기록 항목을 만든다
        new_corrs = []
        for i, ch in enumerate(text):
            if ch == original_char:
                entry = {
                    "page": page_num,
                    "block_id": None,
                    "line": None,
                    "char_index": i,
                    "type": correction_type,
                    "original_ocr": original_char,
                    "corrected": corrected_char,
                    "corrected_by": "human_batch",
                    "confidence": None,
                    "note": note,
                }
                new_corrs.append(entry)

        if not new_corrs:
            continue

        # 본문부터 고친다 — 이것이 화면에 보이는 것이다.
        # save_page_text가 이 쪽의 사람 교정을 새 본문 위로 옮겨 저장한다(_plan_corrections_rebase).
        saved = save_page_text(
            doc_path, part_id, page_num, text.replace(original_char, corrected_char)
        )
        notice = rebase_notice(page_num, saved)
        if notice:
            notices.append(notice)

        # 기록을 덧붙인다. 위에서 읽어 둔 목록이 아니라 **옮겨 붙인 뒤의 파일**을 다시 읽는다 —
        # 옛 목록으로 쓰면 방금 옮긴 교정과 자유 편집 교정본(corrected_text)을 지운다(2026-10-02).
        # 덧붙이는 항목은 《무엇을 고쳤나》의 기록이다. 본문이 이미 바뀌어 원문 글자가
        # 그 자리에 없으므로 교정 적용 때는 건너뛰어진다(두 번 바꾸지 않는다).
        fresh = get_page_corrections(doc_path, part_id, page_num)
        save_data = {
            "part_id": part_id,
            "corrections": (fresh.get("corrections") or []) + new_corrs,
            "corrected_text": fresh.get("corrected_text"),
        }
        save_page_corrections(doc_path, part_id, page_num, save_data)

        total += len(new_corrs)
        details.append({"page": page_num, "corrected": len(new_corrs)})

    return {
        "total_corrected": total,
        "pages_affected": len(details),
        "details": details,
        "corrections_notices": notices,
    }

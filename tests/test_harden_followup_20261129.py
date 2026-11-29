"""D-155 감사가 과제로 남긴 것(B-089~B-091)을 고친 것을 고정한다 (2026-11-29).

1. 해석 폴더 가져오기 — 커밋 실패가 응답·화면 머리에 닿고, 도중에 거부되면 반쯤 쓴 폴더가 제자리에
   남지 않으며 쓴 것은 지우지 않고 서고 휴지통(.trash)으로 간다. 이미 있는 저장소는 덮어쓰지 않는다.
2. 같은 저장소의 커밋이 동시에 돌아도 하나도 빠지지 않는다(저장소별 잠금).
3. 백업을 여러 번 불러도 옛 백업이 사라지지 않는다(세대 폴더, 상한을 넘는 것만 휴지통). 복원은
   어느 세대에서든 된다.
4. 참조 사전 지우기가 휴지통을 거친다.
5. 길이 머리 없는(chunked) 본문도 크기 상한을 넘으면 413이고, 정상 업로드는 그대로 된다.
7. LLM 주소 저장 — 다른 출처 요청은 403, 링크 로컬·메타데이터 주소는 거부, 내부망 주소는 받는다.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import git
import pytest
from fastapi.testclient import TestClient

from app.server import app

SRC = Path(__file__).resolve().parent.parent / "src"


# ── 공용 픽스처 ─────────────────────────────────────────────────────────────


@pytest.fixture()
def lib_client(tmp_path):
    """빈 서고 + 문헌 d1(manifest만). 출력: (TestClient, 서고 경로)."""
    from app._state import set_library_path
    from core.library import init_library

    lib = tmp_path / "lib"
    init_library(lib)
    doc = lib / "documents" / "d1"
    doc.mkdir(parents=True)
    (doc / "manifest.json").write_text(
        json.dumps({"document_id": "d1", "title": "담초", "parts": []}), encoding="utf-8"
    )
    set_library_path(lib.resolve())
    with TestClient(app) as c:
        yield c, lib.resolve()


def _folder_files(interp_id: str, extra: list[tuple[str, bytes]] = ()):
    manifest = json.dumps(
        {"interpretation_id": interp_id, "source_document_id": "d1", "title": "가져온 것"}
    ).encode()
    files = [("files", (f"{interp_id}/manifest.json", manifest, "application/json"))]
    files += [("files", (f"{interp_id}/{name}", data, "application/octet-stream"))
              for name, data in extra]
    return files


# ── 0. 시험의 네트워크 차단이 비동기 접속에도 걸린다(conftest) ─────────────


def test_async_connect_to_relaying_local_port_is_blocked():
    """Windows Proactor 루프의 접속(ConnectEx)도 막힌다 — 이 PC의 Ollama(11434)에 닿지 않는다.

    2026-11-29: 쓰기 GET 자동 검출 시험이 /api/llm/accounts를 불렀을 때 비동기 접속이 차단을 비껴
    이 PC의 Ollama에 닿았다(socket.connect만 막고 있었다).
    """
    import asyncio

    import httpx

    async def go():
        async with httpx.AsyncClient(timeout=3) as client:
            await client.get("http://127.0.0.1:11434/api/version")

    with pytest.raises(httpx.ConnectError) as ei:
        asyncio.run(go())
    # 원인 사슬 어딘가에 conftest의 차단 문구가 있어야 한다(Ollama가 꺼져 있어서 난 실패가 아니라)
    chain, e = [], ei.value
    while e is not None and len(chain) < 20:
        chain.append(e)
        e = e.__cause__ or e.__context__
        if isinstance(e, BaseExceptionGroup):  # noqa: F821 — 3.11+ 내장(이 저장소는 3.12)
            chain.extend(e.exceptions)
            e = e.exceptions[0]
    assert any("차단" in str(x) for x in chain), [repr(x) for x in chain]


# ── 1. 해석 폴더 가져오기 ───────────────────────────────────────────────────


def test_folder_import_reports_commit_failure(lib_client, monkeypatch):
    """git이 없거나 초기화가 실패해도 200이지만, 응답에 committed: False와 사유가 있다.

    화면 머리(X-CTB-Commit-Blocked)도 붙는다.
    """
    c, lib = lib_client

    def boom(*a, **k):
        raise git.GitCommandNotFound("git", "없음")

    monkeypatch.setattr(git.Repo, "init", boom)
    r = c.post("/api/import/interpretation-folder", files=_folder_files("i2", [("a.json", b"{}")]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["git"]["committed"] is False, body
    assert body["git"].get("detail"), body
    assert r.headers.get("X-CTB-Commit-Blocked") == "1", dict(r.headers)
    # 파일 자체는 가져왔다
    assert (lib / "interpretations" / "i2" / "a.json").exists()


def test_folder_import_reports_hook_block(lib_client, monkeypatch):
    """훅이 커밋을 막은 경우(commit_index가 None)도 응답의 git 칸에 실린다."""
    from core import git_commit_guard

    c, _lib = lib_client
    monkeypatch.setattr(git_commit_guard, "commit_index", lambda repo, msg: (None, "훅이 막음"))
    r = c.post("/api/import/interpretation-folder", files=_folder_files("i3"))
    assert r.status_code == 200, r.text
    g = r.json()["git"]
    assert g["committed"] is False and g["reason"] == "hook_blocked", g


def test_folder_import_success_reports_commit(lib_client):
    c, lib = lib_client
    r = c.post("/api/import/interpretation-folder", files=_folder_files("i4", [("a.json", b"{}")]))
    assert r.status_code == 200, r.text
    assert r.json()["git"]["committed"] is True
    assert "X-CTB-Commit-Blocked" not in r.headers
    repo = git.Repo(lib / "interpretations" / "i4")
    assert "a.json" in repo.git.ls_files().splitlines()


@pytest.mark.parametrize("bad_name", ["../../escape.txt", "sub/../../x.txt", "C:pwn.txt"])
def test_rejected_folder_import_leaves_nothing_in_place_and_trashes_written(lib_client, bad_name):
    """도중에 거부되면 제자리(interpretations/i5)에 반쯤 쓴 폴더가 없다.

    쓴 것은 지우지 않고 서고 휴지통에 있다.
    """
    c, lib = lib_client
    files = _folder_files("i5", [("a.json", b'{"x": 1}'), (bad_name, b"x")])
    r = c.post("/api/import/interpretation-folder", files=files)
    assert r.status_code == 400, r.text
    assert not (lib / "interpretations" / "i5").exists()
    trashed = list((lib / ".trash" / "interpretations").glob("*_i5"))
    assert len(trashed) == 1, list((lib / ".trash").rglob("*"))
    assert (trashed[0] / "a.json").read_bytes() == b'{"x": 1}'
    # 임시 자리도 남지 않는다
    tmp_root = lib / ".ctb-import-tmp"
    assert not tmp_root.exists() or not any(tmp_root.iterdir())


def test_existing_interpretation_is_not_overwritten(lib_client):
    """같은 id가 이미 있으면 파일을 건드리지 않고 등록만 한다(덮어쓰기 없음) — 항목 8."""
    c, lib = lib_client
    target = lib / "interpretations" / "i6"
    target.mkdir(parents=True)
    (target / "manifest.json").write_text('{"keep": true}', encoding="utf-8")
    (target / "a.json").write_text("원래 것", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in target.iterdir()}
    r = c.post(
        "/api/import/interpretation-folder",
        files=_folder_files("i6", [("a.json", "덮어쓰려는 것".encode()), ("new.json", b"{}")]),
    )
    assert r.status_code == 200, r.text
    assert r.json()["file_count"] == 0
    assert {p.name: p.read_bytes() for p in target.iterdir()} == before


def test_folder_import_has_no_irreversible_delete():
    """해석 폴더 가져오기 코드에 rmtree·unlink가 없다 — 실패 정리는 휴지통 길로만."""
    import inspect

    from app.routers import version

    src = inspect.getsource(version.api_import_interpretation_folder)
    assert "rmtree" not in src and ".unlink(" not in src


# ── 2. 같은 저장소의 동시 커밋 ──────────────────────────────────────────────


def test_concurrent_commits_to_one_repo_all_land(tmp_path):
    """스레드 N개가 같은 해석 저장소에 동시에 커밋해도 N개가 전부 이력에 남는다(index.lock 경합)."""
    from core.interpretation import git_commit_interpretation

    repo_path = tmp_path / "interp"
    repo_path.mkdir()
    repo = git.Repo.init(repo_path)
    (repo_path / "seed.txt").write_text("시작", encoding="utf-8")
    repo.git.add("-A")
    repo.index.commit("chore: 시작")

    n = 12
    start = threading.Barrier(n)
    results: list = [None] * n

    def work(i: int) -> None:
        (repo_path / f"f{i:02d}.txt").write_text(str(i), encoding="utf-8")
        start.wait()
        try:
            results[i] = git_commit_interpretation(repo_path, f"feat: {i}")
        except Exception as e:  # noqa: BLE001 — 경합 실패를 결과로 모은다
            results[i] = e

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    errors = [r for r in results if isinstance(r, Exception)]
    assert not errors, errors
    tracked = set(git.Repo(repo_path).git.ls_files().splitlines())
    assert {f"f{i:02d}.txt" for i in range(n)} <= tracked
    assert git.Repo(repo_path).git.status("--porcelain") == ""


def test_repo_lock_is_per_repo_and_reentrant(tmp_path):
    from core.git_commit_guard import repo_lock

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert repo_lock(a) is repo_lock(str(a) + "/")
    assert repo_lock(a) is not repo_lock(b)
    with repo_lock(a):
        with repo_lock(a):  # 같은 스레드에서 다시 잡아도 멈추지 않는다
            pass


# ── 3. 백업 세대 ────────────────────────────────────────────────────────────


def _make_library(path: Path, marker: str) -> None:
    from core.library import init_library

    if not path.exists():
        init_library(path)
    (path / "marker.txt").write_text(marker, encoding="utf-8")


def _generations(backup_root: Path, name: str) -> list[Path]:
    return sorted(p for p in backup_root.iterdir() if p.name.startswith(name + "_prev"))


def test_backup_keeps_previous_generations(tmp_path):
    """세 번 백업하면 지금 것 + 옛 두 세대가 모두 남는다(예전에는 처음 것이 지워졌다)."""
    from core.backup import backup_library

    lib = tmp_path / "lib"
    dest = tmp_path / "bk" / "lib_backup"
    for i in range(3):
        _make_library(lib, f"판{i}")
        r = backup_library(lib, dest)
        assert r["success"], r
    assert (dest / "marker.txt").read_text(encoding="utf-8") == "판2"
    gens = _generations(dest.parent, dest.name)
    assert [(g / "marker.txt").read_text(encoding="utf-8") for g in gens] == ["판0", "판1"]


def test_backup_sends_only_overflow_generations_to_recycle_bin(tmp_path, fake_recycle_bin):
    """옛 세대가 상한(3)을 넘으면 가장 오래된 것만 휴지통으로 간다 — 지우지 않는다."""
    from core.backup import backup_library

    lib = tmp_path / "lib"
    dest = tmp_path / "bk" / "lib_backup"
    for i in range(6):
        _make_library(lib, f"판{i}")
        assert backup_library(lib, dest)["success"]
    gens = _generations(dest.parent, dest.name)
    assert [(g / "marker.txt").read_text(encoding="utf-8") for g in gens] == ["판2", "판3", "판4"]
    recycled = sorted((p / "marker.txt").read_text(encoding="utf-8") for p in fake_recycle_bin())
    assert recycled == ["판0", "판1"]


def test_backup_counts_legacy_prev_and_never_touches_foreign_folders(tmp_path, fake_recycle_bin):
    """옛 판의 `이름_prev`는 가장 오래된 세대로 센다.

    이 앱이 만들지 않은 `_prev…` 폴더는 건드리지 않는다.
    """
    from core.backup import backup_library

    lib = tmp_path / "lib"
    dest = tmp_path / "bk" / "lib_backup"
    _make_library(lib, "판0")
    assert backup_library(lib, dest)["success"]
    # 옛 판이 남긴 _prev(우리 백업) 하나와, 사람이 만든 비슷한 이름의 폴더 하나
    legacy = dest.with_name(dest.name + "_prev")
    import shutil

    shutil.copytree(dest, legacy)
    foreign = dest.with_name(dest.name + "_prev_mine")
    foreign.mkdir()
    (foreign / "note.txt").write_text("내 것", encoding="utf-8")
    for i in range(1, 6):
        _make_library(lib, f"판{i}")
        assert backup_library(lib, dest)["success"]
    assert (foreign / "note.txt").read_text(encoding="utf-8") == "내 것"
    assert not legacy.exists()  # 가장 오래된 세대라 먼저 휴지통으로
    assert any(p.name == legacy.name for p in fake_recycle_bin())


def test_restore_works_from_any_generation(tmp_path):
    from core.backup import backup_library, restore_from_backup

    lib = tmp_path / "lib"
    dest = tmp_path / "bk" / "lib_backup"
    for i in range(2):
        _make_library(lib, f"판{i}")
        assert backup_library(lib, dest)["success"]
    old = _generations(dest.parent, dest.name)[0]
    out = tmp_path / "restored"
    r = restore_from_backup(old, out)
    assert r["success"], r
    assert (out / "marker.txt").read_text(encoding="utf-8") == "판0"
    assert not (out / "_backup_meta.json").exists()


def test_backup_module_has_no_irreversible_delete():
    src = (SRC / "core" / "backup.py").read_text(encoding="utf-8")
    assert "rmtree" not in src and ".unlink(" not in src


# ── 4. 참조 사전 지우기 ─────────────────────────────────────────────────────


def test_reference_dict_delete_goes_to_recycle_bin(lib_client, fake_recycle_bin):
    c, lib = lib_client
    interp = lib / "interpretations" / "i7"
    interp.mkdir(parents=True)
    (interp / "manifest.json").write_text(
        json.dumps({"interpretation_id": "i7", "source_document_id": "d1"}), encoding="utf-8"
    )
    r = c.post(
        "/api/interpretations/i7/reference-dicts",
        json={"dictionary_data": {"entries": [{"headword": "天"}]}, "filename": "r1.json"},
    )
    assert r.status_code == 200, r.text
    target = interp / "L7_annotation" / "reference_dicts" / "r1.json"
    assert target.exists()
    r = c.delete("/api/interpretations/i7/reference-dicts/r1.json")
    assert r.status_code in (200, 204), r.text
    assert not target.exists()
    assert [p.name for p in fake_recycle_bin()] == ["r1.json"]
    assert c.get("/api/interpretations/i7/reference-dicts").json()["reference_dicts"] == []


def test_reference_dict_delete_without_recycle_bin_renames(tmp_path, monkeypatch):
    """휴지통이 없는 환경이면 이름만 바꿔 남긴다 — 목록에서는 빠지고 파일은 그대로."""
    from core import recycle
    from core.annotation_dict_match import (
        list_reference_dicts,
        register_reference_dict,
        remove_reference_dict,
    )

    def unavailable(p):
        raise recycle.RecycleUnavailable("없음")

    monkeypatch.setattr(recycle, "_backend", unavailable)
    register_reference_dict(tmp_path, {"entries": []}, "r1.json")
    assert remove_reference_dict(tmp_path, "r1.json") is True
    assert list_reference_dicts(tmp_path) == []
    left = list((tmp_path / "L7_annotation" / "reference_dicts").iterdir())
    assert len(left) == 1 and left[0].name.startswith("r1.json.deleted-")


# ── 5. 청크 본문 크기 상한 ──────────────────────────────────────────────────


def _chunks(total: int, size: int = 64 * 1024):
    sent = 0
    while sent < total:
        n = min(size, total - sent)
        sent += n
        yield b" " * n


def test_chunked_body_over_limit_is_413(lib_client, monkeypatch):
    """길이 머리 없는 본문(Transfer-Encoding: chunked)도 읽으면서 세어 상한을 넘으면 413."""
    c, _lib = lib_client
    monkeypatch.setenv("CTB_MAX_UPLOAD_MB", "1")
    r = c.post(
        "/api/interpretations",
        content=_chunks(3 * 1024 * 1024),
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 413, (r.status_code, r.text[:200])
    assert "CTB_MAX_UPLOAD_MB" in r.json()["error"]


def test_chunked_multipart_over_limit_is_413(lib_client, monkeypatch):
    c, lib = lib_client
    monkeypatch.setenv("CTB_MAX_UPLOAD_MB", "1")
    boundary = "ctbboundary"
    head = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; "
        f"filename=\"i8/manifest.json\"\r\nContent-Type: application/json\r\n\r\n"
    ).encode()

    def body():
        yield head
        yield from _chunks(3 * 1024 * 1024)
        yield f"\r\n--{boundary}--\r\n".encode()

    r = c.post(
        "/api/import/interpretation-folder",
        content=body(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert r.status_code == 413, (r.status_code, r.text[:200])
    assert not (lib / "interpretations" / "i8").exists()


def test_normal_uploads_under_limit_still_work(lib_client, monkeypatch):
    """정상 업로드(길이 머리 있는 multipart, chunked JSON)는 상한 아래에서 그대로 된다."""
    c, lib = lib_client
    monkeypatch.setenv("CTB_MAX_UPLOAD_MB", "4")
    big = b"x" * (3 * 1024 * 1024)  # 3MB — 상한(4MB) 아래
    r = c.post("/api/import/interpretation-folder", files=_folder_files("i9", [("big.bin", big)]))
    assert r.status_code == 200, r.text
    assert (lib / "interpretations" / "i9" / "big.bin").stat().st_size == len(big)
    payload = json.dumps(
        {"interp_id": "i10", "source_document_id": "d1", "interpreter_type": "human",
         "interpreter_name": "t", "title": "t"}
    ).encode()
    r = c.post(
        "/api/interpretations",
        content=iter([payload[:10], payload[10:]]),
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code != 413, r.text


# ── 7. LLM 주소 저장 ────────────────────────────────────────────────────────

CROSS = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"}


@pytest.mark.parametrize("headers", [CROSS, {"Origin": "https://evil.example"}])
def test_llm_keys_cross_origin_is_403(lib_client, headers):
    c, lib = lib_client
    r = c.post(
        "/api/settings/llm-keys", json={"ollama_url": "http://evil.example:11434"}, headers=headers
    )
    assert r.status_code == 403, r.text
    assert not (lib / ".env").exists() or "evil" not in (lib / ".env").read_text(encoding="utf-8")


@pytest.mark.parametrize("field", ["ollama_url", "lmstudio_url", "openai_compat_url"])
@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/",
        "http://169.254.169.254:80/latest/meta-data",
        "http://[fe80::1]:11434",
        "http://[fe80::1%25eth0]:11434",
        "http://[::ffff:169.254.169.254]/",
        "http://2852039166/",  # 169.254.169.254를 10진수 하나로
        "http://0xa9fea9fe/",
        "http://metadata.google.internal/",
        "file:///C:/Windows/win.ini",
        "http://user:pw@192.168.0.10:11434",
    ],
)
def test_llm_url_rejects_link_local_and_metadata(lib_client, field, url):
    c, lib = lib_client
    r = c.post("/api/settings/llm-keys", json={field: url})
    assert r.status_code == 400, (field, url, r.text)
    env = lib / ".env"
    assert not env.exists() or url not in env.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "url",
    ["http://192.168.0.10:11434", "http://10.0.0.5:1234/v1", "http://my-gpu-box:11434",
     "https://ollama.example.org", "http://127.0.0.1:11434"],
)
def test_llm_url_accepts_lan_and_remote_servers(lib_client, url):
    """다른 PC의 Ollama·내부망 서버를 쓰는 정상 사용은 막지 않는다."""
    c, lib = lib_client
    r = c.post("/api/settings/llm-keys", json={"ollama_url": url})
    assert r.status_code == 200, r.text
    assert f"OLLAMA_URL={url}" in (lib / ".env").read_text(encoding="utf-8")

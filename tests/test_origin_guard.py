"""이 PC 브라우저를 거친 다른 출처의 요청(CSRF)을 막는다 — app/request_guard.py.

2026-11-29 보안 감사.

위협: 악성 웹사이트가 사용자 브라우저를 시켜 `http://127.0.0.1:<포트>/api/…`를 부른다. CORS가 없어
응답은 못 읽지만 **요청은 실행된다** — FastAPI는 Content-Type 없는 본문을 JSON으로 풀어서
`fetch(u, {method:"POST", mode:"no-cors", body: Blob([JSON])})` 하나로 JSON 라우트 전부가 돌았다.

판정표(request_guard.origin_problem):
  ① Sec-Fetch-Site가 있으면 same-origin·none만 통과(same-site·cross-site 거부, 메서드 무관).
     예외: /api/가 아닌 경로의 GET·HEAD + Sec-Fetch-Mode: navigate(다른 곳 링크로 첫 화면 열기).
  ② 그 머리가 없고 상태를 바꾸는 메서드인데 Origin이 있으면 이 서버 출처(루프백 이름 + 같은
  포트)여야 한다.
  ③ 둘 다 없으면 통과(명령줄·스크립트·시험).
  + /api/ 아래 POST·PUT·PATCH·DELETE에 본문이 있는데 Content-Type이 없으면 415.
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

import git
import pytest
from fastapi.testclient import TestClient

from app import request_guard as rg
from app.server import app
from tests.route_list import api_routes, iter_routes, original_route

STATIC_JS = Path(__file__).resolve().parent.parent / "src" / "app" / "static"
H = "127.0.0.1:8000"


# ── 판정표(순수 함수) ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("method", "path", "headers", "blocked"),
    [
        # ① Sec-Fetch-Site
        ("POST", "/api/x", {"sec-fetch-site": "cross-site"}, True),
        ("DELETE", "/api/x", {"sec-fetch-site": "cross-site"}, True),
        ("GET", "/api/x", {"sec-fetch-site": "cross-site"}, True),  # 쓰기를 하는 GET이 있다
        ("GET", "/api/x", {"sec-fetch-site": "same-site"}, True),  # 같은 PC 다른 포트의 앱
        ("POST", "/api/x", {"sec-fetch-site": "same-origin"}, False),
        ("GET", "/api/x", {"sec-fetch-site": "none"}, False),  # 주소창·북마크
        ("GET", "/", {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}, False),
        (
            "GET",
            "/static/js/x.js",
            {"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors"},
            True,
        ),
        ("GET", "/api/x", {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}, True),
        ("POST", "/", {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}, True),
        # ② Origin만 있을 때(옛 브라우저)
        ("POST", "/api/x", {"origin": "https://evil.example", "host": H}, True),
        ("POST", "/api/x", {"origin": "null", "host": H}, True),
        ("POST", "/api/x", {"origin": "http://127.0.0.1:9999", "host": H}, True),  # 다른 포트
        ("POST", "/api/x", {"origin": "http://127.0.0.1:8000", "host": H}, False),
        ("POST", "/api/x", {"origin": "http://localhost:8000", "host": H}, False),
        ("PUT", "/api/x", {"origin": "http://[::1]:8000", "host": H}, False),
        ("GET", "/api/x", {"origin": "https://evil.example", "host": H}, False),  # GET은 ①이 맡는다
        # ③ 머리 없음
        ("POST", "/api/x", {"host": H}, False),
    ],
)
def test_origin_decision_table(method, path, headers, blocked):
    assert (rg.origin_problem(method, path, headers) is not None) is blocked


@pytest.mark.parametrize(
    ("method", "path", "headers", "rejected"),
    [
        ("POST", "/api/x", {"content-length": "10"}, True),
        ("PUT", "/api/x", {"transfer-encoding": "chunked"}, True),
        ("POST", "/api/x", {"content-length": "10", "content-type": "application/json"}, False),
        ("POST", "/api/x", {"content-length": "0"}, False),
        ("POST", "/api/x", {}, False),
        ("GET", "/api/x", {"content-length": "10"}, False),
        ("POST", "/static/x", {"content-length": "10"}, False),
    ],
)
def test_content_type_decision_table(method, path, headers, rejected):
    assert (rg.content_type_problem(method, path, headers) is not None) is rejected


@pytest.mark.parametrize(
    ("path", "bad"),
    [
        ("/api/documents/d1", False),
        ("/api/documents/d1/parts/vol1/pages/1/ocr", False),
        ("/api/variant-dicts/variant_내 사전", False),
        ("/api/documents/..\\x", True),
        ("/api/documents/../x", True),
        ("/api/documents/./x", True),
        ("/api/documents/C:x", True),
        ("/api/documents/x\x00", True),
        ("/api/documents/x\n", True),
    ],
)
def test_path_decision_table(path, bad):
    assert (rg.path_problem(path) is not None) is bad


# ── 앱에 붙었는가(통합) ─────────────────────────────────────────────────────


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """빈 서고 하나. 다른 출처 요청이 서고를 바꾸지 못하는지 본다."""
    from app._state import set_library_path
    from core.library import init_library

    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    lib = tmp_path / "lib"
    init_library(lib)
    set_library_path(lib.resolve())
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        yield c, tmp_path


CROSS = {
    "Origin": "https://evil.example",
    "Sec-Fetch-Site": "cross-site",
    "Sec-Fetch-Mode": "no-cors",
}
OLD_BROWSER_CROSS = {"Origin": "https://evil.example"}


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        # 서고 전환·생성·백업·복원 — 임의 경로를 받는 설계라 Origin 규칙이 유일한 방어다
        ("POST", "/api/library/switch", {"path": "C:/x"}),
        ("POST", "/api/library/init", {"path": "C:/x"}),
        ("POST", "/api/library/quick-start", None),
        ("POST", "/api/library/restore", {"backup_path": "C:/x", "restore_path": "C:/y"}),
        ("POST", "/api/library/backup", None),
        ("POST", "/api/settings/backup-path", {"path": "C:/x"}),
        ("DELETE", "/api/documents/d1", None),
        ("POST", "/api/interpretations", {"interp_id": "x"}),
    ],
)
@pytest.mark.parametrize("headers", [CROSS, OLD_BROWSER_CROSS], ids=["sec-fetch", "origin-only"])
def test_cross_origin_state_changes_are_403(client, method, url, body, headers):
    c, _ = client
    r = c.request(method, url, json=body, headers=headers)
    assert r.status_code == 403, r.text
    assert "다른 웹사이트" in r.json()["error"]


# 상태를 바꾸는 GET — 메서드를 바꾸면 라우트·화면이 같이 바뀌어 이번에는 그대로 둔다. 대신 다른
# 출처의
# GET을 ① 규칙이 막는 것을 하나씩 고정한다. **새 GET이 쓰기를 하게 되면 이 표에 더한다**
# (test_get_routes_that_write_are_listed가 GET 함수 본문의 직접 쓰기를 찾아 표와 대조한다).
GET_ROUTES_THAT_WRITE = {
    "/api/library/git-health": "서고 git 오염을 발견하면 수리(repair_git_contamination)",
    "/api/settings/decision-models": "?check=true면 서버 키로 OpenRouter를 부른다(비용)",
    "/api/llm/accounts": "Ollama 모델 받기(pull)를 띄울 수 있다",
    "/api/interpretations/{interp_id}/dependency": "dependency.json을 다시 쓴다",
    "/api/interpretations/{interp_id}/entities/page/{page_num}": "옛 단위 이관을 쓰고 커밋한다",
    "/api/interpretations/{interp_id}/entities/{entity_type}": "옛 단위 이관을 쓰고 커밋한다",
    # 아래 다섯은 2026-11-29 동적 검출(test_get_routes_that_write_match_table_dynamically)이 찾았다.
    "/api/interpretations/{interp_id}/entities/{entity_type}/{entity_id}": (
        "unit 하나를 읽을 때도 옛 단위 이관을 쓰고 커밋한다"
    ),
    # 아래 넷:(test_get_routes_that_write_match_table_dynamically)이 찾았다.
    # 처음 쓰는 서고에 앱 기본 이체자 사전을 한 번 복사해 넣는다(D-104, alignment._get_resources_dir
    # —
    # 이미 있으면 쓰지 않는다). 읽기에서 없애려면 목록·활성 사전·캐시가 앱 폴더와 서고 폴더를 함께
    # 봐야
    # 해 D-104 구조가 바뀐다 — 이번에는 표에 둔다.
    "/api/alignment/variant-dict": "처음 쓰는 서고에 기본 이체자 사전을 복사해 넣는다(D-104)",
    "/api/variant-dicts": "처음 쓰는 서고에 기본 이체자 사전을 복사해 넣는다(D-104)",
    "/api/variant-dicts/{name}": "처음 쓰는 서고에 기본 이체자 사전을 복사해 넣는다(D-104)",
    "/api/variant-dicts/{name}/export": "처음 쓰는 서고에 기본 이체자 사전을 복사해 넣는다(D-104)",
}


def test_get_routes_that_write_table_matches_app():
    gets = {r.path for r in api_routes(app) if "GET" in (getattr(r, "methods", None) or set())}
    for p in GET_ROUTES_THAT_WRITE:
        assert p in gets, p


def test_get_routes_that_write_are_listed():
    """GET 함수 본문에 직접 쓰기(저장·커밋·수리·subprocess)가 보이면 위 표에 있어야 한다.

    한계: 도우미 함수 속의 쓰기는 보지 못한다(위 표의 나머지 다섯이 그 꼴이다 — 감사로 찾았다).
    """
    pat = re.compile(
        r"write_json_atomic|\.write_text\(|\.write_bytes\(|git_commit\w*\(|subprocess\.|"
        r"\.unlink\(|shutil\.|repair_\w+\(|migrate_\w+\(|\.commit\("
    )
    found = set()
    for r in api_routes(app):
        if "GET" in (getattr(r, "methods", None) or set()):
            if pat.search(inspect.getsource(r.endpoint)):
                found.add(r.path)
    assert found <= set(GET_ROUTES_THAT_WRITE), (
        f"표에 없는 쓰기 GET: {sorted(found - set(GET_ROUTES_THAT_WRITE))}"
    )


# ── 쓰기 GET 자동 검출(동적, 2026-11-29 B-091) ─────────────────────────────
# 위의 정적 검사는 라우트 함수 본문만 본다 — 도우미 속 쓰기(옛 자료 이관·수리)는 감사로 찾아 표에
# 넣었다.
# 이 시험은 **실제로 불러 본다**: 옛 자료가 남은 서고(해석 저장소 안의 경계 파일 — D-097 이관
# 대상)를
# 한 번 만들어 두고, 모든 GET `/api/` 라우트를 라우트마다
# 그 서고의 새 사본에서 한 번씩 부른 뒤 서고·설정 폴더의 파일 트리(경로·크기·수정 시각·해시)가
# 바뀌었거나
# git 아닌 자식 프로세스를 띄우려 한 라우트를 모은다. 그 집합이 표와 정확히 같아야 한다.
# 표에는 있지만 이 시험이 재지 못하는 것은 아래 사유와 함께 따로 적는다(파일을 쓰지 않는 바깥 호출).

GET_WRITES_NOT_MEASURABLE_HERE = {
    "/api/settings/decision-models": "파일을 쓰지 않는다 — ?check=true면 바깥(OpenRouter) 호출이고 "
    "시험에서는 네트워크가 막혀 있다",
    "/api/llm/accounts": "이 PC에 Ollama가 떠 있고 비전 모델이 없을 때만 받기를 띄운다 — "
    "시험에서는 11434가 막혀 닿지 않는다",
    "/api/library/git-health": "색인에 .git 내부 파일이 든 저장소에서만 수리한다 — 지금의 "
    "git·GitPython은 그런 색인을 만들지 않아(둘 다 .git 경로를 거부한다) 시험 서고를 꾸밀 수 "
    "없다. 본문의 repair_ 호출은 위 정적 검사가 잡는다",
}

# 경로 인자 기본값(tests/test_path_escape.py와 같은 이름) — part_id는 픽스처가 실제 값으로 바꾼다
_SWEEP_DEFAULTS = {
    "doc_id": "d1", "interp_id": "i1", "page_num": "1", "page_number": "1", "page": "1",
    "block_id": "b1", "name": "variant_chars", "filename": "x.json", "layer": "L5_reading",
    # entity_type은 unit — 옛 경계 이관(_ensure_boundaries)이 unit 목록에서만 돈다
    "sub_type": "main_text", "entity_type": "unit", "entity_id": "e1", "tag_id": "t1",
    "ann_id": "a1", "mark_id": "m1", "translation_id": "tr1", "unit_id": "u1",
    "trash_type": "documents", "trash_name": "20260101T000000_d9", "repo_type": "documents",
    "repo_id": "d1", "parser_id": "ndl", "type_id": "x", "commit_hash": "abc",
    "file_path": "a.txt", "document_id": "d1", "interpretation_id": "i1",
}
# 라우트별로 더 줄 쿼리(쓰기 조건을 켜는 값)
_SWEEP_EXTRA_QUERY = {"/api/settings/decision-models": {"check": "true"}}
_SWEEP_PARAM_RE = re.compile(r"\{([a-z_]+)(?::path)?\}")


def _file_tree(*roots: Path) -> dict:
    """루트들 아래 모든 파일의 (크기, 수정 시각, sha256) — 생김·사라짐·바뀜을 비교한다."""
    import hashlib
    import os

    out = {}
    for root in roots:
        for d, _dirs, files in os.walk(root):
            for f in files:
                p = Path(d) / f
                try:
                    st = p.stat()
                    digest = hashlib.sha256(p.read_bytes()).hexdigest()
                except OSError:
                    continue
                rel = p.relative_to(root).as_posix()
                # git 색인은 `git status`가 파일 시각 캐시를 고쳐 쓴다 — 상태가 아니라 캐시다
                # (내용 항목은 그대로). 커밋·이관 같은 진짜 쓰기는 objects·refs·작업 파일로
                # 드러난다.
                if rel == ".git/index" or rel.endswith("/.git/index"):
                    continue
                out[f"{root.name}/{rel}"] = (
                    st.st_size, st.st_mtime_ns, digest
                )
    return out


def _sweep_query(route, part_id: str) -> dict:
    """그럴듯한 쿼리 — 필수 쿼리 칸과 이름 칸(part_id 등)을 채운다."""
    q = {}
    for p in route.dependant.query_params:
        name = p.name
        if name in ("part_id",):
            q[name] = part_id
        elif name in _SWEEP_DEFAULTS:
            q[name] = _SWEEP_DEFAULTS[name]
        elif p.field_info.is_required():
            ann = getattr(p.field_info, "annotation", None)
            q[name] = {int: "1", bool: "false", float: "1"}.get(ann, "x")
    q.update(_SWEEP_EXTRA_QUERY.get(route.path, {}))
    return q


@pytest.fixture(scope="module")
def stale_library_template(tmp_path_factory):
    """옛 자료가 남은 서고 하나(문헌 d1·해석 i1) — 라우트마다 이것을 복사해 쓴다.

    출력: (템플릿 폴더 — lib/·config/를 담는다, 권 id).
    """
    import fitz

    from app._state import get_library_path, set_library_path
    from core.boundaries import boundaries_dir
    from core.library import init_library

    base = tmp_path_factory.mktemp("get-write-sweep")
    lib = base / "lib"
    (base / "config").mkdir()
    init_library(lib)
    saved = get_library_path()
    set_library_path(lib.resolve())
    try:
        with TestClient(app) as c:
            pdf = base / "t.pdf"
            d = fitz.open()
            d.new_page(width=400, height=600)
            d.save(str(pdf))
            d.close()
            r = c.post(
                "/api/documents/create-from-files",
                data={"doc_id": "d1", "title": "담초"},
                files=[("files", ("t.pdf", pdf.read_bytes(), "application/pdf"))],
            )
            assert r.status_code == 200, r.text
            part_id = r.json()["parts"][0]["part_id"]
            r = c.post(
                "/api/interpretations",
                json={"interp_id": "i1", "source_document_id": "d1", "interpreter_type": "human",
                      "interpreter_name": "t", "title": "t"},
            )
            assert r.status_code == 200, r.text
            pdf.unlink()
    finally:
        set_library_path(saved)
    lib = lib.resolve()
    # ① D-097 이전 서고 — 경계 파일이 해석 저장소 안에 남아 있다(읽을 때 원본 저장소로 옮긴다)
    interp = lib / "interpretations" / "i1"
    bdir = boundaries_dir(interp)
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / f"{part_id}.json").write_text(
        json.dumps({"document_id": "d1", "part_id": part_id, "boundaries": []}), encoding="utf-8"
    )
    repo = git.Repo(interp)
    repo.git.add("-A")
    repo.index.commit("chore: 옛 경계 자리")
    repo.close()
    return base, part_id


def test_get_routes_that_write_match_table_dynamically(
    stale_library_template, tmp_path, monkeypatch
):
    """모든 GET /api/ 라우트를 불러 실제로 쓰는(또는 프로그램을 띄우는) 것이 표와 같은지 본다."""
    import shutil
    import subprocess

    from app._state import set_library_path

    template, part_id = stale_library_template
    spawned: list = []
    orig_init = subprocess.Popen.__init__

    def guarded_init(self, args, *a, **kw):
        argv0 = args[0] if isinstance(args, (list, tuple)) and args else str(args).split(" ")[0]
        exe = Path(str(argv0)).name.lower()
        if exe in ("git", "git.exe"):
            return orig_init(self, args, *a, **kw)
        # 꾸러미가 깔렸는지 보는 `python -c "import x"`(core.extras._probe)는 읽기다 — 띄우지는 않되
        # 쓰기로 세지 않는다
        is_probe = (
            isinstance(args, (list, tuple)) and len(args) == 3 and args[1] == "-c"
            and str(args[2]).startswith("import ") and exe.startswith("python")
        )
        if not is_probe:
            spawned.append(exe)
        raise FileNotFoundError(f"시험: 프로그램을 띄우지 않는다 — {exe}")

    monkeypatch.setattr(subprocess.Popen, "__init__", guarded_init)

    gets = [
        r for r in api_routes(app)
        if "GET" in (getattr(r, "methods", None) or set())
        and getattr(r, "dependant", None) is not None
    ]
    assert len(gets) > 80, len(gets)
    writers: dict[str, list] = {}
    with TestClient(app) as c:
        for i, route in enumerate(sorted(gets, key=lambda r: r.path)):
            run = tmp_path / f"r{i:03d}"
            shutil.copytree(template, run)
            lib, cfg = run / "lib", run / "config"
            monkeypatch.setenv("CTB_CONFIG_DIR", str(cfg))
            set_library_path(lib)
            before = _file_tree(lib, cfg)
            spawned.clear()
            path_vals = dict(_SWEEP_DEFAULTS, part_id=part_id)
            url = _SWEEP_PARAM_RE.sub(lambda m: path_vals.get(m.group(1), "x"), route.path)
            c.get(url, params=_sweep_query(route, part_id))
            after = _file_tree(lib, cfg)
            keys = before.keys() | after.keys()
            changed = sorted(k for k in keys if before.get(k) != after.get(k))
            if changed or spawned:
                writers[route.path] = changed[:5] + [f"spawn:{s}" for s in spawned]
    found = set(writers)
    expected = set(GET_ROUTES_THAT_WRITE) - set(GET_WRITES_NOT_MEASURABLE_HERE)
    assert set(GET_WRITES_NOT_MEASURABLE_HERE) <= set(GET_ROUTES_THAT_WRITE)
    assert found == expected, (
        f"표에 없는 쓰기 GET: {sorted(found - expected)}\n"
        f"표에는 있는데 쓰지 않은 GET: {sorted(expected - found)}\n"
        f"바뀐 파일: {json.dumps(writers, ensure_ascii=False, indent=1)}"
    )


@pytest.mark.parametrize("path", sorted(GET_ROUTES_THAT_WRITE))
def test_cross_site_get_that_writes_is_403(client, path):
    c, _ = client
    url = (
        path.replace("{interp_id}", "i1").replace("{page_num}", "1").replace("{entity_type}", "tag")
    )
    r = c.get(url, params={"check": "true"}, headers=CROSS)
    assert r.status_code == 403, r.text


def test_same_origin_and_headerless_requests_pass(client):
    c, _ = client
    same = {"Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"}
    assert c.get("/api/library", headers=same).status_code == 200
    assert c.get("/api/library").status_code == 200  # 명령줄·스크립트
    assert c.get("/api/library", headers={"Sec-Fetch-Site": "none"}).status_code == 200  # 주소창
    r = c.post("/api/library/quick-start", headers=same)
    assert r.status_code == 200, r.text
    # 앱 첫 화면은 다른 곳의 링크로도 열린다
    r = c.get("/", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"})
    assert r.status_code != 403


def test_body_without_content_type_is_415(client):
    """no-cors Blob 본문 — Content-Type이 없는 JSON은 라우트에 닿지 않는다."""
    c, tmp = client
    body = b'{"interp_id": "x1", "source_document_id": "d1"}'
    r = c.post("/api/interpretations", content=body)
    assert r.status_code == 415, r.text
    r = c.post("/api/interpretations", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code != 415


def test_oversized_body_is_413(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("CTB_MAX_UPLOAD_MB", "1")
    r = c.post(
        "/api/interpretations",
        content=b"{" + b" " * (2 * 1024 * 1024) + b"}",
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 413, r.text
    assert "CTB_MAX_UPLOAD_MB" in r.json()["error"]


def test_dns_rebinding_host_is_remote_403(client):
    """DNS 재바인딩(악성 이름을 127.0.0.1로 풀기)은 Host 머리가 루프백이 아니어서 앞 PR이 막는다."""
    c, _ = client
    r = c.get("/api/library", headers={"Host": "evil.example:8000"})
    assert r.status_code == 403


def test_no_websocket_routes():
    """http 미들웨어(BaseHTTPMiddleware)는 WebSocket을 거르지 않는다 — WebSocket 라우트가 생기면
    Origin 검사를 그 라우트에 따로 붙여야 한다. 그때 이 시험이 깨져 알려 준다."""
    from starlette.routing import WebSocketRoute

    # 포함한 라우터 속까지 훑는다(tests/route_list.py) — app.routes만 보면 FastAPI 0.137+에서
    # 라우터 안의 WebSocket 라우트가 안 보여 이 시험이 언제나 통과한다.
    api_routes(app)  # 훑기가 비면 여기서 실패한다
    routes = list(iter_routes(app))
    ws = [r.path for r in routes if isinstance(original_route(r), WebSocketRoute)]
    assert ws == [], (
        f"WebSocket 라우트 {ws} — request_guard.origin_problem을 붙이고 이 시험을 고칠 것"
    )


def test_screen_fetches_always_send_content_type():
    """화면 JS의 fetch는 본문이 있으면 Content-Type을 붙이거나 FormData를 보낸다.

    그래서 415에 걸리지 않는다.
    """
    bad = []
    pat = re.compile(r"\bfetch\s*\(")
    for f in STATIC_JS.rglob("*"):
        if f.suffix not in (".js", ".html") or "vendor" in f.parts:
            continue
        s = f.read_text(encoding="utf-8", errors="replace")
        for m in pat.finditer(s):
            depth, j = 1, m.end()
            while j < len(s) and depth:
                depth += {"(": 1, ")": -1}.get(s[j], 0)
                j += 1
            call = s[m.end() : j]
            if not re.search(r"\bbody\s*:", call) or re.search(r"content-type", call, re.I):
                continue
            if re.search(r"body\s*:\s*(formData|form|fd)\b", call):
                continue
            bad.append(f"{f.relative_to(STATIC_JS)}:{s.count(chr(10), 0, m.start()) + 1}")
    assert not bad, "Content-Type 없이 본문을 보내는 fetch:\n" + "\n".join(bad)

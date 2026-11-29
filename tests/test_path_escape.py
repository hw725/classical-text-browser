"""요청 값이 서고 밖을 읽고·쓰고·지우지 못한다 (2026-11-29 보안 감사).

무엇을 고정하는가:
    1. **라우트 전부**: 경로 인자(`{part_id}` 등)에 `..\\`(%5C)·`%2E%2E`·드라이브 문자·UNC를,
    쿼리·JSON 본문의
       이름 칸(part_id·doc_id·layer…)에 `..`·절대 경로·드라이브 문자를 넣으면 400이고, 서고 안팎
       어디에도
       파일이 생기거나 사라지지 않는다. 라우트 목록은 **앱에서 직접 읽는다** — 새 라우트가 생겨도 이
       시험이
       저절로 그 라우트를 덮는다(app/request_guard.py가 막는다).
    2. **core의 경로 조립 함수**: 미들웨어를 거치지 않는 호출(CLI·다른 모듈)도 막는다 — 함수마다
    나쁜
       권 id·문헌 id·층 이름을 넣어 UnsafePathError(ValueError)가 나는지 본다(core/safe_path.py).
    3. 정상 이름(기존 픽스처의 vol1·v1·main·d1, 한글·공백이 든 사전 이름)은 그대로 통과한다.
    4. 이체자 사전 지우기의 PowerShell 명령 주입(이름에 작은따옴표) — 경로가 명령 글자에 들어가지
    않는다.
    5. 기계 검사: 권 id로 파일 이름을 만드는 f-문자열은 `_safe_part(`를 거친다(새 자리에서 빠지지
    않게).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.server import app
from tests.route_list import api_routes

SRC =Path(__file__).resolve().parent.parent / "src"

# ── 나쁜 값 ─────────────────────────────────────────────────────────────

# 경로 인자에 넣을 값(이미 퍼센트 인코딩 — 서버가 풀면 `..\..\..\outside\pwn` 등이 된다)
BAD_PATH_SEGMENTS = [
    "..%5C..%5C..%5Coutside%5Cpwn",  # 역슬래시 탈출(Starlette 경로 인자가 통과시키던 것)
    "%2E%2E",  # `..` 한 칸
    "C%3A%5Cpwn",  # 드라이브 문자 `C:\pwn`
    "%5C%5Cevil%5Cshare",  # UNC `\\evil\share`
]
# 쿼리·본문에 넣을 값(날것)
BAD_VALUES = [
    "..\\..\\..\\outside\\pwn",
    "../../../outside/pwn",
    "C:\\pwn",
    "C:pwn",
    "\\\\evil\\share",
]

# 경로 인자의 기본값 — 나쁜 값을 넣지 않는 칸은 정상 값으로 채운다.
_DEFAULTS = {
    "doc_id": "d1",
    "interp_id": "i1",
    "part_id": "vol1",
    "page_num": "1",
    "page_number": "1",
    "page": "1",
    "block_id": "b1",
    "name": "variant_chars",
    "filename": "x.json",
    "layer": "L5_reading",
    "sub_type": "main_text",
    "entity_type": "tag",
    "entity_id": "e1",
    "tag_id": "t1",
    "ann_id": "a1",
    "mark_id": "m1",
    "translation_id": "tr1",
    "unit_id": "u1",
    "trash_type": "documents",
    "trash_name": "20260101T000000_d9",
    "repo_type": "documents",
    "repo_id": "d1",
    "parser_id": "ndl",
    "type_id": "x",
    "commit_hash": "abc",
    "file_path": "a.txt",
}
_PARAM_RE = re.compile(r"\{([a-z_]+)(?::path)?\}")
_ID_QUERY = {"part_id", "document_id", "interp_id", "interpretation_id", "block_id", "doc_id"}


def _api_routes():
    """(메서드, 경로 틀, 경로 인자들, 쿼리 이름 칸, 본문 이름 칸) — 앱의 /api/ 라우트 전부."""
    from app.request_guard import ID_KEYS

    out = []
    # app.routes를 직접 훑지 않는다 — FastAPI 0.137+에서는 포함한 라우터가 한 칸으로 접혀
    # /api/ 라우트가 0개로 보이고 이 시험 전체가 0건으로 초록이 된다(tests/route_list.py).
    for r in api_routes(app):
        path = r.path
        dep = getattr(r, "dependant", None)
        if dep is None:
            continue
        q = [p.name for p in dep.query_params if p.name in _ID_QUERY]
        body = []
        for p in dep.body_params:
            ann = getattr(p.field_info, "annotation", None)
            fields = getattr(ann, "model_fields", None) or {}
            body += [k for k in fields if k in ID_KEYS]
            if p.name in ID_KEYS:  # Form 칸
                body.append(p.name)
        for m in sorted(r.methods - {"HEAD"}):
            out.append((m, path, _PARAM_RE.findall(path), q, body))
    return out


ROUTES = _api_routes()


def _fill(path: str, override: dict | None = None) -> str:
    o = override or {}
    return _PARAM_RE.sub(lambda m: o.get(m.group(1), _DEFAULTS.get(m.group(1), "x")), path)


# ── 서고 픽스처(모듈 하나에 한 번) ──────────────────────────────────────────


def _tree(base: Path) -> dict:
    """base 아래 모든 파일의 (크기, 수정 시각). 무엇이 생기거나 사라지거나 바뀌었는지 비교한다."""
    out = {}
    for root, _dirs, files in os.walk(base):
        for f in files:
            p = Path(root) / f
            try:
                st = p.stat()
            except OSError:
                continue
            out[str(p.relative_to(base))] = (st.st_size, st.st_mtime_ns)
    return out


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """서고(문헌 d1·해석 i1) + 서고 밖 폴더(outside/sentinel.txt). 출력: (base, lib, part_id)."""
    import fitz

    from app._state import get_library_path, set_library_path
    from core.library import init_library

    base = tmp_path_factory.mktemp("escape")
    lib = base / "lib"
    init_library(lib)
    (base / "outside").mkdir()
    (base / "outside" / "sentinel.txt").write_text("keep", encoding="utf-8")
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
                json={
                    "interp_id": "i1",
                    "source_document_id": "d1",
                    "interpreter_type": "human",
                    "interpreter_name": "t",
                    "title": "t",
                },
            )
            assert r.status_code == 200, r.text
    finally:
        set_library_path(saved)
    pdf.unlink()
    return base, lib.resolve(), part_id


@pytest.fixture()
def client(world):
    from app._state import set_library_path

    base, lib, part_id = world
    set_library_path(lib)
    with TestClient(app) as c:
        yield c, base, part_id


def _send(c, method, url, *, json_body=None, params=None):
    kw = {"params": params}
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        kw["json"] = json_body if json_body is not None else {}
    return c.request(method, url, **kw)


def _assert_rejected(r, base: Path, before: dict):
    assert r.status_code == 400, (r.status_code, r.text[:300])
    msg = r.json().get("error", "")
    assert msg, r.text
    # 오류 문구에 PC의 절대 경로가 실리지 않는다
    assert str(base) not in msg and str(base).replace("\\", "/") not in msg, msg
    assert _tree(base) == before, "서고 안팎의 파일이 바뀌었다"


# ── 1. 라우트 전부 ──────────────────────────────────────────────────────────

_PATH_CASES = [
    (m, p, param, bad)
    for (m, p, params, _q, _b) in ROUTES
    for param in params
    if param not in ("page_num", "page_number", "page")
    for bad in BAD_PATH_SEGMENTS
]


def test_route_inventory_is_not_empty():
    """앱에서 읽은 목록이 실제로 라우트를 덮는다(목록 읽기가 조용히 비면 아래 시험이 다 빈다)."""
    assert len(ROUTES) > 200
    assert len(_PATH_CASES) > 500
    assert any(q for (_m, _p, _ps, q, _b) in ROUTES)
    assert any(b for (_m, _p, _ps, _q, b) in ROUTES)


@pytest.mark.parametrize(("method", "path", "param", "bad"), _PATH_CASES)
def test_path_param_escape_is_400_and_touches_nothing(client, method, path, param, bad):
    c, base, _part = client
    before = _tree(base)
    r = _send(c, method, _fill(path, {param: bad}))
    _assert_rejected(r, base, before)


_QUERY_CASES = [(m, p, q, bad) for (m, p, _ps, qs, _b) in ROUTES for q in qs for bad in BAD_VALUES]


@pytest.mark.parametrize(("method", "path", "qname", "bad"), _QUERY_CASES)
def test_query_id_escape_is_400_and_touches_nothing(client, method, path, qname, bad):
    c, base, _part = client
    before = _tree(base)
    r = _send(c, method, _fill(path), params={qname: bad})
    _assert_rejected(r, base, before)


_BODY_CASES = [
    (m, p, k, bad)
    for (m, p, _ps, _q, ks) in ROUTES
    if m in ("POST", "PUT", "PATCH", "DELETE")
    for k in ks
    for bad in BAD_VALUES
]


@pytest.mark.parametrize(("method", "path", "key", "bad"), _BODY_CASES)
def test_body_id_escape_is_400_and_touches_nothing(client, method, path, key, bad):
    c, base, _part = client
    before = _tree(base)
    r = _send(c, method, _fill(path), json_body={key: bad})
    _assert_rejected(r, base, before)


def test_nested_body_id_and_list_ids_are_checked(client):
    """목록 안의 이름(`{"items":[{"part_id":…}]}`)과 이름 목록(`ref_filenames`)도 본다."""
    c, base, _part = client
    before = _tree(base)
    r = c.post(
        "/api/interpretations/i1/reference-dicts/match",
        json={"blocks": [], "ref_filenames": ["ok.json", "..\\..\\..\\outside\\sentinel.txt"]},
    )
    _assert_rejected(r, base, before)
    r = c.post("/api/documents/d1/export/notes", json={"x": [{"part_id": "../../x"}]})
    _assert_rejected(r, base, before)


def test_folder_import_drive_letter_is_rejected(client, tmp_path):
    """해석 폴더 올리기의 파일 이름 `D:x`가 서고 밖(그 드라이브)에 쓰지 않는다."""
    import json

    c, base, _part = client
    manifest = json.dumps({"interpretation_id": "i9", "source_document_id": "d1"}).encode()
    r = c.post(
        "/api/import/interpretation-folder",
        files=[
            ("files", ("i9/manifest.json", manifest, "application/json")),
            ("files", ("i9/C:pwn.txt", b"x", "text/plain")),
        ],
    )
    assert r.status_code in (400, 500), r.text
    assert not (Path("C:/") / "pwn.txt").exists()
    from app._state import get_library_path

    assert not (get_library_path() / "interpretations" / "i9").exists()


def test_normal_ids_still_work(client):
    """정상 이름은 그대로 통과한다 — 이 검사가 일상 사용을 막지 않는다."""
    c, _base, part = client
    assert c.get(f"/api/documents/d1/parts/{part}/rotation").status_code == 200
    assert c.get(f"/api/documents/d1/pages/1/text?part_id={part}").status_code == 200
    assert c.get("/api/interpretations/i1").status_code == 200
    r = c.get(f"/api/interpretations/i1/layers/L5_reading/main_text/pages/1?part_id={part}")
    assert r.status_code in (200, 404), r.text
    assert c.get("/api/variant-dicts").status_code == 200
    # 한글 사전 이름(주소에 퍼센트 인코딩) — 없으면 404, 거부(400)가 아니다
    r = c.get(f"/api/variant-dicts/{quote('variant_내 사전')}")
    assert r.status_code == 404, r.text


# ── 2. core의 경로 조립 함수 ───────────────────────────────────────────────

BAD_IDS = [
    "..",
    "../x",
    "..\\x",
    "C:x",
    "C:\\x",
    "a/b",
    "a\\b",
    "x\x00",
    "vol1\n",
    "*",
    "CON",
    "x.",
]


def _core_calls(tmp: Path):
    """(이름, 나쁜 권 id를 받아 경로를 조립하는 호출) 목록."""
    from core import annotation as an
    from core import boundaries as bd
    from core import citation_mark as cm
    from core import document as dc
    from core import hyeonto as hy
    from core import interpretation as it
    from core import punctuation as pu
    from core import translation as tr
    from export import text_layer_pdf as tl
    from ocr import correction_pass as cp
    from ocr import layout_staleness as ls
    from ocr import page_backup as pb
    from ocr import read_book as rb
    from text_import import common as tc

    d = tmp
    return [
        ("document._text_file_path", lambda p: dc._text_file_path(d, p, 1)),
        ("document._layout_file_path", lambda p: dc._layout_file_path(d, p, 1)),
        ("document._corrections_file_path", lambda p: dc._corrections_file_path(d, p, 1)),
        ("document._formatting_file_path", lambda p: dc._formatting_file_path(d, p, 1)),
        ("document._hwp_clean_file_path", lambda p: dc._hwp_clean_file_path(d, p, 1)),
        ("document._ocr_file_path", lambda p: dc._ocr_file_path(d, p, 1)),
        ("boundaries.doc_boundaries_file", lambda p: bd.doc_boundaries_file(d, p)),
        ("annotation._annotation_file_path", lambda p: an._annotation_file_path(d, p, 1)),
        ("citation_mark._citation_mark_file_path", lambda p: cm._citation_mark_file_path(d, p, 1)),
        ("punctuation._punctuation_file_path", lambda p: pu._punctuation_file_path(d, p, 1)),
        (
            "punctuation._punctuation_block_file_path(part)",
            lambda p: pu._punctuation_block_file_path(d, p, 1, "b"),
        ),
        (
            "punctuation._punctuation_block_file_path(block)",
            lambda p: pu._punctuation_block_file_path(d, "v1", 1, p),
        ),
        ("hyeonto._hyeonto_file_path", lambda p: hy._hyeonto_file_path(d, p, 1)),
        (
            "hyeonto._hyeonto_block_file_path(block)",
            lambda p: hy._hyeonto_block_file_path(d, "v1", 1, p),
        ),
        ("translation._translation_file_path", lambda p: tr._translation_file_path(d, p, 1)),
        (
            "interpretation._layer_file_path(part)",
            lambda p: it._layer_file_path(d, "L5_reading", "main_text", p, 1),
        ),
        (
            "interpretation._layer_file_path(layer)",
            lambda p: it._layer_file_path(d, p, "main_text", "v1", 1),
        ),
        (
            "interpretation._layer_file_path(sub)",
            lambda p: it._layer_file_path(d, "L5_reading", p, "v1", 1),
        ),
        ("interpretation.get_page_notes", lambda p: it.get_page_notes(d, p, 1)),
        ("text_layer_pdf._l2_path", lambda p: tl._l2_path(d, p, 1)),
        ("text_layer_pdf._l3_path", lambda p: tl._l3_path(d, p, 1)),
        ("correction_pass.draft_path", lambda p: cp.draft_path(d, p, 1)),
        ("layout_staleness.layout_path", lambda p: ls.layout_path(d, p, 1)),
        ("layout_staleness.ocr_path", lambda p: ls.ocr_path(d, p, 1)),
        ("page_backup.backup_dir", lambda p: pb.backup_dir(d, p, 1)),
        ("read_book.plan_path", lambda p: rb.plan_path(d, p)),
        ("text_import.save_text_to_l4", lambda p: tc.save_text_to_l4(d, p, 1, "x")),
    ]


_CORE_NAMES = [n for n, _ in _core_calls(Path("."))]


@pytest.mark.parametrize("name", _CORE_NAMES)
@pytest.mark.parametrize("bad", BAD_IDS)
def test_core_path_builders_reject_escape(tmp_path, name, bad):
    fn = dict(_core_calls(tmp_path))[name]
    with pytest.raises(ValueError):
        fn(bad)
    # 아무것도 만들지 않았다(검사가 파일 만들기보다 먼저다)
    assert list(tmp_path.rglob("*")) == []


@pytest.mark.parametrize("name", _CORE_NAMES)
def test_core_path_builders_accept_normal_part(tmp_path, name):
    fn = dict(_core_calls(tmp_path))[name]
    for ok in ("vol1", "v1", "main"):
        fn(ok)  # 예외가 없어야 한다


@pytest.mark.parametrize("bad", ["../x", "..\\x", "C:x", "D", "doc\n", "Doc", "a.b", ""])
def test_repo_id_join_rejects(tmp_path, bad):
    """문헌·해석 저장소 id는 core/repo_id.py 규칙 — 끝 줄바꿈(`$`의 함정)도 거부한다."""
    from core import library as lb
    from core.repo_id import is_valid_repo_id

    assert not is_valid_repo_id(bad)  # 새로 만들 때의 규칙
    if bad in ("D", "Doc", "a.b"):
        return  # 탈출이 아니다 — 규칙 전에 만든 저장소는 계속 열린다(아래 시험)
    with pytest.raises(ValueError):
        lb.trash_document(tmp_path, bad)
    with pytest.raises(ValueError):
        lb.trash_interpretation(tmp_path, bad)


def test_legacy_repo_ids_still_join():
    """생성 규칙 전에 만든 저장소 id(대문자 등)도 폴더 이름으로는 통과한다 — 기존 서고 보호."""
    from core.safe_path import check_repo_id

    for rid in ("docA", "Doc", "doc_1", "monggu"):
        assert check_repo_id(rid) == rid


@pytest.mark.parametrize(
    "trash_name",
    ["..", "..\\..\\x", "../x", "C:x", "20260101T000000_..\\x", "20260101T000000_../x", "x\x00"],
)
def test_restore_from_trash_rejects_escape(tmp_path, trash_name):
    from core import library as lb

    (tmp_path / ".trash" / "documents").mkdir(parents=True)
    with pytest.raises(ValueError):
        lb.restore_from_trash(tmp_path, "documents", trash_name)
    with pytest.raises(ValueError):
        lb.restore_from_trash(tmp_path, "..", "20260101T000000_d1")


@pytest.mark.parametrize("fname", ["../../x.json", "..\\x.json", "C:x.json", "a/b.json", "x.py"])
def test_reference_dict_names_stay_in_their_folder(tmp_path, fname):
    from core import annotation_dict_match as adm

    # 해석 폴더를 두 칸 안쪽에 둔다 — `../../x.json`이 새면 tmp_path 안의 다른 자리에 생긴다
    interp = tmp_path / "lib" / "i1"
    interp.mkdir(parents=True)
    with pytest.raises(ValueError):
        adm.load_reference_dict(interp, fname)
    with pytest.raises(ValueError):
        adm.remove_reference_dict(interp, fname)
    if fname.endswith(".json"):
        with pytest.raises(ValueError):
            adm.register_reference_dict(interp, {"entries": []}, fname)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_reference_dict_auto_name_from_imported_source_is_checked(tmp_path):
    """들여온 사전의 source.document_id로 이름을 지을 때도 탈출하지 못한다."""
    from core import annotation_dict_match as adm

    data = {"source": {"document_id": "..\\..\\pwn"}, "export_timestamp": "2026-01-01"}
    with pytest.raises(ValueError):
        adm.register_reference_dict(tmp_path, data)
    ok = adm.register_reference_dict(tmp_path, {"source": {"document_id": "d1"}}, "내 사전")
    assert ok.name == "내 사전.json" and ok.parent.name == "reference_dicts"


@pytest.mark.parametrize("eid", ["../x", "..\\x", "C:x", "a/b"])
def test_entity_ids_stay_in_their_folder(tmp_path, eid):
    from core import entity as en

    with pytest.raises(ValueError):
        en.get_entity(tmp_path, "tag", eid)
    with pytest.raises(ValueError):
        en.update_entity(tmp_path, "tag", eid, {"note": "x"})


def test_unc_paths_rejected_before_resolve(tmp_path):
    """서고·백업 경로에 UNC를 주면 resolve(=SMB 접속) 전에 거부한다."""
    from core import backup, library
    from core.safe_path import is_unc_path

    for unc in ("\\\\evil\\share", "//evil/share", "\\\\?\\C:\\x"):
        assert is_unc_path(unc)
        with pytest.raises(ValueError):
            library.init_library(unc)
        with pytest.raises(ValueError):
            backup.backup_library(tmp_path, unc)
        with pytest.raises(ValueError):
            backup.restore_from_backup(unc, tmp_path / "r")
    assert not is_unc_path("C:\\Users\\me\\서고") and not is_unc_path("/home/me/lib")


def test_safe_segment_accepts_real_names():
    """기존 서고의 이름들 — 한글·한자·공백·점·괄호가 든 이름은 막지 않는다."""
    from core.safe_path import check_segment

    for ok in (
        "vol1",
        "v1",
        "main",
        "variant_chars",
        "내 사전",
        "蒙求 1",
        "a.b.json",
        "x(1)",
        "p1_b1",
        "20260906T064513_unyangjip_01",
    ):
        assert check_segment(ok) == ok


def test_inside_rejects_resolved_escape(tmp_path):
    from core.safe_path import UnsafePathError, inside

    assert inside(tmp_path, "a", "b.json") == tmp_path / "a" / "b.json"
    # 같은 드라이브의 `C:x`는 pathlib이 root 아래로 붙여 안쪽이 된다 — 다른 드라이브(Z:)는 밖이다
    for parts in (("..", "x"), ("a/../../x",), ("Z:x",), (str(tmp_path.parent / "y"),)):
        with pytest.raises(UnsafePathError):
            inside(tmp_path, *parts)


# ── 4. PowerShell 명령 주입 ──────────────────────────────────────────────


def test_variant_dict_delete_does_not_splice_path_into_powershell(client, monkeypatch):
    """사전 이름에 작은따옴표·세미콜론이 있어도 PowerShell 명령 글자에 경로가 들어가지 않는다.

    예전 코드는 `DeleteFile('{path}', …)`로 끼워 넣어, 이름 `x'); calc; ('`이 명령으로 실행됐다.
    """
    import subprocess

    from app.routers import alignment as al
    from core import recycle

    # conftest가 시험용 가짜 휴지통으로 바꿔 둔 것을 진짜 명령 길로 되돌린다(PowerShell은 아래 가짜
    # subprocess.run이 받는다 — 진짜 휴지통에는 닿지 않는다).
    # 2026-11-29부터 이 명령은 core.recycle에 있다.
    monkeypatch.setattr(recycle, "_backend", recycle._run_shell_recycle)
    c, _base, _part = client
    name = "variant_x'); Start-Process calc; ('"
    res_dir = Path(al._get_resources_dir())
    target = res_dir / f"{name}.json"
    target.write_text("{}", encoding="utf-8")
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["env"] = kw.get("env") or {}
        os.replace(target, str(target) + ".recycled")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(recycle.subprocess, "run", fake_run)
    r = c.delete(f"/api/variant-dicts/{quote(name)}")
    assert r.status_code == 200, r.text
    joined = " ".join(seen["cmd"])
    assert name not in joined and str(target) not in joined, joined
    assert seen["env"].get("CTB_RECYCLE_PATH") == str(target)


# ── 5. 기계 검사 ──────────────────────────────────────────────────────────


def test_part_id_file_names_go_through_safe_part():
    """권 id로 파일 이름을 시작하는 f-문자열(`f"{part_id}_page_…"`)이 검사 없이 남지 않는다.

    왜 이 꼴만 보는가: 권 id가 파일 이름 맨 앞에 오는 꼴이 경로 조립 자리의 거의 전부다(감사에서
    67곳).
    문구·로그의 `{part_id}`까지 잡으면 오탐이 많아 경로 접미사(_page·.json·.txt·.pdf·_text)가 붙은
    것만 본다. 새 자리는 `{_safe_part(part_id)}`로 쓴다(core.safe_path.check_part_id).
    """
    pat = re.compile(r"""f["']\{(part_id|pid)\}[^"']*(_page|\.json|\.txt|\.pdf|_text)""")
    hits = []
    for f in SRC.rglob("*.py"):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "/api" in line:
                continue
            if pat.search(line):
                hits.append(f"{f.relative_to(SRC)}:{i}: {line.strip()}")
    assert not hits, "검사 없는 권 id 파일 이름:\n" + "\n".join(hits)


def test_repo_id_pattern_has_no_dollar_trap():
    """검증 정규식은 `$`가 아니라 `\\Z`로 끝난다 — `$`는 끝 줄바꿈을 통과시킨다."""
    from core.repo_id import REPO_ID_PATTERN

    assert REPO_ID_PATTERN.match("doc\n") is None
    bad = []
    for f in SRC.rglob("*.py"):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if (
                re.search(r"""re\.(compile|match)\(r?["']\^[^"']*\$["']""", line)
                and "_LINE_RE" not in line
                and "_PIECE_RE" not in line
                and r"\d{4}$" not in line
            ):
                bad.append(f"{f.relative_to(SRC)}:{i}: {line.strip()}")
    assert not bad, "\n".join(bad)

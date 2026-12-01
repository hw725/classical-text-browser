"""2026-12-01 사용자 지적 여섯 건의 회귀 시험.

1. 주석 사전 → 번역 참조 사전 한 번에 보내기(「번역에 보내기」 단추가 두 API를 잇는다)
2. 편성 탭에서 《줄 찍어 경계 넣기》(사이드바 폼을 편성 탭에도 단다)
3. 쪼개기 뒤 부모 카드가 조각 글을 한 번 더 보이던 것 — 부모는 첫 조각 앞까지만
4. 리셋 뒤 화면이 죽은 경계를 붙들어 텍스트가 계속 비던 것
5. 서버 시작 때 표점 Docker를 띄우지 않고, 표점 탭이 필요할 때 켠다
6. 표점·현토를 방향키로 옮기며 키보드로 넣는다(반각 키 → 전각 부호)
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests.js_harness import run_js

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "src" / "app" / "static"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── 6. 표점 키보드 ─────────────────────────────────

PUNCT_NAMES = ["_handlePunctKeydown", "PUNCT_KEYS"]
PUNCT_SETUP = """
let _seq = 0;
function _genTempId() { return "t" + (++_seq); }
function _renderCharArea() {}
function _renderMarksList() {}
function _renderPreview() {}
function _removeMark(id) { punctState.marks = punctState.marks.filter((m) => m.id !== id); }
const punctState = {
  originalText: "學而時習之", marks: [], presets: [{ after: "。" }, { before: "《", after: "》" }],
  selectedSlot: null, selectionRange: null, activePaletteTab: "fullwidth",
};
const key = (k, extra) => _handlePunctKeydown(Object.assign(
  { key: k, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false, isComposing: false,
    preventDefault() {} }, extra || {}));
const marks = () => punctState.marks.map((m) => [m.target.start, m.target.end, m.before, m.after]);
"""


def _punct(tmp_path, body: str) -> dict:
    return run_js(tmp_path, "punctuation-editor.js", PUNCT_NAMES, PUNCT_SETUP, body)


def test_punct_keys_move_and_insert_fullwidth(tmp_path):
    r = _punct(
        tmp_path,
        """
        key("End");                 // 마지막 글자 뒤
        key(","); key(".");          // ，。 — 같은 자리에 둘
        const two = marks();
        key("Backspace");            // 마지막 것(。) 하나만 지운다
        const one = marks();
        key("ArrowLeft"); key("ArrowLeft");
        const slot = punctState.selectedSlot;
        console.log(JSON.stringify({ two, one, slot }));
        """,
    )
    assert r["two"] == [[4, 4, None, "，"], [4, 4, None, "。"]]
    assert r["one"] == [[4, 4, None, "，"]]
    assert r["slot"] == 2


def test_punct_range_wraps_pair_and_opener_goes_before_next_char(tmp_path):
    r = _punct(
        tmp_path,
        """
        key("Home");                                   // 글머리(-1)
        key("ArrowRight", { shiftKey: true });
        key("ArrowRight", { shiftKey: true });         // 學而 고름
        key("<");                                      // 《學而》
        const wrapped = marks();
        punctState.marks = [];
        key("Home"); key("[");                         // 글머리에 「 — 첫 글자 앞
        console.log(JSON.stringify({ wrapped, opener: marks() }));
        """,
    )
    assert r["wrapped"] == [[0, 1, "《", "》"]]
    assert r["opener"] == [[0, 0, "「", None]]


def test_punct_halfwidth_tab_keeps_halfwidth_and_ignores_other_keys(tmp_path):
    r = _punct(
        tmp_path,
        """
        punctState.activePaletteTab = "halfwidth";
        key("Home"); key("ArrowRight"); key(",");
        key("a"); key("가");
        key(",", { ctrlKey: true });   // 단축키는 건드리지 않는다
        console.log(JSON.stringify({ m: marks() }));
        """,
    )
    assert r["m"] == [[0, 0, None, ","]]


# ── 6. 현토 키보드 ─────────────────────────────────

HT_SETUP = """
let popupAt = null;
function _renderHyeontoCharArea() {}
function _hidePopup() {}
function _showPopup(i) { popupAt = i; }
function _removeAnnotation(id) {
  hyeontoState.annotations = hyeontoState.annotations.filter((a) => a.id !== id);
}
const hyeontoState = {
  originalText: "學而時習之", selectedChar: null, selectionRange: null,
  annotations: [{ id: "a1", target: { start: 2, end: 2 }, position: "after", text: "하고" }],
};
const key = (k, extra) => _handleHtKeydown(Object.assign(
  { key: k, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false, isComposing: false,
    preventDefault() {} }, extra || {}));
"""


def test_hyeonto_arrows_enter_and_backspace(tmp_path):
    r = run_js(
        tmp_path,
        "hyeonto-editor.js",
        ["_handleHtKeydown"],
        HT_SETUP,
        """
        key("ArrowRight"); key("ArrowRight"); key("ArrowRight");   // 0 → 1 → 2
        const at = hyeontoState.selectedChar;
        key("Enter");
        key("Backspace");                                          // 2번 글자의 토를 지운다
        key("ArrowRight", { shiftKey: true });
        console.log(JSON.stringify({ at, popupAt, left: hyeontoState.annotations.length,
          range: hyeontoState.selectionRange }));
        """,
    )
    assert r["at"] == 2 and r["popupAt"] == 2
    assert r["left"] == 0
    assert r["range"] == {"start": 2, "end": 3}


def test_hyeonto_insert_moves_cursor_to_next_char_and_ignores_ime_enter():
    js = _read("src/app/static/js/hyeonto-editor.js")
    body = re.search(r"^function _insertAnnotation\(.*?^\}$", js, re.M | re.S).group(0)
    assert "selectedChar = Math.min(end + 1" in body
    assert "e.isComposing" in js.split("function _bindHyeontoEvents")[1].split("\n}\n")[0]


# ── 3. 쪼개기 뒤 부모 카드 ─────────────────────────

FAKE_DOM = """
function el(tag) {
  return { tag, children: [], style: {}, dataset: {}, classList: { contains: () => false },
    textContent: "", className: "", title: "",
    appendChild(c) { this.children.push(c); return c; },
    insertBefore(c) { this.children.push(c); return c; },
    addEventListener() {}, set innerHTML(v) { this.children = []; } };
}
const container = el("div");
const document = { createElement: el, getElementById: () => container };
const viewerState = { docId: "d", partId: "p" };
const compState = { selectedTbId: null, units: [] };
function _selectUnit() {} function _deleteUnit() {}
const text = (n) => {
  const out = [];
  (function walk(x) {
    if (x.textContent) out.push(x.textContent);
    (x.children || []).forEach(walk);
  })(n);
  return out;
};
"""


def test_split_parent_card_shows_only_text_before_first_fragment(tmp_path):
    r = run_js(
        tmp_path,
        "composition-editor.js",
        ["_renderUnits"],
        FAKE_DOM,
        """
        compState.units = [
          { id: "p", sequence_index: 0, original_text: "序文甲乙丙丁戊己庚辛壬癸", source_refs: [],
            metadata: { level: 2 } },
          { id: "c1", sequence_index: 1, original_text: "甲乙丙丁戊", source_refs: [],
            metadata: { level: 3, role: "fragment" } },
          { id: "c2", sequence_index: 2, original_text: "己庚辛壬癸", source_refs: [],
            metadata: { level: 3, role: "fragment" } },
        ];
        _renderUnits();
        console.log(JSON.stringify({ cards: container.children.map(text) }));
        """,
    )
    parent = r["cards"][0]
    assert "序文" in parent and not any("甲乙丙" in t for t in parent), parent
    assert any("조각 2개" in t for t in parent)
    assert not any("품음" in t for t in parent)  # 조각은 경고 대상이 아니다
    assert any("甲乙丙丁戊" in t for t in r["cards"][1])


# ── 4. 리셋 뒤 화면 상태 ───────────────────────────


def test_reset_drops_stale_selection_and_rebuilds_candidates():
    js = _read("src/app/static/js/composition-editor.js")
    body = re.search(r"^async function _resetComposition\(.*?^\}$", js, re.M | re.S).group(0)
    tail = body.split("await _loadCompositionData();")[-1]
    for needle in (
        "selectedUnitId = null",
        "refreshContentsTree",
        "currentBoundariesTag = null",
        "_proposeBoundaries()",
    ):
        assert needle in tail, needle
    assert "권 전체" in body  # 확인창이 《지금 쪽만》으로 읽히지 않게


# ── 2. 편성 탭 줄 찍기 ─────────────────────────────


def test_composition_tab_mounts_pick_insert_box():
    html = _read("src/app/static/index.html")
    assert 'id="comp-insert-host"' in html
    comp = _read("src/app/static/js/composition-editor.js")
    act = re.search(r"^function activateCompositionMode\(.*?^\}$", comp, re.M | re.S).group(0)
    assert "mountBoundaryInsertBox" in act and "comp-insert-host" in act
    assert 'addEventListener("boundaries-changed"' in comp
    tree = _read("src/app/static/js/contents-tree.js")
    assert re.search(r"^function mountBoundaryInsertBox\(", tree, re.M)
    ins = re.search(r"^async function _insertBoundary\(.*?^\}$", tree, re.M | re.S).group(0)
    assert "boundaries-changed" in ins
    # 펼침 상태 칸을 사이드바와 나눈다 —
    # 같으면 트리를 다시 그릴 때 사이드바 폼이 《찍기》를 가로챈다
    assert 'stateKey: "compInsertOpen"' in tree


# ── 1. 주석 사전 → 번역 ────────────────────────────


def test_send_dictionary_to_translation_chains_export_and_register(tmp_path):
    r = run_js(
        tmp_path,
        "annotation-editor.js",
        ["_sendDictionaryToTranslation"],
        """
        const calls = [];
        let toast = null;
        const interpState = { interpId: "interp1" };
        function _showSaveStatus() {}
        function showToast(m, k) { toast = [m, k]; }
        async function fetch(url, opt) {
          calls.push([url, opt ? JSON.parse(opt.body) : null]);
          if (url.endsWith("/export/dictionary"))
            return { ok: true, json: async () => ({ entries: [{ headword: "學" }] }) };
          return { ok: true, json: async () => ({ filename: "from_annotation_interp1.json" }) };
        }
        """,
        """
        await _sendDictionaryToTranslation();
        console.log(JSON.stringify({ calls, toast }));
        """,
    )
    (u1, _), (u2, b2) = r["calls"]
    assert u1 == "/api/interpretations/interp1/export/dictionary"
    assert u2 == "/api/interpretations/interp1/reference-dicts"
    assert b2["filename"] == "from_annotation_interp1"  # 고정 이름 — 다시 보내면 덮어쓴다
    assert b2["dictionary_data"]["entries"][0]["headword"] == "學"
    assert r["toast"][1] == "success"
    assert 'id="ann-dict-to-translation-btn"' in _read("src/app/static/index.html")


# ── 5. 표점 서비스는 필요할 때 켠다 ────────────────


def test_start_scripts_do_not_start_punctuation_by_default():
    bat = _read("start_server.bat")
    assert 'if not "%PUNCT_AUTO_START%"=="1"' in bat
    assert all(ord(c) < 128 for c in bat)  # .bat은 ASCII만(AGENTS.md 파일 다루기)
    sh = _read("start_server.sh")
    assert '"${PUNCT_AUTO_START:-0}" != "1"' in sh
    compose = _read("punctuation-service/docker-compose.yml")
    assert "unless-stopped" not in compose and 'restart: "no"' in compose


def _service_dir(tmp_path: Path, env: bool = True) -> Path:
    d = tmp_path / "punctuation-service"
    d.mkdir()
    (d / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    if env:
        (d / ".env").write_text("PUNCT_MODEL_HOST_PATH=x\n", encoding="utf-8")
    return tmp_path


def test_can_start_locally_conditions(tmp_path, monkeypatch):
    from core import punct_service as ps

    monkeypatch.delenv("PUNCT_MODEL_HOST_PATH", raising=False)
    monkeypatch.setattr(ps.shutil, "which", lambda name: "docker")
    root = _service_dir(tmp_path)
    assert ps.can_start_locally("http://127.0.0.1:8765", root) == (True, None)
    ok, why = ps.can_start_locally("http://punct.example:9000", root)
    assert not ok and "다른 기계" in why
    ok, why = ps.can_start_locally(None, root)
    assert not ok
    no_env = tmp_path / "other"
    no_env.mkdir()
    ok, why = ps.can_start_locally("http://127.0.0.1:8765", _service_dir(no_env, env=False))
    assert not ok and "PUNCT_MODEL_HOST_PATH" in why
    monkeypatch.setattr(ps.shutil, "which", lambda name: None)
    ok, why = ps.can_start_locally("http://127.0.0.1:8765", root)
    assert not ok and "Docker" in why


def test_start_local_service_runs_compose_and_reports_failure(tmp_path):
    from core import punct_service as ps

    seen = {}

    def ok_runner(cmd, **kw):
        seen["cmd"], seen["cwd"] = cmd, kw["cwd"]
        return subprocess.CompletedProcess(cmd, 0, "", "")

    assert ps.start_local_service(tmp_path, runner=ok_runner) == {"ok": True}
    assert seen["cmd"] == ["docker", "compose", "up", "-d"]
    assert seen["cwd"].endswith("punctuation-service")

    def bad_runner(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "error during connect: daemon not running")

    r = ps.start_local_service(tmp_path, runner=bad_runner)
    assert not r["ok"] and "daemon not running" in r["error"]


def test_start_route_refuses_remote_service(monkeypatch):
    from fastapi.testclient import TestClient

    from app.server import app

    monkeypatch.setenv("EXTERNAL_PUNCT_URL", "http://punct.example:9000")
    with TestClient(app) as c:
        r = c.post("/api/llm/punctuation/external/start")
    assert r.status_code == 400
    assert "다른 기계" in r.json()["error"]


@pytest.mark.parametrize("needle", ["_startExternalPunctService(aiBtn, statusEl)"])
def test_punct_editor_starts_service_when_unreachable(needle):
    js = _read("src/app/static/js/punctuation-editor.js")
    assert needle in js
    assert "start_server.bat이 함께 시작하는" not in js  # 옛 안내 문구가 남지 않게


def test_route_counts_doc_mentions_start_route():
    # 라우트 수 자체는 test_doc_drift가 본다 — 여기서는 새 라우트가 트리 설명에 들어갔는지만
    assert "외부 표점 켜기 (25 라우트)" in _read("AGENTS.md")

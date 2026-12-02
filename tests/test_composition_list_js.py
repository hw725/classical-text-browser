"""편성 「경계 목록」의 《고르는 중》(D-168 — 옛 ③을 목록에 합침)이 서버와 같은 것을 세는가.

화면 JS(`composition-editor.js`·`composition-list.js`)를 node로 돌리고, 그 화면이 만든 요청을
**진짜 라우트**에 보낸다. 지키는 것:
  1. 「자동으로 나누기」로 편 후보: 체크 = 저장 뒤에 남을 경계. 서버가 고른 자리와 손으로 넣은
     경계는 체크된 채, 이번에 고르지 않은 자동 경계는 체크가 빠진 채(없어짐) 선다.
  2. 새 줄의 체크를 빼면 그 경계는 세워지지 않는다. 손으로 넣은 경계는 지울 대상에 들지 않는다.
  3. 막대의 숫자(새 n · 없어짐 m)가 서버가 실제로 쓴 수와 같다.
  4. 저장 요청에 지문(base)이 실려 그사이 바뀐 상태를 서버가 거절(409)하고, 화면은 낡았다고 한다.
  5. 「후보 보기」로 편 후보에서 저장 경계의 체크를 다 빼면 지우기만 하는 저장이 된다(규칙도 함께).
  6. 같은 자리에 깊이가 다른 저장 경계가 둘이면 줄도 둘이다.
  7. 고르는 중에는 저장된 목록·줄 도구·경계 넣기가 감춰지고, 「자동으로 나누기」는 응답을
     편집기(compReviewFromAuto)에 넘긴다 — 목록 파일은 체크 상태를 따로 들지 않는다.
"""

from __future__ import annotations

import json

from tests.js_harness import run_js
from tests.test_segmentation import _setup, client  # noqa: F401 — fixture 재사용

EDITOR_NAMES = [
    "_adoptProposals",
    "_planApply",
    "_propKey",
    "_propRoleLevel",
    "_mergeCurrentBoundaries",
    "_isProposalBoundary",
    "_isTocProposal",
    "_isLlmProposal",
    "_planOpts",
    "_rulesToSave",
    "_applyProposals",
    "_refreshApplyState",
    "_exitReview",
]

EDITOR_SETUP = """
const viewerState = { docId: "d1", partId: __PART__, pageNum: 1 };
const compState = { currentBoundaries: __ROWS__, currentBoundariesTag: null };
const proposeState = { data: null, docId: null, partId: null, seq: 0, rulesDigest: null,
  checked: new Set(), selected: new Set(), levels: new Map(), roles: new Map(), anchor: null,
  llm: null, located: null, review: false, source: null, base: null, stale: false,
  autoRules: null, busy: false };
const DATA = __DATA__;
const FORM_RULES = __RULES__;
const REPLIES = __REPLIES__;   // apply 라우트가 차례로 줄 답 [{status, json}]
const calls = [];
const toasts = [];
const events = [];
const els = {};
function el(id) { return (els[id] = els[id] || { id, hidden: false, disabled: false,
  textContent: "", innerHTML: "", dataset: {}, style: {} }); }
const document = { getElementById: (id) => el(id), dispatchEvent: (e) => events.push(e.type) };
class CustomEvent { constructor(t) { this.type = t; } }
function showToast(m, k) { toasts.push([m, k]); }
function confirm() { return true; }
function _mergeLlmProposals() {}
function _mergeLocatedProposals() {}
async function _ensureCurrentBoundaries() {}
function _renderProposals() {}
function _renderDiff() {}
function _parkRowTools() {}
function _markRulesSaved() {}
function _enterReview() { proposeState.review = true; }
function _rulesFromForm() { return FORM_RULES; }
function _formDigest(r) { return JSON.stringify(r || FORM_RULES); }
async function fetch(url, opt) {
  const body = opt && opt.body ? JSON.parse(opt.body) : null;
  calls.push([url, body]);
  const r = REPLIES.shift() || { status: 200, json: { new: 0, removed: 0, created: [] } };
  return { ok: r.status < 400, status: r.status, json: async () => r.json };
}
function bar() { return { added: Number(el("comp-list-preview-text").dataset.added),
  removed: Number(el("comp-list-preview-text").dataset.removed),
  note: el("comp-apply-note").textContent, saveOff: el("comp-list-save").disabled }; }
"""


def _editor(tmp_path, *, part_id, rows, data, body, rules=None, replies=None) -> dict:
    setup = (
        EDITOR_SETUP.replace("__PART__", json.dumps(part_id))
        .replace("__ROWS__", json.dumps(rows, ensure_ascii=False))
        .replace("__DATA__", json.dumps(data, ensure_ascii=False))
        .replace("__RULES__", json.dumps(rules or {"title_words": ["談草"]}, ensure_ascii=False))
        .replace("__REPLIES__", json.dumps(replies or [], ensure_ascii=False))
    )
    return run_js(tmp_path, "composition-editor.js", EDITOR_NAMES, setup, body)


def _rules(client, words):  # noqa: F811
    r = client.put("/api/documents/d1/segmentation-rules", json={"rules": {"title_words": words}})
    assert r.status_code == 200, r.text


def _preview(client, part_id):  # noqa: F811
    r = client.post(
        "/api/documents/d1/segmentation/auto",
        json={"part_id": part_id, "use_toc": False, "preview": True},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _propose(client, part_id, rules=None):  # noqa: F811
    body = {"part_id": part_id, "use_toc": False}
    if rules is not None:
        body["rules"] = rules
    r = client.post("/api/documents/d1/segmentation/propose", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _rows(client, part_id):  # noqa: F811
    return client.get(f"/api/documents/d1/boundaries?part_id={part_id}").json()["boundaries"]


def _saved_with_manual(client, part_id):  # noqa: F811
    """口談만으로 나눠 저장하고 손으로 경계 하나를 넣는다. 출력: 손 경계 id."""
    _rules(client, ["口談"])
    d0 = _preview(client, part_id)
    r = client.post(
        "/api/documents/d1/segmentation/apply",
        json={"part_id": part_id, "spans": d0["spans"], "base": d0["base"]},
    )
    assert r.status_code == 200, r.text
    manual = client.post(
        "/api/documents/d1/boundaries",
        json={"part_id": part_id, "start": {"page": 3, "line": 0, "offset": 2}, "title": "손"},
    )
    assert manual.status_code == 200, manual.text
    return manual.json()["boundary"]["id"]


AUTO_BODY = """
await _adoptProposals(DATA, { docId: "d1", partId: viewerState.partId, seq: proposeState.seq,
  digest: null, source: "auto" });
const byKey = new Map(DATA.proposals.map((p) => [_propKey(p), p]));
const rowsOf = (f) => DATA.proposals.filter(f).map(_propKey);
const newRows = rowsOf((p) => !p.boundary_id && proposeState.checked.has(_propKey(p)));
const dropRows = rowsOf((p) => p.boundary_id && !proposeState.checked.has(_propKey(p)));
const manualChecked = rowsOf((p) => p.manual && proposeState.checked.has(_propKey(p))).length;
const before = bar();
proposeState.checked.delete(newRows[0]);   // 사람이 새 줄 하나를 뺐다
_refreshApplyState();
const after = bar();
await _applyProposals();
const sent = calls.filter(([, b]) => !b.dry_run).pop();
console.log(JSON.stringify({ review0: true, newRows: newRows.length, dropRows: dropRows.length,
  manualChecked, before, after, sent, dry: calls.filter(([, b]) => b.dry_run).length,
  reviewAfter: proposeState.review, events, toasts }));
"""


def test_auto_review_save_matches_server(client, tmp_path):  # noqa: F811
    """口談으로 저장 + 손 경계 → 談草로 바꿔 자동으로 나누기: 談草 줄은 새로, 口談 줄은 없어짐."""
    _lib, part_id = _setup(client, tmp_path)
    manual_id = _saved_with_manual(client, part_id)
    _rules(client, ["談草"])
    pv = _preview(client, part_id)
    rows = _rows(client, part_id)
    n_new, n_drop = pv["would_create"], len(pv["drop"])
    assert n_new >= 2 and n_drop >= 1, pv

    got = _editor(
        tmp_path,
        part_id=part_id,
        rows=rows,
        data=pv,
        body=AUTO_BODY,
        replies=[
            {"status": 200, "json": {"dry_run": True, "removed": n_drop, "would_create": n_new}},
            {"status": 200, "json": {"new": n_new - 1, "removed": n_drop, "created": []}},
        ],
    )
    # 처음 체크: 서버가 고른 새 자리는 체크, 이번에 안 고른 자동 경계는 체크 빠짐, 손 경계는 체크
    assert got["newRows"] == n_new and got["dropRows"] == n_drop and got["manualChecked"] == 1
    assert got["before"]["added"] == n_new and got["before"]["removed"] == n_drop
    assert got["after"]["added"] == n_new - 1 and not got["after"]["saveOff"]
    assert got["dry"] == 1  # 지울 것이 있으니 먼저 세어 묻는다
    url, sent = got["sent"]
    assert url.endswith("/segmentation/apply")
    assert sent["replace"] == "listed" and sent["base"] == pv["base"]
    assert manual_id not in sent["drop"]
    assert (
        "rules" not in sent
    )  # 저장된 규칙으로 센 것 — 새로 찾은 규칙이 없으면 규칙은 건드리지 않는다
    assert all(s["kind"] != "front" for s in sent["spans"])  # 자동은 「(앞부분)」을 세우지 않는다
    assert got["reviewAfter"] is False and "boundaries-changed" in got["events"]

    # 화면이 만든 요청을 진짜 라우트에 보낸다 — 숫자가 막대와 같아야 한다
    r = client.post("/api/documents/d1/segmentation/apply", json=sent)
    assert r.status_code == 200, r.text
    assert r.json()["new"] == got["after"]["added"]
    assert r.json()["removed"] == got["after"]["removed"]
    assert manual_id in {b["id"] for b in _rows(client, part_id)}
    # 같은 요청을 한 번 더 보내면(낡은 후보) 지문이 달라 거절된다
    assert client.post("/api/documents/d1/segmentation/apply", json=sent).status_code == 409


STALE_BODY = """
await _adoptProposals(DATA, { docId: "d1", partId: viewerState.partId, seq: proposeState.seq,
  digest: null, source: "auto" });
await _applyProposals();
const first = { stale: proposeState.stale, review: proposeState.review, ...bar() };
const n = calls.length;
await _applyProposals();   // 낡은 채로 다시 눌러도 요청이 나가지 않는다
console.log(JSON.stringify({ first, more: calls.length - n, toasts }));
"""


def test_conflict_marks_the_review_stale_and_keeps_it_open(client, tmp_path):  # noqa: F811
    """409로 거절되면 고르는 중은 열린 채 《그사이 바뀌었다》가 뜬다. 다시 눌러도 안 나간다."""
    _lib, part_id = _setup(client, tmp_path)
    _rules(client, ["談草"])
    pv = _preview(client, part_id)
    got = _editor(
        tmp_path,
        part_id=part_id,
        rows=[],
        data=pv,
        body=STALE_BODY,
        replies=[{"status": 409, "json": {"error": "낡음", "stale": True}}],
    )
    assert got["first"]["stale"] is True and got["first"]["review"] is True
    assert got["first"]["saveOff"] is True and "바뀌었습니다" in got["first"]["note"]
    assert got["more"] == 0


PROPOSE_BODY = """
await _adoptProposals(DATA, { docId: "d1", partId: viewerState.partId, seq: proposeState.seq,
  digest: _formDigest(FORM_RULES), source: "propose" });
const savedKeys = DATA.proposals.filter((p) => p.boundary_id).map(_propKey);
const allChecked = savedKeys.every((k) => proposeState.checked.has(k));
const newChecked = DATA.proposals
  .filter((p) => !p.boundary_id && proposeState.checked.has(_propKey(p))).length;
const idle = bar();
proposeState.checked = new Set();   // 전체 ☑를 풀었다 — 저장된 경계를 다 지운다
_refreshApplyState();
const cleared = bar();
await _applyProposals();
const sent = calls.filter(([, b]) => !b.dry_run).pop();
console.log(JSON.stringify({ saved: savedKeys.length, allChecked, newChecked, idle, cleared,
  sent }));
"""


def test_propose_review_can_save_deletions_only_with_rules(client, tmp_path):  # noqa: F811
    """「후보 보기」: 저장된 경계는 처음부터 체크(안 건드리면 경계는 그대로). 체크를 다 빼면
    지우기만 하는 저장이 되고 ②의 규칙이 함께 간다 — 예전에는 체크가 0이면 막혔다."""
    _lib, part_id = _setup(client, tmp_path)
    manual_id = _saved_with_manual(client, part_id)
    rows = _rows(client, part_id)
    form_rules = {"title_words": ["談草"]}
    pro = _propose(client, part_id, rules=form_rules)
    got = _editor(
        tmp_path,
        part_id=part_id,
        rows=rows,
        data=pro,
        rules=form_rules,
        body=PROPOSE_BODY,
        replies=[
            {"status": 200, "json": {"dry_run": True, "removed": len(rows), "would_create": 0}},
            {"status": 200, "json": {"new": 0, "removed": len(rows), "created": []}},
        ],
    )
    assert got["saved"] == len(rows) and got["allChecked"] and got["newChecked"] == 0
    # 아무것도 안 건드리면 바뀌는 경계는 없다 — 그래도 규칙만 저장하는 길은 열려 있다
    assert got["idle"]["added"] == 0 and got["idle"]["removed"] == 0
    assert not got["idle"]["saveOff"] and "규칙만" in got["idle"]["note"]
    assert got["cleared"]["removed"] == len(rows) and got["cleared"]["added"] == 0
    _url, sent = got["sent"]
    assert sent["spans"] == [] and sorted(sent["drop"]) == sorted(b["id"] for b in rows)
    assert manual_id in sent["drop"]  # 손으로 넣은 것도 사람이 체크를 빼면 지운다
    assert sent["rules"] == form_rules and sent["base"] == pro["base"]
    r = client.post("/api/documents/d1/segmentation/apply", json=sent)
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == got["cleared"]["removed"] and r.json()["new"] == 0
    assert _rows(client, part_id) == []
    assert r.json()["rules"]["title_words"] == ["談草"]


DUP_BODY = """
await _adoptProposals(DATA, { docId: "d1", partId: viewerState.partId, seq: proposeState.seq,
  digest: _formDigest(FORM_RULES), source: "propose" });
const here = DATA.proposals.filter((p) => p.page === __PAGE__ && p.line_index === __LINE__);
const one = here.find((p) => p.dup);
proposeState.checked.delete(_propKey(one));   // 겹친 둘 중 하나만 뺀다
const plan = _planApply(DATA, proposeState.checked, compState.currentBoundaries, _planOpts());
console.log(JSON.stringify({ rows: here.length, ids: here.map((p) => p.boundary_id),
  keys: here.map(_propKey), drop: plan.drop, dupId: one.boundary_id,
  removed: plan.removed.length }));
"""


def test_two_saved_boundaries_at_one_place_get_two_rows(client, tmp_path):  # noqa: F811
    """같은 자리에 깊이가 다른 저장 경계 둘 — 예전에는 한 줄로 겹쳐 하나가 화면에서 사라졌다."""
    _lib, part_id = _setup(client, tmp_path)
    _rules(client, ["談草"])
    d0 = _preview(client, part_id)
    assert (
        client.post(
            "/api/documents/d1/segmentation/apply",
            json={"part_id": part_id, "spans": d0["spans"], "base": d0["base"]},
        ).status_code
        == 200
    )
    first = _rows(client, part_id)[0]
    twin = client.post(
        "/api/documents/d1/boundaries",
        json={
            "part_id": part_id,
            "start": first["start"],
            "level": int(first["level"]) + 1,
            "title": "겹침",
        },
    )
    assert twin.status_code == 200, twin.text
    rows = _rows(client, part_id)
    same = [b for b in rows if b["start"] == first["start"]]
    assert len(same) == 2, rows
    pro = _propose(client, part_id, rules={"title_words": ["談草"]})
    body = DUP_BODY.replace("__PAGE__", str(first["start"]["page"])).replace(
        "__LINE__", str(first["start"]["line"])
    )
    got = _editor(tmp_path, part_id=part_id, rows=rows, data=pro, body=body)
    assert got["rows"] == 2 and len(set(got["keys"])) == 2
    assert sorted(got["ids"]) == sorted(b["id"] for b in same)
    assert got["drop"] == [got["dupId"]] and got["removed"] == 1


LIST_NAMES = [
    "_clAutoPreview",
    "compListSetReview",
    "_clViewRows",
    "_clRender",
    "_clRenderBars",
    "_clUrl",
    "_clToast",
    "_clPosKey",
    "_clCmp",
    "_clIsAuto",
    "_clEsc",
]

LIST_SETUP = """
const viewerState = { docId: "d1", partId: "p", pageNum: 1 };
const compListState = { key: "d1|p", rows: __ROWS__, selected: new Set(["x"]), anchorId: null,
  loading: false, busy: false, review: false };
const PREVIEW = { spans: [{}], drop: [], proposals: [], lines: [] };
const calls = [];
const handed = [];
const els = {};
function el(id) { return (els[id] = els[id] || { id, hidden: false, disabled: false,
  textContent: "", innerHTML: "", checked: true }); }
const document = { getElementById: (id) => el(id), querySelector: () => el("help") };
function showToast() {}
async function compReviewFromAuto(d) { handed.push(d); compListSetReview(true); }
async function fetch(url, opt) {
  calls.push([url, JSON.parse(opt.body)]);
  return { ok: true, status: 200, json: async () => PREVIEW };
}
"""

LIST_BODY = """
_clRender();
const idle = { rows: el("comp-list-rows").hidden, host: el("comp-insert-host").hidden,
  tools: el("comp-list-rows").innerHTML.includes("comp-lrow-tools") };
await _clAutoPreview();
const review = { rows: el("comp-list-rows").hidden, host: el("comp-insert-host").hidden,
  batch: el("comp-list-batch").hidden, auto: el("comp-list-auto").disabled,
  reset: el("comp-list-reset").disabled, selected: compListState.selected.size };
const n = calls.length;
await _clAutoPreview();           // 고르는 중에는 다시 나누지 않는다
compListSetReview(false);
console.log(JSON.stringify({ idle, review, sent: calls[0],
  handed: handed.length === 1 && handed[0] === PREVIEW, again: calls.length - n,
  back: el("comp-list-rows").hidden, hasState: "preview" in compListState }));
"""


def test_list_hands_auto_to_the_review_and_hides_itself(tmp_path):
    rows = [{"id": "x", "title": "가", "level": 2, "start": {"page": 1, "line": 0}, "auto": True}]
    setup = LIST_SETUP.replace("__ROWS__", json.dumps(rows, ensure_ascii=False))
    got = run_js(tmp_path, "composition-list.js", LIST_NAMES, setup, LIST_BODY)
    assert got["idle"] == {"rows": False, "host": False, "tools": True}
    url, sent = got["sent"]
    assert url.endswith("/segmentation/auto") and sent["preview"] is True
    assert got["handed"] is True
    assert got["review"] == {
        "rows": True,
        "host": True,
        "batch": True,
        "auto": True,
        "reset": True,
        "selected": 0,
    }
    assert got["again"] == 0 and got["back"] is False
    assert got["hasState"] is False  # 체크 상태를 목록 파일이 따로 들지 않는다

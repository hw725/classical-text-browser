"""편성 「경계 목록」 화면(D-167 2단계)이 서버와 같은 것을 세고 같은 것을 저장하는가.

화면 JS(`composition-list.js`)를 node로 돌리고, 그 화면이 만든 요청을 **진짜 라우트**에 보낸다.
지키는 것:
  1. 미리 보기에서 새 줄의 체크를 빼면 그 경계는 세워지지 않는다. 《없어짐》 줄은 지워진다.
  2. 손으로 넣은 경계는 미리 보기 목록에도 저장 요청에도 지울 대상으로 들어가지 않는다.
  3. 화면이 보이는 숫자(새 n · 없어짐 m)가 서버가 실제로 쓴 수와 같다.
  4. 저장 요청에 미리 볼 때의 지문(base)이 실려, 그사이 바뀐 상태를 서버가 거절할 수 있다.
"""

from __future__ import annotations

import json

from tests.js_harness import run_js
from tests.test_segmentation import _setup, client  # noqa: F401 — fixture 재사용

NAMES = [
    "_clAutoPreview",
    "_clSavePreview",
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

SETUP = """
const viewerState = { docId: "d1", partId: __PART__, pageNum: 1 };
const compListState = { key: "d1|p", rows: __ROWS__, selected: new Set(), anchorId: null,
  loading: false, busy: false, preview: null, previewStale: false };
const PREVIEW = __PREVIEW__;
const calls = [];
const toasts = [];
function showToast(m, k) { toasts.push([m, k]); }
class CustomEvent { constructor(t) { this.type = t; } }
const document = { getElementById: () => null, dispatchEvent: () => {} };
async function fetch(url, opt) {
  calls.push([url, opt && opt.body ? JSON.parse(opt.body) : null]);
  if (url.endsWith("/segmentation/auto")) return { ok: true, json: async () => PREVIEW };
  return { ok: true, status: 200, json: async () => ({ new: 0, removed: 0 }) };
}
"""

BODY = """
await _clAutoPreview();
const pv = compListState.preview;
const view = _clViewRows();
const newIdx = view.filter((r) => r.type === "new").map((r) => r.idx);
if (newIdx.length) pv.newOff.add(newIdx[0]);  // 사람이 새 줄 하나를 뺐다
const after = _clViewRows();
await _clSavePreview();
console.log(JSON.stringify({
  types: view.map((r) => r.type),
  newShown: after.filter((r) => r.type === "new" && r.on).length,
  dropShown: after.filter((r) => r.type === "drop" && r.on).length,
  sent: calls[calls.length - 1],
  toasts,
}));
"""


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


def _rows(client, part_id):  # noqa: F811
    return client.get(f"/api/documents/d1/boundaries?part_id={part_id}").json()["boundaries"]


def test_list_preview_save_matches_server(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    # ① 口談만으로 나눠 저장 → ② 談草로 규칙을 바꿔 미리 보기: 談草 줄은 새로, 口談 줄은 없어짐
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
    manual_id = manual.json()["boundary"]["id"]
    _rules(client, ["談草"])
    pv = _preview(client, part_id)
    rows = _rows(client, part_id)
    n_new = pv["would_create"]
    n_drop = len(pv["drop"])
    assert n_new >= 2 and n_drop >= 1, pv

    setup = (
        SETUP.replace("__PART__", json.dumps(part_id))
        .replace("__ROWS__", json.dumps(rows, ensure_ascii=False))
        .replace("__PREVIEW__", json.dumps(pv, ensure_ascii=False))
    )
    got = run_js(tmp_path, "composition-list.js", NAMES, setup, BODY)
    assert got["types"].count("new") == n_new and got["types"].count("drop") == n_drop
    assert got["newShown"] == n_new - 1 and got["dropShown"] == n_drop
    url, sent = got["sent"]
    assert url.endswith("/segmentation/apply")
    assert sent["replace"] == "listed" and sent["base"] == pv["base"]
    assert manual_id not in sent["drop"]

    # 화면이 만든 요청을 진짜 라우트에 보낸다 — 숫자가 화면과 같아야 한다
    r = client.post("/api/documents/d1/segmentation/apply", json=sent)
    assert r.status_code == 200, r.text
    assert r.json()["new"] == got["newShown"] and r.json()["removed"] == got["dropShown"]
    ids = {b["id"] for b in _rows(client, part_id)}
    assert manual_id in ids
    # 같은 요청을 한 번 더 보내면(낡은 미리 보기) 지문이 달라 거절된다
    again = client.post("/api/documents/d1/segmentation/apply", json=sent)
    assert again.status_code == 409

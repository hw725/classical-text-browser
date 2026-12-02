"""D-168 편성 ③ 후보 목록을 「경계 목록」에 합치기 1단계(서버).

지키는 것:
  1. `segmentation/auto` preview의 후보가 `segmentation/propose`의 후보와 같다 — 목록의
     「고르는 중」 상태가 ③ 행(근거·확신도·날짜·장소·억제)을 그대로 그릴 수 있다.
  2. preview가 행 목록(lines)·쪽(pages)·목차 정보(toc)·집계(stats)·규칙(rules)을
     propose와 같은 이름·같은 값으로 준다.
  3. propose가 지문(base)을 주고, 그 지문으로 저장한 뒤 경계가 바뀌면 apply가 409로 거절한다.
     (예전 ③ 「적용」에는 이 확인이 없었다.)
"""

from __future__ import annotations

from pathlib import Path

from tests.test_segmentation import (  # noqa: F401 — fixture 재사용
    BODY_P5,
    BODY_P6,
    TOC_PAGE,
    _setup,
    client,
)

RULES = {"rules": {"title_words": ["談草", "口談"]}}
# 미리 보기만 얹는 칸 — 나머지는 propose 후보와 글자 그대로 같아야 한다
PREVIEW_ONLY = ("chosen", "existing")


def _propose(client, part_id, **extra):  # noqa: F811
    r = client.post("/api/documents/d1/segmentation/propose", json={"part_id": part_id, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _preview(client, part_id, **extra):  # noqa: F811
    r = client.post(
        "/api/documents/d1/segmentation/auto",
        json={"part_id": part_id, "preview": True, **extra},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _strip(rows):
    return [{k: v for k, v in p.items() if k not in PREVIEW_ONLY} for p in rows]


def _same_shape(pro, pre):
    """두 길의 응답에서 목록이 쓰는 것이 모두 같은지."""
    assert _strip(pre["proposals"]) == pro["proposals"]
    assert pre["lines"] == pro["lines"]
    assert pre["pages"] == pro["pages"]
    assert pre["stats"] == pro["stats"]
    assert pre["rules"] == pro["rules"]
    assert pre["toc"] == pro["toc"]


def test_preview_and_propose_give_the_same_candidates(client, tmp_path):  # noqa: F811
    """저장된 규칙이 있는 담초 — 두 길의 후보·행·집계가 같다."""
    _lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    pro = _propose(client, part_id, use_toc=False)
    pre = _preview(client, part_id, use_toc=False)
    assert len(pro["proposals"]) >= 3
    _same_shape(pro, pre)
    # 표지를 그리는 칸이 빠지지 않았다(예전 preview는 이 셋을 버렸다)
    for key in ("date", "place", "suppressed", "reasons", "confidence"):
        assert all(key in p for p in pre["proposals"]), key
    # 문턱 아래 후보도 온다 — 「문턱 아래 보기」가 그것을 쓴다
    assert len(pre["proposals"]) == len(pro["proposals"])
    assert pre["base"] == pro["base"]


def test_preview_and_propose_agree_with_a_toc(client, tmp_path):  # noqa: F811
    """목차가 있는 문집 — 목차 쪽이 빠진 행·목차 대조·못 찾은 항목까지 같다."""
    lib, part_id = _setup(client, tmp_path)
    pages = Path(lib) / "documents" / "d1" / "L4_text" / "pages"
    # 목차의 마지막 항목 하나는 본문에 없게 해서 《못 찾음 + 비슷한 행》 길도 잰다
    (pages / f"{part_id}_page_001.txt").write_text(
        "\n".join([*TOC_PAGE, "無此篇題"]), encoding="utf-8"
    )
    (pages / f"{part_id}_page_002.txt").write_text("\n".join(BODY_P5), encoding="utf-8")
    (pages / f"{part_id}_page_003.txt").write_text("\n".join(BODY_P6), encoding="utf-8")
    # 규칙이 비어 있으면 preview는 규칙을 찾아 쓰고 propose는 기본값을 쓴다 — 견주려면
    # 저장된 규칙이 있어야 한다(아래 test_empty_rules_is_where_the_two_paths_part가 그 차이를 잰다)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    pro = _propose(client, part_id)
    pre = _preview(client, part_id, use_llm_toc=False)
    assert pro["toc"] and pro["toc"]["pages"] == [1]
    _same_shape(pro, pre)
    assert all(ln["page"] != 1 for ln in pre["lines"])
    if pro["toc"]["unmatched"]:
        assert "near" in pre["toc"]["unmatched"][0]


def test_empty_rules_is_where_the_two_paths_part(client, tmp_path):  # noqa: F811
    """저장된 규칙이 없을 때만 두 길이 갈린다 — preview는 전문에서 규칙을 찾아 쓰고,
    propose는 받은 규칙(없으면 기본값)을 쓴다. preview가 실제로 쓴 규칙(응답의 rules)을
    propose에 그대로 주면 다시 같아진다. 화면은 이 규칙을 폼에 옮겨 적어야 한다."""
    lib, part_id = _setup(client, tmp_path)
    pages = Path(lib) / "documents" / "d1" / "L4_text" / "pages"
    (pages / f"{part_id}_page_001.txt").write_text("\n".join(TOC_PAGE), encoding="utf-8")
    (pages / f"{part_id}_page_002.txt").write_text("\n".join(BODY_P5), encoding="utf-8")
    (pages / f"{part_id}_page_003.txt").write_text("\n".join(BODY_P6), encoding="utf-8")
    pre = _preview(client, part_id, use_llm_toc=False)
    assert pre["rules"]["origin"] == "induced"
    assert _propose(client, part_id)["rules"] != pre["rules"]  # 기본값과는 다르다
    pro = _propose(client, part_id, rules=pre["rules"])
    _same_shape(pro, pre)


def test_propose_base_guards_the_save(client, tmp_path):  # noqa: F811
    """후보를 본 뒤 다른 곳에서 경계가 바뀌면, 그 지문으로 한 저장은 거절된다."""
    _lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    pro = _propose(client, part_id, use_toc=False)
    keep = ("title", "kind", "start", "end")
    spans = [{k: v for k, v in s.items() if k in keep} for s in pro["spans"]]
    # 그사이 손으로 경계 하나를 넣는다
    r = client.post(
        "/api/documents/d1/boundaries",
        json={"part_id": part_id, "start": {"page": 3, "line": 0, "offset": 2}, "title": "손"},
    )
    assert r.status_code == 200, r.text
    stale = client.post(
        "/api/documents/d1/segmentation/apply",
        json={"part_id": part_id, "spans": spans, "base": pro["base"]},
    )
    assert stale.status_code == 409 and stale.json()["stale"] is True
    # 다시 본 지문으로는 저장된다
    again = _propose(client, part_id, use_toc=False)
    assert again["base"] != pro["base"]
    ok = client.post(
        "/api/documents/d1/segmentation/apply",
        json={"part_id": part_id, "spans": spans, "base": again["base"]},
    )
    assert ok.status_code == 200, ok.text


def test_propose_base_is_the_whole_part_even_when_pages_are_picked(client, tmp_path):  # noqa: F811
    """쪽을 골라 물어도 지문은 권 전체로 잰다 — apply가 권 전체와 견주기 때문이다."""
    _lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    whole = _propose(client, part_id, use_toc=False)
    some = _propose(client, part_id, use_toc=False, pages=[1, 2])
    assert some["pages"] == [1, 2] and some["base"] == whole["base"]


def _spans(pro):
    keep = ("title", "kind", "start", "end")
    return [{k: v for k, v in s.items() if k in keep} for s in pro["spans"]]


def _live_ids(client, part_id):  # noqa: F811
    r = client.get(f"/api/documents/d1/boundaries?part_id={part_id}")
    return [b["id"] for b in r.json()["boundaries"]]


def test_apply_can_save_deletions_only(client, tmp_path):  # noqa: F811
    """체크를 다 빼고 저장 = 지우기만. 예전에는 세울 구간이 0개면 400이라 다른 길로 빠졌다."""
    _lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    pro = _propose(client, part_id, use_toc=False)
    url = "/api/documents/d1/segmentation/apply"
    assert client.post(url, json={"part_id": part_id, "spans": _spans(pro)}).status_code == 200
    ids = _live_ids(client, part_id)
    assert len(ids) >= 2
    base = _propose(client, part_id, use_toc=False)["base"]
    r = client.post(
        url,
        json={"part_id": part_id, "spans": [], "replace": "listed", "drop": ids[:1], "base": base},
    )
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == 1 and r.json()["new"] == 0
    assert _live_ids(client, part_id) == ids[1:]


def test_apply_can_save_rules_only(client, tmp_path):  # noqa: F811
    """경계는 그대로 두고 규칙만 저장 — 같은 저장 라우트로 간다. 경계 커밋은 생기지 않는다."""
    _lib, part_id = _setup(client, tmp_path)
    url = "/api/documents/d1/segmentation/apply"
    r = client.post(
        url,
        json={"part_id": part_id, "spans": [], "replace": "listed", "rules": RULES["rules"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["git"] is None and r.json()["rules_error"] is None
    assert r.json()["rules"]["title_words"] == ["談草", "口談"]
    assert _propose(client, part_id, use_toc=False)["rules"]["title_words"] == ["談草", "口談"]


def test_apply_with_no_spans_is_refused_unless_listed(client, tmp_path):  # noqa: F811
    """구간 없이 replace=proposal·all을 받으면 《제안 경계 전부 지우기》가 된다 — 받지 않는다."""
    _lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    pro = _propose(client, part_id, use_toc=False)
    url = "/api/documents/d1/segmentation/apply"
    assert client.post(url, json={"part_id": part_id, "spans": _spans(pro)}).status_code == 200
    ids = _live_ids(client, part_id)
    for body in (
        {"spans": []},
        {"spans": [], "replace": "all"},
        {"spans": [], "replace": "proposal", "rules": RULES["rules"]},
        {"spans": [], "replace": "listed"},
    ):
        assert client.post(url, json={"part_id": part_id, **body}).status_code == 400, body
    assert _live_ids(client, part_id) == ids


def test_dry_run_checks_the_base_too(client, tmp_path):  # noqa: F811
    """확인창의 숫자를 세는 요청도 낡은 지문이면 거절한다 — 낡은 수를 먼저 보이지 않는다."""
    _lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    pro = _propose(client, part_id, use_toc=False)
    url = "/api/documents/d1/segmentation/apply"
    body = {"part_id": part_id, "spans": _spans(pro), "base": pro["base"], "dry_run": True}
    assert client.post(url, json=body).status_code == 200
    r = client.post(
        "/api/documents/d1/boundaries",
        json={"part_id": part_id, "start": {"page": 3, "line": 0, "offset": 2}, "title": "손"},
    )
    assert r.status_code == 200, r.text
    assert client.post(url, json=body).status_code == 409


def test_toc_page_with_no_entries_is_left_out_on_both_paths(client, tmp_path, monkeypatch):  # noqa: F811
    """목차 쪽은 잡혔는데 항목을 하나도 못 읽은 책 — 두 길 모두 그 쪽을 본문에서 뺀다.
    예전 propose는 항목이 있을 때만 빼서 목차 쪽의 줄이 후보로 올라왔다."""
    import core.toc

    lib, part_id = _setup(client, tmp_path)
    pages = Path(lib) / "documents" / "d1" / "L4_text" / "pages"
    (pages / f"{part_id}_page_001.txt").write_text("\n".join(TOC_PAGE), encoding="utf-8")
    (pages / f"{part_id}_page_002.txt").write_text("\n".join(BODY_P5), encoding="utf-8")
    (pages / f"{part_id}_page_003.txt").write_text("\n".join(BODY_P6), encoding="utf-8")
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    monkeypatch.setattr(core.toc, "extract_toc_entries_rule", lambda *_a, **_k: [])
    pro = _propose(client, part_id)
    pre = _preview(client, part_id, use_llm_toc=False)
    assert pro["pages"] == [2, 3] and all(ln["page"] != 1 for ln in pro["lines"])
    assert pro["toc"]["pages"] == [1] and pro["toc"]["entries"] == []
    _same_shape(pro, pre)


def test_apply_relevels_in_place_and_keeps_the_id(client, tmp_path):  # noqa: F811
    """깊이를 바꾼 저장 경계 — 옛 깊이 경계가 남고 새 경계가 더 서던 것을 제자리 고침으로.
    id가 그대로여야 그 단위에 단 표점·번역·주석이 따라온다."""
    _lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    pro = _propose(client, part_id, use_toc=False)
    url = "/api/documents/d1/segmentation/apply"
    assert client.post(url, json={"part_id": part_id, "spans": _spans(pro)}).status_code == 200
    rows = client.get(f"/api/documents/d1/boundaries?part_id={part_id}").json()["boundaries"]
    target = rows[1]
    old = int(target["level"])
    span = {
        "title": target["title"],
        "kind": target.get("kind") or "",
        "level": old + 1,
        "start": {
            "page": target["start"]["page"],
            "line_index": target["start"]["line"],
            "char_offset": target["start"].get("offset") or 0,
        },
        "end": {"page": target["start"]["page"], "line_index": target["start"]["line"]},
    }
    body = {
        "part_id": part_id,
        "spans": [span],
        "replace": "listed",
        "levels": {target["id"]: old + 1},
    }
    dry = client.post(url, json={**body, "dry_run": True}).json()
    assert dry["would_create"] == 0 and dry["removed"] == 0 and dry["releveled"] == 1
    r = client.post(url, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["new"] == 0 and r.json()["removed"] == 0 and r.json()["releveled"] == 1
    after = client.get(f"/api/documents/d1/boundaries?part_id={part_id}").json()["boundaries"]
    assert [b["id"] for b in after] == [b["id"] for b in rows]
    assert next(b for b in after if b["id"] == target["id"])["level"] == old + 1

"""D-167 편성 탭 다시 짜기 1단계(서버) — 미리 보기·지문 비교·일괄 수정·자동만 리셋.

지키는 것:
  1. 자동 나누기 preview는 아무것도 쓰지 않는다(경계·규칙·커밋 모두).
  2. 미리 보기가 지울 대상에 손으로 넣은 경계를 넣지 않는다.
  3. 미리 본 뒤 다른 곳에서 경계가 바뀌면 저장(apply base)이 409로 거절된다.
  4. 일괄 수정은 하나라도 틀리면 아무것도 쓰지 않고, 맞으면 한 번 커밋한다.
  5. 「처음부터 다시」(reset scope=auto)는 자동으로 생긴 경계만 지운다.
"""

from __future__ import annotations

from pathlib import Path

from tests.test_segmentation import _setup, client  # noqa: F401 — fixture 재사용

RULES = {"rules": {"title_words": ["談草", "口談"]}}


def _commits(lib) -> int:
    import git

    return len(list(git.Repo(Path(lib) / "documents" / "d1").iter_commits()))


def _list(client, part_id):  # noqa: F811
    return client.get(f"/api/documents/d1/boundaries?part_id={part_id}").json()["boundaries"]


def _manual(client, part_id, page=3, line=0, offset=2):  # noqa: F811
    r = client.post(
        "/api/documents/d1/boundaries",
        json={
            "part_id": part_id,
            "start": {"page": page, "line": line, "offset": offset},
            "title": "손",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["boundary"]["id"]


def _preview(client, part_id):  # noqa: F811
    r = client.post(
        "/api/documents/d1/segmentation/auto",
        json={"part_id": part_id, "use_toc": False, "preview": True},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_auto_preview_writes_nothing(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    n0 = _commits(lib)
    d = _preview(client, part_id)
    assert d["preview"] is True and d["base"]
    assert len(d["spans"]) >= 2 and d["would_create"] == len(d["spans"])
    assert any(p["chosen"] for p in d["proposals"])
    assert _list(client, part_id) == []
    assert _commits(lib) == n0


def _manifest_rules(lib):
    import json

    m = json.loads((Path(lib) / "documents" / "d1" / "manifest.json").read_text(encoding="utf-8"))
    return m.get("segmentation_rules")


def test_auto_preview_returns_induced_rules_instead_of_saving(client, tmp_path):  # noqa: F811
    """○+날짜 일기(2단 규약): 예전 자동 트리는 규칙을 저장했다. 미리 보기는 돌려주기만 하고,
    저장(apply rules=…)할 때 경계와 함께 저장된다."""
    from tests.test_rule_induction import _COL, _DAYS

    lib, part_id = _setup(client, tmp_path)
    pages = Path(lib) / "documents" / "d1" / "L4_text" / "pages"
    rows = []
    for k in range(12):
        rows.append(f"{_COL[:8]}○{_DAYS[k]}晴{_COL[:6]}")
        rows.append(_COL)
    for i in range(1, 4):
        (pages / f"{part_id}_page_{i:03d}.txt").write_text(
            "\n".join(rows[(i - 1) * 8 : i * 8]), encoding="utf-8"
        )
    d = _preview(client, part_id)
    assert d["stage"]["level"] == 2 and "mark" in (d["induced"] or [])
    assert d["suggested_rules"]["origin"] == "induced"
    assert not _manifest_rules(lib)
    r = client.post(
        "/api/documents/d1/segmentation/apply",
        json={
            "part_id": part_id,
            "spans": d["spans"],
            "base": d["base"],
            "rules": d["suggested_rules"],
        },
    )
    assert r.status_code == 200, r.text
    assert _manifest_rules(lib)["signals"]["mark"] is True


def test_auto_preview_without_a_convention_suggests_nothing(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    d = _preview(client, part_id)
    assert d["stage"]["level"] == 0 and d["suggested_rules"] is None
    assert not _manifest_rules(lib)


def test_preview_then_save_keeps_manual_and_matches(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    manual_id = _manual(client, part_id)
    d = _preview(client, part_id)
    assert all(x["id"] != manual_id for x in d["drop"])
    assert d["manual_kept"] == 1
    r = client.post(
        "/api/documents/d1/segmentation/apply",
        json={"part_id": part_id, "spans": d["spans"], "replace": "proposal", "base": d["base"]},
    )
    assert r.status_code == 200, r.text
    rows = _list(client, part_id)
    ids = [b["id"] for b in rows]
    assert manual_id in ids and len(ids) == len(d["spans"]) + 1
    # 목록의 《자동/손》 표시는 서버의 지울 대상 판정과 같아야 한다 — 손 경계 하나만 auto가 아니다
    assert [b["id"] for b in rows if not b["auto"]] == [manual_id]
    # 다시 미리 보면 지울 것도 새로 설 것도 없다 — 미리 본 것과 저장된 것이 같다
    d2 = _preview(client, part_id)
    assert d2["would_create"] == 0 and d2["drop"] == []


def test_stale_preview_is_rejected(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    d = _preview(client, part_id)
    _manual(client, part_id)  # 미리 본 뒤 다른 곳에서 경계가 하나 늘었다
    n0 = _commits(lib)
    r = client.post(
        "/api/documents/d1/segmentation/apply",
        json={"part_id": part_id, "spans": d["spans"], "base": d["base"]},
    )
    assert r.status_code == 409 and r.json()["stale"] is True
    assert len(_list(client, part_id)) == 1 and _commits(lib) == n0


def test_stale_preview_after_l4_change(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    d = _preview(client, part_id)
    page = Path(lib) / "documents" / "d1" / "L4_text" / "pages" / f"{part_id}_page_003.txt"
    page.write_text(page.read_text(encoding="utf-8") + "\n追加", encoding="utf-8")
    r = client.post(
        "/api/documents/d1/segmentation/apply",
        json={"part_id": part_id, "spans": d["spans"], "base": d["base"]},
    )
    assert r.status_code == 409


def _built(client, part_id):  # noqa: F811
    client.put("/api/documents/d1/segmentation-rules", json=RULES)
    d = _preview(client, part_id)
    r = client.post(
        "/api/documents/d1/segmentation/apply",
        json={"part_id": part_id, "spans": d["spans"], "base": d["base"]},
    )
    assert r.status_code == 200, r.text
    return _list(client, part_id)


def test_batch_applies_all_in_one_commit(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    rows = _built(client, part_id)
    assert len(rows) >= 3
    n0 = _commits(lib)
    a, b, c = rows[0], rows[1], rows[-1]
    r = client.post(
        "/api/documents/d1/boundaries/batch",
        json={
            "part_id": part_id,
            "ops": [
                {"op": "level", "id": b["id"], "level": 3},
                {"op": "title", "id": a["id"], "title": "새 제목"},
                {"op": "delete", "id": c["id"]},
            ],
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["deleted"] == [c["id"]] and out["base"]
    assert _commits(lib) == n0 + 1
    after = {x["id"]: x for x in _list(client, part_id)}
    assert c["id"] not in after
    assert after[b["id"]]["level"] == 3 and after[a["id"]]["title"] == "새 제목"


def test_batch_rejects_all_when_one_fails(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    rows = _built(client, part_id)
    before = _list(client, part_id)
    n0 = _commits(lib)
    r = client.post(
        "/api/documents/d1/boundaries/batch",
        json={
            "part_id": part_id,
            "ops": [
                {"op": "delete", "id": rows[0]["id"]},
                {"op": "level", "id": "없는-id", "level": 2},
            ],
        },
    )
    assert r.status_code == 400 and len(r.json()["errors"]) == 1
    assert _list(client, part_id) == before and _commits(lib) == n0


def test_batch_move_by_shift_and_stale_base(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    rows = _built(client, part_id)
    target = rows[-1]
    r = client.post(
        "/api/documents/d1/boundaries/batch",
        json={"part_id": part_id, "ops": [{"op": "move", "id": target["id"], "shift": 1}]},
    )
    assert r.status_code == 200, r.text
    moved = next(x for x in _list(client, part_id) if x["id"] == target["id"])
    assert moved["start"] != target["start"]
    base = r.json()["base"]
    # 받은 지문으로 다시 고치면 통과, 그사이 바뀌면 409
    ok = client.post(
        "/api/documents/d1/boundaries/batch",
        json={
            "part_id": part_id,
            "base": base,
            "ops": [{"op": "title", "id": target["id"], "title": "가"}],
        },
    )
    assert ok.status_code == 200, ok.text
    stale = client.post(
        "/api/documents/d1/boundaries/batch",
        json={
            "part_id": part_id,
            "base": base,
            "ops": [{"op": "title", "id": target["id"], "title": "나"}],
        },
    )
    assert stale.status_code == 409


def test_reset_auto_keeps_manual(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    rows = _built(client, part_id)
    manual_id = _manual(client, part_id)
    r = client.post(
        "/api/documents/d1/composition/reset", json={"part_id": part_id, "scope": "auto"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["deprecated_count"] == len(rows) and r.json()["kept_manual"] == 1
    assert [b["id"] for b in _list(client, part_id)] == [manual_id]


def test_reset_rejects_unknown_scope(client, tmp_path):  # noqa: F811
    lib, part_id = _setup(client, tmp_path)
    r = client.post(
        "/api/documents/d1/composition/reset", json={"part_id": part_id, "scope": "everything"}
    )
    assert r.status_code == 400

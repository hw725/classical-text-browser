"""번역에 실을 용어 풀이를 고른다 — 이 단위의 주석 사전 + 같은 문헌 다른 단위의 일반 풀이(D-169).

왜 이 모듈이 있나:
    번역은 그 단위(기사)에 단 L7 사전형 주석을 프롬프트에 싣는다(D-131). 그런데 같은 말이
    다른 단위에 또 나오면 그 풀이는 실리지 않았다 — 1번 기사에서 확정한 「嗣後」가 2번 기사
    번역에는 없었다. 사람이 쓰려면 「번역에 보내기」→ 참조 사전 켜기 → 체크 → 「선택 항목 적용」을
    기사마다 되풀이해야 했다.

    그렇다고 문헌의 사전을 몽땅 실으면 관계없는 풀이가 번역을 끌고 간다. 그래서 **이미 있는
    칸**으로 고른다 — 사전 항목의 `scope`(general = 일반 용법 / this_text_unit = 이 글에서만)와
    주석의 `status`(사람이 확정했는가). 새 연결을 저장하지 않고 읽을 때마다 조립한다.

다른 단위에서 넘어오는 조건(모두 채워야 한다):
    1. scope == "general" — 이 글에서만 쓰인 뜻(this_text_unit)·범위를 모르는 것은 넘기지 않는다
    2. status가 reviewed·accepted — 사람이 본 풀이만. scope는 LLM이 채운 값이라 틀릴 수 있다
    3. 표제어가 지금 번역하는 글에 실제로 나온다
    4. 범주가 Grammar가 아니다 — 한 글자 허사(之·也)는 어느 글에나 나와 매번 실린다
    5. 사전 뜻(dictionary_meaning)이 있다 — 넘어갈 때는 **사전 뜻만** 싣는다. 문맥 뜻
       (contextual_meaning)은 그 단위의 것이라 다른 단위에서는 틀린 말이 된다
    같은 표제어의 일반 풀이가 단위마다 다르면 **가장 최근에 확정한 것 하나**만 싣는다 — 여럿을
    실으면 모델이 섞어 쓴다. 이 단위가 이미 확정한 표제어는 넘겨받지 않는다(제 풀이가 우선).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from core.annotation_dict_llm import TYPE_FOR_CATEGORY

# 다른 단위에서 넘겨받는 풀이의 상한 — 긴 기사에 흔한 말이 많아도 프롬프트가 원문보다 길어지지 않게
SHARED_LIMIT = 40
CONFIRMED_STATUSES = ("reviewed", "accepted")
_FILE_RE = re.compile(r"^(?P<part>.+)_page_(?P<page>\d+)_annotation\.json\Z")


def _row(a: dict, d: dict, meaning: str, origin: dict | None = None) -> dict:
    """프롬프트 한 줄이 될 항목. origin은 다른 단위에서 온 것일 때 그 자리(권·쪽·단위)."""
    row = {
        "headword": d["headword"],
        "reading": d.get("headword_reading") or "",
        "category": d.get("category") or "",
        "meaning": meaning,
        "status": a.get("status"),
    }
    if origin:
        row["origin"] = origin
    return row


def _own_terms(interp_path: Path, part_id: str, page: int, block_id: str, text: str):
    """이 단위의 사전형 주석 — 확정과 검토 전을 나눈다. 뜻은 문맥 뜻을 먼저 쓴다(D-131)."""
    from core.annotation import load_annotations

    try:
        data = load_annotations(interp_path, part_id, int(page))
    except Exception:  # noqa: BLE001 — 용어 풀이를 못 읽어도 번역은 된다
        data = {}
    confirmed, drafts = [], []
    for blk in data.get("blocks") or []:
        if blk.get("block_id") != block_id:
            continue
        for a in blk.get("annotations") or []:
            d = a.get("dictionary") or {}
            head = d.get("headword")
            if not head or head not in text:
                continue
            meaning = d.get("contextual_meaning") or d.get("dictionary_meaning") or ""
            row = _row(a, d, meaning)
            (confirmed if a.get("status") in CONFIRMED_STATUSES else drafts).append(row)
    return confirmed, drafts


def _shared_terms(
    interp_path: Path,
    part_id: str,
    page: int,
    block_id: str,
    text: str,
    skip: set[str],
    limit: int | None = SHARED_LIMIT,
) -> list[dict]:
    """같은 문헌 다른 단위의 일반 풀이. 표제어마다 가장 최근에 확정한 것 하나.

    주석 파일을 모두 읽는다(쪽마다 한 파일). 색인을 따로 두지 않는 까닭: 색인은 또 하나의
    저장물이 되어 주석을 고칠 때마다 맞춰야 하고, 어긋나면 낡은 풀이가 조용히 실린다.
    """
    folder = interp_path / "L7_annotation" / "main_text"
    if not folder.is_dir():
        return []
    best: dict[str, tuple[str, dict]] = {}
    for path in sorted(folder.glob("*_annotation.json")):
        m = _FILE_RE.match(path.name)
        if not m:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # 깨진 파일 하나 때문에 번역을 막지 않는다
        same_file = m["part"] == part_id and int(m["page"]) == int(page)
        for blk in data.get("blocks") or []:
            if same_file and blk.get("block_id") == block_id:
                continue  # 이 단위 자신 — _own_terms가 맡는다
            for a in blk.get("annotations") or []:
                d = a.get("dictionary") or {}
                head = d.get("headword")
                if not head or head in skip or head not in text:
                    continue
                if d.get("scope") != "general" or d.get("category") == "Grammar":
                    continue
                if a.get("status") not in CONFIRMED_STATUSES:
                    continue
                meaning = (d.get("dictionary_meaning") or "").strip()
                if not meaning:
                    continue
                stamp = str(a.get("reviewed_at") or "")
                if head in best and best[head][0] >= stamp:
                    continue
                origin = {
                    "part_id": m["part"],
                    "page": int(m["page"]),
                    "block_id": blk.get("block_id"),
                }
                best[head] = (stamp, _row(a, d, meaning, origin))
    # 글에 먼저 나오는 말부터 — 상한에 걸려도 앞쪽 말이 남는다
    rows = sorted((r for _, r in best.values()), key=lambda r: text.index(r["headword"]))
    return rows[:limit] if limit else rows


def collect_translation_terms(
    interp_path: str | Path, part_id: str, page: int, block_id: str, text: str
) -> dict:
    """번역할 글(text)에 실을 용어 풀이 셋을 돌려준다.

    입력: 해석 저장소 경로, 지금 단위의 자리(권·쪽·단위 id), 번역할 글(문장 하나 또는 단위 전체).
    출력: {"confirmed": [...], "drafts": [...], "shared": [...]} — 항목은 headword·reading·
          category·meaning·status(+shared는 origin). 저장하지 않는다.
    """
    interp_path = Path(interp_path)
    confirmed, drafts = _own_terms(interp_path, part_id, page, block_id, text)
    skip = {r["headword"] for r in confirmed}
    shared = _shared_terms(interp_path, part_id, page, block_id, text, skip)
    return {"confirmed": confirmed, "drafts": drafts, "shared": shared}


def format_term_rows(rows: list[dict]) -> str:
    """항목들을 프롬프트 줄로. 같은 줄은 한 번만(주석을 두 번 단 말)."""
    lines = []
    for r in rows:
        reading = f"({r['reading']})" if r["reading"] else ""
        cat = f" [{r['category']}]" if r["category"] else ""
        lines.append(f"- {r['headword']}{reading}{cat}: {r['meaning']}")
    return "\n".join(dict.fromkeys(lines))


REUSE_NOTE = (
    "같은 문헌의 다른 기사({where})에서 확정한 일반 풀이를 가져왔습니다 — "
    "사전 뜻은 그대로, 문맥 뜻만 이 기사의 것입니다."
)


def reuse_shared_terms(
    interp_path: str | Path,
    part_id: str,
    page: int,
    block_id: str,
    generated: list[dict],
    existing: list[dict] | None = None,
) -> int:
    """LLM이 방금 만든 사전 항목 중, 다른 단위에서 이미 확정한 일반 풀이가 있는 말은 그 풀이를 쓴다.

    왜: 같은 말의 사전을 기사마다 새로 만들면 풀이가 조금씩 달라지고, 나중에 사람이 같은 말끼리
    찾아 맞춰야 한다. 만들 때 맞춰 두면 그 일이 생기지 않는다(D-169 덧붙임). 고르는 규칙은
    번역과 같다(_shared_terms — general · 확정 · Grammar 아님 · 사전 뜻 있음, 가장 최근 확정).

    바꾸는 것: 사전 뜻·독음(있을 때)·범주·범위(general). **문맥 뜻과 학술 해설은 그대로** —
    이 기사에 맞게 방금 쓴 것이다. 메모(notes)에 어디서 가져왔는지 적는다(스키마에 표지 칸을
    더하지 않는다 — 옛 판이 새 파일을 못 읽게 된다). 상태는 그대로다: 가져온 것도 검토 전이다.

    입력: generated — 병합 전 LLM 항목(L7 형식). **제자리에서 고친다.**
        existing — 그 단위에 지금 저장된 주석. 사람이 본(reviewed·accepted) 주석에 사전이 있으면
            그 사전은 이 단위에서 사람이 본 것이다 — 다른 단위의 풀이로 바꾸지 않고 세지도 않는다.
    출력: 풀이를 가져다 쓴 항목 수.
    """
    heads = [
        (a.get("dictionary") or {}).get("headword")
        for a in generated
        if isinstance(a, dict) and a.get("dictionary")
    ]
    heads = [h for h in heads if h]
    if not heads:
        return 0
    # 표제어를 이어 붙인 글을 주어 《이 말들 가운데》로 찾는다 — 규칙을 한 벌만 두려는 것이다
    rows = _shared_terms(
        Path(interp_path), part_id, page, block_id, "\n".join(heads), set(), limit=None
    )
    by_head = {r["headword"]: r for r in rows}
    kept = {
        e.get("id")
        for e in existing or []
        if e.get("status") in CONFIRMED_STATUSES and e.get("dictionary")
    }
    used = 0
    for a in generated:
        d = a.get("dictionary") if isinstance(a, dict) else None
        row = by_head.get((d or {}).get("headword"))
        if not row or a.get("id") in kept:
            continue
        d["dictionary_meaning"] = row["meaning"]
        if row["reading"]:
            d["headword_reading"] = row["reading"]
        if row["category"] and row["category"] != d.get("category"):
            d["category"] = row["category"]
            # 주석 유형(색·필터)은 범주에서 정한다(D-019 덧붙임) — 범주만 바꾸면 옛 유형이 남는다
            a["type"] = TYPE_FOR_CATEGORY.get(row["category"], "term")
        d["scope"] = "general"
        o = row["origin"]
        note = REUSE_NOTE.format(where=f"{o['part_id']} {o['page']}쪽")
        if note not in (d.get("notes") or ""):
            d["notes"] = f"{d['notes']}\n{note}" if d.get("notes") else note
        used += 1
    return used

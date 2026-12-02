"""편성(composition) API 라우터 — 경계·제안·목차·적용·쪼개기.

편성은 **원본 저장소(문헌)의 것**이다 (D-097).

왜 여기에 따로 있는가:
    v1.3.0까지 편성은 해석 저장소의 엔티티였고 경로도 `/api/interpretations/…`였다.
    그런데 편성이 하는 일은 《이 원문이 어디서 글이 바뀌는가》를 정하는 것이지 해석이 아니다.
    한 문헌에 해석 저장소가 여럿이면 저장소마다 같은 편성을 다시 해야 했고, 화면은 문헌을
    고른 뒤 해석 저장소를 또 골라야 편성 탭이 열렸다. 편성을 문헌으로 옮기면 그 둘이 사라진다 —
    문헌 하나만 고르면 편성까지 가고, 그 문헌의 해석 저장소들은 같은 편성을 공유한다.
    표점·현토·번역·주석부터가 해석 저장소의 일이다.

저장 자리: documents/{doc_id}/boundaries/{part_id}.json (core.boundaries)
커밋 자리: 그 문헌 저장소. 해석 저장소는 dependency.json의 base_commit으로 《어느 편성을
          보고 해석했는가》를 가리킨다(fork/upstream).
"""

import json
import logging

from fastapi import APIRouter, BackgroundTasks, Query
from fastapi.responses import JSONResponse
from jsonschema import ValidationError
from pydantic import BaseModel

from app._state import get_library_path, require_repo_path
from core.entity import doc_contents, doc_part_lines, doc_units

logger = logging.getLogger(__name__)

router = APIRouter(tags=["composition"])


# =========================================
#   Pydantic 모델 (요청 본문)
# =========================================


class SegmentationProposeRequest(BaseModel):
    """글 경계 제안 요청 (D-088)."""

    part_id: str
    pages: list[int] | None = None  # None이면 권 전체
    rules: dict | None = None  # None이면 manifest.segmentation_rules → 기본값
    # 목차 신호 (D-089). use_toc=True면 toc가 없을 때 규칙으로 자동 판별·추출한다.
    use_toc: bool = True
    toc: dict | None = None  # {"pages": [...], "entries": [{"title","level","page_hint"}]}


class SegmentationTocRequest(BaseModel):
    """목차 판별·추출 요청 (D-089). 아무것도 저장하지 않는다."""

    part_id: str
    reference_text: str | None = None  # 빈 문자열은 해제 없이, 생략은 저장본을 쓴다
    toc_pages: list[int] | None = None  # None이면 앞쪽 쪽에서 자동 판별
    use_llm: bool = False  # True면 LLM으로 항목 구조화(실패 시 규칙으로)
    force_provider: str | None = None
    force_model: str | None = None


class SegmentationSpan(BaseModel):
    title: str
    kind: str = ""
    level: int | None = None  # 깊이 (D-092). 없으면 volume → 1, 그 밖 2
    role: str | None = None  # container·article·fragment. 없으면 깊이로 추정
    start: dict  # {"page": int, "line_index": int, "char_offset"?}
    end: dict


class SegmentationApplyRequest(BaseModel):
    """승인한 구간을 단위로 만든다."""

    part_id: str
    spans: list[SegmentationSpan]
    pages: list[int] | None = None  # 제안 때와 같은 범위여야 행 번호가 맞는다
    # 적용은 누적이 아니다 — 《제안 패널의 체크 상태가 곧 트리》(사용자, 2026-09-03).
    # replace="proposal": 전에 제안으로 만든 경계 중 이번 선택에 없는 것은 지운다
    #   (손으로 넣은 것은 둔다).
    # replace="all": 이 권의 살아 있는 경계를 전부 지우고 새로 세운다(자동 트리).
    # replace="none": 예전처럼 더하기만.
    # replace="listed": 화면이 지목한 id(drop)만 지운다 — ③이 《지금 경계 + 새 후보》가 된 뒤
    #   (D-122 덧붙임 2) 체크를 뺀 행이 곧 지울 경계다. 손으로 넣은 것도 지목하면 지운다.
    #   목록에 없던 경계는 건드리지 않는다.
    replace: str = "proposal"
    drop: list[str] | None = None  # replace="listed"일 때 지울 경계 id
    # D-122: 편성 탭의 저장 자리는 「적용」 하나다. 규칙을 함께 보내면 경계를 쓴 **뒤에** 저장한다 —
    # 두 요청으로 나누면 경계 적용이 실패했는데 규칙만 저장된 채 남는다(Codex 지적 2026-09-09).
    rules: dict | None = None
    # dry_run: 무엇을 세우고 무엇을 지울지 세기만 한다(확인창의 숫자). 아무것도 쓰지 않는다.
    dry_run: bool = False
    # D-167: 미리 본 때의 지문(`segmentation/auto` preview가 준 `base`). 주면 저장 직전 지금의
    # 경계·규칙·확정본과 견주어 다르면 409로 거절한다 — 낡은 미리 보기로 남의 수정을 덮지 않게.
    base: str | None = None
    # D-168: 저장된 경계의 깊이를 **제자리에서** 바꾼다({경계 id: 깊이}). 예전 ③은 깊이를 바꾼 행을
    # 새 깊이의 구간으로만 보내서, 옛 깊이의 경계가 그대로 남고 새 경계가 하나 더 섰다. 지우고 새로
    # 세우면 id가 바뀌어 그 단위에 단 표점·번역·주석이 길을 잃으므로 id를 지키며 깊이만 고친다.
    levels: dict[str, int] | None = None


class SegmentationAutoRequest(BaseModel):
    """자동 트리 — 목차 감지 → 제안 → 적용을 한 번에."""

    part_id: str
    use_llm_toc: bool | None = None  # None이면 저장된 규칙의 toc_llm을 따른다 (D-116)
    force_provider: str | None = None
    force_model: str | None = None
    replace: str = "all"
    toc_only: bool | None = None  # None이면 목차가 잡혔을 때만 True
    # 편성 탭 목차 줄(D-116): 껐으면 목차 감지·대조·LLM을 모두 건너뛰고, 쪽을 적었으면 그 쪽을 쓴다
    use_toc: bool = True
    toc_pages: list[int] | None = None
    # D-167: True면 아무것도 저장하지 않는다 — 규칙도, 경계도. 세울 구간·지울 경계·제안 규칙·
    # 지문(base)을 돌려주고, 화면이 사람의 확인을 받은 뒤 `segmentation/apply`로 저장한다.
    # 미리 보기는 손으로 넣은 경계를 지울 대상에 넣지 않는다(replace="proposal" 기준).
    preview: bool = False


class SegmentationSignalsRequest(BaseModel):
    """전문에서 경계 규약(신호)을 세는 요청 (D-116·D-117). 저장하지 않는다."""

    part_id: str
    toc_pages: list[int] | None = None  # 사람이 적은 목차 쪽(없으면 규칙으로 판별)


class SegmentationPreviewRequest(BaseModel):
    """규칙을 바꾸면 경계가 어떻게 달라지는지 미리 재는 요청 (D-121). 저장하지 않는다."""

    part_id: str
    rules: dict  # 바꾸려는 규칙 전체(화면이 만든 것). 지금 저장된 규칙과 견준다
    use_toc: bool = True
    toc_pages: list[int] | None = None


class SegmentationWordsRequest(BaseModel):
    """사람이 말한 것을 규칙 변경으로 옮기는 요청 (D-121). 저장하지 않는다."""

    part_id: str
    said: str  # 연구자가 쓴 문장
    force_provider: str | None = None
    force_model: str | None = None
    use_toc: bool = True
    toc_pages: list[int] | None = None
    # 화면의 초안 규칙(아직 저장 안 된 체크 상태). 없으면 저장된 규칙 위에 얹는다(D-122).
    rules: dict | None = None

class SegmentationSignalsLlmRequest(BaseModel):
    """4단 — LLM에 시작 표지의 공통점을 묻는 요청 (D-117). 저장하지 않는다."""

    # 해제는 문헌에 저장되지만, 화면에서 막 붙여 넣고 아직 저장하지 않았을 수 있다 —
    # 모달이 《해제 N자를 함께 보냅니다》라고 적으므로 온 것을 그대로 쓴다(없으면 저장본)
    reference_text: str | None = None

    part_id: str
    force_provider: str | None = None
    force_model: str | None = None
    scope: str = "starts"  # starts·context·pages·all — 표본 범위(core.rule_induction.SAMPLE_SCOPES)
    dry_run: bool = False  # True면 모델을 부르지 않고 표본 크기만 돌려준다(보내기 전 알림)


class SegmentationStructureLlmRequest(BaseModel):
    """구조를 통째로 묻기 (D-125) — 권 전문(텍스트)을 보내 《글이 시작하는 행》을 받는다.

    저장하지 않는다.
    """

    part_id: str
    force_provider: str | None = None
    force_model: str | None = None
    reference_text: str | None = None  # 저장 전 해제 — signals/llm과 같은 이유
    dry_run: bool = False  # True면 모델을 부르지 않고 《몇 행·몇 자·몇 번》만 돌려준다
    max_chars: int | None = None  # 묶음 크기(글자). None이면 core.structure_llm.DEFAULT_MAX_CHARS
    # "llm" = 생성 모델에게 행 번호를 묻는다(D-125). "jev" = 판정 모델이 행마다 고른다.
    # 라우트를 늘리지 않는 까닭: 라우트 수가 문서·기계 검사(D-079)에 걸려 있다.
    engine: str = "llm"
    match_toc: bool = True  # engine="jev"일 때 총목 항목도 본문 행에 《고르기》로 붙인다(층위 1~2)
    # 목차 대조를 후보로 세울 확률 문턱. **None이면 이 책의 답에서 뽑는다**(derive_toc_threshold) —
    # 좋은 문턱의 자리는 책마다 다르고, 상수는 우연히 맞는 자리에 떨어진 것일 뿐이다.
    # 숫자를 주면 그 값으로 고정한다(비교 측정·재현용).
    toc_min_prob: float | None = None


class EscalateExportRequest(BaseModel):
    """애매한 후보 내보내기 (D-137) — 붙여 넣을 글을 만든다. 모델을 부르지 않는다."""

    part_id: str
    # 화면이 지금 보고 있는 애매한 후보 자리 [{page, line_index}]. None이면 서고 메모(판정 실행 때
    # 적어 둔 것)를 쓴다. 화면이 보내는 것을 우선하는 까닭: 규칙 후보와 합쳐진 뒤의 목록이 사람이
    # 실제로 보는 《애매한 후보》다.
    candidates: list[dict] | None = None
    chunk_size: int = 100
    book_type: str | None = None  # "diary"·"collection"·None(둘 다 힌트)


class EscalateImportRequest(BaseModel):
    """판정 들이기 (D-137) — 채팅 LLM의 답을 붙여 넣는다. 경계는 저장하지 않는다."""

    part_id: str
    answer_text: str


class BoundaryUpdateRequest(BaseModel):
    """단위의 경계를 옮기거나 제목·상태를 바꾼다 (D-090).

    start·end는 {"page", "line", "offset"}. offset은 행 안의 글자(2단계 — 澹齋日錄류처럼
    행 중간에서 날이 바뀌는 판식). start.offset 생략 = 행 첫머리, end.offset 생략 = 행 끝.
    shift_start·shift_end는 행 단위이며 옮긴 뒤 오프셋은 행 첫머리·행 끝이 된다.
    """

    title: str | None = None
    status: str | None = None
    start: dict | None = None  # {"page", "line", "offset"?}
    end: dict | None = None
    level: int | None = None  # 깊이 바꾸기 (D-092)
    role: str | None = None  # 역할 바꾸기: container·article·fragment
    shift_start: int | None = None
    shift_end: int | None = None


class BoundaryInsertRequest(BaseModel):
    """경계 넣기 (D-092) — 임의 행·행 중간에서 단위를 나눈다. 새 id는 뒤 단위(이 경계)에 붙는다."""

    part_id: str
    start: dict  # {"page", "line", "offset"}
    level: int = 2
    role: str | None = None  # container·article·fragment (없으면 깊이로 추정)
    title: str | None = None
    kind: str = "manual"


class SplitUnitRequest(BaseModel):
    """단위 쪼개기 요청 본문.

    쪼개기는 언제나 《기사 **안**을 문단으로 나누는》 일이다 — 별도 기사를 만들지 않는다
    (사용자 명시 2026-09-03). 기사 단위는 경계 제안·《경계 넣기》가 정한다.
    """

    original_unit_id: str
    part_id: str
    pieces: list[str]  # === 구분선으로 나눈 텍스트 조각들


class ResetCompositionRequest(BaseModel):
    """편성 리셋 요청 본문.

    scope="listed"(기본): unit_ids에 든 것만 deprecated로 돌린다(예전 동작).
    scope="auto"(D-167 「처음부터 다시」): 이 권에서 자동으로 생긴(제안에서 온) 경계만 전부
    돌린다 — 손으로 넣은 경계는 남긴다(사용자 결정 2026-12-01). unit_ids는 보지 않는다.
    """

    part_id: str
    unit_ids: list[str] = []  # deprecated로 전환할 단위 ID 목록
    scope: str = "listed"


class BoundaryBatchOp(BaseModel):
    """일괄 수정 한 줄 (D-167).

    op: level(깊이) · title(제목) · role(역할) · move(시작 자리) · delete(지우기).
    move는 start({"page","line","offset"?}) 또는 shift(행 수, ±) 중 하나.
    """

    op: str
    id: str
    level: int | None = None
    title: str | None = None
    role: str | None = None
    start: dict | None = None
    shift: int | None = None


class BoundaryBatchRequest(BaseModel):
    """여러 경계를 한 번에 고친다 (D-167) — 전부 검사한 뒤 한 번 저장·한 번 커밋.

    하나라도 실패하면 아무것도 쓰지 않는다. base를 주면 지금 상태와 견주어 다르면 409.
    """

    part_id: str
    ops: list[BoundaryBatchOp]
    base: str | None = None


# =========================================
#   공통 헬퍼
# =========================================


def _doc(doc_id: str):
    """(문헌 경로, 오류 응답). 서고·문헌이 없으면 두 번째가 응답이다."""
    if get_library_path() is None:
        return None, JSONResponse({"error": "서고가 설정되지 않았습니다."}, status_code=409)
    doc_path = require_repo_path("documents", doc_id)
    if not doc_path.exists():
        return None, JSONResponse({"error": f"문헌을 찾을 수 없습니다: {doc_id}"}, status_code=404)
    return doc_path, None


def _document_head(doc_path) -> str | None:
    """원본 저장소의 현재 커밋. 앵커가 어느 확정본 기준인지 남긴다."""
    try:
        import git as _git

        return _git.Repo(doc_path).head.commit.hexsha
    except Exception:  # noqa: BLE001
        return None


def _boundary_rows(
    doc_path, document_id: str, part_id: str | None, include_text: bool = False
) -> list[dict]:
    """경계 색인 《보기》 (D-090): 단위를 원본 위치 순서로 늘어놓고 행 앵커를 계산한다.

    경계는 별도 데이터가 아니다. 위치의 정본은 경계 목록이고, 행 번호·좌표는 여기서
    계산한다. 그래서 합치기·쪼개기·옮기기 어느 경로로 바꿔도 색인이 어긋나지 않는다.
    """
    from core.segmentation import anchor_from_refs

    rows = []
    page_cache: dict[tuple, dict] = {}
    for blk in doc_units(doc_path, document_id, part_id):
        if blk.get("status") == "deprecated":
            continue
        refs = [r for r in (blk.get("source_refs") or []) if r and r.get("page")]
        if not refs:
            continue
        pid = refs[0].get("part_id") or (blk.get("metadata") or {}).get("part_id")
        key = (document_id, pid or "")
        if key not in page_cache:
            _ls, texts = doc_part_lines(doc_path, document_id, pid) if pid else ([], {})
            page_cache[key] = texts
        anchor_pos = anchor_from_refs(refs, page_cache[key]) or {}
        meta = blk.get("metadata") or {}
        a = meta.get("anchor") or {}
        rows.append(
            {
                "id": blk["id"],
                "document_id": document_id,
                "part_id": pid,
                "sequence_index": blk.get("sequence_index"),
                "title": meta.get("title") or (blk.get("original_text") or "").strip()[:20],
                "kind": a.get("kind") or meta.get("kind") or "manual",
                "level": int(a.get("level", 2) or 2),
                "role": meta.get("role"),
                "role_estimated": bool(meta.get("role_estimated")),
                # 자동으로 생긴 경계인가(D-167) — `_is_proposal_boundary`와 같은 판정. kind만 보면
                # 제안 적용이 kind 없이 세운 경계(metadata.source="proposal")를 손 경계로 잘못 센다
                "auto": meta.get("source") == "proposal"
                or (meta.get("kind") or "manual") != "manual",
                "status": a.get("status") or blk.get("status"),
                "anchor_status": a.get("status"),
                "unit_status": blk.get("status"),
                "confidence": a.get("confidence"),
                "reasons": a.get("reasons") or [],
                "start": anchor_pos.get("start"),
                "end": anchor_pos.get("end"),
                "bbox": a.get("bbox"),
                "l4_commit": a.get("l4_commit"),
            }
        )
        if include_text:
            # 「단위 손보기」가 본문을 다루므로 여기서만 싣는다 — 사이드바 색인은 이것 없이 가볍게.
            # 한 단위가 3만 자를 넘는 일이 있어(천진담초 실측) 기본으로 실으면 색인이 무거워진다.
            rows[-1]["original_text"] = blk.get("original_text") or ""
            rows[-1]["source_refs"] = refs
    rows.sort(
        key=lambda r: (
            r["part_id"] or "",
            (r["start"] or {}).get("page", 0),
            (r["start"] or {}).get("line", 0),
            r["sequence_index"] or 0,
        )
    )
    for i, r in enumerate(rows):
        r["order"] = i
    return rows


def _is_proposal_boundary(b: dict) -> bool:
    """제안(날짜·어휘·목차·front)에서 온 경계인가.

    손으로 넣은 것(kind manual, source 없음)과 구분한다.
    """
    if (b.get("metadata") or {}).get("source") == "proposal":
        return True
    return (b.get("kind") or "manual") != "manual"


def _span_key(s) -> tuple[int, int, int, int]:
    """구간의 자리·층위 키 — 경계와 같은 모양(쪽·행·글자·깊이)."""
    st = s.start or {}
    return (
        int(st.get("page", 0)),
        int(st.get("line_index", 0)),
        int(st.get("char_offset") or 0),
        int(s.level) if s.level else (1 if s.kind == "volume" else 2),
    )


def _boundary_key(b: dict) -> tuple[int, int, int, int]:
    st = b.get("start") or {}
    return (
        int(st.get("page", 0)),
        int(st.get("line", 0)),
        int(st.get("offset", 0)),
        int(b.get("level", 2)),
    )


def _live(b: dict) -> bool:
    return b.get("status") not in ("deprecated", "archived")


def _replace_boundaries(data: dict, spans, mode: str, drop_ids=None) -> int:
    """적용 전에 바꿔치기 대상 경계를 지운다. 지운 수를 돌려준다.

    proposal — 제안에서 온 경계 중 이번 선택(같은 자리·층위)에 없는 것.
    all — 살아 있는 경계 전부(자동 트리가 다시 세운다).
    listed — drop_ids에 든 것만(③에서 체크를 뺀 행). 손으로 넣은 것도 지목하면 지운다.
    none — 지우지 않는다(예전 동작).
    """
    if mode == "none":
        return 0
    keep_keys = {_span_key(s) for s in spans}
    drop = set(drop_ids or [])
    before = data.get("boundaries") or []
    kept = []
    removed = 0
    for b in before:
        if not _live(b) or _boundary_key(b) in keep_keys:
            kept.append(b)
            continue
        if (
            mode == "all"
            or (mode == "proposal" and _is_proposal_boundary(b))
            or (mode == "listed" and b.get("id") in drop)
        ):
            removed += 1
            continue
        kept.append(b)
    data["boundaries"] = kept
    return removed


def _relevel_boundaries(data: dict, levels: dict | None) -> int:
    """살아 있는 경계의 깊이를 제자리에서 바꾼다(D-168). 바뀐 수를 돌려준다. id는 그대로다."""
    if not levels:
        return 0
    changed = 0
    for b in data.get("boundaries") or []:
        want = levels.get(b.get("id"))
        if want is None or not _live(b):
            continue
        want = max(1, int(want))
        if int(b.get("level") or 2) != want:
            b["level"] = want
            changed += 1
    return changed


def _composition_base(data: dict, rules, page_texts: dict) -> str:
    """편성 상태의 지문 (D-167) — 살아 있는 경계·저장된 규칙·확정본(L4) 쪽 텍스트의 해시.

    왜: 미리 보기를 띄운 뒤 다른 곳(다른 탭, 다른 창)에서 경계나 확정본이 바뀌었는데 그 낡은
    미리 보기를 저장하면 남의 수정을 조용히 덮는다. 미리 볼 때 이 값을 주고, 저장할 때 다시 재어
    다르면 거절한다. 커밋 해시를 쓰지 않는 것은 쪼개기·리셋이 커밋을 뒤로 미루기(백그라운드)
    때문이다 — 내용이 같은데 커밋만 늦게 닿아도 거절하게 된다.
    """
    import hashlib

    live = [
        {
            k: b.get(k)
            for k in ("id", "start", "level", "role", "title", "kind", "status", "anchor_status")
        }
        for b in data.get("boundaries") or []
        if _live(b)
    ]
    payload = {
        "b": live,
        "r": rules or {},
        "t": {str(k): v for k, v in sorted((page_texts or {}).items())},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _current_base(doc_path, doc_id: str, part_id: str, data=None, page_texts=None) -> str:
    """지금 이 권의 지문. 이미 읽은 경계·쪽 텍스트가 있으면 그것을 쓴다(다시 읽지 않는다)."""
    from core.boundaries import load_doc_boundaries
    from core.document import get_document_info
    from core.segmentation import collect_document_lines

    if data is None:
        data = load_doc_boundaries(doc_path, doc_id, part_id)
    if page_texts is None:
        _lines, page_texts = collect_document_lines(doc_path, part_id, None)
    try:
        rules = get_document_info(doc_path).get("segmentation_rules")
    except FileNotFoundError:
        rules = None
    return _composition_base(data, rules, page_texts)


def _stale_response(what: str = "미리 보기") -> JSONResponse:
    """낡은 미리 보기·목록으로 저장하려 할 때의 409 응답."""
    return JSONResponse(
        {
            "error": (
                f"{what}를 띄운 뒤에 경계·규칙·확정본이 바뀌어 저장하지 않았습니다. "
                "→ 해결: 목록을 새로 불러오거나 「자동으로 나누기」를 다시 눌러 본 뒤 저장하세요."
            ),
            "stale": True,
        },
        status_code=409,
    )


def _find_home(doc_path, doc_id: str, unit_id: str, part_hint: str | None = None):
    """경계 id가 든 (권 id, 경계 목록, 항목). 없으면 (None, None, None).

    part_hint를 주면 그 권부터 본다 — 화면은 늘 보고 있는 권을 안다.
    """
    from core.boundaries import find_boundary, list_doc_parts, load_doc_boundaries

    parts = list_doc_parts(doc_path)
    if part_hint and part_hint in parts:
        parts = [part_hint] + [p for p in parts if p != part_hint]
    for pid in parts:
        data = load_doc_boundaries(doc_path, doc_id, pid)
        item = find_boundary(data, unit_id)
        if item is not None:
            return pid, data, item
    return None, None, None


def _dangling_tags(doc_id: str, unit_id: str) -> list[str]:
    """이 문헌의 해석 저장소들에서 지운 단위를 가리키고 있는 태그 id.

    편성은 문헌의 것이고 태그는 해석의 것이다(D-097) — 경계를 지우면 저장소마다 남는
    태그가 생길 수 있으므로, 지우지 않고 응답에 실어 사람이 옮기게 한다.
    """
    from core.boundaries import document_of
    from core.entity import list_entities

    lib = get_library_path()
    root = (lib / "interpretations") if lib else None
    if root is None or not root.exists():
        return []
    out: list[str] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or document_of(d) != doc_id:
            continue
        try:
            out += [t["id"] for t in list_entities(d, "tag") if t.get("block_id") == unit_id]
        except Exception as e:  # noqa: BLE001 — 한 저장소의 실패가 지우기를 막지 않는다
            logger.warning("태그를 읽지 못했습니다 (%s): %s", d.name, e)
    return out


# =========================================
#   경계 제안·목차 (아무것도 저장하지 않는다)
# =========================================


@router.post("/api/documents/{doc_id}/segmentation/propose")
async def api_segmentation_propose(doc_id: str, body: SegmentationProposeRequest):
    """L4 확정 텍스트에서 글 단위 경계 후보를 제안한다 (D-088). 아무것도 저장하지 않는다.

    목적: 일기·담초처럼 글마다 표제가 서는 문헌에서 《어디서 글이 바뀌는가》를 기계가
          먼저 찍고, 사용자가 승인한 것만 단위가 된다.
    입력: part_id, pages(None=전체), rules(None=문헌 설정 → 기본값).
    출력: core.segmentation.propose_boundaries() 결과 + "lines"(화면 표시용 행 목록).
    """
    from core.document import get_document_info
    from core.segmentation import (
        collect_document_lines,
        normalize_rules,
        propose_boundaries,
        signal_on,
    )

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err

    rules = body.rules
    if rules is None:
        try:
            rules = get_document_info(doc_path).get("segmentation_rules")
        except FileNotFoundError:
            rules = None
    rules = normalize_rules(rules)

    lines, page_texts = collect_document_lines(doc_path, body.part_id, body.pages)
    if not lines:
        return JSONResponse(
            {"error": "확정 텍스트(L4)가 있는 쪽이 없습니다. OCR·교정을 먼저 하세요."},
            status_code=400,
        )
    # 지문(D-168): 후보를 본 때의 경계·저장된 규칙·확정본. 화면이 저장할 때 apply의 base로
    # 돌려보내면 그사이 바뀐 것을 잡는다. 지문은 권 전체로 재므로(apply가 그렇게 견준다) 쪽을
    # 골라 물었으면 다시 읽고, 아래에서 목차 쪽을 빼기 전에 잰다.
    base = _current_base(
        doc_path, doc_id, body.part_id, None, dict(page_texts) if body.pages is None else None
    )

    # 목차 신호 (D-089): 목차 쪽은 본문 후보에서 빼고, 항목을 본문 행에 순서대로 대응시킨다.
    # 규칙의 signals.toc(D-122)가 꺼져 있으면 요청이 켜 달라고 해도 안 쓴다 — 「목차가 없다」는
    # 말을 규칙에 적은 것이라 저장·자동 트리·제안이 다 같은 답을 내야 한다.
    toc_info = None
    toc_matches = None
    if body.use_toc and signal_on(rules, "toc"):
        from core.toc import (
            TocEntry,
            align_toc_to_body,
            detect_toc_pages,
            extract_toc_entries_rule,
            locate_title,
        )

        page_lines = {p: t.split("\n") for p, t in page_texts.items()}
        if body.toc and body.toc.get("entries"):
            toc_pages = [int(p) for p in (body.toc.get("pages") or [])]
            entries = [
                TocEntry(
                    title=str(e.get("title", "")).strip(),
                    level=int(e.get("level", 2)),
                    page_hint=e.get("page_hint"),
                )
                for e in body.toc["entries"]
                if str(e.get("title", "")).strip()
            ]
        else:
            toc_pages = detect_toc_pages(page_lines, rules["max_title_chars"])
            entries = extract_toc_entries_rule(page_lines, toc_pages) if toc_pages else []
        # 목차 쪽이 잡혔으면 항목을 하나도 못 읽었어도 그 쪽은 본문 후보에서 뺀다(D-168).
        # 예전에는 항목이 있을 때만 뺐고 `segmentation/auto`는 늘 뺐다 — 같은 책에서 두 길의
        # 후보가 달랐다(목차 쪽의 줄이 후보로 올라왔다).
        if entries or toc_pages:
            body_lines = [ln for ln in lines if ln.page not in set(toc_pages)]
            matches, unmatched = align_toc_to_body(entries, body_lines)
            toc_matches = [m.to_dict() for m in matches]
            toc_info = {
                "pages": toc_pages,
                "entries": [e.to_dict() for e in entries],
                "matches": toc_matches,
                # 못 찾은 항목마다 《비슷한 행》 후보 — 화면이 「여기서 시작」으로 넣게 한다
                # (D-122 덧붙임)
                "unmatched": [
                    entries[i].to_dict()
                    | {
                        "index": i,
                        "near": locate_title(entries[i].title, body_lines),
                    }
                    for i in unmatched
                ],
            }
            lines = body_lines
            for p in toc_pages:
                page_texts.pop(p, None)

    result = propose_boundaries(lines, rules, toc_matches=toc_matches)
    result["lines"] = [
        {"page": ln.page, "line_index": ln.line_index, "text": ln.text} for ln in lines
    ]
    result["pages"] = sorted(page_texts)
    result["toc"] = toc_info
    result["base"] = base
    return result


@router.post("/api/documents/{doc_id}/segmentation/signals")
async def api_segmentation_signals(doc_id: str, body: SegmentationSignalsRequest):
    """전문에서 이 책의 경계 규약을 센다 (D-116). 아무것도 저장하지 않는다.

    목적: 책마다 다른 글의 시작 표지(○+날짜·談草·卷頭·행머리 어휘)를 코드가 아니라 전문에서
          찾아 신호 목록으로 돌려준다. 화면은 이것을 체크박스로 보이고, 고른 것이 규칙이 된다.
    입력: part_id.
    출력: core.rule_induction.induce_signals() 결과 + "source"(L4·L2 쪽 수)
          + "saved_rules"(지금 저장된 규칙 — 체크 상태의 출발점) + "recommended_rules".
    확정본(L4)이 없는 쪽은 OCR 결과(L2)로 센다 — 규약을 세는 데는 글자 몇이 틀려도 되지만,
    제안·적용은 L4만 읽으므로 source를 화면이 알려 준다.
    """
    from core.document import get_document_info
    from core.rule_induction import collect_lines_any_layer, induce_signals, rules_from_signals
    from core.segmentation import normalize_rules

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        saved = get_document_info(doc_path).get("segmentation_rules")
    except FileNotFoundError:
        saved = None
    lines, source = collect_lines_any_layer(doc_path, body.part_id)
    if not lines:
        return JSONResponse(
            {"error": "텍스트가 있는 쪽이 없습니다. OCR을 먼저 하세요."}, status_code=400
        )
    # 1단 — 목차부터(D-117). 사람이 쪽을 적었으면 그 쪽으로 대조한다.
    toc = _toc_signal_for(lines, saved, body.toc_pages)
    result = induce_signals(lines, saved, toc=toc)
    result["source"] = source
    # 좌표에서 잰 판식을 목록(서지)의 행자수와 맞댄다(D-120 ③) — 서로가 서로의 검산이다
    try:
        from core.document import get_bibliography
        from core.page_format import compare_with_catalog

        bib = get_bibliography(doc_path) or {}
        result["page_format"]["catalog"] = compare_with_catalog(
            {"haengja": tuple(result["page_format"]["haengja"] or ()) or None},
            bib.get("printing_info"),
        )
    except Exception:  # noqa: BLE001 — 서지가 없어도 규약 세기는 그대로 된다
        result["page_format"]["catalog"] = None
    result["saved_rules"] = normalize_rules(saved) if saved else None
    result["recommended_rules"] = rules_from_signals(result, saved)
    return result


@router.post("/api/documents/{doc_id}/segmentation/rules-from-words")
async def api_rules_from_words(doc_id: str, body: SegmentationWordsRequest):
    """연구자가 말한 것을 규칙 변경으로 옮기고, 무엇이 달라지는지 함께 잰다 (D-121 두 번째 입구).

    **아무것도 저장하지 않는다.** 경계도 만들지 않는다. 모델은 말을 규칙 칸으로 옮기기만 하고,
    옮기지 못한 말은 unsupported로 그대로 돌려준다 — 비슷한 칸으로 조용히 바꿔치기하지 않는다.
    어휘를 더하라는 말은 전문에서 세어 《몇 번 나오는지》를 함께 준다(0번이면 이 책의 말이 아니다).

    입력: part_id, said(사람이 쓴 문장), force_provider·force_model, use_toc·toc_pages.
    출력: {"rules": 바꾼 규칙 또는 null, "talk": 옮김 결과, "preview": 미리 보기 또는 null}.
    """
    from app._state import _get_llm_router
    from core.document import get_document_info
    from core.rule_preview import preview_rule_change
    from core.rule_talk import rules_from_words
    from core.segmentation import collect_document_lines, normalize_rules

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        saved = get_document_info(doc_path).get("segmentation_rules")
    except FileNotFoundError:
        saved = None
    lines, page_texts = collect_document_lines(doc_path, body.part_id, None)
    if not lines:
        return JSONResponse(
            {"error": "확정 텍스트(L4)가 있는 쪽이 없습니다. OCR·교정을 먼저 하세요."},
            status_code=400,
        )
    base = body.rules if body.rules is not None else saved
    proposed, talk = await rules_from_words(
        body.said,
        lines,
        base,
        _get_llm_router(),
        body.force_provider,
        body.force_model,
    )
    preview = None
    if proposed is not None:
        toc_pages, toc_matches = _toc_for_preview(
            lines, page_texts, base, body.use_toc, body.toc_pages
        )
        preview = preview_rule_change(
            lines, base, proposed, toc_matches=toc_matches, toc_pages=toc_pages
        )
    return {
        "rules": proposed,
        "talk": talk,
        "preview": preview,
        "saved_rules": normalize_rules(saved) if saved else None,
    }


@router.post("/api/documents/{doc_id}/segmentation/preview")
async def api_segmentation_preview(doc_id: str, body: SegmentationPreviewRequest):
    """규칙을 바꾸면 경계가 어떻게 달라지는지 미리 센다 (D-121). **아무것도 저장하지 않는다.**

    목적: 규칙 변경은 사람·통계·LLM 셋 어디서든 온다. 어디서 왔든 《켜면 이렇게 달라집니다》를
          먼저 보이고 사람이 정하게 한다 — 이 프로젝트가 LLM의 말을 세어 확인하는 것과 같은 태도다.
    입력: part_id, rules(바꾸려는 규칙 전체), use_toc·toc_pages(제안 때와 같은 조건으로 견주려고).
    출력: core.rule_preview.preview_rule_change() 결과 + "saved_rules".
    """
    from core.document import get_document_info
    from core.rule_preview import preview_rule_change
    from core.segmentation import collect_document_lines, normalize_rules

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        saved = get_document_info(doc_path).get("segmentation_rules")
    except FileNotFoundError:
        saved = None
    lines, page_texts = collect_document_lines(doc_path, body.part_id, None)
    if not lines:
        return JSONResponse(
            {"error": "확정 텍스트(L4)가 있는 쪽이 없습니다. OCR·교정을 먼저 하세요."},
            status_code=400,
        )
    toc_pages, toc_matches = _toc_for_preview(
        lines, page_texts, saved, body.use_toc, body.toc_pages
    )
    result = preview_rule_change(
        lines, saved, body.rules, toc_matches=toc_matches, toc_pages=toc_pages
    )
    result["saved_rules"] = normalize_rules(saved) if saved else None
    return result


def _toc_for_preview(lines, page_texts, rules, use_toc: bool, toc_pages: list[int] | None):
    """미리 보기용 목차 자료. 출력: (목차 쪽, 대조 목록) — 없으면 ([], None).

    목차 자료는 규칙이 아니라 책의 것이라 양쪽이 같다. **쓰는지**는 양쪽 규칙의 signals.toc가
    따로 정한다(D-122) — preview_rule_change가 한쪽씩 결정한다.
    """
    from core.segmentation import normalize_rules
    from core.toc import align_toc_to_body, detect_toc_pages, extract_toc_entries_rule

    if not use_toc:
        return [], None
    page_lines = {p: t.split("\n") for p, t in page_texts.items()}
    rules_now = normalize_rules(rules)
    pages = (
        [int(p) for p in toc_pages if int(p) in page_lines]
        if toc_pages
        else detect_toc_pages(page_lines, rules_now["max_title_chars"])
    )
    if not pages:
        return [], None
    entries = extract_toc_entries_rule(page_lines, pages)
    if not entries:  # propose와 같다 — 항목이 없으면 목차 쪽도 본문이다
        return [], None
    body_lines = [ln for ln in lines if ln.page not in set(pages)]
    matches, _un = align_toc_to_body(entries, body_lines)
    return pages, [m.to_dict() for m in matches]


def _toc_signal_for(lines, rules, toc_pages: list[int] | None):
    """입력: 행·규칙·요청 쪽. 출력: 목차 요약. 목적: 대조는 코어에 위임한다."""
    from core.rule_induction import toc_signal

    return toc_signal(lines, rules, toc_pages=toc_pages)


@router.post("/api/documents/{doc_id}/segmentation/signals/llm")
async def api_segmentation_signals_llm(doc_id: str, body: SegmentationSignalsLlmRequest):
    """층계 4단 (D-117): 통계가 못 찾은 책 — LLM에 《시작 표지의 공통점》을 묻는다. 저장하지 않는다.

    모델은 경계를 찍지 않는다. 표본 행(짧은 행·행갈음 뒤·내려쓴 행 ≤ 80줄)만 보고 정해진
    종류(행머리 어휘·행끝 어휘·기호·없음)로 답하고, 코드가 전문에서 세어 되풀이되는 것만
    신호 행으로 돌려준다. 화면은 그 행을 신호 목록에 넣고, 켤지는 사람이 정한다.
    출력: {"signals": [...], "provider", "model", "error", "raw", "note", "sample_count"}
    """
    from app._state import _get_llm_router
    from core.document import get_document_info
    from core.rule_induction import collect_lines_any_layer, extract_start_patterns_llm
    from core.segmentation import normalize_rules

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        rules = normalize_rules(get_document_info(doc_path).get("segmentation_rules"))
    except FileNotFoundError:
        rules = normalize_rules(None)
    lines, _source = collect_lines_any_layer(doc_path, body.part_id)
    if not lines:
        return JSONResponse(
            {"error": "텍스트가 있는 쪽이 없습니다. OCR을 먼저 하세요."}, status_code=400
        )
    from core.rule_induction import SAMPLE_SCOPES, sample_size

    scope = body.scope if body.scope in SAMPLE_SCOPES else "starts"
    if body.dry_run:
        # 실행 게이트(전역 규칙 11)는 도구 층에 — 보내기 전에 《몇 줄·몇 자》를 화면이 보인다
        return {"signals": [], "dry_run": True, **sample_size(lines, rules, scope)}
    rows, meta = await extract_start_patterns_llm(
        lines,
        rules,
        _get_llm_router(),
        body.force_provider,
        body.force_model,
        reference_text=(
            body.reference_text if body.reference_text is not None else rules.get("reference_text")
        )
        or "",
        scope=scope,
    )
    return {"signals": rows, "sample_count": meta.get("sample_lines", 0), **meta}


def _structure_jev(doc_path, body, lines, rules, max_chars: int):
    """판정 모델(Jev)로 《글이 시작하는 행》을 고르고, 총목이 있으면 그 항목도 본문에 붙인다.

    입력: 문헌 경로, 요청, 확정본 행, 규칙, 묶음 글자 수. 출력: 라우트 응답 dict.

    두 층을 나눠 채운다 — **총목이 답하는 것은 권·集(층위 1~2), 본문 판정이 답하는 것은 그 안의
    낱글**이다(2026-09-21 실측: 운양집 1책 총목 102항목 중 개별 작품은 하나도 없었다). 그래서
    목차 대조를 먼저 하고, 본문 후보의 층위를 그 아래로 내린다.
    저장하지 않는다 — 화면이 ③에 세우고 「적용」이 저장한다.
    """
    from core.segmentation import signal_on
    from core.structure_llm import (
        ask_structure_jev,
        derive_toc_threshold,
        jev_structure_size,
        judge_label,
        nest_under_toc,
        toc_picks_to_proposals,
    )
    from core.toc import detect_toc_pages, extract_toc_entries_rule, match_toc_entries_jev

    # 총목 찾기는 규칙 그대로다(잘 듣는다) — 판정 모델은 《그 항목이 본문 어느 행인가》만 맡는다
    page_lines: dict[int, list[str]] = {}
    for ln in lines:
        page_lines.setdefault(ln.page, []).append(ln.text)
    toc_pages: list[int] = []
    entries: list = []
    if body.match_toc and signal_on(rules, "toc"):
        toc_pages = detect_toc_pages(page_lines, rules["max_title_chars"])
        if toc_pages:
            entries = extract_toc_entries_rule(page_lines, toc_pages)
    body_lines = [ln for ln in lines if ln.page not in set(toc_pages)]
    size = jev_structure_size(body_lines, max_chars)
    toc_calls = sum(1 for e in entries if len(str(getattr(e, "title", "") or "")) >= 2)
    planned = size["calls"] + toc_calls

    from llm.decision_models import load_selection, make_decision_client
    from llm.jev import JevGateExceeded

    # 판정 모델은 설정 《판정 모델》에서 고른 OpenRouter 모델이다(D-142, 사용자 결정 2026-10-17).
    # 본문 판정과 목차 대조는 《텍스트 모델》(기본 typesafe/jev-1.14), 텍스트 모델이 실패한
    # 호출만 《폴백 모델》(기본 perplexity/pplx-decider-v1.2, 비우면 폴백 없음)이 대신 답한다 —
    # D-139의 《Jev 주 · decider 폴백》 구조를 그대로 두고 모델만 고르게 했다.
    # TypeSafe 직결 키가 서고 .env에 있어도 쓰지 않는다(직결은 《추가 예정》 — 같은 결정).
    # 문턱은 답한 모델의 계통마다 judge_thresholds가 고른다(decider 계통은 decider 값).
    # 둘 다 서고를 넘긴다 — 서고 .env의 OpenRouter 키를 찾고 사용 기록도 서고에 남긴다.
    # 상한: 텍스트 모델은 목차 + 본문 만큼, 폴백은 본문 전부를 떠맡는 최악만큼.
    library_root = get_library_path()
    selection = load_selection()
    jev = make_decision_client(
        selection["text"], max_calls=planned + 5, library_root=library_root
    )
    body_judge = jev
    fallback = None
    if selection["text_fallback"] and selection["text_fallback"] != selection["text"]:
        fallback = make_decision_client(
            selection["text_fallback"], max_calls=size["calls"] + 5, library_root=library_root
        )
        if not fallback.has_key:
            fallback = None  # 같은 키라 텍스트 모델도 없다 — 아래에서 400
    # 입력만 청구된다(Jev $0.042/M, decider는 게이트웨이 cost — 어림은 $0.04/M). CJK 한 글자를
    # 1~1.5토큰으로 어림한다 — 실측은 호출 뒤 usage로.
    est = (
        (size["chars"] + size["questions"] * 120) / 1_000_000 * body_judge.INPUT_USD_PER_M
        + toc_calls * 400 / 1_000_000 * jev.INPUT_USD_PER_M
    )
    # 폴백(decider)이 본문을 모두 떠맡는 최악의 비용. decider는 질문마다 글(state)을 다시
    # 세어 과금한다(head-repo docs/clef-vs-jev-20261003 《재측정》 — 질문 10개면 ≈10배).
    # 그래서 《호출당 글자 수 × 호출당 질문 수》로 어림한다. 예전 미리 보기는 이 몫을 빼고
    # Jev 값만 보였다(2026-10-11 전수).
    fallback_max = None
    if fallback is not None:
        per_call_q = size["questions"] / max(1, size["calls"])
        fallback_max = (
            (size["chars"] * max(1.0, per_call_q) + size["questions"] * 120)
            / 1_000_000 * fallback.INPUT_USD_PER_M
        )
    if body.dry_run:
        # 실행 게이트(전역 규칙 11)는 도구 층에 — 보내기 전에 《몇 행·몇 번·얼마》를 화면이 보인다.
        # 키가 없으면 그것도 여기서 말한다 — 실제 실행은 아래에서 400으로 거절된다(2026-10-06
        # 설치 검증: 키 없는 PC의 미리 보기가 크기·값만 말하고, 누르면 400이었다)
        no_key = {} if body_judge.has_key else {"needs_key": "openrouter"}
        return {
            "proposals": [],
            "has_key": bool(body_judge.has_key),
            **no_key,
            "dry_run": True,
            "engine": "jev",
            "lines": size["lines"],
            "chars": size["chars"],
            "calls": planned,
            "questions": size["questions"] + toc_calls,
            "toc_entries": len(entries),
            "cost_usd_est": round(est, 6),  # 4자리면 작은 권이 $0.0으로 보인다
            # 폴백이 본문을 모두 떠맡을 때의 최대(없으면 null) — 화면이 따로 보인다
            "fallback_cost_usd_max": round(fallback_max, 6) if fallback_max is not None else None,
            "fallback_judge": judge_label(fallback) if fallback is not None else None,
            "judge": judge_label(body_judge),
            # 목차 대조를 맡을 모델(설정의 텍스트 모델, openrouter:<모델>)
            "toc_judge": judge_label(jev) if jev.has_key else None,
        }

    if not body_judge.has_key:
        return JSONResponse(
            {
                "error": "판정 모델 키를 찾지 못했습니다. 설정 → 《판정 모델》에서 OpenRouter 키를 "
                "넣으세요 — 판정은 거기서 고른 OpenRouter 모델(텍스트 "
                f"{selection['text']})로 부릅니다(OPENROUTER_API_KEY 환경변수, 서고·프로젝트 "
                ".env, ~/.claude/data/triage/.env도 읽습니다).",
                "needs_key": "openrouter",
            },
            status_code=400,
        )
    try:
        jev.gate(toc_calls + size["calls"])
        if fallback is not None:
            fallback.gate(size["calls"])  # 최악은 폴백이 본문 전부를 떠맡는 것
    except JevGateExceeded as e:
        return JSONResponse({"error": str(e)}, status_code=400)

    toc_props: list[dict] = []
    toc_meta: dict = {"entries": len(entries), "picked": 0, "none": 0, "failed": 0}
    # 목차 대조는 텍스트 모델만 한다(D-136·D-142 — 폴백 모델로 잰 적이 없다). 본문 판정의 주도 같은
    # 모델이라 키가 없으면 위에서 이미 400으로 돌아갔다 — 《키 없어 목차만 건너뜀》 갈래는 없다
    if entries:
        res = match_toc_entries_jev(entries, body_lines, jev)
        if body.toc_min_prob is None:
            # 같은 Jev 모델이면 길(직결·OpenRouter)이 달라도 확률 모양이 같다고 본다
            # — 문턱 도출 그대로
            min_prob, how = derive_toc_threshold(res["picks"])
        else:
            min_prob, how = float(body.toc_min_prob), {"how": "given", "value": body.toc_min_prob}
        toc_props = toc_picks_to_proposals(res["picks"], entries, min_prob)
        for t in toc_props:
            # 본문 후보처럼 《누가 답했나》 — 직결인지 경유인지 보인다
            t["judge"] = judge_label(jev)
        n_accept = sum(1 for p in toc_props if p.get("band") == "accept")
        toc_meta = {
            "judge": judge_label(jev),
            "entries": len(entries),
            "picked": len(res["picks"]),
            # 옛 이름을 지키되 뜻은 《미리 체크되는 것》 — 화면 문구가 이 값을 쓴다
            "above_threshold": n_accept,
            "escalated": len(toc_props) - n_accept,
            "none": len(res["none"]),
            "failed": len(res["failed"]),
            "min_prob": round(min_prob, 3),
            "threshold_from": how,
            # 《없음》 답은 자리가 없어 ③의 후보가 될 수 없다. 개수만 남기면 버리는 것과 같으므로
            # 제목을 실어 사람이 보고 손으로 넣게 한다(Jev 1차 거름망 — 가운데는 버리지 않는다).
            # Jev가 답하지 못한 항목(failed)은 대역이 없으므로 여기 섞지 않는다
            "unplaced": [
                {
                    "entry": n.get("entry"),
                    "title": str(n.get("title") or "")[:40],
                    "top_sim": n.get("top_sim"),
                    "why": n.get("why") or "판정 모델이 《없음》을 골랐다",
                }
                for n in res["none"]
            ],
        }
    props, meta = ask_structure_jev(
        body_lines,
        body_judge,
        max_chars=max_chars,
        max_title_chars=int(rules.get("max_title_chars") or 20),
        fallback=fallback,  # 문턱은 답한 모델마다 judge_thresholds가 고른다
    )
    # 층을 세우는 것은 확신한 목차 자리뿐이다 — 체크 해제로 선 escalate 자리로 층위를 내리면
    # 사람이 고르지 않은 경계가 본문 후보의 깊이를 정한다
    props = nest_under_toc([t for t in toc_props if t.get("band") == "accept"], props)
    proposals = sorted(toc_props + props, key=lambda p: (p["page"], p["line_index"]))
    _remember_escalate(doc_path, body.part_id, lines, proposals)
    meta["toc"] = toc_meta
    meta["engine"] = "jev"  # 요청 값 그대로(《판정 모델》 길) — 실제로 답한 모델은 answered_by
    # 사용량은 주·목차(Jev)·폴백(decider)을 합친다 — 같은 클라이언트는 한 번만 센다.
    # D-139 전에는 폴백이 Jev라 《주 + Jev》만 세도 됐다. decider가 폴백이 되자 그 셈이 폴백 비용을
    # 빼게 되어 셋을 함께 센다(test_route_falls_back_to_the_decider_when_jev_fails가 잰다).
    judges = []
    for c in (body_judge, jev, fallback):
        if c is not None and all(c is not seen for seen in judges):
            judges.append(c)
    usages = [c.usage() for c in judges]
    meta["usage"] = {
        k: (round(sum(u.get(k, 0) for u in usages), 6) if k == "cost_usd" else
            sum(u.get(k, 0) for u in usages))
        for k in usages[0]
    }
    meta["usage_by"] = {judge_label(c): u for c, u in zip(judges, usages)}
    return {"proposals": proposals, **meta}


def _remember_escalate(doc_path, part_id: str, lines, proposals: list[dict]) -> None:
    """판정 실행 직후 애매한 후보(escalate)를 서고 메모에 적는다 (D-137).

    왜: 서버 없이 도는 Claude 세션(`scripts/escalate_review.py`)이 《화면이 방금 세운 애매한
    후보》를 알 길이 이것뿐이다. 경계가 아니라 메모이고 문헌 저장소 밖(서고 루트)에 둔다. 실패해도
    판정 응답은 그대로 돌려준다 — 메모는 덤이다.
    """
    library_root = get_library_path()
    if doc_path is None or library_root is None:
        return
    try:
        from core.escalate_review import save_candidates

        esc = [p for p in proposals if p.get("band") == "escalate"]
        save_candidates(
            library_root,
            doc_path.name,
            part_id,
            lines,
            [(p["page"], p["line_index"]) for p in esc],
            source="judge",
            probs={f"p{p['page']}-L{p['line_index']}": p.get("prob") for p in esc},
        )
    except Exception:  # noqa: BLE001
        logger.warning("애매한 후보 메모를 적지 못했습니다", exc_info=True)


def _escalate_lines(doc_path, part_id: str):
    """2차 판정이 문맥으로 쓰는 확정본 행. 목차 쪽도 빼지 않는다 — 목차 escalate 후보도 있다."""
    from core.segmentation import collect_document_lines

    lines, _texts = collect_document_lines(doc_path, part_id, None)
    return lines


@router.post("/api/documents/{doc_id}/segmentation/escalate/export")
async def api_escalate_export(doc_id: str, body: EscalateExportRequest):
    """애매한 후보 내보내기 (D-137): 지시문 + 후보 JSON 줄을 ≤100개씩 글 덩어리로 돌려준다.

    **모델을 부르지 않는다** — 사람이 덩어리를 채팅 LLM에 붙여 넣는다. 확률은 싣지 않는다.
    출력: {"chunks": [{"label": "1/3", "ids", "text"}], "count", "skipped", "chunk_size"}.
    """
    from core.escalate_review import check_path_id, export_chunks, save_candidates

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        check_path_id(body.part_id, "권")  # 메모 자리가 서고 밖으로 빠지지 않게(《..》·경로 구분자)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    lines = _escalate_lines(doc_path, body.part_id)
    library_root = get_library_path()
    try:
        if body.candidates is not None:
            # 화면이 보는 목록으로 메모를 갈아 둔다 — 들이기가 이 목록에 대조한다
            positions = [(c.get("page"), c.get("line_index")) for c in body.candidates]
            store = save_candidates(
                library_root, doc_id, body.part_id, lines, positions, source="screen",
                chunk_size=body.chunk_size,
            )
            # 문헌·권을 넘겨 묶음마다 표지를 싣는다 — 들이기가 다른 권의 답을 가려낸다
            out = export_chunks(lines, [c["id"] for c in store["candidates"]], store["chunk_size"],
                                body.book_type, doc_id, body.part_id)
        else:
            from core.escalate_review import export_from_store

            out = export_from_store(library_root, doc_id, body.part_id, lines, body.chunk_size,
                                    body.book_type)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    if not out["count"]:
        return JSONResponse(
            {
                "error": "내보낼 애매한 후보가 없습니다. "
                "「애매한 후보 보기」에 후보가 있는지 확인하세요."
            },
            status_code=400,
        )
    return out


@router.post("/api/documents/{doc_id}/segmentation/escalate/import")
async def api_escalate_import(doc_id: str, body: EscalateImportRequest):
    """판정 들이기 (D-137): 붙여 넣은 답을 내보낸 후보에 대조한다 — **체크 제안만** 돌려준다.

    없는 id는 거부, 빠진 id는 누락, 모양이 틀린 항목은 건너뛴다. 모델이 행을 더할 수 없다.
    경계는 저장하지 않는다(「적용」만 저장한다). 받아들인 판정은 서고 메모에 더해 《저장된 판정
    불러오기》와 CLI가 같은 것을 보게 한다.
    400으로 거부하는 것: 후보 없음·너무 긴 글·내보낸 글을 그대로 붙인 것·다른 문헌·권의 묶음 표지
    (`core.escalate_review.import_answers`).
    """
    from core.escalate_review import import_answers

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        return import_answers(get_library_path(), doc_id, body.part_id, body.answer_text)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@router.get("/api/documents/{doc_id}/segmentation/escalate")
async def api_escalate_state(doc_id: str, part_id: str = Query(...)):
    """서고 메모의 애매한 후보와 들인 2차 판정 (D-137). Claude 세션이 CLI로 들인 판정을 화면이
    불러올 때 쓴다.

    출력: {"candidates": [{id, text}], "verdicts": {id: {start, conf}}, "updated"}.
    verdicts는 **지금 후보 목록에 있는 자리**의 것만 — 메모는 목록 밖의 옛 판정도 품는다."""
    from core.escalate_review import current_verdicts, load_store

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        store = load_store(get_library_path(), doc_id, part_id)
    except ValueError as e:  # 권 id가 폴더 이름 하나가 아니다(《..》·경로 구분자)
        return JSONResponse({"error": str(e)}, status_code=400)
    return {
        "candidates": [
            {"id": c["id"], "text": c.get("text")} for c in store.get("candidates") or []
        ],
        "verdicts": current_verdicts(store),
        "updated": store.get("updated"),
        "source": store.get("source"),
    }


@router.post("/api/documents/{doc_id}/segmentation/structure/llm")
async def api_segmentation_structure_llm(doc_id: str, body: SegmentationStructureLlmRequest):
    """구조를 통째로 묻기 (D-125): 권의 확정본 전문을 행 번호와 함께 보내 《새 글이 시작하는 행》을
    받는다.

    모델은 위치를 만들지 않고 고르기만 한다 — 답은 행 번호이고, 코드가 실제 행인지·제목이 그 행의
    글자인지 확인해 ③의 후보와 같은 모양으로 돌려준다. 확정본(L4)만 본다(제안·적용이 L4만 읽는다,
    D-088). 저장하지 않는다 — 화면이 ③에 《LLM 구조》 후보로 세우고, 「적용」이 저장한다.
    출력: {"proposals": [...], "provider", "model", "error", "calls", "sent_lines", "sent_chars",
           "said", "dropped", "title_fixed", "reasons", "notes"} — dry_run이면 {"dry_run": True,
           "lines", "chars", "calls"}.
    """
    from app._state import _get_llm_router
    from core.document import get_document_info
    from core.segmentation import collect_document_lines, normalize_rules
    from core.structure_llm import DEFAULT_MAX_CHARS, ask_structure_llm, structure_size

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        rules = normalize_rules(get_document_info(doc_path).get("segmentation_rules"))
    except FileNotFoundError:
        rules = normalize_rules(None)
    lines, _texts = collect_document_lines(doc_path, body.part_id, None)
    if not lines:
        return JSONResponse(
            {"error": "확정본(L4)이 있는 쪽이 없습니다. 「권 전체 OCR」로 확정본을 먼저 채우세요."},
            status_code=400,
        )
    max_chars = DEFAULT_MAX_CHARS
    if body.max_chars and body.max_chars > 500:
        max_chars = int(body.max_chars)
    if body.engine == "jev":
        return _structure_jev(doc_path, body, lines, rules, max_chars)
    if body.dry_run:
        # 실행 게이트(전역 규칙 11)는 도구 층에 — 보내기 전에 《몇 행·몇 자·몇 번》을 화면이 보인다
        return {"proposals": [], "dry_run": True, **structure_size(lines, max_chars)}
    proposals, meta = await ask_structure_llm(
        lines,
        _get_llm_router(),
        body.force_provider,
        body.force_model,
        reference_text=(
            body.reference_text if body.reference_text is not None else rules.get("reference_text")
        )
        or "",
        max_chars=max_chars,
        max_title_chars=int(rules.get("max_title_chars") or 20),
    )
    return {"proposals": proposals, **meta}


@router.post("/api/documents/{doc_id}/segmentation/toc")
async def api_segmentation_toc(doc_id: str, body: SegmentationTocRequest):
    """목차 쪽을 판별하고 항목을 뽑는다 (D-089). 저장하지 않는다.

    규칙(짧은 행 비율·目錄/卷之 표지·葉 번호 꼬리)으로 앞쪽 쪽을 고르고, use_llm이면 LLM이
    항목을 구조화한다(텍스트만 넘긴다 — 비전 불필요, JSON 강제, 사고 끔). 실패하면 규칙 추출.
    출력: {"toc_pages", "entries", "method", "meta"}
    """
    from app._state import _get_llm_router
    from core.segmentation import collect_document_lines
    from core.toc import detect_toc_pages, extract_toc_entries_llm, extract_toc_entries_rule

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err

    _lines, page_texts = collect_document_lines(doc_path, body.part_id, None)
    if not page_texts:
        return JSONResponse({"error": "확정 텍스트(L4)가 있는 쪽이 없습니다."}, status_code=400)
    page_lines = {p: t.split("\n") for p, t in page_texts.items()}
    toc_pages = body.toc_pages or detect_toc_pages(page_lines)
    if not toc_pages:
        return {
            "toc_pages": [],
            "entries": [],
            "method": "rule",
            "meta": {"reason": "목차로 보이는 쪽이 없습니다"},
        }
    if body.use_llm:
        # 사람이 붙여 넣은 해제·참고 텍스트(문헌 설정)를 LLM에 같이 준다
        try:
            from core.document import get_document_info
            from core.segmentation import normalize_rules

            _rules = normalize_rules(get_document_info(doc_path).get("segmentation_rules"))
            reference_text = _rules.get("reference_text") or ""
        except Exception:  # noqa: BLE001 — 참고는 없어도 된다
            reference_text = ""
        if body.reference_text is not None:
            reference_text = body.reference_text
        entries, meta = await extract_toc_entries_llm(
            page_lines,
            toc_pages,
            _get_llm_router(),
            body.force_provider,
            body.force_model,
            reference_text=reference_text,
        )
    else:
        entries, meta = extract_toc_entries_rule(page_lines, toc_pages), {"method": "rule"}
    return {
        "toc_pages": toc_pages,
        "entries": [e.to_dict() for e in entries],
        "method": meta.get("method", "rule"),
        "meta": meta,
    }


# =========================================
#   경계 적용·자동 트리 (문헌 저장소에 쓴다)
# =========================================


@router.post("/api/documents/{doc_id}/segmentation/apply")
async def api_segmentation_apply(doc_id: str, body: SegmentationApplyRequest):
    """승인한 구간들을 경계로 만든다 (D-088).

    D-092: 구간 하나 = 경계 하나. 행 목록은 한 번만 읽고, 경계 파일은 한 번만 쓰고, 커밋도 한 번.
    전에는 구간마다 create_entity → 권 전체 확정본을 다시 읽어(208쪽 0.6초) 43구간에 30초가
    걸렸고, 그 사이에 《내용 새로고침》을 누르면 아직 없는 것으로 보였다(실측 2026-09-03).
    """
    from core.boundaries import (
        git_commit_boundaries,
        insert_boundary,
        load_doc_boundaries,
        new_boundary,
        save_doc_boundaries,
    )
    from core.rule_induction import save_segmentation_rules
    from core.segmentation import boundary_bbox, collect_document_lines

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    # 세울 구간이 없어도 되는 것은 《지목한 것만 지운다》(listed)일 때뿐이다(D-168) — 지우기만
    # 하거나 규칙만 저장하는 것도 편성 목록의 저장 하나로 간다. 다른 replace 값은 구간이 없으면
    # 《제안에서 온 경계를 전부 지운다》가 되므로 받지 않는다.
    if not body.spans and not (
        body.replace == "listed" and (body.drop or body.levels or body.rules is not None)
    ):
        return JSONResponse({"error": "적용할 구간이 없습니다."}, status_code=400)
    if body.dry_run:
        # 확인창의 숫자 — 《지금 경계 중 M개를 지운다》는 실제 대상 수여야 한다(Codex 지적).
        data = load_doc_boundaries(doc_path, doc_id, body.part_id)
        # 낡은 목록으로 센 숫자를 확인창에 보이지 않는다(D-168) — 저장과 같은 지문 확인
        if (
            body.base is not None
            and _current_base(doc_path, doc_id, body.part_id, data, None) != body.base
        ):
            return _stale_response()
        releveled = _relevel_boundaries(data, body.levels)
        # 이미 같은 자리·층위에 살아 있는 경계는 《세우는》 것이 아니다 — 확인창은 새로 서는 수만
        # 말한다
        live_keys = {_boundary_key(b) for b in data.get("boundaries") or [] if _live(b)}
        would_create = sum(1 for s in body.spans if _span_key(s) not in live_keys)
        removed = _replace_boundaries(data, body.spans, body.replace, body.drop)
        return {
            "created": [],
            "would_create": would_create,
            "existing": len(body.spans) - would_create,
            "removed": removed,
            "releveled": releveled,
            "dry_run": True,
        }

    lines, page_texts = collect_document_lines(doc_path, body.part_id, body.pages)
    keys = [(ln.page, ln.line_index) for ln in lines]
    l4_commit = _document_head(doc_path)
    data = load_doc_boundaries(doc_path, doc_id, body.part_id)
    # D-167: 비교와 저장 사이에 await가 없다 — 한 작업자 안에서 다른 요청이 끼어들 틈이 없다.
    # 이 아래에 await를 넣으면 그 틈이 생긴다.
    if body.base is not None:
        full_texts = page_texts if body.pages is None else None
        if _current_base(doc_path, doc_id, body.part_id, data, full_texts) != body.base:
            return _stale_response()
    # 깊이를 먼저 고친다 — 그래야 같은 자리의 새 깊이 구간이 《이미 있는 경계》로 맞는다
    releveled = _relevel_boundaries(data, body.levels)
    removed = _replace_boundaries(data, body.spans, body.replace, body.drop)
    created = []
    errors = []
    role_changed = 0
    new_count = 0  # 실제로 새로 선 경계(같은 자리를 다시 보낸 것은 세지 않는다)
    for span in body.spans:
        s = span.start or {}
        key = (int(s.get("page", 0)), int(s.get("line_index", 0)))
        if key not in keys:
            errors.append(f"구간을 찾을 수 없습니다: {span.title}")
            continue
        start = {"page": key[0], "line": key[1], "offset": int(s.get("char_offset") or 0)}
        level = int(span.level) if span.level else (1 if span.kind == "volume" else 2)
        item = new_boundary(
            start=start,
            level=level,
            role=span.role or None,
            title=span.title or None,
            kind=span.kind or "manual",
            status="draft",
            anchor_status="approved",
            page_texts=page_texts,
            l4_commit=l4_commit,
            bbox=boundary_bbox(
                doc_path,
                body.part_id,
                {"page": start["page"], "line": start["line"], "offset": start["offset"]},
                {"page": start["page"], "line": start["line"], "offset": None},
            ),
        )
        item["metadata"] = {"source": "proposal"}  # 제안에서 온 경계 — 다음 적용 때 바꿔치기 대상
        try:
            kept = insert_boundary(data, item)  # 같은 자리·층위가 있으면 그것(중복 없음)
            if kept is item:
                new_count += 1
            if kept is not item and span.role and kept.get("role") != span.role:
                # 같은 자리를 다시 적용하며 역할만 바꾼 것 — 끼워 넣기는 옛것을 돌려주므로
                # 여기서 옮겨 적는다(D-122). 제목은 사람이 고쳤을 수 있어 건드리지 않는다.
                kept["role"] = span.role
                role_changed += 1
            created.append(
                {"id": kept["id"], "title": kept.get("title"), "sequence_index": len(created)}
            )
        except Exception as e:  # noqa: BLE001 — 한 구간의 실패가 나머지를 막지 않는다
            errors.append(f"{span.title}: {e}")
    # 바꿔치기는 전체 선택이 성립할 때만 저장한다. 일부만 쓰면 《지우기》는 다 되고 《넣기》는
    # 덜 된 채로 남아, 있던 경계만 잃는다(Codex 지적 2026-09-08). 아무것도 쓰지 않고 되돌린다.
    if errors:
        return JSONResponse(
            {
                "error": (
                    f"구간 {len(errors)}개를 확정본에서 찾지 못해 아무것도 적용하지 않았습니다. "
                    "→ 해결: 「후보 보기」로 후보를 다시 세운 뒤 적용하세요 "
                    "(제안한 뒤에 확정본이 바뀌면 행 번호가 어긋납니다)."
                ),
                "created": [],
                "removed": 0,
                "errors": errors,
                "git": None,
            },
            status_code=400,
        )
    git = None
    if new_count or removed or role_changed or releveled:
        save_doc_boundaries(doc_path, data)
        git = git_commit_boundaries(
            doc_path,
            f"feat: 경계 제안 적용 — 새 경계 {new_count}개(구간 {len(created)}), "
            f"바꿔치기로 {removed}개 제거"
            + (f", 깊이 {releveled}개 바꿈" if releveled else "")
            + " (D-088·D-092)",
        )
    # 규칙은 경계를 쓴 **뒤에** 저장한다 — 경계가 실패하면 규칙도 저장되지 않는다(D-122)
    rules_saved = None
    rules_error = None
    if body.rules is not None:
        try:
            rules_saved = save_segmentation_rules(doc_path, body.rules)
        except Exception as e:  # noqa: BLE001 — 경계는 이미 커밋됐다. 그 사실을 숨기지 않는다
            rules_error = f"경계는 적용됐지만 규칙 저장에 실패했습니다: {e}"
    return {
        "created": created,
        "new": new_count,
        "removed": removed,
        "role_changed": role_changed,
        "releveled": releveled,
        "errors": errors,
        "git": git,
        "rules": rules_saved,
        "rules_error": rules_error,
    }


@router.post("/api/documents/{doc_id}/segmentation/auto")
async def api_segmentation_auto(doc_id: str, body: SegmentationAutoRequest):
    """자동 트리: 목차 감지 → (LLM 구조화) → 경계 제안(층위 추정) → 승인된 것을 적용(바꿔치기).

    사용자가 원한 것: Workflowy처럼 사이드바에 개요가 자동으로 서고, 그 안에서 고친다.
    편성 탭의 제안 패널은 검토용이고 이것이 기본 경로다.
    출력: {"toc_pages", "proposals", "accepted", "applied", "removed", "unmatched_toc", "git"}
    """
    from app._state import _get_llm_router
    from core.document import get_document_info
    from core.rule_induction import (
        collect_lines_any_layer,
        induce_signals,
        induction_found_something,
        rules_are_empty,
        rules_from_signals,
        save_segmentation_rules,
    )
    from core.segmentation import (
        _list_part_pages,
        collect_document_lines,
        normalize_rules,
        propose_boundaries,
        signal_on,
    )
    from core.toc import (
        align_toc_to_body,
        detect_toc_pages,
        extract_toc_entries_llm,
        extract_toc_entries_rule,
        locate_title,
    )

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        saved_rules = get_document_info(doc_path).get("segmentation_rules")
    except FileNotFoundError:
        saved_rules = None
    induced = None
    suggested_rules = None  # 미리 보기에서 새로 찾았지만 저장하지 않은 규칙
    if rules_are_empty(saved_rules):
        # 아직 규칙이 없으면 전문에서 먼저 찾아 저장한다(D-116). 사람이 화면에서 고친 것이
        # 있으면(origin이 있으면) 그것을 따르고 다시 세지 않는다.
        all_lines, _src = collect_lines_any_layer(doc_path, body.part_id)
        if all_lines:
            # 층계 1단(D-117): 목차가 규약인 책은 텍스트 규약을 저장하지 않는다
            toc_sig = (
                _toc_signal_for(all_lines, saved_rules, body.toc_pages) if body.use_toc else None
            )
            induced = induce_signals(all_lines, saved_rules, toc=toc_sig)
            saved_rules = rules_from_signals(induced, saved_rules)
            # 아무것도 못 찾았으면 저장하지 않는다 — 확정본이 늘면 다음 자동 트리가 다시 센다
            if induction_found_something(induced) and body.preview:
                # 미리 보기는 아무것도 저장하지 않는다(D-167) — 저장은 사람이 확인한 뒤
                # apply가 경계와 함께(rules) 한다
                suggested_rules = saved_rules
            elif induction_found_something(induced):
                try:
                    save_segmentation_rules(doc_path, saved_rules)
                except ValidationError as exc:
                    # 권 목록 등 기존 문헌 정보가 깨졌다면 적용 전에 멈추고 복구할 곳을 알린다.
                    field = ".".join(str(p) for p in exc.absolute_path) or "manifest"
                    return JSONResponse(
                        {
                            "error": (
                                f"문헌 정보({field})가 스키마와 맞지 않아 규칙을 저장하지 "
                                "못했습니다. → 해결: 서지 화면에서 문헌 정보를 고친 뒤 다시 "
                                "실행하세요."
                            )
                        },
                        status_code=400,
                    )
    rules = normalize_rules(saved_rules)
    use_llm_toc = rules["toc_llm"] if body.use_llm_toc is None else bool(body.use_llm_toc)
    lines, page_texts = collect_document_lines(doc_path, body.part_id, None)
    if not lines:
        return JSONResponse(
            {"error": "확정 텍스트(L4)가 있는 쪽이 없습니다. OCR·교정을 먼저 하세요."},
            status_code=400,
        )
    # 규칙은 확정본(L4)만 읽는다. 일부 쪽에만 L4가 있으면 나머지 쪽의 날짜·권점은 보지도 못하고
    # 「후보 0」이 나온다 — 그 사실을 화면이 말해 주어야 한다(浩齋辰巳日錄 실측 2026-09-06:
    # OCR 77쪽 중 L4는 序 한 쪽이어서 날짜 340개를 두고 개요가 비었다).
    pages_total = len(_list_part_pages(doc_path, body.part_id, get_document_info))
    page_lines = {p: t.split("\n") for p, t in page_texts.items()}
    if not body.use_toc or not signal_on(rules, "toc"):  # 규칙의 목차 스위치(D-122)
        toc_pages = []
    elif body.toc_pages:
        toc_pages = [int(p) for p in body.toc_pages if int(p) in page_lines]
    else:
        toc_pages = detect_toc_pages(page_lines, rules["max_title_chars"])
    toc_matches = None
    unmatched = []
    toc_meta = None
    toc_info = None  # `segmentation/propose`의 "toc"와 같은 모양(D-168) — 미리 보기만 쓴다
    if toc_pages:
        if use_llm_toc:
            entries, toc_meta = await extract_toc_entries_llm(
                page_lines,
                toc_pages,
                _get_llm_router(),
                body.force_provider,
                body.force_model,
                reference_text=rules.get("reference_text") or "",
            )
        else:
            entries = extract_toc_entries_rule(page_lines, toc_pages)
        body_lines = [ln for ln in lines if ln.page not in set(toc_pages)]
        matches, un = align_toc_to_body(entries, body_lines)
        toc_matches = [m.to_dict() for m in matches]
        unmatched = [entries[i].to_dict() for i in un]
        if body.preview:
            toc_info = {
                "pages": toc_pages,
                "entries": [e.to_dict() for e in entries],
                "matches": toc_matches,
                "unmatched": [
                    entries[i].to_dict()
                    | {"index": i, "near": locate_title(entries[i].title, body_lines)}
                    for i in un
                ],
            }
        lines = body_lines
    result = propose_boundaries(lines, rules, toc_matches=toc_matches)
    toc_only = body.toc_only if body.toc_only is not None else bool(toc_matches)
    # 목차만 고르는 기본값에서도 卷 표제(kind="volume")는 남긴다 — 빠지면 트리에 묶음이 없다
    chosen = [
        p
        for p in result["proposals"]
        if p["accepted"]
        and (
            not toc_only or p["kind"] == "volume" or any(r.startswith("toc:") for r in p["reasons"])
        )
    ]
    # 구간은 《다음 선택 경계 앞까지》가 아니라 경계 목록이 알아서 정하므로 시작만 넘기면 된다
    spans = [
        SegmentationSpan(
            title=p["title"],
            kind=p["kind"] or "",
            level=int(p.get("level") or 2),
            role=p.get("role"),
            start={
                "page": p["page"],
                "line_index": p["line_index"],
                "char_offset": p.get("char_offset") or 0,
            },
            end={"page": p["page"], "line_index": p["line_index"], "char_end": None},
        )
        for p in chosen
    ]
    if body.preview:
        return _auto_preview(
            doc_path,
            doc_id,
            body.part_id,
            spans=spans,
            proposals=result["proposals"],
            chosen=chosen,
            page_texts=page_texts,
            extra={
                # 목록의 「고르는 중」 상태가 ③ 행을 그대로 그리는 데 쓰는 것(D-168) —
                # `segmentation/propose`와 같은 이름·같은 모양이다
                "lines": [
                    {"page": ln.page, "line_index": ln.line_index, "text": ln.text} for ln in lines
                ],
                "pages": sorted(p for p in page_texts if p not in set(toc_pages)),
                "toc": toc_info,
                "stats": result.get("stats"),
                "rules": result.get("rules"),
                "toc_pages": toc_pages,
                "toc_meta": toc_meta,
                "llm_toc": bool(use_llm_toc),
                "induced": (
                    [s["id"] for s in induced["signals"] if s["recommended"]] if induced else None
                ),
                "stage": induced["stage"] if induced else None,
                "rules_origin": rules["origin"],
                "suggested_rules": suggested_rules,
                "pages_total": pages_total,
                "pages_with_text": len(page_texts),
                "toc_only": toc_only,
                "unmatched_toc": unmatched,
            },
        )
    applied = await api_segmentation_apply(
        doc_id,
        SegmentationApplyRequest(
            part_id=body.part_id,
            spans=spans,
            replace=body.replace,
        ),
    )
    if isinstance(applied, JSONResponse):
        return applied
    return {
        "toc_pages": toc_pages,
        "toc_meta": toc_meta,
        "llm_toc": bool(use_llm_toc),
        # 이번에 규칙을 새로 찾았으면 무엇을 켰는지 —
        # 화면 토스트가 《○+날짜·談草로 세웠다》고 말한다
        "induced": ([s["id"] for s in induced["signals"] if s["recommended"]] if induced else None),
        "stage": induced["stage"] if induced else None,
        "rules_origin": rules["origin"],
        "pages_total": pages_total,
        "pages_with_text": len(page_texts),
        "proposals": len(result["proposals"]),
        "accepted": sum(1 for p in result["proposals"] if p["accepted"]),
        "toc_only": toc_only,
        "applied": len(applied.get("created", [])),
        "removed": applied.get("removed", 0),
        "errors": applied.get("errors", []),
        "unmatched_toc": unmatched,
        "git": applied.get("git"),
    }


def _auto_preview(
    doc_path, doc_id, part_id, *, spans, proposals, chosen, page_texts, extra
) -> dict:
    """자동 나누기 미리 보기 응답 (D-167). 아무것도 쓰지 않는다.

    출력:
      spans — 저장할 때 apply에 그대로 보낼 구간(SegmentationSpan 모양)
      proposals — 모든 후보(채택 여부 accepted·이번에 고른 것 chosen·이미 있음 existing)
      drop — 저장하면 지워질 지금 경계(제안에서 온 것 중 이번 선택에 없는 것. 손으로 넣은 것은
             넣지 않는다 — 사용자 결정 2026-12-01)
      would_create·existing — 새로 설 수·이미 같은 자리에 있는 수
      base — 지문. 저장할 때 apply의 base로 돌려보내면 그사이 바뀐 것을 잡는다
    """
    from core.boundaries import load_doc_boundaries

    data = load_doc_boundaries(doc_path, doc_id, part_id)
    base = _current_base(doc_path, doc_id, part_id, data, page_texts)
    live = [b for b in data.get("boundaries") or [] if _live(b)]
    live_keys = {_boundary_key(b) for b in live}
    keep_keys = {_span_key(s) for s in spans}
    drop = [
        {
            "id": b["id"],
            "title": b.get("title"),
            "start": b.get("start"),
            "level": b.get("level", 2),
        }
        for b in live
        if _is_proposal_boundary(b) and _boundary_key(b) not in keep_keys
    ]
    chosen_ids = {id(p) for p in chosen}
    rows = []
    for p in proposals:
        key = (
            int(p["page"]),
            int(p["line_index"]),
            int(p.get("char_offset") or 0),
            int(p.get("level") or 2),
        )
        # 후보는 `segmentation/propose`가 주는 것 그대로다(D-168 — 날짜·장소·억제·근거를
        # 빠뜨리면 목록이 ③의 표지를 못 그린다). 미리 보기만의 두 칸(chosen·existing)을 얹는다.
        rows.append({**p, "chosen": id(p) in chosen_ids, "existing": key in live_keys})
    would_create = sum(1 for s in spans if _span_key(s) not in live_keys)
    return {
        "preview": True,
        "base": base,
        "spans": [s.model_dump() for s in spans],
        "proposals": rows,
        "drop": drop,
        "would_create": would_create,
        "existing": len(spans) - would_create,
        "manual_kept": sum(1 for b in live if not _is_proposal_boundary(b)),
        **extra,
    }


# =========================================
#   경계 색인 (읽기)
# =========================================


@router.get("/api/documents/{doc_id}/boundaries/export.csv")
async def api_export_boundaries_csv(doc_id: str, part_id: str | None = Query(None)):
    """경계 색인을 CSV로 (D-090). 열 이름은 연구자 DB의 article_index 관례. UTF-8 BOM."""
    import csv
    import io as _io

    from fastapi.responses import Response

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    rows = _boundary_rows(doc_path, doc_id, part_id)
    buf = _io.StringIO()
    w = csv.writer(buf)

    # 데이터 버전 각인 (D-128 1항). 경계 CSV는 연구자 DB로 들어가 논문 표가 되므로,
    # 「어느 시점 확정본의 경계인가」가 파일 안에 남아야 한다.
    #
    # 왜 머리말 줄이 아니라 《열》인가: 처음에는 맨 위에 주석 한 줄을 얹었는데, 그러면
    # 머리줄이 둘째 줄로 밀려 이 CSV를 읽는 쪽이 전부 깨진다(실측 — test_segmentation.py의
    # 열 이름 검사가 바로 걸렸다). 이 파일에는 이미 `l4_commit`이라는 《행별 출처》 열
    # 관례가 있으므로 그 옆에 붙인다. 정렬·필터를 해도 출처가 행을 따라간다.
    from core.corpus_version import corpus_snapshot

    _snapshot = corpus_snapshot(doc_path.parent.parent, document_ids=[doc_id])
    _stamp = _snapshot["corpus_hash"] + ("" if _snapshot["reproducible"] else " (미커밋)")
    w.writerow(
        [
            "기사id",
            "문헌",
            "권",
            "순서",
            "유형",
            "층위",
            "제목",
            "시작쪽",
            "시작행",
            "끝쪽",
            "끝행",
            "상태",
            "신뢰도",
            "근거",
            "l4_commit",
            "코퍼스",
        ]
    )
    for r in rows:
        s_, e_ = r.get("start") or {}, r.get("end") or {}
        w.writerow(
            [
                r["id"],
                r.get("document_id"),
                r.get("part_id"),
                r["order"],
                r.get("kind"),
                r.get("level", 2),
                r.get("title"),
                s_.get("page", ""),
                s_.get("line", ""),
                e_.get("page", ""),
                e_.get("line", ""),
                r.get("status"),
                r.get("confidence") if r.get("confidence") is not None else "",
                " ".join(r.get("reasons") or []),
                (r.get("l4_commit") or "")[:12],
                _stamp,
            ]
        )
    data = ("﻿" + buf.getvalue()).encode("utf-8")
    name = f"boundaries_{doc_id}{('_' + part_id) if part_id else ''}.csv"
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/api/documents/{doc_id}/contents")
async def api_contents_tree(doc_id: str):
    """내용 트리 — 문헌 > 권 > 단위 (D-085 → B-004).

    목적: 교감 뒤에는 쪽이 아니라 내용으로 찾아가야 한다. 사이드바 「내용」 트리가 이 응답으로
          그려지고, 단위를 누르면 pages[].page로 가며 해석 편집기 다섯이 그 단위로 맞춰진다(D-096).
    출력: core.entity.doc_contents() 참조.

    왜 Work로 묶지 않는가: Work(저작) 엔티티는 D-099에서 없앴다 — 편성은 문헌의 것이다(D-097).
    저작이 여럿인 문집은 층위 1의 《묶음》 경계가 나타낸다 — 트리의 층위 그대로다(D-098·D-099).
    """
    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    try:
        return doc_contents(doc_path, doc_id)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"내용 트리 조회 실패: {e}"}, status_code=400)


@router.get("/api/documents/{doc_id}/boundaries")
async def api_list_boundaries(
    doc_id: str,
    part_id: str | None = Query(None),
    include_text: bool = Query(False),
):
    """경계 색인 보기 (D-090): 단위를 원본 위치 순서로, 시작·끝 행과 좌표 캐시를 붙여.

    include_text=1이면 각 단위의 확정본 본문과 출처 쪽을 함께 싣는다 — 편성 탭의
    「단위 손보기」가 본문을 다루기 때문이다. 사이드바 색인은 이것 없이 부른다(가볍게).
    """
    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    rows = _boundary_rows(doc_path, doc_id, part_id, include_text=include_text)
    return {"boundaries": rows, "total": len(rows)}


# =========================================
#   경계 넣기·옮기기·지우기
# =========================================


@router.post("/api/documents/{doc_id}/boundaries")
async def api_insert_boundary(doc_id: str, body: BoundaryInsertRequest):
    """경계를 넣는다 = 그 자리에서 단위를 쪼갠다. 앞 단위의 id는 그대로, 새 id는 뒤 단위에."""
    from core.boundaries import (
        git_commit_boundaries,
        insert_boundary,
        load_doc_boundaries,
        new_boundary,
        save_doc_boundaries,
    )
    from core.segmentation import boundary_bbox, collect_document_lines

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    lines, page_texts = collect_document_lines(doc_path, body.part_id, None)
    keys = [(ln.page, ln.line_index) for ln in lines]
    start = {
        "page": int(body.start.get("page", 0)),
        "line": int(body.start.get("line", 0)),
        "offset": int(body.start.get("offset") or 0),
    }
    if (start["page"], start["line"]) not in keys:
        return JSONResponse({"error": "그 쪽·행에 확정 텍스트(L4)가 없습니다."}, status_code=400)
    data = load_doc_boundaries(doc_path, doc_id, body.part_id)
    item = new_boundary(
        start=start,
        level=max(1, int(body.level)),
        role=body.role or None,
        title=body.title
        or (
            lines[keys.index((start["page"], start["line"]))].text[start["offset"] :].strip()[:20]
            or None
        ),
        kind=body.kind or "manual",
        status="draft",
        page_texts=page_texts,
        l4_commit=_document_head(doc_path),
    )
    item["bbox"] = boundary_bbox(
        doc_path,
        body.part_id,
        {"page": start["page"], "line": start["line"], "offset": start["offset"]},
        {"page": start["page"], "line": start["line"], "offset": None},
    )
    try:
        kept = insert_boundary(data, item)  # 같은 자리·층위가 이미 있으면 그것을 돌려준다
    except FileExistsError as e:
        return JSONResponse({"error": str(e)}, status_code=409)
    existing = kept is not item
    git = None
    if not existing:
        save_doc_boundaries(doc_path, data)
        git = git_commit_boundaries(
            doc_path, f"feat: 경계 넣기 — {item.get('title') or item['id'][:8]} (D-092)"
        )
    row = next(
        (r for r in _boundary_rows(doc_path, doc_id, body.part_id) if r["id"] == kept["id"]),
        None,
    )
    return {"boundary": row, "existing": existing, "git": git}


@router.put("/api/documents/{doc_id}/boundaries/{unit_id}")
async def api_update_boundary(
    doc_id: str,
    unit_id: str,
    body: BoundaryUpdateRequest,
    part_id: str | None = Query(None),
):
    """경계를 옮기거나 제목·층위·역할·상태를 바꾼다.

    행 단위. 끝은 저장하지 않으므로 《끝을 옮긴다》는 곧 《다음 경계(같은 층위 이상)를 옮긴다》이다.
    """
    from core.boundaries import (
        find_boundary,
        git_commit_boundaries,
        move_boundary,
        save_doc_boundaries,
        unit_end,
        update_boundary,
    )
    from core.segmentation import boundary_bbox, collect_document_lines

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    pid, data, item = _find_home(doc_path, doc_id, unit_id, part_id)
    if item is None:
        return JSONResponse({"error": f"경계를 찾을 수 없습니다: {unit_id}"}, status_code=404)
    lines, page_texts = collect_document_lines(doc_path, pid, None)
    keys = [(ln.page, ln.line_index) for ln in lines]
    if not keys:
        return JSONResponse({"error": "확정 텍스트(L4)가 없습니다."}, status_code=400)

    def _norm(pos: dict | None, fallback: dict) -> dict:
        if not pos:
            return dict(fallback)
        return {
            "page": int(pos.get("page", fallback["page"])),
            "line": int(pos.get("line", 0)),
            "offset": int(pos.get("offset") or 0),
        }

    def _shift_lines(pos: dict, delta: int) -> dict:
        k = (int(pos["page"]), int(pos["line"]))
        i = keys.index(k) if k in keys else 0
        i = max(0, min(len(keys) - 1, i + int(delta)))
        return {"page": keys[i][0], "line": keys[i][1], "offset": 0}

    touched: list[str] = []
    start_moved = False
    start = _norm(body.start, item["start"])
    if body.shift_start:
        start = _shift_lines(start, body.shift_start)
    if (int(start["page"]), int(start["line"])) not in keys:
        return JSONResponse({"error": "시작 행이 현재 확정본에 없습니다."}, status_code=400)
    if start != item["start"]:
        try:
            move_boundary(data, unit_id, start, page_texts)
        except ValueError as e:
            # 같은 자리에 겹쳐 놓으려 했다 — 아무것도 저장하지 않고 왜인지 말한다
            return JSONResponse(
                {"error": f"{e} → 해결: 다른 행으로 옮기거나 그 경계를 먼저 지우세요."},
                status_code=400,
            )
        item["l4_commit"] = _document_head(doc_path)
        touched.append(unit_id)
        start_moved = True
    if body.end or body.shift_end:
        bounds = data["boundaries"]
        idx = next(i for i, b in enumerate(bounds) if b.get("id") == unit_id)
        nxt_start = unit_end(bounds, idx)
        _dead = ("deprecated", "archived")
        nxt = next(
            (
                b
                for b in bounds[idx + 1 :]
                if b.get("start") == nxt_start and b.get("status") not in _dead
            ),
            None,
        )
        if nxt is not None:
            # end는 《이 단위의 마지막 자리》이므로 다음 경계는 그 바로 뒤
            # (end.offset이 있으면 그 글자)
            if body.end:
                e = _norm(body.end, nxt["start"])
                new_next = e if e.get("offset") else _shift_lines(e, 1)
            else:
                new_next = _shift_lines(nxt["start"], body.shift_end)
            if new_next != nxt["start"]:
                move_boundary(data, nxt["id"], new_next, page_texts)
                nxt["l4_commit"] = _document_head(doc_path)
                touched.append(nxt["id"])
    fields: dict = {}
    if body.title is not None:
        fields["title"] = body.title
    if body.status is not None:
        fields["anchor_status"] = body.status
    if body.level is not None:
        fields["level"] = max(1, int(body.level))
    if body.role is not None:
        if body.role not in ("container", "article", "fragment"):
            return JSONResponse(
                {"error": "role은 container·article·fragment 중 하나입니다."}, status_code=400
            )
        fields["role"] = body.role
    if fields:
        update_boundary(data, unit_id, fields)
        if unit_id not in touched:
            touched.append(unit_id)
    # 시작 행의 L2 좌표 캐시(화면 표시용). 시작이 그대로면 다시 재지 않는다 —
    # 제목·역할·층위만 바꿔도 L2를 읽어 오던 군더더기였다.
    b = find_boundary(data, unit_id)
    if start_moved or b.get("bbox") is None:
        b["bbox"] = boundary_bbox(
            doc_path,
            pid,
            {
                "page": b["start"]["page"],
                "line": b["start"]["line"],
                "offset": b["start"]["offset"],
            },
            {"page": b["start"]["page"], "line": b["start"]["line"], "offset": None},
        )
    save_doc_boundaries(doc_path, data)
    title = b.get("title") or unit_id[:8]
    git = git_commit_boundaries(doc_path, f"fix: 경계 수정 — {title} (D-092)")
    row = next((r for r in _boundary_rows(doc_path, doc_id, pid) if r["id"] == unit_id), None)
    return {"boundary": row, "touched": touched, "git": git}


@router.delete("/api/documents/{doc_id}/boundaries/{unit_id}")
async def api_delete_boundary(doc_id: str, unit_id: str, part_id: str | None = Query(None)):
    """경계를 지운다 = 그 단위를 앞 단위에 합친다. 앞 단위의 id가 남는다 (D-092).

    관계·태그가 지운 id를 가리키고 있으면 그대로 두고 응답에 알린다 — 사람이 옮긴다.
    """
    from core.boundaries import delete_boundary, git_commit_boundaries, save_doc_boundaries

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    pid, data, item = _find_home(doc_path, doc_id, unit_id, part_id)
    if item is None:
        return JSONResponse({"error": f"경계를 찾을 수 없습니다: {unit_id}"}, status_code=404)
    ids = [b["id"] for b in data["boundaries"]]
    idx = ids.index(unit_id)
    prev_id = next(
        (
            b["id"]
            for b in reversed(data["boundaries"][:idx])
            if b.get("status") not in ("deprecated", "archived")
        ),
        None,
    )
    removed = delete_boundary(data, unit_id)
    save_doc_boundaries(doc_path, data)
    dangling = _dangling_tags(doc_id, unit_id)
    git = git_commit_boundaries(
        doc_path, f"fix: 경계 지우기 — {removed.get('title') or unit_id[:8]} (D-092)"
    )
    return {
        "deleted": unit_id,
        "merged_into": prev_id,
        "dangling_tags": dangling,
        "git": git,
    }


@router.post("/api/documents/{doc_id}/boundaries/batch")
async def api_batch_boundaries(doc_id: str, body: BoundaryBatchRequest):
    """여러 경계를 한 번에 고친다 (D-167) — 목록에서 범위를 골라 깊이를 바꾸거나 지울 때.

    입력: {part_id, ops:[{op, id, level?|title?|role?|start?|shift?}], base?}
    출력: {applied, deleted, dangling_tags:{id:[태그]}, touched, git, base(고친 뒤 지문)}
    목적: 단건 API를 수백 번 부르면 수백 번 저장·커밋하고, 중간에 하나가 실패하면 반만 고쳐진다.
          여기서는 사본에 전부 적용해 보고 하나라도 실패하면 아무것도 쓰지 않는다.
    """
    import copy

    from core.boundaries import (
        delete_boundary,
        find_boundary,
        git_commit_boundaries,
        load_doc_boundaries,
        move_boundary,
        save_doc_boundaries,
        update_boundary,
    )
    from core.segmentation import boundary_bbox, collect_document_lines

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    if not body.ops:
        return JSONResponse({"error": "고칠 것이 없습니다."}, status_code=400)
    data = load_doc_boundaries(doc_path, doc_id, body.part_id)
    lines, page_texts = collect_document_lines(doc_path, body.part_id, None)
    # 비교와 저장 사이에 await가 없다(D-167) — 이 함수 안에 await를 넣지 말 것
    if body.base is not None and (
        _current_base(doc_path, doc_id, body.part_id, data, page_texts) != body.base
    ):
        return _stale_response("목록")
    keys = [(ln.page, ln.line_index) for ln in lines]
    work = copy.deepcopy(data)
    errors: list[str] = []
    deleted: list[str] = []
    touched: list[str] = []
    moved: set[str] = set()
    l4_commit = _document_head(doc_path)
    for i, op in enumerate(body.ops, start=1):
        b = find_boundary(work, op.id)
        if b is None or not _live(b):
            errors.append(f"{i}번째: 경계를 찾을 수 없습니다 ({op.id[:8]})")
            continue
        name = b.get("title") or op.id[:8]
        try:
            if op.op == "delete":
                delete_boundary(work, op.id)
                deleted.append(op.id)
            elif op.op == "level":
                if op.level is None or int(op.level) < 1:
                    raise ValueError("깊이는 1 이상이어야 합니다")
                update_boundary(work, op.id, {"level": int(op.level)})
            elif op.op == "title":
                if op.title is None:
                    raise ValueError("제목이 비었습니다")
                update_boundary(work, op.id, {"title": op.title})
            elif op.op == "role":
                if op.role not in ("container", "article", "fragment"):
                    raise ValueError("역할은 container·article·fragment 중 하나입니다")
                update_boundary(work, op.id, {"role": op.role})
            elif op.op == "move":
                st = b["start"]
                if op.start is not None:
                    new = {
                        "page": int(op.start.get("page", st["page"])),
                        "line": int(op.start.get("line", 0)),
                        "offset": int(op.start.get("offset") or 0),
                    }
                elif op.shift:
                    k = (int(st["page"]), int(st["line"]))
                    j = keys.index(k) if k in keys else 0
                    j = max(0, min(len(keys) - 1, j + int(op.shift)))
                    new = {"page": keys[j][0], "line": keys[j][1], "offset": 0}
                else:
                    raise ValueError("옮길 자리(start)나 행 수(shift)가 없습니다")
                if (new["page"], new["line"]) not in keys:
                    raise ValueError("그 행이 지금 확정본에 없습니다")
                if new != st:
                    move_boundary(work, op.id, new, page_texts)
                    b["l4_commit"] = l4_commit
                    moved.add(op.id)
            else:
                raise ValueError(f"모르는 작업입니다: {op.op}")
        except (ValueError, FileNotFoundError) as e:
            errors.append(f"{i}번째({name}): {e}")
            continue
        if op.id not in touched and op.op != "delete":
            touched.append(op.id)
    if errors:
        return JSONResponse(
            {
                "error": (
                    f"{len(errors)}건이 맞지 않아 아무것도 고치지 않았습니다. "
                    "→ 해결: 목록을 새로 불러온 뒤 다시 해 보세요."
                ),
                "errors": errors,
            },
            status_code=400,
        )
    for bid in moved - set(deleted):
        b = find_boundary(work, bid)
        st = b["start"]
        b["bbox"] = boundary_bbox(
            doc_path,
            body.part_id,
            {"page": st["page"], "line": st["line"], "offset": st["offset"]},
            {"page": st["page"], "line": st["line"], "offset": None},
        )
    save_doc_boundaries(doc_path, work)
    git = git_commit_boundaries(
        doc_path, f"fix: 경계 일괄 수정 — {len(body.ops)}건(지우기 {len(deleted)}) (D-167)"
    )
    return {
        "applied": len(body.ops),
        "deleted": deleted,
        "dangling_tags": {d: t for d in deleted if (t := _dangling_tags(doc_id, d))},
        "touched": [t for t in touched if t not in deleted],
        "git": git,
        "base": _current_base(doc_path, doc_id, body.part_id, None, page_texts),
    }


# =========================================
#   단위 안 손보기 (쪼개기·리셋)
# =========================================


@router.post("/api/documents/{doc_id}/composition/split")
async def api_split_unit(doc_id: str, body: SplitUnitRequest, bg: BackgroundTasks):
    """단위를 여러 조각으로 쪼갠다 (백그라운드 git commit).

    D-092: 쪼개기 = 원본 단위 **안에** 경계를 더 넣는 것. 원본 id는 첫 조각으로 그대로 남고,
    둘째 조각부터 새 경계(새 id)가 선다. 새 경계는 원본보다 한 단 깊은 《조각》이라 원본 기사가
    그것들을 품는다 — 기사 자체는 쪼개지지 않는다. 본문은 저장하지 않으므로 《조각 텍스트》는
    자리를 찾는 열쇠일 뿐이다 — 조각의 첫 글자들이 원본 본문에서 나오는 자리에 경계를 놓는다.
    """
    from core.boundaries import (
        git_commit_boundaries,
        insert_boundary,
        new_boundary,
        position_from_char,
        save_doc_boundaries,
    )
    from core.segmentation import collect_document_lines

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    pieces = [str(piece).strip() for piece in (body.pieces or []) if str(piece).strip()]
    if len(pieces) < 2:
        return JSONResponse({"error": "쪼개기 조각은 2개 이상이어야 합니다."}, status_code=400)
    pid, data, orig_b = _find_home(doc_path, doc_id, body.original_unit_id, body.part_id)
    if orig_b is None:
        return JSONResponse(
            {"error": f"원본 단위를 찾을 수 없습니다: {body.original_unit_id}"}, status_code=404
        )
    original = next(
        (u for u in doc_units(doc_path, doc_id, pid) if u["id"] == body.original_unit_id), None
    )
    refs = [r for r in ((original or {}).get("source_refs") or []) if r and r.get("page")]
    if not refs:
        return JSONResponse({"error": "원본 단위에 출처(쪽)가 없습니다."}, status_code=400)
    _lines, page_texts = collect_document_lines(doc_path, pid, None)
    text = original.get("original_text") or ""

    def _to_page_abs(idx: int):
        """단위 본문 안의 오프셋 → (쪽, 쪽 텍스트 절대 오프셋). 본문은 쪽 조각을 개행으로 이었다."""
        consumed = 0
        for r in refs:
            cr = r.get("char_range")
            if not cr:
                continue
            seg = int(cr[1]) - int(cr[0])
            if idx <= consumed + seg:
                return int(r["page"]), int(cr[0]) + (idx - consumed)
            consumed += seg + 1
        return None

    created_ids: list[str] = []
    errors: list[str] = []
    cursor = 0
    for i, piece in enumerate(pieces[1:], start=2):
        key = piece[:6]
        at = text.find(key, cursor) if key else -1
        if at < 0:
            errors.append(f"조각 {i}: 첫 글자 《{key}》를 원본 본문에서 찾지 못했습니다")
            continue
        cursor = at + max(1, len(key))
        where = _to_page_abs(at)
        if where is None:
            errors.append(f"조각 {i}: 자리를 쪽으로 옮기지 못했습니다")
            continue
        page, abs_off = where
        # 조각은 원본보다 《한 단 안쪽》이다. 같은 층위로 넣으면 원본과 나란한 별도 기사가 되어
        # 기사가 쪼개져 버린다 — v1.3.0까지 그렇게 동작했다(사용자 지적).
        item = new_boundary(
            start=position_from_char(page_texts, page, abs_off),
            level=int(orig_b.get("level", 2)) + 1,
            role="fragment",
            title=piece[:20],
            kind="manual",
            status="draft",
            page_texts=page_texts or None,
            l4_commit=_document_head(doc_path),
        )
        try:
            insert_boundary(data, item)
            created_ids.append(item["id"])
        except Exception as e:  # noqa: BLE001
            errors.append(f"조각 {i}: {e}")
    if created_ids:
        save_doc_boundaries(doc_path, data)
    commit_msg = f"feat: 단위 쪼개기 — 경계 {len(created_ids)}개 삽입 (D-092)"
    bg.add_task(git_commit_boundaries, doc_path, commit_msg)
    if errors:
        return JSONResponse(
            {
                "created_count": len(created_ids),
                "created_ids": created_ids,
                "errors": errors,
                "git": "background",
            },
            status_code=207,
        )
    return {
        "created_count": len(created_ids),
        "created_ids": created_ids,
        "deprecated_id": None,  # 원본은 첫 조각으로 남는다(D-092: 앞 id 유지)
        "git": "background",
    }


@router.post("/api/documents/{doc_id}/composition/reset")
async def api_reset_composition(doc_id: str, body: ResetCompositionRequest, bg: BackgroundTasks):
    """여러 단위를 한꺼번에 deprecated 전환한다 (백그라운드 git commit).

    목적: 편성 리셋. 지우지 않고 deprecated로 두는 것은 관계·태그가 가리키던 id가
          갑자기 사라지지 않게 하기 위해서다 — 되살릴 수도 있다.
    """
    from core.boundaries import (
        git_commit_boundaries,
        load_doc_boundaries,
        save_doc_boundaries,
        update_boundary,
    )

    doc_path, err = _doc(doc_id)
    if err is not None:
        return err
    data = load_doc_boundaries(doc_path, doc_id, body.part_id)
    deprecated_count = 0
    errors = []
    if body.scope not in ("listed", "auto"):
        return JSONResponse({"error": "scope는 listed·auto 중 하나입니다."}, status_code=400)
    if body.scope == "auto":
        # 「처음부터 다시」(D-167): 자동으로 생긴 것만. 손으로 넣은 경계는 남긴다.
        targets = [
            b["id"] for b in data.get("boundaries") or [] if _live(b) and _is_proposal_boundary(b)
        ]
    else:
        targets = list(body.unit_ids)
    for tb_id in targets:
        try:
            update_boundary(data, tb_id, {"status": "deprecated"})
            deprecated_count += 1
        except Exception as e:  # noqa: BLE001 — 하나가 없어도 나머지는 처리한다
            errors.append(f"{tb_id[:8]}: {e}")
    if deprecated_count:
        save_doc_boundaries(doc_path, data)
    commit_msg = f"fix: 단위 편성 리셋 — {deprecated_count}개 deprecated"
    bg.add_task(git_commit_boundaries, doc_path, commit_msg)

    if errors:
        return JSONResponse(
            {
                "deprecated_count": deprecated_count,
                "errors": errors,
                "git": "background",
            },
            status_code=207,
        )

    return {
        "deprecated_count": deprecated_count,
        "kept_manual": sum(
            1 for b in data.get("boundaries") or [] if _live(b) and not _is_proposal_boundary(b)
        ),
        "git": "background",
    }

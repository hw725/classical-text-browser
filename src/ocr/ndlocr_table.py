"""NDLOCR-Lite 2.0.0의 표 구조 추정을 L2 형식으로 옮긴다 (D-151).

원본(src/ocr/ndlocr/tablecenternet.py, 손대지 않는다)은 쪽에서 《表組》 블록을 찾아
TableCenterNet으로 셀을 추정하고, 이미 읽은 행들을 셀에 배정해 HTML을 만든다.
이 모듈은 그 결과를 이 프로젝트의 L2(`ocr_page.schema.json`의 OcrTable)로 바꾸는 얇은 층이다.

왜 HTML이 아니라 셀 목록으로 담는가:
  HTML은 보기 형식이다. 저장은 행·열·병합·좌표·글을 따로 두어야 화면이 셀을 그림 위에
  겹쳐 보이거나, 교정한 글로 표를 다시 조립하거나, 다른 형식(마크다운 등)으로 낼 수 있다.

표 안의 글은 L2의 lines에 **그대로 남는다**. 셀은 글을 복사하지 않고 그 줄을 번호로
가리키기만 한다(스탠드오프) — 같은 글이 두 곳에 있으면 한쪽만 고쳐져 어긋난다.
셀 모형(row·col·rowspan·colspan·bbox)은 PAGE XML의 TableCell을 따랐다. TEI·HTML·마크다운은
내보낼 때 이 모형에서 만든다. 표 구조를 모르는 코드(교정·글자층·내보내기)는 달라지지 않는다.
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

def page_result_for_tables(lines: list[dict], page_xml: str) -> dict:
    """엔진의 행 목록을 원본 표 추정 함수가 받는 page_result 모양으로 만든다.

    입력:
      lines: [{"text", "bbox": [x1, y1, x2, y2], "order"}, ...] (엔진의 _process_page 결과)
      page_xml: 읽기 순서까지 매긴 <PAGE> 요소의 XML 문자열(表組 BLOCK이 들어 있다)
    출력: {"page_xml": ..., "json_lines": [...]} — 원본 ocr.py가 만드는 것과 같은 키.
    """
    json_lines = []
    for idx, line in enumerate(lines):
        x1, y1, x2, y2 = (int(v) for v in line["bbox"])
        json_lines.append(
            {
                "boundingBox": [[x1, y1], [x1, y2], [x2, y1], [x2, y2]],
                "id": idx,
                "isVertical": "true" if (y2 - y1) > (x2 - x1) else "false",
                "text": line["text"],
                "isTextline": "true",
            }
        )
    return {"page_xml": page_xml, "json_lines": json_lines}


def tables_from_page(np_image, lines: list[dict], page_xml: str, recognizer) -> list[dict]:
    """쪽의 표 영역마다 구조를 추정해 L2의 OcrTable 딕셔너리 목록으로 돌려준다.

    입력:
      np_image: 쪽 이미지(RGB, HxWx3)
      lines, page_xml: page_result_for_tables()와 같다
      recognizer: tablecenternet.TableCenterNetRecognizer (또는 같은 recognize_rgb를 가진 것)
    출력: [{"bbox", "cells": [{"row","col","rowspan","colspan","bbox","lines"}]}, ...].
      여기서 셀의 lines는 **쪽 전체 행 목록(lines 인자)에서의 번호**다 — 블록에 담을 때
      localize_table()로 그 블록의 줄 번호로 바꾼다.
      표 영역이 없으면 빈 목록. 추정이 실패한 표는 빠진다(기록만 남긴다).
    """
    from .ndlocr import tablecenternet as tcn

    page_result = page_result_for_tables(lines, page_xml)
    _same, raw_tables = tcn.infer_tables_from_page(np_image, page_result, recognizer)

    out = []
    for raw in raw_tables:
        if raw.get("error"):
            logger.warning("표 구조 추정 실패(표 %s): %s", raw.get("table_index"), raw["error"])
            continue
        table = convert_table(raw)
        if table is not None:
            out.append(table)
    return out


def _grid_range(cell: dict) -> Optional[tuple[int, int, int, int]]:
    """셀의 논리 좌표 (c1, c2, r1, r2), 0부터. 원본 `_cell_grid_range`와 같은 규칙이다.

    왜 원본 함수를 부르지 않는가: 원본 모듈은 맨 위에서 onnxruntime을 읽는다. 이 변환은
    숫자 넷을 다듬는 일이라, 그것 때문에 onnxruntime이 없는 환경(CI·기본 설치)에서
    저장된 표를 다루지 못하게 둘 이유가 없다.
    """
    try:
        c1, c2, r1, r2 = (int(v) for v in cell.get("logic_axis_0based", [0, 0, 0, 0]))
    except (TypeError, ValueError):
        return None
    c1, c2 = min(c1, c2), max(c1, c2)
    r1, r2 = min(r1, r2), max(r1, r2)
    if min(c1, r1) < 0 or max(c2, r2) > 255:
        return None
    return c1, c2, r1, r2


def convert_table(raw: dict) -> Optional[dict]:
    """원본의 표 하나(셀 꼭짓점·논리 좌표·배정된 행)를 OcrTable로 바꾼다.

    같은 시작 칸(row, col)에 셀이 둘이면 점수가 높은 것만 남긴다 — 원본 cells_to_html과 같은
    규칙이다. 그래야 저장한 표와 원본이 그리는 표의 칸이 같다.
    """
    cells = raw.get("cells") or []
    starts: dict[tuple[int, int], dict] = {}
    for cell in sorted(cells, key=lambda c: float(c.get("score", 0.0)), reverse=True):
        grid = _grid_range(cell)
        if grid is None:
            continue
        c1, c2, r1, r2 = grid
        if (r1, c1) in starts:
            continue
        xs = [float(p[0]) for p in cell.get("corners", [])]
        ys = [float(p[1]) for p in cell.get("corners", [])]
        item = {
            "row": r1,
            "col": c1,
            "rowspan": r2 - r1 + 1,
            "colspan": c2 - c1 + 1,
            "lines": [int(ln["id"]) for ln in cell.get("_ocr_lines", []) if "id" in ln],
        }
        if xs and ys:
            item["bbox"] = [
                round(min(xs), 2),
                round(min(ys), 2),
                round(max(xs), 2),
                round(max(ys), 2),
            ]
        starts[(r1, c1)] = item

    if not starts:
        return None
    return {
        "bbox": [float(v) for v in raw.get("layout_bbox", [0, 0, 0, 0])],
        "cells": [starts[key] for key in sorted(starts)],
    }


def table_shape(table: dict) -> tuple[int, int]:
    """표의 (행 수, 열 수) — 병합 셀까지 넣어 셀에서 계산한다. 저장하지 않는 값이다."""
    cells = table.get("cells") or []
    rows = max((c["row"] + c.get("rowspan", 1) for c in cells), default=0)
    cols = max((c["col"] + c.get("colspan", 1) for c in cells), default=0)
    return rows, cols


def cell_text(cell: dict, lines: list[dict]) -> str:
    """셀이 가리키는 줄들의 글을 줄바꿈으로 이어 돌려준다. 범위를 벗어난 번호는 건너뛴다."""
    return "\n".join(
        str(lines[i].get("text", "")) for i in cell.get("lines") or [] if 0 <= i < len(lines)
    )


def localize_table(table: dict, page_to_local: dict[int, int]) -> dict:
    """셀의 줄 번호를 쪽 기준에서 블록 기준으로 바꾼 사본을 돌려준다.

    입력: page_to_local — {쪽 행 목록에서의 번호: 이 블록 lines에서의 번호}
    이 블록에 배정되지 않은 줄(다른 블록으로 갔거나 블록 밖이라 버려진 줄)은 셀에서 빠진다 —
    없는 줄을 가리키는 번호를 남기지 않는다.
    """
    out = dict(table)
    cells = []
    for cell in table.get("cells") or []:
        cell = dict(cell)
        cell["lines"] = [page_to_local[i] for i in cell.get("lines") or [] if i in page_to_local]
        cells.append(cell)
    out["cells"] = cells
    return out


def assign_tables_to_blocks(tables: list[dict], blocks: list[dict]) -> dict[str, list[dict]]:
    """표를 L3 블록에 배정한다 — 표 넓이의 절반 넘게 겹치는 블록 중 가장 많이 겹치는 것.

    행 배정(ocr.line_block_match)과 같은 태도다: 어느 블록에도 절반 넘게 들지 않는 표는
    버린다(가까운 블록에 억지로 주지 않는다). skip인 블록에는 주지 않는다.
    """
    out: dict[str, list[dict]] = {}
    for table in tables:
        tx1, ty1, tx2, ty2 = table["bbox"]
        area = max((tx2 - tx1) * (ty2 - ty1), 1.0)
        best_id, best = None, 0.0
        for block in blocks:
            bbox = block.get("bbox")
            if block.get("skip") or not bbox or len(bbox) != 4:
                continue
            w = min(tx2, bbox[2]) - max(tx1, bbox[0])
            h = min(ty2, bbox[3]) - max(ty1, bbox[1])
            if w <= 0 or h <= 0:
                continue
            ratio = (w * h) / area
            if ratio > best:
                best_id, best = block.get("block_id"), ratio
        if best_id and best > 0.5:
            out.setdefault(best_id, []).append(table)
    return out


def scale_table(table: dict, sx: float, sy: float) -> dict:
    """표와 셀의 bbox를 (sx, sy)배 한 사본을 돌려준다(쪽 이미지 크기가 바뀐 L2를 병합할 때)."""

    def _scale(bbox):
        if not bbox or len(bbox) != 4:
            return bbox
        return [
            round(bbox[0] * sx, 2),
            round(bbox[1] * sy, 2),
            round(bbox[2] * sx, 2),
            round(bbox[3] * sy, 2),
        ]

    out = dict(table)
    out["bbox"] = _scale(table.get("bbox"))
    cells = []
    for cell in table.get("cells") or []:
        cell = dict(cell)
        if cell.get("bbox"):
            cell["bbox"] = _scale(cell["bbox"])
        cells.append(cell)
    out["cells"] = cells
    return out

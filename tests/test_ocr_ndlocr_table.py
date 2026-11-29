"""NDLOCR 표 구조를 L2에 담는 계약 (D-151).

지키는 것:
  - 셀은 글을 복사하지 않고 같은 블록의 줄을 번호로 가리킨다(없는 줄을 가리키지 않는다).
  - 표가 붙어도 줄(lines)은 그대로다 — 표 구조를 모르는 코드가 달라지지 않는다.
  - 표 모델을 못 쓰는 환경에서도 쪽의 글자 인식은 그대로 된다(이유는 get_info에 남는다).
  - 표가 없는 쪽에서는 표 모델을 올리지도 받지도 않는다.
  - 쪽 이미지 크기가 바뀌어 L2 좌표를 다시 잴 때 표·셀 좌표도 같이 바뀐다.

실제 TableCenterNet 가중치의 품질은 여기서 재지 않는다 — 가짜 인식기로 변환·배정만 본다.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from PIL import Image

from ocr import ndlocr_table as nt
from ocr.ndlocr_engine import NdlocrEngine
from ocr.pipeline import OcrPipeline

SCHEMA = json.loads(
    (Path(__file__).parent.parent / "schemas" / "source_repo" / "ocr_page.schema.json").read_text(
        encoding="utf-8"
    )
)


def _raw_cell(r1, r2, c1, c2, box, score=0.9, line_ids=()):
    """원본 tablecenternet이 내는 셀 모양(논리 좌표는 [c1, c2, r1, r2])."""
    x1, y1, x2, y2 = box
    return {
        "score": score,
        "corners": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
        "logic_axis_0based": [c1, c2, r1, r2],
        "_ocr_lines": [{"id": i, "text": f"줄{i}"} for i in line_ids],
    }


def _validate(results: list[dict]) -> list:
    page = {"part_id": "main", "page_number": 1, "ocr_results": results}
    return list(jsonschema.Draft202012Validator(SCHEMA).iter_errors(page))


class TestConvert:
    def test_cell_points_to_lines_and_keeps_span(self):
        raw = {
            "layout_bbox": [10, 10, 210, 110],
            "cells": [
                _raw_cell(0, 0, 0, 1, (10, 10, 210, 60), line_ids=(3,)),
                _raw_cell(1, 1, 0, 0, (10, 60, 110, 110), line_ids=(4, 5)),
                _raw_cell(1, 1, 1, 1, (110, 60, 210, 110)),
            ],
        }
        table = nt.convert_table(raw)
        assert table["bbox"] == [10.0, 10.0, 210.0, 110.0]
        assert [(c["row"], c["col"], c["rowspan"], c["colspan"]) for c in table["cells"]] == [
            (0, 0, 1, 2),
            (1, 0, 1, 1),
            (1, 1, 1, 1),
        ]
        assert [c["lines"] for c in table["cells"]] == [[3], [4, 5], []]
        assert "text" not in table["cells"][0]  # 글을 복사하지 않는다
        assert nt.table_shape(table) == (2, 2)

    def test_duplicate_start_keeps_higher_score(self):
        """같은 시작 칸에 셀이 둘이면 점수 높은 쪽 — 원본 cells_to_html과 같은 규칙."""
        raw = {
            "layout_bbox": [0, 0, 100, 100],
            "cells": [
                _raw_cell(0, 0, 0, 0, (0, 0, 50, 50), score=0.4, line_ids=(1,)),
                _raw_cell(0, 0, 0, 0, (0, 0, 60, 60), score=0.8, line_ids=(2,)),
            ],
        }
        table = nt.convert_table(raw)
        assert len(table["cells"]) == 1
        assert table["cells"][0]["lines"] == [2]

    def test_no_cells_is_no_table(self):
        assert nt.convert_table({"layout_bbox": [0, 0, 1, 1], "cells": []}) is None

    def test_cell_with_bad_grid_is_skipped(self):
        """논리 좌표가 음수이거나 255를 넘는 셀은 뺀다 — 원본과 같은 규칙."""
        raw = {
            "layout_bbox": [0, 0, 100, 100],
            "cells": [
                _raw_cell(0, 0, 0, 0, (0, 0, 50, 50), line_ids=(1,)),
                _raw_cell(0, 300, 1, 1, (50, 0, 100, 50)),
                _raw_cell(-1, 0, 2, 2, (0, 50, 50, 100)),
            ],
        }
        assert [(c["row"], c["col"]) for c in nt.convert_table(raw)["cells"]] == [(0, 0)]

    def test_grid_rule_matches_upstream(self):
        """이쪽의 좌표 규칙이 원본 함수와 같은 답을 낸다(onnxruntime이 있는 환경에서만 잰다)."""
        pytest.importorskip("onnxruntime")
        from ocr.ndlocr import tablecenternet as tcn

        for logic in ([0, 1, 2, 3], [3, 0, 5, 2], [-1, 0, 0, 0], [0, 256, 0, 0], [0, 255, 0, 255]):
            cell = {"logic_axis_0based": logic}
            assert nt._grid_range(cell) == tcn._cell_grid_range(cell), logic
        assert nt._grid_range({"logic_axis_0based": "x"}) is None


class TestLocalize:
    def test_page_numbers_become_block_numbers(self):
        table = {"bbox": [0, 0, 1, 1], "cells": [{"row": 0, "col": 0, "lines": [7, 9, 8]}]}
        out = nt.localize_table(table, {7: 0, 8: 1, 9: 2})
        assert out["cells"][0]["lines"] == [0, 2, 1]
        assert table["cells"][0]["lines"] == [7, 9, 8]  # 원본은 그대로

    def test_line_outside_block_is_dropped(self):
        """다른 블록으로 간 줄을 가리키는 번호를 남기지 않는다."""
        table = {"bbox": [0, 0, 1, 1], "cells": [{"row": 0, "col": 0, "lines": [7, 99]}]}
        assert nt.localize_table(table, {7: 0})["cells"][0]["lines"] == [0]

    def test_cell_text_follows_lines(self):
        """셀의 글은 줄에서 읽는다 — 줄의 글이 바뀌면 셀도 따라 바뀐다."""
        lines = [{"text": "甲"}, {"text": "乙"}]
        cell = {"row": 0, "col": 0, "lines": [1, 0, 5]}
        assert nt.cell_text(cell, lines) == "乙\n甲"
        lines[1]["text"] = "丙"
        assert nt.cell_text(cell, lines) == "丙\n甲"


class TestAssign:
    def test_table_goes_to_block_holding_most_of_it(self):
        tables = [{"bbox": [0, 0, 100, 100], "cells": []}]
        blocks = [
            {"block_id": "a", "bbox": [0, 0, 30, 100]},
            {"block_id": "b", "bbox": [30, 0, 100, 100]},
        ]
        assert list(nt.assign_tables_to_blocks(tables, blocks)) == ["b"]

    def test_table_mostly_outside_blocks_is_dropped(self):
        tables = [{"bbox": [0, 0, 100, 100], "cells": []}]
        blocks = [{"block_id": "a", "bbox": [0, 0, 40, 100]}]
        assert nt.assign_tables_to_blocks(tables, blocks) == {}

    def test_skip_block_gets_nothing(self):
        tables = [{"bbox": [0, 0, 100, 100], "cells": []}]
        blocks = [{"block_id": "a", "bbox": [0, 0, 100, 100], "skip": True}]
        assert nt.assign_tables_to_blocks(tables, blocks) == {}


class TestSchema:
    def test_table_field_is_valid(self):
        item = {
            "layout_block_id": "p01_b01",
            "lines": [{"text": "甲"}],
            "tables": [
                {
                    "bbox": [0, 0, 10, 10],
                    "cells": [
                        {"row": 0, "col": 0, "rowspan": 1, "colspan": 2, "lines": [0]},
                        {"row": 1, "col": 0, "bbox": [0, 5, 5, 10], "lines": []},
                    ],
                }
            ],
        }
        assert _validate([item]) == []

    def test_result_without_tables_is_still_valid(self):
        assert _validate([{"layout_block_id": "p01_b01", "lines": [{"text": "甲"}]}]) == []

    def test_cell_cannot_carry_copied_text(self):
        """셀에 글을 복사해 넣는 형식은 받지 않는다 — 두 곳의 글이 어긋나는 길을 막는다."""
        item = {
            "lines": [{"text": "甲"}],
            "tables": [
                {"bbox": [0, 0, 1, 1], "cells": [{"row": 0, "col": 0, "lines": [0], "text": "甲"}]}
            ],
        }
        assert _validate([item])


class TestRescale:
    def test_table_and_cell_bbox_scale_with_lines(self):
        results = [
            {
                "layout_block_id": "b",
                "lines": [{"text": "甲", "bbox": [10, 10, 20, 20]}],
                "tables": [
                    {
                        "bbox": [10, 10, 110, 60],
                        "cells": [{"row": 0, "col": 0, "bbox": [10, 10, 60, 60], "lines": [0]}],
                    }
                ],
            }
        ]
        out = OcrPipeline._rescale_ocr_results(results, 2.0, 0.5)
        assert out[0]["lines"][0]["bbox"] == [20, 5, 40, 10]
        assert out[0]["tables"][0]["bbox"] == [20, 5, 220, 30]
        assert out[0]["tables"][0]["cells"][0]["bbox"] == [20, 5, 120, 30]
        assert out[0]["tables"][0]["cells"][0]["lines"] == [0]
        assert results[0]["tables"][0]["bbox"] == [10, 10, 110, 60]  # 원본은 그대로


# ── 엔진 연결 ──


class _FakeDeim:
    def detect(self, _img):
        return []


def _engine_with_page(lines: list[dict], page_xml: str) -> NdlocrEngine:
    """모델 없이 recognize_page를 돌리는 엔진 — 탐지·인식 단계를 정해 둔 행으로 바꾼다."""
    eng = NdlocrEngine()
    eng._available = True
    eng._deim = _FakeDeim()
    eng._init_models = lambda: None
    eng._process_page = lambda _img, _det, enable_tcy=False: (lines, page_xml)
    return eng


def _png(w: int = 200, h: int = 200) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.full((h, w, 3), 255, dtype=np.uint8)).save(buf, format="PNG")
    return buf.getvalue()


TABLE_XML = '<PAGE><BLOCK TYPE="表組" X="0" Y="100" WIDTH="200" HEIGHT="100"/></PAGE>'


class TestEngine:
    def _lines(self):
        return [
            {"text": "본문", "bbox": [10, 10, 190, 30], "order": 0},
            {"text": "셀가", "bbox": [10, 110, 90, 130], "order": 1},
            {"text": "셀나", "bbox": [110, 110, 190, 130], "order": 2},
        ]

    def test_cells_point_into_their_own_block(self, monkeypatch):
        """쪽 기준 번호(1, 2)가 표가 든 블록의 줄 번호(0, 1)로 바뀐다. 줄은 그대로다."""
        lines = self._lines()
        eng = _engine_with_page(lines, TABLE_XML)
        page_table = {
            "bbox": [0, 100, 200, 200],
            "cells": [
                {"row": 0, "col": 0, "rowspan": 1, "colspan": 1, "lines": [1]},
                {"row": 0, "col": 1, "rowspan": 1, "colspan": 1, "lines": [2, 0]},
            ],
        }
        monkeypatch.setattr(eng, "_infer_tables", lambda *_a: [page_table])
        blocks = [
            {"block_id": "top", "bbox": [0, 0, 200, 100]},
            {"block_id": "tbl", "bbox": [0, 100, 200, 200]},
        ]
        out = {r["layout_block_id"]: r for r in eng.recognize_page(_png(), blocks)}

        assert [ln["text"] for ln in out["top"]["lines"]] == ["본문"]
        assert "tables" not in out["top"]
        assert [ln["text"] for ln in out["tbl"]["lines"]] == ["셀가", "셀나"]
        cells = out["tbl"]["tables"][0]["cells"]
        # 쪽 번호 0(본문)은 다른 블록의 줄이라 셀에서 빠진다.
        assert [c["lines"] for c in cells] == [[0], [1]]
        assert [nt.cell_text(c, out["tbl"]["lines"]) for c in cells] == ["셀가", "셀나"]
        assert _validate(list(out.values())) == []

    def test_enable_table_false_skips_inference(self, monkeypatch):
        eng = _engine_with_page(self._lines(), TABLE_XML)

        def _boom(*_a):
            raise AssertionError("표 추정을 불렀다")

        monkeypatch.setattr(eng, "_infer_tables", _boom)
        out = eng.recognize_page(
            _png(), [{"block_id": "b", "bbox": [0, 0, 200, 200]}], enable_table=False
        )
        assert "tables" not in out[0]
        assert len(out[0]["lines"]) == 3

    def test_page_without_table_block_never_loads_model(self, monkeypatch):
        """表組 블록이 없는 쪽에서는 모델을 올리지도 받지도 않는다."""
        import ocr.ndlocr as pkg

        def _boom(**_kw):
            raise AssertionError("표 모델을 받으려 했다")

        monkeypatch.setattr(pkg, "ensure_table_model", _boom)
        eng = NdlocrEngine()
        page_xml = '<PAGE><BLOCK TYPE="本文"/></PAGE>'
        assert eng._infer_tables(np.zeros((10, 10, 3), np.uint8), self._lines(), page_xml) == []
        assert eng.get_info()["table_structure"] == {"available": None, "reason": None}

    def test_old_onnxruntime_keeps_text_and_says_why(self, monkeypatch):
        """표 모델을 못 올려도 쪽의 글은 그대로 나오고, 이유가 get_info에 남는다."""
        # 원본 모듈이 onnxruntime을 읽는다 — 없는 환경(CI 빠른 계층)에서는 건너뛴다.
        pytest.importorskip("onnxruntime")
        import ocr.ndlocr as pkg
        from ocr.ndlocr import tablecenternet as tcn

        monkeypatch.setattr(pkg, "ensure_table_model", lambda **_kw: Path("없는모델.onnx"))

        class _Broken:
            def __init__(self, *_a, **_kw):
                pass

            def load(self):
                raise RuntimeError("[ONNXRuntimeError] : 9 : NOT_IMPLEMENTED : DeformConv(19)")

        monkeypatch.setattr(tcn, "TableCenterNetRecognizer", _Broken)
        eng = _engine_with_page(self._lines(), TABLE_XML)
        out = eng.recognize_page(_png(), [{"block_id": "b", "bbox": [0, 0, 200, 200]}])

        assert len(out[0]["lines"]) == 3
        assert "tables" not in out[0]
        info = eng.get_info()["table_structure"]
        assert info["available"] is False
        assert "onnxruntime 1.25" in info["reason"]

    def test_failed_load_is_not_retried_every_page(self, monkeypatch):
        """한 번 못 올린 환경에서 쪽마다 다시 올려 보지 않는다(쪽마다 수 초를 버린다)."""
        import ocr.ndlocr as pkg

        calls = []

        def _fail(**_kw):
            calls.append(1)
            return None

        monkeypatch.setattr(pkg, "ensure_table_model", _fail)
        eng = NdlocrEngine()
        img = np.zeros((10, 10, 3), np.uint8)
        assert eng._infer_tables(img, self._lines(), TABLE_XML) == []
        assert eng._infer_tables(img, self._lines(), TABLE_XML) == []
        assert len(calls) == 1


@pytest.mark.parametrize("bad", [None, [], [1, 2, 3]])
def test_scale_table_leaves_malformed_bbox(bad):
    out = nt.scale_table({"bbox": bad, "cells": [{"row": 0, "col": 0, "lines": []}]}, 2, 2)
    assert out["bbox"] == bad

"""글자 상자 — 《가능한 한 글자 단위, 도저히 안 될 때만 줄 단위》(사용자 지시, 2026-12-01 재확인).

그 전: NDL 엔진 셋은 글자 상자가 비었고, PaddleOCR은 줄 상자를 글자 수로 똑같이 나눴고, 웹 판은 줄
상자만 넘겼다.
판정 차례: 엔진이 본 자리(웹 PaddleOCR CTC) > 먹 분포(글자 사이 틈) > 균등 분할 > 줄 단위.
로컬 `src/ocr/char_boxes.py`와 웹 `web/js/engine/charbox.js`가 같은 규칙이다 — 여기서 같은 그림으로
맞춰 본다.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from src.ocr import char_boxes as CB
from src.ocr.base import BaseOcrEngine, OcrBlockResult, OcrCharResult, OcrLineResult
from src.ocr.pipeline import OcrPipeline
from src.ocr.registry import OcrEngineRegistry

ROOT = Path(__file__).resolve().parent.parent
WEB_JS = ROOT / "web" / "js"

# 세로 줄(줄 상자 x 30~70, y 40~360) 안에 고르지 않은 글자 넷: 위아래 범위
BLOBS = [(50, 110), (130, 180), (210, 300), (320, 345)]
LINE_BOX = [30, 40, 70, 360]


def _blob_image(w=100, h=400, blobs=BLOBS):
    arr = np.full((h, w, 3), 255, dtype=np.uint8)
    for a, b in blobs:
        arr[a:b, 35:65, :] = 0
    return arr


def _node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    return node


def _js_line_boxes(tmp_path, arr, text, bbox):
    raw = tmp_path / "img.raw"
    raw.write_bytes(arr.tobytes())
    drv = tmp_path / "cb.mjs"
    drv.write_text(
        f'import * as CB from "{(WEB_JS / "engine" / "charbox.js").as_uri()}";\n'
        'import { readFileSync } from "node:fs";\n'
        f"const data = new Uint8Array(readFileSync({json.dumps(str(raw))}));\n"
        f"const img = {{ width: {arr.shape[1]}, height: {arr.shape[0]}, data }};\n"
        f"const line = {{ text: {json.dumps(text)}, bbox: {json.dumps(bbox)} }};\n"
        "console.log(JSON.stringify(CB.lineCharBoxes(line, img)));\n",
        encoding="utf-8",
    )
    r = subprocess.run(
        [_node(), str(drv)], capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_ink_cuts_fall_in_gaps_between_glyphs():
    """먹 분포: 고른 나눔(80px마다)이 아니라 글자 사이 빈 틈에서 자른다. 균등 분할이면 둘째 글자
    상자가
    첫 글자(50~110)의 아래를 먹고 셋째 글자(210~300)의 위를 놓쳤다."""
    boxes, method = CB.line_char_boxes("一二三四", LINE_BOX, _blob_image())
    assert method == "ink"
    tops = [b[1] for b in boxes] + [boxes[-1][3]]
    # 각 자름이 앞 글자 끝과 뒤 글자 시작 사이(빈 틈)에 있다
    for k in range(1, 4):
        assert BLOBS[k - 1][1] <= tops[k] <= BLOBS[k][0], (k, tops)
    assert tops[0] == 50 and tops[-1] == 345, tops  # 먹이 있는 구간으로 좁힌다


def test_web_and_local_char_boxes_agree(tmp_path):
    """같은 그림·같은 줄이면 웹 판(charbox.js)과 로컬(char_boxes.py)이 같은 상자를 낸다.
    한쪽만 고치면 깨진다."""
    arr = _blob_image()
    py_boxes, py_method = CB.line_char_boxes("一二三四", LINE_BOX, arr)
    js = _js_line_boxes(tmp_path, arr, "一二三四", LINE_BOX)
    assert js["method"] == py_method == "ink"
    assert js["boxes"] == py_boxes
    # 가로 줄도(글자 셋, 가운데가 넓은 꼴)
    h = np.full((60, 300, 3), 255, dtype=np.uint8)
    for a, b in [(20, 60), (80, 190), (210, 260)]:
        h[15:45, a:b, :] = 30
    hb = [10, 10, 290, 50]
    py_boxes, py_method = CB.line_char_boxes("가나다", hb, h)
    js = _js_line_boxes(tmp_path, h, "가나다", hb)
    assert js["method"] == py_method == "ink" and js["boxes"] == py_boxes


def test_no_contrast_falls_back_to_even_and_joined_chars_stay_line_only():
    """먹 대비가 없으면 균등 분할, 이체자 선택자가 든 줄은 글자를 나눌 수 없어 줄 단위로 둔다."""
    blank = np.full((400, 100, 3), 255, dtype=np.uint8)
    boxes, method = CB.line_char_boxes("一二", LINE_BOX, blank)
    assert method == "even" and boxes == [[30, 40, 70, 200], [30, 200, 70, 360]]
    assert CB.line_char_boxes("葛\U000e0100川", LINE_BOX, blank) is None


def test_fill_keeps_engine_boxes_replaces_estimates_and_keeps_confidence():
    """엔진이 본 상자는 그대로, 짐작값(PaddleOCR 균등 분할)은 먹 분포로 바꾼다.
    글자별 확신도는 잇는다."""
    arr = _blob_image()
    seen = [
        {"char": c, "bbox": [0, i, 1, i + 1], "confidence": 0.5} for i, c in enumerate("一二三四")
    ]
    results = [
        {"lines": [{"text": "一二三四", "bbox": LINE_BOX, "characters": [dict(c) for c in seen]}]}
    ]
    counts = CB.fill_char_boxes(results, arr)
    assert counts["engine"] == 1 and results[0]["lines"][0]["characters"] == seen
    counts = CB.fill_char_boxes(results, arr, replace_estimates=True)
    chars = results[0]["lines"][0]["characters"]
    assert counts["ink"] == 1 and chars[1]["bbox"][1] >= 110 and chars[1]["confidence"] == 0.5


class _PageNoCharBoxes(BaseOcrEngine):
    """쪽 단위 엔진(NDL 계열 흉내) — 줄 상자만 내고 글자 상자는 비운다."""

    engine_id = "page_nocb"
    display_name = "page"
    requires_network = False
    supports_page_level = True

    def is_available(self):
        return True

    def recognize(self, image_bytes, **kw):  # pragma: no cover - 쪽 경로만 쓴다
        raise NotImplementedError

    def recognize_page(self, page_image_bytes, blocks, progress_callback=None, **kwargs):
        return [
            {
                "layout_block_id": blocks[0]["block_id"],
                "lines": [
                    {
                        "text": "一二三四",
                        "bbox": LINE_BOX,
                        "characters": [{"char": c} for c in "一二三四"],
                    }
                ],
            }
        ]


def test_pipeline_saves_char_boxes_and_method_counts(tmp_path):
    """OCR 파이프라인이 저장하는 L2에 글자 상자가 들어가고,
    ocr_config.char_boxes에 방법별 줄 수가 남는다."""
    doc = tmp_path / "documents" / "doc001"
    (doc / "L1_source").mkdir(parents=True)
    Image.fromarray(_blob_image()).save(doc / "L1_source" / "vol1_page_001.png")
    (doc / "L3_layout").mkdir()
    (doc / "L3_layout" / "vol1_page_001.json").write_text(
        json.dumps(
            {
                "part_id": "vol1",
                "page_number": 1,
                "blocks": [
                    {"block_id": "p01_b01", "bbox": [0, 0, 1, 1], "reading_order": 1, "skip": False}
                ],
            }
        ),
        encoding="utf-8",
    )
    reg = OcrEngineRegistry()
    reg.register(_PageNoCharBoxes())
    OcrPipeline(reg, str(tmp_path)).run_page("doc001", "vol1", 1, engine_id="page_nocb")
    l2 = json.loads((doc / "L2_ocr" / "vol1_page_001.json").read_text(encoding="utf-8"))
    chars = l2["ocr_results"][0]["lines"][0]["characters"]
    assert all(c["bbox"] for c in chars), chars
    assert BLOBS[0][1] <= chars[1]["bbox"][1] <= BLOBS[1][0]
    assert l2["ocr_config"]["char_boxes"]["ink"] == 1


def test_paddle_engine_declares_its_char_boxes_are_estimates():
    """PaddleOCR 엔진의 글자 상자는 줄 상자 균등 분할이라
    파이프라인이 먹 분포로 다시 정해야 한다."""
    from src.ocr.paddleocr_engine import PaddleOcrEngine

    assert PaddleOcrEngine.char_boxes_estimated is True
    assert BaseOcrEngine.char_boxes_estimated is False
    _ = (OcrBlockResult, OcrCharResult, OcrLineResult)  # 같은 모양을 쓰는 기본 클래스 — import 확인


def _node_json(tmp_path, body: str):
    drv = tmp_path / "web_cb.mjs"
    eng = (WEB_JS / "engine").as_uri()
    drv.write_text(
        f'import * as CB from "{eng}/charbox.js";\n'
        f'import * as Pd from "{eng}/paddle.js";\n'
        f'import * as X from "{WEB_JS.as_uri()}/local-export.js";\n{body}\n',
        encoding="utf-8",
    )
    r = subprocess.run(
        [_node(), str(drv)], capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_web_paddle_ctc_positions_become_char_boxes(tmp_path):
    """웹 PaddleOCR: CTC 탐욕 풀이가 글자마다 시점을 남기고, 그 자리로 글자 상자를 정한다(방법 ctc).
    시점 8칸 폭, 글 폭 240px에서 글자 셋이 2~3·10·20~22 시점에 나오면 자름은 시점 사이 가운데다."""
    out = _node_json(
        tmp_path,
        """
const T = 30, C = 4, dict = ["가", "나", "다"];
const probs = new Float32Array(T * C);
for (let t = 0; t < T; t++) probs[t * C] = 1; // 기본은 blank
const put = (t, c) => { probs[t * C] = 0; probs[t * C + c] = 1; };
put(2, 1); put(3, 1); put(10, 2); put(20, 3); put(21, 3); put(22, 3);
const r = Pd.ctcDecode(probs, T, C, dict);
const cuts = CB.ctcCuts(r.spans, 8, 240);
const line = { text: r.text, bbox: [0, 0, 240, 40], ctc: cuts };
console.log(JSON.stringify({ text: r.text, spans: r.spans, got: CB.lineCharBoxes(line, null) }));
""",
    )
    assert out["text"] == "가나다" and out["spans"] == [[2, 3], [10, 10], [20, 22]]
    assert out["got"]["method"] == "ctc"
    xs = [b[0] for b in out["got"]["boxes"]]
    assert xs == [0, 56, 124], xs  # (4·8+10·8)/2=56, (11·8+20·8)/2=124


def test_web_export_carries_char_boxes_and_method_counts(tmp_path):
    """웹 판 내보내기(L2)가 글자 상자와 방법별 줄 수(ocr_config.char_boxes)를 싣는다 —
    전에는 글자 상자가 언제나 null이었다."""
    out = _node_json(
        tmp_path,
        """
const it = { imgW: 400, imgH: 600, engine: { id: "koten", version: "1.4.3" }, lines: [
  { text: "天地", bbox: [0, 0, 40, 200], conf: [0.9, 0.8],
    cb: [[0, 0, 40, 90], [0, 90, 40, 200]], cbm: "ink" },
  { text: "玄", bbox: [50, 0, 90, 100] } ] };
console.log(JSON.stringify(X.ocrPageJson(it, "vol1", 1)));
""",
    )
    a, b = out["ocr_results"][0]["lines"]
    assert [c["bbox"] for c in a["characters"]] == [[0, 0, 40, 90], [0, 90, 40, 200]]
    assert [c["confidence"] for c in a["characters"]] == [0.9, 0.8]
    assert b["characters"] is None  # 상자도 확신도도 없으면 줄 단위
    assert out["ocr_config"]["char_boxes"] == {"ctc": 0, "ink": 1, "even": 0, "line_only": 1}

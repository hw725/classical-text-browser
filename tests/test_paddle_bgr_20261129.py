"""PaddleOCR에 넘기는 numpy 배열은 BGR이어야 한다 (2026-11-29, 웹 판 대조에서 발견).

PaddleOCR 3.x(PaddleX)는 numpy 배열을 cv2처럼 BGR로 읽는다. PIL로 연 RGB 배열을 그대로 넘기면
빨강·파랑이 뒤바뀐 그림을 읽는다 — 합성 한글 6쪽에서 글은 같았지만 줄 상자가 60개 중 5개 달랐다.
예외도 경고도 나지 않으므로 시험이 배열을 직접 본다.
"""

import io

import pytest

np = pytest.importorskip("numpy")
from PIL import Image  # noqa: E402

from src.ocr.paddleocr_engine import PaddleOcrEngine  # noqa: E402


class _FakeOcr:
    """predict에 들어온 배열만 받아 두는 가짜 PaddleOCR."""

    def __init__(self):
        self.seen = None

    def predict(self, arr):
        self.seen = arr
        return []


def _png(color, mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, (4, 3), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.parametrize(
    "mode,color,expected_bgr",
    [
        ("RGB", (255, 0, 0), [0, 0, 255]),  # 빨강 → BGR로 (0,0,255)
        ("RGB", (10, 20, 30), [30, 20, 10]),
        ("RGBA", (0, 0, 255, 128), [255, 0, 0]),  # 투명 포함 파랑 → 알파는 버리고 BGR
        ("L", 77, [77, 77, 77]),  # 흑백은 세 채널 같은 값
    ],
)
def test_predict_receives_bgr_array(monkeypatch, mode, color, expected_bgr):
    eng = PaddleOcrEngine()
    eng._worker_python = None  # 이 프로세스 안에서 도는 길(워커도 같은 함수를 부른다)
    fake = _FakeOcr()
    monkeypatch.setattr(eng, "_get_ocr", lambda lang=None: fake)

    eng.recognize(_png(color, mode), writing_direction="horizontal_ltr", language="korean")

    assert fake.seen is not None, "predict가 불리지 않았다"
    assert fake.seen.shape == (3, 4, 3)
    assert fake.seen[0, 0].tolist() == expected_bgr
    # 뒤집은 보기(음수 stride)를 그대로 넘기지 않는다 — 일부 전처리가 연속 배열을 가정한다
    assert fake.seen.flags["C_CONTIGUOUS"]

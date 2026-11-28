"""NDLOCR-Lite 엔진(2.0.0)의 변환 코드를 모델 없이 돌려 본다.

**왜 이 파일이 생겼나(2026-11-29).** 1.1.3 때 이 엔진은 탐지 결과에서 좌표와 신뢰도 다섯 값만
`ndl_parser`에 넘기고 있었다. 탐지기가 행마다 주는 《예측 글자 수 등급》이 거기서 버려져
모든 행이 100자 모델로 갔다 — 30·50자 모델은 올려 두기만 하고 한 번도 부르지 않았다.
예외도 경고도 없었고, 엔진의 변환 코드를 도는 시험이 없어 2.0.0으로 올리며 원본과 맞춰 보기
전까지 드러나지 않았다. 古典籍 엔진의 `test_ocr_kotenocr_contract.py`와 같은 결로, 탐지기와
인식기 자리에 가짜를 꽂아 **모델 고르는 규칙**을 잰다.

재는 것: 등급 → 모델 배정, 넘침(25자·45자)에서 큰 모델로 다시 읽기, 98자 이상 가로 행 반 자르기,
읽기 순서(문서 순서), 縦中横 옵션이 켜졌을 때만 래퍼를 쓰는가, 모델 판 고정.
재지 않는 것: 인식 품질(실제 이미지로 1쪽 — 2026-11-29에 원본 2.0.0 직접 실행과 표본 4장
220행이 글자까지 같음을 확인했다).
"""

from __future__ import annotations

import numpy as np

from ocr.ndlocr_engine import NdlocrEngine, _RecogLine


def _classes() -> dict:
    """클래스 이름표는 저장소에 실린 설정에서 읽는다(손으로 베끼면 원본이 바꿀 때 시험만 남는다)."""
    from pathlib import Path

    from yaml import safe_load

    import ocr.ndlocr as pkg

    cfg = Path(pkg.__file__).parent / "config" / "ndl.yaml"
    return safe_load(cfg.read_text(encoding="utf-8"))["names"]


class _FakeDeim:
    classes = _classes()


class _FakeRec:
    """인식기 자리 — 어느 모델이 어떤 폭의 크롭을 받았는지 적고, 정해 둔 길이의 글을 돌려준다."""

    def __init__(self, name: str, length: int = 5) -> None:
        self.name = name
        self.length = length
        self.widths: list[int] = []

    def read(self, img) -> str:
        self.widths.append(int(img.shape[1]))
        return self.name[0] * self.length


def _engine(len30: int = 5, len50: int = 5, len100: int = 5) -> NdlocrEngine:
    eng = NdlocrEngine()
    eng._deim = _FakeDeim()
    eng._parseq30 = _FakeRec("a", len30)
    eng._parseq50 = _FakeRec("b", len50)
    eng._parseq100 = _FakeRec("c", len100)
    return eng


def _line(idx: int, grade: float, w: int = 200, h: int = 20) -> _RecogLine:
    return _RecogLine(np.zeros((h, w, 3), dtype=np.uint8), idx, grade)


class TestCascade:
    def test_grade_picks_model(self):
        """등급 3 → 30자 모델, 등급 2 → 50자 모델, 그 밖 → 100자 모델."""
        eng = _engine()
        out = eng._cascade_recognize([_line(0, 3), _line(1, 2), _line(2, 1), _line(3, 100.0)])
        assert out == ["aaaaa", "bbbbb", "ccccc", "ccccc"]
        assert len(eng._parseq30.widths) == 1
        assert len(eng._parseq50.widths) == 1
        assert len(eng._parseq100.widths) == 2

    def test_overflow_goes_to_bigger_model(self):
        """30자 모델의 답이 25자 이상이면 50자로, 그 답이 45자 이상이면 100자 모델로 다시 읽는다."""
        eng = _engine(len30=25, len50=45, len100=60)
        out = eng._cascade_recognize([_line(0, 3)])
        assert out == ["c" * 60]
        calls = [len(r.widths) for r in (eng._parseq30, eng._parseq50, eng._parseq100)]
        assert calls == [1, 1, 1]

    def test_just_under_limit_stays(self):
        eng = _engine(len30=24)
        assert eng._cascade_recognize([_line(0, 3)]) == ["a" * 24]
        assert eng._parseq50.widths == []

    def test_long_horizontal_line_is_split(self):
        """100자 모델의 답이 98자 이상인 **가로** 행은 반으로 잘라 따로 읽어 잇는다."""
        eng = _engine(len100=98)
        out = eng._cascade_recognize([_line(0, 1, w=400, h=20)])
        assert out == ["c" * 196]
        assert eng._parseq100.widths == [400, 200, 200]

    def test_long_vertical_line_is_not_split(self):
        eng = _engine(len100=98)
        out = eng._cascade_recognize([_line(0, 1, w=20, h=400)])
        assert out == ["c" * 98]
        assert eng._parseq100.widths == [20]

    def test_result_keeps_line_order(self):
        """모델별로 흩어 읽어도 결과는 행 번호 순서다."""
        eng = _engine()
        out = eng._cascade_recognize([_line(0, 1), _line(1, 3), _line(2, 2), _line(3, 3)])
        assert out == ["ccccc", "aaaaa", "bbbbb", "aaaaa"]


def _det(box, cls=1, grade=3.0, conf=0.9) -> dict:
    return {
        "box": box,
        "confidence": conf,
        "class_index": cls,
        "pred_char_count": grade,
        "pred_markdown_style": 0,
    }


class TestProcessDetections:
    def test_grade_reaches_cascade(self):
        """탐지기가 준 등급이 XML을 거쳐 캐스케이드까지 간다 — 1.1.3 때 여기서 끊겨 있었다."""
        eng = _engine()
        img = np.full((600, 800, 3), 255, dtype=np.uint8)
        dets = [
            _det([700, 50, 740, 500], grade=3.0),
            _det([600, 50, 640, 500], grade=2.0),
            _det([500, 50, 540, 500], grade=1.0),
        ]
        lines = eng._process_detections(img, dets)
        assert len(lines) == 3
        assert sorted(x["text"][0] for x in lines) == ["a", "b", "c"]
        assert len(eng._parseq30.widths) == 1 and len(eng._parseq50.widths) == 1

    def test_order_is_document_order(self):
        """order는 0부터 이어지는 문서 순서이고, 세로쓰기는 오른쪽 열이 먼저다."""
        eng = _engine()
        img = np.full((600, 800, 3), 255, dtype=np.uint8)
        dets = [_det([100, 50, 140, 500]), _det([700, 50, 740, 500]), _det([400, 50, 440, 500])]
        lines = eng._process_detections(img, dets)
        assert [x["order"] for x in lines] == [0, 1, 2]
        assert [x["bbox"][0] for x in lines] == [700, 400, 100]

    def test_no_detection_returns_empty(self):
        eng = _engine()
        assert eng._process_detections(np.zeros((100, 100, 3), dtype=np.uint8), []) == []


class TestTcyOption:
    def test_off_by_default_uses_plain_recognizers(self):
        eng = _engine()
        assert eng._recognizers() == (eng._parseq30, eng._parseq50, eng._parseq100)
        assert eng._tcy is None

    def test_on_wraps_each_recognizer_once(self):
        from ocr.ndlocr.tcy_wrapper import TateChuYokoWrapper

        eng = _engine()
        first = eng._recognizers(enable_tcy=True)
        assert all(isinstance(r, TateChuYokoWrapper) for r in first)
        assert eng._recognizers(enable_tcy=True) is first

    def test_wrapper_passes_horizontal_line_through(self):
        """縦中横 래퍼는 세로 행에서만 일한다 — 가로 행은 안쪽 인식기 답 그대로다."""
        eng = _engine()
        out = eng._cascade_recognize([_line(0, 3, w=200, h=20)], enable_tcy=True)
        assert out == ["aaaaa"]


class TestModelPin:
    def test_models_are_v2_set_with_hashes(self):
        import ocr.ndlocr as pkg

        assert pkg.MODEL_VERSION == "2.0.0"
        assert all("261124" in name for name in pkg.MODELS)
        assert sum(1 for name in pkg.MODELS if name.startswith("parseq-ndl-24x")) == 3
        for name, (sha, size) in {**pkg.MODELS, **pkg.TABLE_MODELS}.items():
            assert len(sha) == 64 and int(sha, 16) >= 0, name
            assert size > 20_000_000, name

    def test_old_version_file_with_same_name_is_not_accepted(self, tmp_path, monkeypatch):
        """같은 이름의 옛 판 파일(크기가 다르다)은 《있다》로 치지 않는다 — 古典籍 PARSeq."""
        import ocr.ndlkotenocr as koten

        monkeypatch.setenv("NDLKOTENOCR_MODEL_PATH", str(tmp_path))
        for name in koten.MODELS:
            (tmp_path / name).write_bytes(b"old")
        assert koten.models_available() is False
        assert koten.ensure_models(auto_download=False) is None


class TestModelFetch:
    def test_wrong_hash_is_rejected_and_part_removed(self, tmp_path):
        """받은 파일의 해시가 다르면 제자리에 놓지 않고 임시 파일도 남기지 않는다."""
        from ocr import model_fetch

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def raise_for_status(self):
                pass

            def iter_bytes(self, chunk_size=0):
                yield b"not the model"

        class _Httpx:
            calls: list[str] = []

            @classmethod
            def stream(cls, method, url, **kw):
                cls.calls.append(url)
                return _Resp()

        target = tmp_path / "m.onnx"
        ok = model_fetch._download_one(_Httpx, target, "m.onnx", "0" * 64, ["http://a/", "http://b/"])
        assert ok is False
        assert _Httpx.calls == ["http://a/m.onnx", "http://b/m.onnx"]
        assert list(tmp_path.iterdir()) == []

    def test_right_hash_is_placed(self, tmp_path):
        import hashlib

        from ocr import model_fetch

        data = b"model bytes"

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def raise_for_status(self):
                pass

            def iter_bytes(self, chunk_size=0):
                yield data

        class _Httpx:
            @staticmethod
            def stream(method, url, **kw):
                return _Resp()

        target = tmp_path / "m.onnx"
        sha = hashlib.sha256(data).hexdigest()
        assert model_fetch._download_one(_Httpx, target, "m.onnx", sha, ["http://a/"]) is True
        assert target.read_bytes() == data
        assert model_fetch.models_ok(tmp_path, {"m.onnx": (sha, len(data))})

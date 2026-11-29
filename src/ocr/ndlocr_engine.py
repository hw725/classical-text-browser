"""NDLOCR-Lite OCR 엔진.

일본 국립국회도서관(NDL)의 ndlocr-lite를 래핑한 오프라인 OCR 엔진.
DEIM(레이아웃/행 탐지) + PARSeq(문자 인식) + XY-Cut(읽기순서)로 구성.

지원 언어: 한문(CJK 한자), 일본어.
한글은 학습 데이터에 포함되지 않아 인식 불가.
국한문(한자+한글 혼용) 문헌에서는 한글 부분이 깨진다.

원본: https://github.com/ndl-lab/ndlocr-lite (태그 2.0.0)
라이선스: CC BY 4.0 (National Diet Library, Japan). 레이아웃 모델은 DINOv3 License도 따른다.

2.0.0에서 달라진 것(이 파일이 따라간 것):
  - 인식 모델 셋이 24px 입력 세대로 바뀌었다(손글씨 인식 개선). 글자 사전은 그대로다.
  - 탐지 결과에 《예측 글자 수 등급》이 실려 온다 — 그것으로 30·50·100자 모델을 고른다.
    (1.1.3 때 이 파일은 그 값을 버리고 있어 모든 행이 100자 모델로 갔다. 아래 _process_detections.)
  - 100자 모델의 답이 98자 이상인 가로 행은 반으로 잘라 다시 읽는다.
  - 縦中横(세로쓰기 안의 가로 숫자·영문) 보정은 옵션이다(enable_tcy, 기본 꺼짐 — 원본 CLI와 같다).

의존성 (선택 설치):
  uv sync --extra ndlocr
  → onnxruntime, networkx, ordered-set, tqdm
"""

from __future__ import annotations

import io
import logging
import xml.etree.ElementTree as ET
from typing import Callable, Optional

import numpy as np
from PIL import Image

from .base import (
    BaseOcrEngine,
    OcrBlockResult,
    OcrCharResult,
    OcrEngineUnavailableError,
    OcrLineResult,
)
from .line_block_match import match_lines_to_blocks

logger = logging.getLogger(__name__)


# ── ndlocr 카테고리 → 우리 block_type 매핑 ─────────────────────
# ndlocr DEIM 모델이 탐지하는 17개 클래스를
# 이 프로젝트의 block_type (resources/block_types.json)으로 매핑.
NDLOCR_TO_BLOCK_TYPE = {
    0: "main_text",  # text_block (본문 블록 컨테이너)
    1: "main_text",  # line_main (본문 행)
    2: "annotation",  # line_caption (캡션 행)
    3: "unknown",  # line_ad (광고 — 고전적에서 드묾)
    4: "annotation",  # line_note (割注, 쌍행주)
    5: "marginal_note",  # line_note_tochu (頭注, 두주)
    6: "illustration",  # block_fig (도판)
    7: "unknown",  # block_ad (광고 블록)
    8: "page_title",  # block_pillar (柱, 판심제)
    9: "page_number",  # block_folio (ノンブル, 장차)
    10: "unknown",  # block_rubi (루비)
    11: "illustration",  # block_chart (도표)
    12: "unknown",  # block_eqn (수식)
    13: "unknown",  # block_cfm (확인필요)
    14: "unknown",  # block_eng (영문 블록)
    15: "illustration",  # block_table (표)
    16: "main_text",  # line_title (제목 행)
}

# LINE 유형의 class_index 집합 (행 단위로 PARSeq 인식 대상)
_LINE_CLASS_INDICES = {1, 2, 3, 4, 5, 16}


class _RecogLine:
    """인식 대상 행 하나 — 크롭 이미지·행 번호·탐지기가 준 예측 글자 수 등급."""

    def __init__(self, npimg, idx, pred_char_cnt, pred_str=""):
        self.npimg = npimg
        self.idx = idx
        self.pred_char_cnt = pred_char_cnt
        self.pred_str = pred_str

    def __lt__(self, other):
        return self.idx < other.idx


class NdlocrEngine(BaseOcrEngine):
    """NDLOCR-Lite 기반 오프라인 OCR 엔진.

    특징:
      - ONNX Runtime 기반 → Python 3.10+ 호환 (3.13 포함)
      - PaddleOCR 대안: PaddlePaddle 의존성 없이 오프라인 OCR 가능
      - 페이지 단위 인식 지원 (supports_page_level=True)
      - 레이아웃 탐지 기능 내장 (17개 클래스)

    제한:
      - 한문(CJK 한자)/일본어만 지원. 한글 인식 불가.
      - 모델 파일(약 150MB)이 필요. 첫 사용 시 자동 다운로드.
    """

    engine_id = "ndlocr"
    display_name = "NDLOCR-Lite 2.0.0 (근현대 인쇄물·손글씨·오프라인)"
    requires_network = False
    supports_page_level = True
    supports_layout_detection = True

    def __init__(self):
        """엔진 초기화. 모델은 첫 사용 시 lazy 로드."""
        self._deim = None  # DEIM 레이아웃 탐지기
        self._parseq30 = None  # PARSeq 30자 이하 모델
        self._parseq50 = None  # PARSeq 50자 이하 모델
        self._parseq100 = None  # PARSeq 100자 이하 (기본) 모델
        self._tcy = None  # 縦中横 보정을 씌운 인식기 셋 (enable_tcy일 때 처음 만든다)
        self._table = None  # 표 구조 인식기 (쪽에 표가 처음 나올 때 만든다)
        self._table_unavailable: Optional[str] = None  # 표 구조를 못 쓰는 이유(한 번 정해지면 유지)
        self._available: Optional[bool] = None
        self._unavailable_reason: Optional[str] = None

    # ── 공개 인터페이스 ──────────────────────────────────────

    def is_available(self) -> bool:
        """onnxruntime 설치 + ONNX 모델 파일 존재 여부를 확인한다.

        결과를 캐시하여 반복 호출 비용을 줄인다.
        """
        if self._available is not None:
            return self._available

        # 1) onnxruntime 설치 확인
        try:
            import onnxruntime  # noqa: F401
        except ImportError:
            self._available = False
            self._unavailable_reason = (
                "onnxruntime이 설치되지 않았습니다. 설치: uv sync --extra ndlocr"
            )
            logger.info(f"NDLOCR-Lite 사용 불가: {self._unavailable_reason}")
            return False

        # 2) 모델 파일 확인
        from .ndlocr import models_available

        if not models_available():
            # 모델은 없지만 런타임은 있으므로 "사용 가능"으로 표시.
            # 실제 OCR 호출 시 ensure_models()로 자동 다운로드 시도.
            self._available = True
            self._unavailable_reason = None
            logger.info(
                "NDLOCR-Lite: onnxruntime 설치됨. "
                "모델 파일 미감지 — 첫 OCR 실행 시 자동 다운로드됩니다."
            )
            return True

        self._available = True
        self._unavailable_reason = None
        return True

    def recognize(
        self,
        image_bytes: bytes,
        writing_direction: str = "vertical_rtl",
        language: str = "classical_chinese",
        **kwargs,
    ) -> OcrBlockResult:
        """단일 블록(크롭 이미지)에서 텍스트를 인식한다.

        DEIM으로 블록 내 행을 탐지한 뒤 PARSeq로 각 행을 인식.
        블록 이미지에서는 DEIM 정확도가 다소 떨어질 수 있다.
        가능하면 recognize_page()를 사용하는 것을 권장.
        """
        if not self.is_available():
            raise OcrEngineUnavailableError(self._unavailable_reason or "NDLOCR-Lite 사용 불가")

        self._init_models()

        # 이미지 로드
        pil_image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        np_image = np.array(pil_image)

        # DEIM으로 행 탐지
        detections = self._deim.detect(np_image)

        # LINE 유형만 필터링
        line_dets = [d for d in detections if d["class_index"] in _LINE_CLASS_INDICES]

        if not line_dets:
            # 행이 탐지되지 않으면 이미지 전체를 단일 행으로 간주
            return self._recognize_single_line(np_image)

        # ndl_parser → XML → reading_order로 처리
        lines_with_text = self._process_detections(
            np_image, detections, enable_tcy=bool(kwargs.get("enable_tcy"))
        )

        # OcrBlockResult 구성
        ocr_lines = []
        for line_info in lines_with_text:
            chars = [OcrCharResult(char=ch) for ch in line_info["text"]]
            ocr_lines.append(
                OcrLineResult(
                    text=line_info["text"],
                    bbox=line_info.get("bbox"),
                    characters=chars,
                )
            )

        return OcrBlockResult(
            lines=ocr_lines,
            engine_id=self.engine_id,
            language=language,
            writing_direction=writing_direction,
        )

    def recognize_page(
        self,
        page_image_bytes: bytes,
        blocks: list[dict],
        progress_callback: Optional[Callable] = None,
        **kwargs,
    ) -> list[dict]:
        """페이지 전체를 한 번에 인식한다 (권장 경로).

        처리 흐름:
          1. DEIM으로 전체 페이지에서 LINE 탐지
          2. ndl_parser로 XML 구성
          3. XY-Cut으로 읽기 순서 결정
          4. PARSeq 캐스케이드로 각 LINE 인식
          5. 인식된 LINE을 L3 block의 bbox와 공간적으로 매칭
          6. 블록별로 그룹화된 결과 반환

        입력:
          page_image_bytes: 전체 페이지 이미지 (PNG 바이트)
          blocks: L3 레이아웃의 블록 목록
          progress_callback: 진행 상황 콜백

        출력:
          ocr_page.schema.json 호환 딕셔너리 목록.
          각 항목: {"layout_block_id": "p01_b01", "lines": [...]}
        """
        if not self.is_available():
            raise OcrEngineUnavailableError(self._unavailable_reason or "NDLOCR-Lite 사용 불가")

        self._init_models()

        # 1. 이미지 로드
        pil_image = Image.open(io.BytesIO(page_image_bytes)).convert("RGB")
        np_image = np.array(pil_image)

        # 진행 콜백: 시작
        processable = [b for b in blocks if not b.get("skip", False)]
        total = len(processable)

        if progress_callback:
            progress_callback(
                {
                    "current": 0,
                    "total": total,
                    "block_id": "",
                    "status": "detecting_lines",
                }
            )

        # 2. DEIM + ndl_parser + XY-Cut + PARSeq
        lines_with_text, page_xml = self._process_page(
            np_image, self._deim.detect(np_image), enable_tcy=bool(kwargs.get("enable_tcy"))
        )

        # 표 구조(D-151): 쪽에 表組 블록이 있을 때만 돈다. 끄려면 enable_table=False.
        tables_by_block: dict[str, list[dict]] = {}
        if kwargs.get("enable_table", True) and lines_with_text:
            tables = self._infer_tables(np_image, lines_with_text, page_xml)
            if tables:
                from .ndlocr_table import assign_tables_to_blocks

                tables_by_block = assign_tables_to_blocks(tables, blocks)

        if progress_callback:
            progress_callback(
                {
                    "current": 0,
                    "total": total,
                    "block_id": "",
                    "status": "matching_blocks",
                }
            )

        # 3. LINE → L3 block 매칭
        block_results = self._match_lines_to_blocks(lines_with_text, blocks)

        # 4. 결과 구성
        # 표의 셀은 줄을 번호로 가리킨다(D-151). 쪽 기준 번호를 블록 기준으로 바꾸려고
        # 행 객체 → 쪽 번호를 적어 둔다(match_lines_to_blocks는 같은 객체를 돌려준다).
        page_index = {id(line): i for i, line in enumerate(lines_with_text)}
        results = []
        for idx, block in enumerate(blocks):
            block_id = block.get("block_id", "unknown")
            skip = block.get("skip", False)

            if skip:
                continue

            matched_lines = block_results.get(block_id, [])

            # OcrLineResult → dict 변환
            line_dicts = []
            for line_info in matched_lines:
                chars = [OcrCharResult(char=ch).to_dict() for ch in line_info["text"]]
                line_dict = {"text": line_info["text"]}
                if line_info.get("bbox"):
                    line_dict["bbox"] = [round(v, 2) for v in line_info["bbox"]]
                if chars:
                    line_dict["characters"] = chars
                line_dicts.append(line_dict)

            result_item = {
                "layout_block_id": block_id,
                "lines": line_dicts,
            }
            if tables_by_block.get(block_id):
                from .ndlocr_table import localize_table

                page_to_local = {
                    page_index[id(line_info)]: local
                    for local, line_info in enumerate(matched_lines)
                    if id(line_info) in page_index
                }
                result_item["tables"] = [
                    localize_table(t, page_to_local) for t in tables_by_block[block_id]
                ]
            results.append(result_item)

            if progress_callback:
                progress_callback(
                    {
                        "current": idx + 1,
                        "total": total,
                        "block_id": block_id,
                        "status": "processing",
                    }
                )

        logger.info(
            f"NDLOCR 페이지 인식 완료: {len(lines_with_text)}행 탐지 → {len(results)}블록에 매칭"
        )
        return results

    def detect_layout(
        self,
        page_image_bytes: bytes,
        page_number: int = 1,
        conf_threshold: float = 0.0,
    ) -> list[dict]:
        """레이아웃만 탐지한다 (OCR 없이).

        DEIM이 탐지한 영역을 우리 block_type으로 매핑하여 반환.

        입력:
          page_image_bytes: 전체 페이지 이미지 (PNG/JPEG 바이트)
          page_number: 페이지 번호 (block_id 생성에 사용)
          conf_threshold: 신뢰도 임계값 (0이면 DEIM 기본값 사용, >0이면 후필터링)

        출력: L3 layout blocks 호환 딕셔너리 목록.
        """
        if not self.is_available():
            raise OcrEngineUnavailableError(self._unavailable_reason or "NDLOCR-Lite 사용 불가")

        self._init_models()

        pil_image = Image.open(io.BytesIO(page_image_bytes)).convert("RGB")
        np_image = np.array(pil_image)

        detections = self._deim.detect(np_image)

        layout_blocks = []
        block_idx = 0

        for det in detections:
            class_index = det["class_index"]
            # LINE 유형은 레이아웃 블록으로 변환하지 않음 (행은 블록 내부)
            if class_index in _LINE_CLASS_INDICES:
                continue

            # conf_threshold > 0이면 후필터링 적용
            det_conf = float(det.get("confidence", 0))
            if conf_threshold > 0 and det_conf < conf_threshold:
                continue

            x1, y1, x2, y2 = det["box"]
            block_type = NDLOCR_TO_BLOCK_TYPE.get(class_index, "unknown")

            layout_blocks.append(
                {
                    "block_id": f"p{page_number:02d}_b{block_idx + 1:02d}",
                    "block_type": block_type,
                    "bbox": [int(x1), int(y1), int(x2), int(y2)],
                    "reading_order": block_idx,
                    "writing_direction": "vertical_rtl",
                    "confidence": det_conf,
                    "skip": block_type in ("illustration", "page_number"),
                }
            )
            block_idx += 1

        return layout_blocks

    def get_info(self) -> dict:
        """엔진 정보 + 지원 언어 경고를 포함한 딕셔너리."""
        info = super().get_info()
        info["supported_languages"] = ["classical_chinese", "japanese"]
        info["language_warning"] = "한문(漢文)·일본어만 인식 가능합니다. 한글은 인식할 수 없습니다."
        # 어떤 원본의 어떤 모델인지 화면에서 확인할 수 있게 적는다.
        from .ort_device import ort_device

        info["device"] = ort_device()
        info["model_source"] = (
            "ndl-lab/ndlocr-lite 2.0.0 — DEIMv2-s 800 (레이아웃) + "
            "PARSeq-tiny 24px ×3 (30/50/100자 캐스케이드)"
        )
        # 표 구조는 onnxruntime 1.25 이상에서만 돈다(DeformConv). 아직 써 보지 않았으면 None.
        tried = self._table is not None or bool(self._table_unavailable)
        info["table_structure"] = {
            "available": (self._table is not None) if tried else None,
            "reason": self._table_unavailable,
        }
        if self._unavailable_reason:
            info["unavailable_reason"] = self._unavailable_reason
        return info

    # ── 내부 헬퍼 ────────────────────────────────────────────

    def _init_models(self) -> None:
        """DEIM + PARSeq 모델을 lazy 로드한다.

        모델 파일이 없으면 자동 다운로드를 시도한다.
        """
        if self._deim is not None:
            return

        from .ndlocr import (
            DEIM_MODEL,
            PARSEQ30_MODEL,
            PARSEQ50_MODEL,
            PARSEQ100_MODEL,
            ensure_models,
            get_config_dir,
        )

        model_dir = ensure_models(auto_download=True)
        if model_dir is None:
            raise OcrEngineUnavailableError(
                "NDLOCR-Lite 모델 파일을 찾을 수 없고, 다운로드에도 실패했습니다. "
                "수동 다운로드: https://github.com/ndl-lab/ndlocr-lite/tree/2.0.0/src/model"
            )

        config_dir = get_config_dir()

        logger.info("NDLOCR-Lite 모델 로딩 중...")

        from yaml import safe_load

        from .ndlocr.deim import DEIM
        from .ndlocr.parseq import PARSEQ
        from .ort_device import ort_device

        # DEIM 레이아웃 탐지기
        device = ort_device()  # GPU판 onnxruntime이면 cuda (2026-09-10)
        self._deim = DEIM(
            model_path=str(model_dir / DEIM_MODEL),
            class_mapping_path=str(config_dir / "ndl.yaml"),
            score_threshold=0.2,
            conf_threshold=0.25,
            iou_threshold=0.2,
            device=device,
        )

        # PARSeq 문자 인식기 (3개 모델 — 캐스케이드)
        char_config = config_dir / "NDLmoji.yaml"
        with open(char_config, encoding="utf-8") as f:
            charobj = safe_load(f)
        charlist = list(charobj["model"]["charset_train"])

        self._parseq30 = PARSEQ(
            model_path=str(model_dir / PARSEQ30_MODEL),
            charlist=charlist,
            device=device,
        )
        self._parseq50 = PARSEQ(
            model_path=str(model_dir / PARSEQ50_MODEL),
            charlist=charlist,
            device=device,
        )
        self._parseq100 = PARSEQ(
            model_path=str(model_dir / PARSEQ100_MODEL),
            charlist=charlist,
            device=device,
        )

        logger.info("NDLOCR-Lite 모델 로딩 완료")

    def _recognizers(self, enable_tcy: bool = False) -> tuple:
        """캐스케이드에 쓸 인식기 셋(30·50·100자)을 돌려준다.

        enable_tcy면 縦中横 보정 래퍼를 씌운 셋이다. 래퍼는 세로 행(h>w)에서만 일하고
        가로 행은 안쪽 인식기에 그대로 넘긴다(원본 tcy_wrapper.py).

        왜 기본이 꺼짐인가: 縦中横는 근현대 일본어 조판의 것이다(세로 본문 속 「12」「No」).
        한문 고전적에는 없고, 켜면 좁은 세로 행마다 잉크 분할을 한 번 더 한다.
        """
        if not enable_tcy:
            return self._parseq30, self._parseq50, self._parseq100
        if self._tcy is None:
            from .ndlocr.tcy_wrapper import TateChuYokoWrapper

            self._tcy = (
                TateChuYokoWrapper(self._parseq30),
                TateChuYokoWrapper(self._parseq50),
                TateChuYokoWrapper(self._parseq100),
            )
        return self._tcy

    def _process_detections(
        self,
        np_image: np.ndarray,
        detections: list[dict],
        enable_tcy: bool = False,
    ) -> list[dict]:
        """탐지 결과 → 글이 든 LINE 목록. _process_page()에서 행만 돌려주는 짧은 길이다."""
        return self._process_page(np_image, detections, enable_tcy=enable_tcy)[0]

    def _infer_tables(
        self, np_image: np.ndarray, lines: list[dict], page_xml: str
    ) -> list[dict]:
        """쪽의 표 구조를 추정해 OcrTable 목록으로 돌려준다. 못 쓰는 환경이면 빈 목록.

        왜 조용히 빈 목록인가: 표 구조는 덧붙임이다. 표 모델을 못 올린다고 쪽의 글자 인식까지
        실패로 만들면 안 된다. 대신 이유를 get_info()의 table_structure.reason에 남겨
        화면이 《이 환경에서는 표 구조를 쓸 수 없다》고 말할 수 있게 한다.
        """
        if self._table_unavailable:
            return []
        # 表組 블록이 없는 쪽에서는 모델을 올리지도 받지도 않는다(대부분의 쪽이 그렇다).
        if "表組" not in page_xml:
            return []
        try:
            if self._table is None:
                from .ndlocr import ensure_table_model

                model_path = ensure_table_model(auto_download=True)
                if model_path is None:
                    raise RuntimeError("표 구조 모델을 받지 못했습니다. 네트워크를 확인하세요.")
                # 원본 모듈은 맨 위에서 onnxruntime을 읽는다 — 모델이 있을 때만 읽는다.
                from .ndlocr.tablecenternet import TableCenterNetRecognizer
                from .ort_device import ort_device

                self._table = TableCenterNetRecognizer(
                    model_path, device=ort_device()
                ).load()
        except Exception as e:  # noqa: BLE001 — 옛 onnxruntime(DeformConv 없음)·내려받기 실패
            self._table = None
            msg = str(e)
            if "DeformConv" in msg or "NOT_IMPLEMENTED" in msg:
                msg = (
                    "이 환경의 onnxruntime이 표 구조 모델의 DeformConv 연산을 실행하지 못합니다. "
                    "onnxruntime 1.25 이상이 필요합니다(파이썬 3.11 이상)."
                )
            self._table_unavailable = msg
            logger.warning("NDLOCR 표 구조 추정을 쓸 수 없습니다: %s", msg)
            return []
        try:
            from .ndlocr_table import tables_from_page

            return tables_from_page(np_image, lines, page_xml, self._table)
        except Exception as e:  # noqa: BLE001 — 표 하나 때문에 쪽 인식을 버리지 않는다
            logger.warning("NDLOCR 표 구조 추정 실패(이 쪽은 표 없이 저장): %s", e)
            return []

    def _process_page(
        self,
        np_image: np.ndarray,
        detections: list[dict],
        enable_tcy: bool = False,
    ) -> tuple[list[dict], str]:
        """DEIM 탐지 결과를 처리하여 (글이 든 LINE 목록, 쪽 XML)을 반환한다.

        쪽 XML은 읽기 순서까지 매긴 <PAGE> 요소다 — 표 구조 추정이 여기서 表組 블록을 찾는다.

        원본 ocr.py의 _run_ocr_on_image_array()를 따른다:
          1. ndl_parser로 탐지 결과 → XML 문자열 구성
          2. XY-Cut으로 읽기 순서 결정
          3. 각 LINE을 이미지에서 크롭
          4. PARSeq 캐스케이드로 각 LINE 인식

        출력: ([{"text": "인식결과", "bbox": [x,y,x2,y2], "order": 0}, ...], page_xml)
        """
        from .ndlocr.ndl_parser import convert_to_xml_string3
        from .ndlocr.reading_order.xy_cut.eval import eval_xml

        img_h, img_w = np_image.shape[:2]
        classeslist = list(self._deim.classes.values())

        # ndl_parser가 기대하는 형식으로 변환
        resultobj = [dict(), dict()]
        resultobj[0][0] = []
        for i in range(17):
            resultobj[1][i] = []

        for det in detections:
            xmin, ymin, xmax, ymax = det["box"]
            conf = det["confidence"]
            if det["class_index"] == 0:
                resultobj[0][0].append([xmin, ymin, xmax, ymax])
            # ★ 일곱 값을 넘긴다: 좌표 넷·신뢰도·예측 글자 수 등급·마크다운 양식.
            #   여섯째 값이 없으면 ndl_parser가 PRED_CHAR_CNT를 100으로 적고, 그러면 모든 행이
            #   100자 모델로 간다(캐스케이드가 죽는다). 1.1.3 때 이 자리가 다섯 값이었다.
            resultobj[1][det["class_index"]].append(
                [
                    xmin,
                    ymin,
                    xmax,
                    ymax,
                    conf,
                    det.get("pred_char_count", 100.0),
                    det.get("pred_markdown_style", 0),
                ]
            )

        # XML 구성 (원본과 같이 & 를 먼저 바꾼다 — 클래스 이름에 들어 있으면 파싱이 죽는다)
        xmlstr = convert_to_xml_string3(img_w, img_h, "page.jpg", classeslist, resultobj)
        xmlstr = xmlstr.replace("&", "&amp;")
        xmlstr = "<OCRDATASET>" + xmlstr + "</OCRDATASET>"

        root = ET.fromstring(xmlstr)

        # XY-Cut 읽기 순서 결정
        eval_xml(root, logger=None)

        alllineobj = []
        for idx, lineobj in enumerate(root.findall(".//LINE")):
            xmin = int(lineobj.get("X"))
            ymin = int(lineobj.get("Y"))
            line_w = int(lineobj.get("WIDTH"))
            line_h = int(lineobj.get("HEIGHT"))
            try:
                pred_char_cnt = float(lineobj.get("PRED_CHAR_CNT", "100"))
            except (ValueError, TypeError):
                pred_char_cnt = 100.0

            # 이미지에서 행 크롭
            lineimg = np_image[ymin : ymin + line_h, xmin : xmin + line_w, :]
            alllineobj.append(_RecogLine(lineimg, idx, pred_char_cnt))

        # 행 클래스가 하나도 없는데 탐지는 있는 쪽(원본의 폴백): 탐지 상자를 그대로 행으로 읽는다.
        if not alllineobj and detections:
            page = root.find("PAGE")
            for idx, det in enumerate(detections):
                xmin, ymin, xmax, ymax = (int(v) for v in det["box"])
                line_w, line_h = xmax - xmin, ymax - ymin
                if line_w <= 0 or line_h <= 0 or page is None:
                    continue
                line_elem = ET.SubElement(page, "LINE")
                line_elem.set("TYPE", "本文")
                line_elem.set("X", str(xmin))
                line_elem.set("Y", str(ymin))
                line_elem.set("WIDTH", str(line_w))
                line_elem.set("HEIGHT", str(line_h))
                pred_char_cnt = float(det.get("pred_char_count", 100.0))
                lineimg = np_image[ymin:ymax, xmin:xmax, :]
                alllineobj.append(_RecogLine(lineimg, len(alllineobj), pred_char_cnt))

        page_elem = root.find("PAGE")
        page_xml = ET.tostring(page_elem, encoding="unicode") if page_elem is not None else ""

        if not alllineobj:
            return [], page_xml

        # PARSeq 캐스케이드 인식
        resultlinesall = self._cascade_recognize(alllineobj, enable_tcy=enable_tcy)

        # 결과 구성
        lines_with_text = []
        for idx, lineobj in enumerate(root.findall(".//LINE")):
            if idx >= len(resultlinesall):
                break
            xmin = int(lineobj.get("X"))
            ymin = int(lineobj.get("Y"))
            line_w = int(lineobj.get("WIDTH"))
            line_h = int(lineobj.get("HEIGHT"))
            text = resultlinesall[idx]

            lines_with_text.append(
                {
                    "text": text,
                    "bbox": [xmin, ymin, xmin + line_w, ymin + line_h],
                    # 읽기 순서 = XML **문서 순서**다(원본 ocr.py도 findall 순서 그대로 잇는다).
                    # eval_xml이 요소를 읽는 차례로 다시 놓는다. ORDER 속성은 블록 안에서의
                    # 번호라, 그것으로 쪽 전체를 정렬하면 블록 밖 행(표 숫자 등)과 본문 단락의
                    # 앞뒤가 바뀐다 — 표가 있는 표본 쪽에서 본문 13행이 표 뒤로 밀렸다
                    # (2026-11-29 실측, D-150).
                    "order": idx,
                }
            )

        return lines_with_text, page_xml

    def _cascade_recognize(self, alllineobj: list, enable_tcy: bool = False) -> list[str]:
        """PARSeq 캐스케이드 인식 — 원본 ocr.py의 process_cascade()와 같은 규칙.

        탐지기가 행마다 준 《예측 글자 수 등급》으로 모델을 고른다:
          - 등급 3: 30자 모델 먼저. 답이 25자 이상이면 50자 모델로 다시
          - 등급 2: 50자 모델 먼저. 답이 45자 이상이면 100자 모델로 다시
          - 그 외: 100자 모델. 답이 98자 이상이고 가로 행이면 반으로 잘라 따로 읽어 잇는다
            (100자 모델의 출력 길이 한계에 걸린 긴 가로 행)

        왜 이렇게 하는가:
          짧은 행에 긴 입력용 모델을 쓰면 글자가 가로로 눌려 오인식이 는다.
          작은 모델부터 읽고, 답이 그 모델의 한계에 닿으면 큰 모델로 다시 읽는다.

        세 모델은 서로 독립이라 원본처럼 스레드 풀로 함께 돌린다(onnxruntime 세션의 run은
        스레드에 안전하다). 결과는 행 번호(idx) 순서로 돌려준다.
        """
        from concurrent.futures import ThreadPoolExecutor

        rec30, rec50, rec100 = self._recognizers(enable_tcy)

        list30, list50, list100 = [], [], []
        for obj in alllineobj:
            if obj.pred_char_cnt == 3:
                list30.append(obj)
            elif obj.pred_char_cnt == 2:
                list50.append(obj)
            else:
                list100.append(obj)

        done: list = []
        with ThreadPoolExecutor(thread_name_prefix="ndlocr-rec") as executor:
            jobs30 = [(o, executor.submit(rec30.read, o.npimg)) for o in list30]
            jobs50 = [(o, executor.submit(rec50.read, o.npimg)) for o in list50]
            jobs100 = [(o, executor.submit(rec100.read, o.npimg)) for o in list100]

            for obj, future in jobs30:
                text = future.result() or ""
                if len(text) >= 25:
                    jobs50.append((obj, executor.submit(rec50.read, obj.npimg)))
                else:
                    obj.pred_str = text
                    done.append(obj)

            for obj, future in jobs50:
                text = future.result() or ""
                if len(text) >= 45:
                    jobs100.append((obj, executor.submit(rec100.read, obj.npimg)))
                else:
                    obj.pred_str = text
                    done.append(obj)

            halves: list = []  # (원래 행, 왼쪽 절반 future, 오른쪽 절반 future)
            for obj, future in jobs100:
                text = future.result() or ""
                obj.pred_str = text
                h, w = obj.npimg.shape[:2]
                if len(text) >= 98 and h < w:
                    mid = w // 2
                    halves.append(
                        (
                            obj,
                            executor.submit(rec100.read, obj.npimg[:, :mid, :]),
                            executor.submit(rec100.read, obj.npimg[:, mid:, :]),
                        )
                    )
                else:
                    done.append(obj)

            for obj, left, right in halves:
                obj.pred_str = (left.result() or "") + (right.result() or "")
                done.append(obj)

        # 원래 인덱스 순서로 정렬
        done.sort(key=lambda o: o.idx)
        return [o.pred_str for o in done]

    def _recognize_single_line(self, np_image: np.ndarray) -> OcrBlockResult:
        """이미지 전체를 단일 행으로 간주하여 인식한다.

        DEIM이 행을 탐지하지 못한 경우의 폴백.
        """
        text = self._parseq100.read(np_image) or ""
        chars = [OcrCharResult(char=ch) for ch in text]
        line = OcrLineResult(text=text, characters=chars)
        return OcrBlockResult(
            lines=[line] if text else [],
            engine_id=self.engine_id,
        )

    def _match_lines_to_blocks(
        self,
        lines: list[dict],
        blocks: list[dict],
    ) -> dict[str, list[dict]]:
        """탐지된 LINE을 L3 block에 배정한다 — ocr.line_block_match 공용 규칙(D-086).

        블록 밖의 행은 버린다(가장 가까운 블록에 주지 않는다). 그래서 파이프라인이
        블록 커버리지와 무관하게 언제나 쪽 전체에 탐지를 돌릴 수 있다.
        """
        return match_lines_to_blocks(lines, blocks)

    @staticmethod
    def _calc_overlap(bbox1: list, bbox2: list) -> float:
        """두 bbox의 겹침 비율 (intersection / bbox1 면적)."""
        x1 = max(bbox1[0], bbox2[0])
        y1 = max(bbox1[1], bbox2[1])
        x2 = min(bbox1[2], bbox2[2])
        y2 = min(bbox1[3], bbox2[3])

        if x2 <= x1 or y2 <= y1:
            return 0.0

        intersection = (x2 - x1) * (y2 - y1)
        area1 = max((bbox1[2] - bbox1[0]) * (bbox1[3] - bbox1[1]), 1)
        return intersection / area1

    @staticmethod
    def _distance_to_bbox(cx: float, cy: float, bbox: list) -> float:
        """점 (cx, cy)에서 bbox까지의 최소 거리."""
        bx1, by1, bx2, by2 = bbox
        # bbox 내부이면 거리 0
        dx = max(bx1 - cx, 0, cx - bx2)
        dy = max(by1 - cy, 0, cy - by2)
        return (dx * dx + dy * dy) ** 0.5

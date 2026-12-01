"""OCR 파이프라인.

L3 레이아웃 → 이미지 크롭 → OCR 엔진 → L2 결과 저장.
모든 OCR 실행은 이 파이프라인을 통해야 한다.

사용법:
    from src.ocr import OcrPipeline, OcrEngineRegistry

    registry = OcrEngineRegistry()
    registry.auto_register()

    pipeline = OcrPipeline(registry, library_root="/path/to/library")
    result = pipeline.run_page(doc_id="doc001", part_id="vol1", page_number=1)
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from core.safe_path import check_part_id as _safe_part
from core.safe_path import check_repo_id as _safe_repo

from .base import OcrBlockResult, OcrEngineError
from .char_boxes import fill_char_boxes
from .image_utils import (
    DEFAULT_RENDER_SCALE,
    crop_block,
    get_page_image_path,
    load_page_image,
    load_page_image_from_pdf,
    preprocess_for_ocr,
    resolve_part_pdf,
)
from .ocr_prompt import load_document_guidance
from .registry import OcrEngineRegistry

logger = logging.getLogger(__name__)


def _add_counts(into: dict, counts: dict) -> None:
    """글자 상자 방법별 줄 수를 더한다(into를 제자리에서)."""
    for k, v in (counts or {}).items():
        into[k] = into.get(k, 0) + v


@dataclass
class OcrPageResult:
    """한 페이지의 OCR 결과.

    파이프라인의 최종 출력.
    ocr_page.schema.json 형식으로 저장된다.
    """

    doc_id: str
    part_id: str
    page_number: int
    ocr_results: list[dict] = field(default_factory=list)
    engine_id: str = ""
    total_blocks: int = 0
    processed_blocks: int = 0
    skipped_blocks: int = 0
    elapsed_sec: float = 0.0
    errors: list[str] = field(default_factory=list)
    # 글자 상자를 어떻게 정했는지 줄 수(ocr/char_boxes.py) — 저장할 때 ocr_config.char_boxes로
    # 적는다
    char_boxes: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """ocr_page.schema.json 호환 딕셔너리.

        스키마 필수 필드: part_id, page_number, ocr_results
        스키마 옵션 필드: ocr_engine, ocr_config
        """
        return {
            "part_id": self.part_id,
            "page_number": self.page_number,
            "ocr_engine": self.engine_id or None,
            "ocr_config": None,
            "ocr_results": self.ocr_results,
        }

    def to_summary(self) -> dict:
        """API 응답용 요약 (스키마 외 메타데이터 포함)."""
        return {
            "status": "completed" if not self.errors else "partial",
            "engine": self.engine_id,
            "total_blocks": self.total_blocks,
            "processed_blocks": self.processed_blocks,
            "skipped_blocks": self.skipped_blocks,
            "elapsed_sec": round(self.elapsed_sec, 2),
            "ocr_results": self.ocr_results,
            "errors": self.errors,
        }


@dataclass
class PreparedPage:
    """OCR 직전까지 준비된 쪽 — 레이아웃·블록(좌표 보정됨)·이미지. run_page와 교정 패스가 공유."""

    layout: Optional[dict] = None
    blocks: list = field(default_factory=list)
    page_image: object = None  # PIL.Image.Image
    total_blocks: int = 0
    error: Optional[str] = None


class OcrPipeline:
    """OCR 파이프라인.

    주요 메서드:
      run_page(): 페이지의 모든 블록을 OCR
      run_block(): 단일 블록만 OCR (재실행용)
    """

    def __init__(
        self,
        registry: OcrEngineRegistry,
        library_root: str,
    ):
        """파이프라인 초기화.

        입력:
          registry: OCR 엔진 레지스트리 (auto_register() 호출 완료 상태)
          library_root: 서고 루트 경로
        """
        self.registry = registry
        self.library_root = library_root

    def prepare_page(
        self,
        doc_id: str,
        part_id: str,
        page_number: int,
        block_ids: Optional[list[str]] = None,
    ) -> "PreparedPage":
        """레이아웃·이미지를 읽고 bbox를 실제 이미지 좌표로 맞춘다 (OCR 직전 상태).

        입력: doc_id, part_id, page_number, block_ids(None이면 전체).
        출력: PreparedPage — layout·blocks(reading_order 정렬, 스케일 보정됨)·page_image.
              실패하면 error 문자열만 채워진다.

        왜 run_page에서 떼어 냈는가 (D-082):
            LLM 교정 패스는 같은 블록 이미지를 잘라 《다시 읽되 L2에 저장하지 않는다》.
            레이아웃 로드·이미지 로드·좌표 보정은 OCR과 완전히 같은 절차라 두 곳에
            두면 한쪽만 고쳐지는 날이 온다(좌표 보정은 D-069류 사고의 단골 자리다).
        """
        # 2. L3 레이아웃 로드
        layout = self._load_layout(doc_id, part_id, page_number)
        if layout is None:
            return PreparedPage(error=f"L3 레이아웃을 찾을 수 없습니다: page {page_number}")
        # 회전이 바뀐 뒤의 옛 레이아웃은 크기만 맞춰 늘이면 엉뚱한 데를 자른다(D-123, Codex 지적).
        # 도장이 없는 옛 파일은 0으로 본다 — 회전을 저장한 적 없는 문헌은 그대로 돈다.
        from core.document import page_rotation

        current_rotation = page_rotation(
            Path(self.library_root) / "documents" / _safe_repo(doc_id), part_id, page_number
        )
        layout_rotation = int(layout.get("rotation") or 0)
        if layout_rotation != current_rotation:
            return PreparedPage(
                error=(
                    f"레이아웃이 다른 회전({layout_rotation}°)에서 만들어졌습니다 "
                    f"(지금 {current_rotation}°): page {page_number}\n"
                    "→ 해결: 레이아웃을 다시 잡거나(자동 감지·전면 블록) 지운 뒤 OCR하세요."
                )
            )

        blocks = layout.get("blocks", [])
        total_blocks = len(blocks)

        # block_ids 필터링
        if block_ids is not None:
            blocks = [b for b in blocks if b.get("block_id") in block_ids]

        # reading_order로 정렬
        blocks.sort(key=lambda b: b.get("reading_order", 999))

        # 3. 이미지 로드
        # 우선 개별 이미지 파일을 탐색하고, 없으면 PDF에서 추출한다.
        image_path = get_page_image_path(self.library_root, doc_id, part_id, page_number)
        if image_path is not None:
            # 이미지 파일도 권의 회전을 따른다(D-123) — PDF 경로는 load_page_image_from_pdf가 돌린다
            from core.document import page_rotation
            from ocr.image_utils import rotate_page_image

            page_image = rotate_page_image(
                load_page_image(image_path),
                page_rotation(
                    Path(self.library_root) / "documents" / _safe_repo(doc_id), part_id, page_number
                ),
            )
        else:
            # PDF에서 페이지 추출 시도
            # part_id를 반드시 넘긴다 — 없으면 다권본에서 첫 권을 읽는다.
            page_image = load_page_image_from_pdf(
                self.library_root, doc_id, page_number, part_id=part_id
            )
            if page_image is None:
                return PreparedPage(
                    error=(
                        f"L1 이미지를 찾을 수 없습니다: page {page_number} "
                        f"(L1_source에 이미지 파일도 PDF도 없음)"
                    )
                )

        # 4-a. 좌표계 보정: L3 레이아웃의 image_width/height와 실제 이미지 크기가
        #       다를 수 있다. (예: GUI에서 PDF.js 1x 뷰포트 기준으로 저장했는데,
        #       OCR 파이프라인은 PyMuPDF 2x 스케일로 로드하는 경우)
        #       이 경우 bbox 좌표를 실제 이미지 크기에 맞게 스케일링한다.
        layout_w = layout.get("image_width", 0)
        layout_h = layout.get("image_height", 0)
        actual_w, actual_h = page_image.size

        # 방어 로직: image_width가 0이거나 누락된 경우,
        # PDF의 1x 뷰포트 크기로 추정한다.
        # 왜 필요한가: 프론트엔드는 PDF.js viewport(scale=1.0) 기준으로
        #   bbox를 저장하므로, image_width가 누락되면 스케일링이 건너뛰어져
        #   1x 좌표로 2x 이미지를 crop하게 되어 엉뚱한 영역이 잘린다.
        if (layout_w <= 0 or layout_h <= 0) and actual_w > 0:
            # PDF에서 1x 뷰포트 크기를 얻어 layout 크기로 사용
            pdf_vp_size = self._get_pdf_viewport_size(doc_id, page_number, part_id)
            if pdf_vp_size:
                layout_w, layout_h = pdf_vp_size
                logger.warning(
                    f"L3에 image_width 누락 — PDF 뷰포트로 추정: "
                    f"{layout_w}×{layout_h} (실제 이미지: {actual_w}×{actual_h})"
                )
            else:
                # PDF도 없으면 bbox 범위에서 추정 (최후 수단)
                max_x = max((b.get("bbox", [0, 0, 0, 0])[2] for b in blocks), default=0)
                max_y = max((b.get("bbox", [0, 0, 0, 0])[3] for b in blocks), default=0)
                if (max_x > 0 and max_x < actual_w * 0.8) or (max_y > 0 and max_y < actual_h * 0.8):
                    # bbox 최대값이 실제 이미지 크기의 80% 미만이면
                    # 스케일 불일치가 확실하므로 비율을 추정
                    # 가장 흔한 케이스: PDF 2x (viewport = actual / 2)
                    layout_w = actual_w // 2
                    layout_h = actual_h // 2
                    logger.warning(
                        f"L3에 image_width 누락, PDF 뷰포트도 없음 — "
                        f"bbox 범위에서 추정: {layout_w}×{layout_h}"
                    )

        if layout_w > 0 and layout_h > 0 and (layout_w != actual_w or layout_h != actual_h):
            scale_x = actual_w / layout_w
            scale_y = actual_h / layout_h
            logger.info(
                f"bbox 좌표 스케일링: L3 ({layout_w}×{layout_h}) → "
                f"실제 ({actual_w}×{actual_h}), scale=({scale_x:.2f}, {scale_y:.2f})"
            )
            for block in blocks:
                bbox = block.get("bbox")
                if bbox and len(bbox) == 4:
                    old_bbox = list(bbox)
                    block["bbox"] = [
                        round(bbox[0] * scale_x),
                        round(bbox[1] * scale_y),
                        round(bbox[2] * scale_x),
                        round(bbox[3] * scale_y),
                    ]
                    logger.debug(
                        f"  블록 {block.get('block_id', '?')}: {old_bbox} → {block['bbox']}"
                    )
        elif layout_w > 0 and layout_w == actual_w:
            logger.debug(f"bbox 스케일링 불필요: L3 = 실제 = {actual_w}×{actual_h}")

        return PreparedPage(
            layout=layout, blocks=blocks, page_image=page_image, total_blocks=total_blocks
        )

    def run_page(
        self,
        doc_id: str,
        part_id: str,
        page_number: int,
        engine_id: Optional[str] = None,
        block_ids: Optional[list[str]] = None,
        progress_callback: Optional[Callable[[dict], None]] = None,
        **engine_kwargs,
    ) -> OcrPageResult:
        """페이지의 블록들을 OCR 실행한다.

        입력:
          doc_id: 문서 ID
          part_id: 파트 ID
          page_number: 페이지 번호 (1-indexed)
          engine_id: OCR 엔진 (None이면 기본 엔진)
          block_ids: OCR할 블록 ID 목록 (None이면 전체)
          progress_callback: 블록 처리 진행 시 호출되는 콜백 (SSE 스트리밍용).
              호출 형식:
              callback({"current": 2, "total": 5, "block_id": "p01_b02", ...})
          **engine_kwargs: 엔진에 전달할 추가 인자 (force_provider, force_model 등)

        출력: OcrPageResult

        처리 순서:
          1. L3 layout_page.json 로드 → 블록 목록
          2. L1 이미지 로드
          3. 각 블록: 크롭 → OCR → 결과 수집
          4. 결과를 L2 JSON으로 저장
        """
        start_time = time.time()
        result = OcrPageResult(doc_id=doc_id, part_id=part_id, page_number=page_number)

        # 1. 엔진 확인
        engine = self.registry.get_engine(engine_id)
        result.engine_id = engine.engine_id

        # 2. 레이아웃·이미지 준비 (교정 패스와 공유하는 절차)
        prepared = self.prepare_page(doc_id, part_id, page_number, block_ids)
        if prepared.error:
            result.errors.append(prepared.error)
            return result
        blocks = prepared.blocks
        page_image = prepared.page_image
        result.total_blocks = prepared.total_blocks
        actual_w, actual_h = page_image.size

        # 문헌 지침을 한 번 만들어 모든 블록 호출에 싣는다 (D-081).
        # 서지(연대·판종·문자 체계)와 manifest.ocr_guidance 에서 조립한다.
        # 호출자가 이미 doc_guidance 를 줬으면 그것을 존중한다. 좌표 기반 엔진은
        # 이 인자를 무시한다.
        if "doc_guidance" not in engine_kwargs:
            doc_dir = Path(self.library_root) / "documents" / _safe_repo(doc_id)
            guidance = load_document_guidance(doc_dir)
            if guidance:
                engine_kwargs["doc_guidance"] = guidance

        # ── 페이지 단위 OCR 분기 (NDL 계열) — D-086 ───────────────
        # supports_page_level=True인 엔진은 **언제나** 쪽 전체에 행 탐지를 돌린다.
        # 예전에는 「블록이 쪽의 70% 이상을 덮고 전체 블록을 처리할 때만」이었고,
        # 그 밖(블록 몇 개만 그린 쪽, 한 블록만 다시 돌리기)은 블록 크롭을 엔진에
        # 넘겼다. 그런데 이 엔진들의 행 탐지기는 1280px 쪽 전체로 학습된 것이라
        # 좁은 크롭 위에서는 행을 못 찾고 폴백(블록 전체를 한 행으로)으로 떨어졌다.
        # 합성 세로쓰기 쪽 실측: 쪽 전체 CER 0.09 vs 열 크롭 0.45.
        # 커버리지 조건이 있던 이유(선택하지 않은 영역의 글자가 섞임)는 행 배정
        # 규칙에서 해결했다 — 블록 밖의 행은 버린다(line_block_match).
        # block_ids가 있으면 blocks는 이미 그 블록들로 좁혀져 있어(prepare_page)
        # 그 블록 안의 행만 남고, 저장은 기존 L2와 병합한다.
        use_page_level = bool(getattr(engine, "supports_page_level", False))
        if use_page_level:
            try:
                page_bytes = self._page_image_to_bytes(page_image)
                page_results = engine.recognize_page(
                    page_bytes,
                    blocks,
                    progress_callback=progress_callback,
                    **engine_kwargs,
                )
                result.ocr_results = page_results
                # 글자 상자 — 쪽 단위 엔진의 줄 bbox는 쪽 그림 좌표다(먹 분포 > 균등 분할)
                _add_counts(
                    result.char_boxes,
                    fill_char_boxes(
                        page_results, page_image, getattr(engine, "char_boxes_estimated", False)
                    ),
                )
                result.processed_blocks = len(page_results)
                result.elapsed_sec = time.time() - start_time

                self._save_ocr_result(
                    doc_id,
                    part_id,
                    page_number,
                    result,
                    merge_with_existing=(block_ids is not None),
                    image_size=page_image.size,
                )

                logger.info(
                    f"OCR 완료 (페이지 단위): {doc_id}/{part_id}/page_{page_number:03d} — "
                    f"{result.processed_blocks} 블록, {result.elapsed_sec:.1f}초"
                )
                return result
            except NotImplementedError:
                # recognize_page() 미구현 → 아래 블록별 경로로 폴백
                logger.info(f"{engine.engine_id}: 페이지 단위 미지원, 블록별로 전환")
            except Exception as e:
                # 페이지 단위 실패 → 블록별 경로로 폴백 (기존 기능 보호)
                logger.warning(f"페이지 단위 OCR 실패, 블록별로 전환: {e}")
        # ── 페이지 단위 분기 끝 ────────────────────────────────

        # 4. 블록별 OCR (기존 경로 — 수정하지 않음)
        # processable_blocks: skip이 아닌 실제 처리 대상 블록 수
        processable_blocks = [b for b in blocks if not b.get("skip", False)]
        total_processable = len(processable_blocks)

        for proc_idx, block in enumerate(blocks):
            block_id = block.get("block_id", "unknown")
            skip = block.get("skip", False)

            if skip:
                result.skipped_blocks += 1
                logger.debug(f"블록 건너뜀 (skip=true): {block_id}")
                continue

            # 진행률 콜백: 처리 시작 알림
            current_num = result.processed_blocks + len(result.errors) + 1
            if progress_callback:
                progress_callback(
                    {
                        "current": current_num,
                        "total": total_processable,
                        "block_id": block_id,
                        "status": "processing",
                    }
                )

            try:
                ocr_dict = self._process_block(
                    engine, page_image, block, char_box_counts=result.char_boxes, **engine_kwargs
                )
                ocr_dict["layout_block_id"] = block_id
                result.ocr_results.append(ocr_dict)
                result.processed_blocks += 1
            except OcrEngineError as e:
                error_msg = f"블록 {block_id} OCR 실패: {e}"
                result.errors.append(error_msg)
                logger.warning(error_msg)

        result.elapsed_sec = time.time() - start_time

        # 5. L2 JSON 저장
        self._save_ocr_result(
            doc_id,
            part_id,
            page_number,
            result,
            merge_with_existing=(block_ids is not None),
            image_size=page_image.size,
        )

        logger.info(
            f"OCR 완료: {doc_id}/{part_id}/page_{page_number:03d} — "
            f"{result.processed_blocks}/{result.total_blocks} 블록, "
            f"{result.elapsed_sec:.1f}초"
        )

        return result

    def run_block(
        self,
        doc_id: str,
        part_id: str,
        page_number: int,
        block_id: str,
        engine_id: Optional[str] = None,
        **engine_kwargs,
    ) -> OcrPageResult:
        """단일 블록만 OCR 실행 (재실행용).

        기존 L2 결과에서 해당 블록만 업데이트한다.
        engine_kwargs는 run_page()를 통해 엔진의 recognize()에 전달된다.
        """
        return self.run_page(
            doc_id,
            part_id,
            page_number,
            engine_id=engine_id,
            block_ids=[block_id],
            **engine_kwargs,
        )

    def _get_pdf_viewport_size(
        self,
        doc_id: str,
        page_number: int,
        part_id: Optional[str] = None,
    ) -> Optional[tuple[int, int]]:
        """PDF의 1x 뷰포트 크기를 반환한다.

        왜 필요한가:
            프론트엔드는 PDF.js viewport(scale=1.0) 기준으로 bbox를 저장한다.
            L3에 image_width가 누락된 경우, PDF의 1x 뷰포트 크기를 알면
            올바른 스케일 비율을 계산할 수 있다.
            PyMuPDF의 page.rect가 PDF.js viewport(scale=1.0)과 동일한 크기다.
            (PDF.js의 userUnit=1, PyMuPDF의 기본 단위 = 72 DPI = 1x)

        왜 part_id가 필요한가: 권마다 종이 크기가 다를 수 있다. 엉뚱한 권의
        크기로 배율을 잡으면 crop 영역이 통째로 어긋난다.

        반환: (width, height) 정수 튜플, PDF가 없으면 None
        """
        doc_path = Path(self.library_root) / "documents" / _safe_repo(doc_id)
        pdf_path = resolve_part_pdf(doc_path, part_id)
        if pdf_path is None or not pdf_path.exists():
            return None

        try:
            import fitz
        except ImportError:
            return None

        # with를 쓰는 이유: 예외 경로에서도 파일 핸들이 닫힌다(Windows 잠금 방지).
        try:
            with fitz.open(str(pdf_path)) as doc:
                page_idx = page_number - 1
                if page_idx < 0 or page_idx >= len(doc):
                    return None
                rect = doc[page_idx].rect
                return (round(rect.width), round(rect.height))
        except Exception:
            return None

    def recognize_block(self, engine, page_image, block: dict, **engine_kwargs) -> dict:
        """블록 하나를 잘라 인식만 하고 **저장하지 않는다.** 교정 패스(D-082)용.

        입력: engine, prepare_page()가 돌려준 page_image와 block, 엔진 kwargs.
        출력: OcrBlockResult.to_dict() (layout_block_id 포함).
        """
        ocr_dict = self._process_block(engine, page_image, block, **engine_kwargs)
        ocr_dict["layout_block_id"] = block.get("block_id", "unknown")
        # 교정 패스도 확정본(정자)과 대조하므로 같은 정자화를 거친다(D-138). 이 경로는 L2 에 바로
        # 저장하지 않아 기록을 남길 자리가 없다 — 바꾼 글자는 교정 화면의 대조에서 드러난다.
        from .script_normalize import applies, normalize_block

        if applies(getattr(engine, "engine_id", None)):
            normalize_block(ocr_dict)
        return ocr_dict

    def _process_block(
        self,
        engine,
        page_image,
        block: dict,
        char_box_counts: Optional[dict] = None,
        **engine_kwargs,
    ) -> dict:
        """단일 블록을 OCR 처리한다.

        입력: 엔진, 페이지 이미지, 블록 정보(L3), char_box_counts(글자 상자 방법별 줄 수를 더해 갈
        dict, 없어도 된다)
        출력: OCR 결과 딕셔너리 (ocr_page.schema.json 형식) — 줄마다 글자 상자를 채워서

        engine_kwargs는 엔진의 recognize()에 그대로 전달된다.
        LlmOcrEngine의 경우 force_provider, force_model 등을 받을 수 있다.
        """
        bbox = block.get("bbox")
        if not bbox or len(bbox) != 4:
            raise OcrEngineError(f"유효하지 않은 bbox: {bbox}")

        # 이미지 크롭 (디버그: 이미지 크기 대비 bbox 비율 확인)
        img_w, img_h = page_image.size
        logger.debug(
            f"crop 블록 {block.get('block_id', '?')}: "
            f"bbox={bbox}, image={img_w}×{img_h}, "
            f"비율=({bbox[2] / img_w:.2%}, {bbox[3] / img_h:.2%})"
        )
        cropped = crop_block(page_image, bbox)

        # 전처리
        writing_direction = block.get("writing_direction", "vertical_rtl")
        language = block.get("language", "classical_chinese")
        processed = preprocess_for_ocr(cropped, writing_direction=writing_direction)

        # 블록 종류를 엔진에 넘긴다 (D-081).
        #
        # 예전에는 여기서 block_type을 버렸다. 협주는 작은 글자 2행 병기라 읽기
        # 순서가 본문과 다른데, LLM 엔진은 그 사실을 이미지에서 스스로 알아내야
        # 했다. 레이아웃 분석은 이 어휘를 다 알고 있으니 정보가 없는 게 아니라
        # 전달되지 않은 것이었다. 좌표 기반 엔진은 이 인자를 무시한다(**kwargs).
        block_kwargs = dict(engine_kwargs)
        if block.get("block_type") and "block_type" not in block_kwargs:
            block_kwargs["block_type"] = block["block_type"]

        # OCR 실행
        ocr_result: OcrBlockResult = engine.recognize(
            processed,
            writing_direction=writing_direction,
            language=language,
            **block_kwargs,
        )

        out = ocr_result.to_dict()
        # 글자 상자 — 블록 경로의 줄 bbox는 엔진에 넘긴 전처리 그림(processed)의 좌표라 그 그림으로
        # 잰다
        try:
            from io import BytesIO

            from PIL import Image

            with Image.open(BytesIO(processed)) as im:
                counts = fill_char_boxes(
                    [out], im, getattr(engine, "char_boxes_estimated", False)
                )
        except Exception as e:  # 그림을 못 열면 균등 분할로라도(줄 단위보다는 낫다)
            logger.warning(f"글자 상자 먹 분포 실패 — 균등 분할로: {e}")
            counts = fill_char_boxes([out], None, getattr(engine, "char_boxes_estimated", False))
        if char_box_counts is not None:
            _add_counts(char_box_counts, counts)
        return out

    def _load_layout(
        self,
        doc_id: str,
        part_id: str,
        page_number: int,
    ) -> Optional[dict]:
        """L3 layout_page.json을 로드한다.

        실제 프로젝트 경로 규칙:
          {library_root}/documents/{doc_id}/L3_layout/{part_id}_page_{NNN}.json

        왜 이 경로인가:
          core/document.py의 _layout_file_path()와 동일한 컨벤션.
          다권본에서 part_id를 파일명에 포함해 고유하게 식별한다.
        """
        filename = f"{_safe_part(part_id)}_page_{page_number:03d}.json"
        layout_path = (
            Path(self.library_root)
            / "documents"
            / _safe_repo(doc_id)
            / "L3_layout"
            / filename
        )

        if not layout_path.exists():
            return None

        with open(layout_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save_ocr_result(
        self,
        doc_id: str,
        part_id: str,
        page_number: int,
        result: OcrPageResult,
        merge_with_existing: bool = False,
        image_size: Optional[tuple[int, int]] = None,
    ) -> str:
        """OCR 결과를 L2 JSON으로 저장한다.

        실제 프로젝트 경로 규칙:
          {library_root}/documents/{doc_id}/L2_ocr/{part_id}_page_{NNN}.json

        반환: 저장된 파일 경로
        """
        filename = f"{_safe_part(part_id)}_page_{page_number:03d}.json"
        l2_dir = Path(self.library_root) / "documents" / _safe_repo(doc_id) / "L2_ocr"
        l2_dir.mkdir(parents=True, exist_ok=True)

        output_path = l2_dir / filename

        # 엔진 인공물 신자체 → 정자(D-138).
        # 페이지 단위·블록별 두 경로가 모두 여기를 지나므로 한 곳에서 한다.
        # result.ocr_results 를 제자리에서 바꾸므로 호출자(API 응답)도 바뀐 글자를 본다.
        from .script_normalize import applies, normalize_block, summary

        script_records: dict[str, dict] = {}
        if applies(result.engine_id):
            # 이 문헌이 승인한 쌍(D-080 결정 3, 예: 為↔爲)이면 보류 글자도 바꾼다 — 문헌 안에서만
            from core.alignment import load_document_approvals

            approved = load_document_approvals(
                Path(self.library_root) / "documents" / _safe_repo(doc_id)
            ).is_variant
            for i, item in enumerate(result.ocr_results):
                bid = item.get("layout_block_id") or f"#{i}"
                script_records[bid] = normalize_block(item, approved)

        data = result.to_dict()
        # 좌표계 기록 (D-087): bbox는 이 크기의 이미지 픽셀이다. 예전에는 배율 2.0을
        # 전제로 기록하지 않았는데, 스캔 해상도에 맞춰 렌더하면서 쪽마다 달라졌다.
        if image_size:
            data["image_width"], data["image_height"] = int(image_size[0]), int(image_size[1])
        # 어느 회전의 이미지였는지도 적는다(D-123) — 작업이 시작할 때의 값이 아니라 저장 시점의
        # manifest를 읽지만, 회전 저장은 사람이 화면에서 하는 일이라 OCR 도중에 바뀌는 일은
        # 드물다. 바뀌었다면 화면이 《다시 OCR》을 요구한다
        from core.document import page_rotation

        data["rotation"] = page_rotation(
            Path(self.library_root) / "documents" / _safe_repo(doc_id), part_id, page_number
        )

        if merge_with_existing and output_path.exists():
            with open(output_path, "r", encoding="utf-8") as f:
                existing_data = json.load(f)

            existing_results = existing_data.get("ocr_results", [])
            # 회전이 다른 옛 결과는 환산으로 못 맞춘다(90°는 축이 바뀐다) — 섞지 않고 버린다(D-123)
            if int(existing_data.get("rotation") or 0) != data["rotation"]:
                logger.info(
                    f"기존 L2는 다른 회전({existing_data.get('rotation') or 0}°)의 것 — "
                    f"섞지 않고 새 결과만 남긴다: page {page_number}"
                )
                existing_results = []
            # 옛 결과가 다른 크기의 이미지 위에서 만들어졸 수 있다(예: 배율 2.0 시절).
            # 그대로 섞으면 한 파일 안에 두 좌표계가 공존한다. 새 크기로 환산한다.
            if image_size and existing_results:
                old_size = self._existing_image_size(existing_data, doc_id, part_id, page_number)
                if old_size and tuple(old_size) != (int(image_size[0]), int(image_size[1])):
                    sx = image_size[0] / old_size[0]
                    sy = image_size[1] / old_size[1]
                    existing_results = self._rescale_ocr_results(existing_results, sx, sy)
                    logger.info(
                        f"기존 L2 좌표 환산: {old_size[0]}×{old_size[1]} → "
                        f"{image_size[0]}×{image_size[1]}"
                    )
            incoming_results = data.get("ocr_results", [])

            incoming_by_id = {
                item.get("layout_block_id"): item
                for item in incoming_results
                if item.get("layout_block_id")
            }
            incoming_by_id_all = set(incoming_by_id)

            merged_results = []
            for old_item in existing_results:
                block_id = old_item.get("layout_block_id")
                if block_id in incoming_by_id:
                    merged_results.append(incoming_by_id.pop(block_id))
                else:
                    merged_results.append(old_item)

            merged_ids = {
                m.get("layout_block_id") for m in merged_results if m.get("layout_block_id")
            }
            for new_item in incoming_results:
                block_id = new_item.get("layout_block_id")
                if block_id and block_id not in merged_ids:
                    merged_results.append(new_item)
                    merged_ids.add(block_id)

            data["ocr_results"] = merged_results

            # 다시 인식하지 않은 블록의 정자화 기록은 이어받는다
            # (다시 인식한 블록은 새 기록으로 갈아 끼운다)
            old_cfg = existing_data.get("ocr_config") or {}
            old_blocks = (old_cfg.get("script_normalize") or {}).get("blocks") or {}
            kept_ids = {m.get("layout_block_id") for m in merged_results} - set(incoming_by_id_all)
            for bid, rec in old_blocks.items():
                if bid in kept_ids and bid not in script_records:
                    script_records[bid] = rec

        # 글자 상자를 어떻게 정했는지(engine: 엔진이 본 자리, ink: 먹 분포, even: 균등 분할,
        # line_only: 줄 단위만).
        # 다시 인식한 블록만 센다 — 병합으로 남은 옛 블록은 이 수에 없다.
        if result.char_boxes:
            data["ocr_config"] = {
                **(data.get("ocr_config") or {}),
                "char_boxes": dict(result.char_boxes),
            }

        if any(r["changed"] or r["ambiguous"] for r in script_records.values()):
            data["ocr_config"] = {
                **(data.get("ocr_config") or {}),
                "script_normalize": summary(script_records),
            }

        # 원자적 저장(D-069) — open("w")는 먼저 0바이트로 자른다. L2 OCR 결과가 빈 파일로
        # 남으면 그 쪽은 OCR을 다시 돌려야 한다. 함수 안 import는 ocr → core 의존을 늦게 맺으려고.
        from core.document import write_json_atomic

        write_json_atomic(Path(output_path), data)

        logger.info(f"L2 OCR 결과 저장: {output_path}")
        return str(output_path)

    def _existing_image_size(
        self, existing_data: dict, doc_id: str, part_id: str, page_number: int
    ) -> Optional[tuple[int, int]]:
        """기존 L2가 어떤 크기의 이미지 좌표인지 알아낸다.

        기록이 있으면 그것. 없으면(D-087 이전 파일) PDF 원본은 배율 2.0으로 렌더했으므로
        뷰포트×2.0. 이미지 파일 원본은 렌더가 없으니 크기가 바뀌지 않았다 → None(환산 없음).
        """
        w, h = existing_data.get("image_width"), existing_data.get("image_height")
        if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w > 0 and h > 0:
            return (int(w), int(h))
        vp = self._get_pdf_viewport_size(doc_id, page_number, part_id)
        if vp:
            return (round(vp[0] * DEFAULT_RENDER_SCALE), round(vp[1] * DEFAULT_RENDER_SCALE))
        return None

    @staticmethod
    def _rescale_ocr_results(results: list[dict], sx: float, sy: float) -> list[dict]:
        """L2 결과의 행·글자 bbox를 (sx, sy)배 한다. 텍스트는 건드리지 않는다."""

        def _scale(bbox):
            if not bbox or len(bbox) != 4:
                return bbox
            return [
                round(bbox[0] * sx, 2),
                round(bbox[1] * sy, 2),
                round(bbox[2] * sx, 2),
                round(bbox[3] * sy, 2),
            ]

        out = []
        for item in results:
            item = dict(item)
            lines = []
            for line in item.get("lines") or []:
                line = dict(line)
                if line.get("bbox"):
                    line["bbox"] = _scale(line["bbox"])
                if line.get("characters"):
                    chars = []
                    for ch in line["characters"]:
                        ch = dict(ch)
                        if ch.get("bbox"):
                            ch["bbox"] = _scale(ch["bbox"])
                        chars.append(ch)
                    line["characters"] = chars
                lines.append(line)
            item["lines"] = lines
            # 표 구조(D-151)의 좌표도 같은 좌표계다 — 빼먹으면 표만 옛 크기에 남는다.
            if item.get("tables"):
                from .ndlocr_table import scale_table

                item["tables"] = [scale_table(t, sx, sy) for t in item["tables"]]
            out.append(item)
        return out

    @staticmethod
    def _page_image_to_bytes(page_image) -> bytes:
        """PIL Image → PNG bytes 변환 (페이지 단위 OCR 엔진에 전달용).

        왜 별도 메서드인가:
          recognize_page()는 bytes를 입력으로 받는다 (PIL Image 직접 의존 방지).
          파이프라인 내부에서만 사용하는 변환 헬퍼.
        """
        import io as _io

        buf = _io.BytesIO()
        page_image.convert("RGB").save(buf, format="PNG")
        return buf.getvalue()

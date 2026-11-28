"""NDLOCR-Lite 벤더링 패키지.

원본: https://github.com/ndl-lab/ndlocr-lite (태그 2.0.0, 2026-11-24)
라이선스: CC BY 4.0 (National Diet Library, Japan)
  - 레이아웃 모델(DEIMv2)의 백본이 DINOv3를 증류한 것이라 DINOv3 License도 따른다
    (원본 README·LICENCE_DEPENDENCEIES).

이 패키지는 ndlocr-lite의 핵심 소스를 벤더링한 것이다.
  - deim.py·parseq.py·ndl_parser.py·tcy_wrapper.py·character_inclusion.py·tablecenternet.py와
    config/ 는 2.0.0 원본 그대로다(줄바꿈만 LF). 고칠 일이 생기면 이 파일들이 아니라
    감싸는 쪽(src/ocr/ndlocr_engine.py)을 고친다 — 다음 판으로 올릴 때 diff가 깨끗해야 한다.
ONNX 모델 파일(인식 4개 약 150MB, 표 구조 1개 약 27MB)은 첫 사용 시 자동으로 받는다.

지원 언어: 한문(CJK 한자), 일본어. 한글은 인식 불가.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

from .. import model_fetch

logger = logging.getLogger(__name__)

# ── 모델 파일 관리 ──────────────────────────────────────

# 모델 캐시 디렉토리
_DEFAULT_MODEL_DIR = Path.home() / ".cache" / "classical-text-browser" / "ndlocr-models"

# 모델은 원본 저장소의 **태그**에 고정한다. master를 가리키던 때 원본이 v1.2.0에서
# PARSeq 모델 셋을 통째로 바꿔(파일명 변경) 새 설치의 자동 다운로드가 404로 죽었다.
# 판을 올릴 때는 MODEL_VERSION·MODELS(파일명·SHA-256·크기)를 함께 바꾸고
# 실제 이미지로 인식 결과를 확인한다.
MODEL_VERSION = "2.0.0"
_GITHUB_RAW_BASE = f"https://raw.githubusercontent.com/ndl-lab/ndlocr-lite/{MODEL_VERSION}/src/model/"
# 원본이 공식 배포처로 적은 주소(원본 src/model_download.py). 판 번호가 주소에 들어 있다(v2).
_NDL_DIST_BASE = "https://lab.ndl.go.jp/dataset/ndlocr-lite/onnx/v2/"
# 받는 순서: 태그 고정 GitHub raw → NDL 배포처. 어느 쪽에서 받든 SHA-256이 같아야 쓴다.
MODEL_BASE_URLS = (_GITHUB_RAW_BASE, _NDL_DIST_BASE)

# 모델 파일명 (엔진이 이 이름으로 연다)
DEIM_MODEL = "deim-s-1024x1024-261124.onnx"  # 이름은 1024지만 입력은 800×800이다
PARSEQ30_MODEL = "parseq-ndl-24x256-30-tiny-499epoch-261124.onnx"
PARSEQ50_MODEL = "parseq-ndl-24x384-50-tiny-278epoch-261124.onnx"
PARSEQ100_MODEL = "parseq-ndl-24x768-100-tiny-153epoch-261124.onnx"
TABLE_MODEL = "tablecenternet_s_800_v3.onnx"

# 인식에 꼭 필요한 모델: 파일명 → (SHA-256, 바이트 크기).
# SHA-256은 원본 src/model_download.py가 공표한 값이다.
MODELS: dict[str, tuple[str, int]] = {
    DEIM_MODEL: ("f9a41c8453dd687f370bee199fd6d47ecf583cc14f1d839a0b416db39b356e8c", 40280965),
    PARSEQ30_MODEL: ("063ec5b3201bce79d56c3ad73b5726cf76ec6a82f42e11a89466ae683755296c", 36738502),
    PARSEQ50_MODEL: ("d3dd9e7733aeff5c9f50687c7da6e8d01915a0bf07cfbefe1d9ac58241c61471", 37808553),
    PARSEQ100_MODEL: ("06462b0dbd5b0b8508545c8c3d485cf20dbf4ffa652fe145e69c9e7457080602", 42588187),
}
# 표 구조 추정을 켰을 때만 받는 모델(쪽에 표가 처음 나올 때).
TABLE_MODELS: dict[str, tuple[str, int]] = {
    TABLE_MODEL: ("fc26e20e0ece97be0d03b495481c33a3982f268966920297061b8c90215cdefa", 28483157),
}

# 옛 코드·시험이 읽던 이름(파일명 목록).
MODEL_FILES = list(MODELS)


def get_model_dir() -> Path:
    """ONNX 모델 디렉토리 경로를 반환한다.

    우선순위:
      1. 환경변수 NDLOCR_MODEL_PATH (사용자가 직접 지정)
      2. 기본 캐시 디렉토리 (~/.cache/classical-text-browser/ndlocr-models/)
    """
    env_path = os.environ.get("NDLOCR_MODEL_PATH")
    if env_path:
        return Path(env_path)
    return _DEFAULT_MODEL_DIR


def models_available() -> bool:
    """인식 모델 넷이 모두 제 크기로 있는지 확인한다(옛 판 파일은 이름이 달라 세지 않는다)."""
    return model_fetch.models_ok(get_model_dir(), MODELS)


def ensure_models(auto_download: bool = True) -> Optional[Path]:
    """인식 모델을 확인하고, 없으면 받는다.

    입력: auto_download — True이면 없을 때 자동으로 받는다.
    출력: 모델 디렉토리 경로(성공), None(실패).
    """
    return model_fetch.ensure_models(
        get_model_dir(), MODELS, MODEL_BASE_URLS, "NDLOCR-Lite", auto_download=auto_download
    )


def table_model_available() -> bool:
    """표 구조 모델이 제 크기로 있는지 확인한다."""
    return model_fetch.models_ok(get_model_dir(), TABLE_MODELS)


def ensure_table_model(auto_download: bool = True) -> Optional[Path]:
    """표 구조 모델 파일의 경로를 돌려준다. 없으면 받는다(실패하면 None)."""
    model_dir = model_fetch.ensure_models(
        get_model_dir(),
        TABLE_MODELS,
        MODEL_BASE_URLS,
        "NDLOCR-Lite 표 구조",
        auto_download=auto_download,
    )
    return None if model_dir is None else model_dir / TABLE_MODEL


def get_config_dir() -> Path:
    """config 디렉토리 경로를 반환한다 (ndl.yaml, NDLmoji.yaml 위치)."""
    return Path(__file__).parent / "config"

"""PaddleOCR 엔진 래퍼.

이 파일은 BaseOcrEngine을 구현한다.
PaddleOCR 외에도 Tesseract, Google Vision, Claude Vision 등
어떤 OCR 엔진이든 같은 패턴으로 추가할 수 있다.

설치:
  paddleocr·paddlepaddle(CPU판)은 기본 의존성이라 `uv sync`(설치 프로그램)가 함께 넣는다.
  GPU판은 별도 환경 `.venv-gpu`가 정본이다(D-078, user-guide 7-A.6-2) — 이 앱의 .venv에는
  넣지 않는다. 환경이 이상하면 `doctor.bat`(scripts/doctor.py)이 판정한다.

주의:
  - PaddlePaddle 3.x의 CPU 경로는 OneDNN이 PIR 속성 변환을 못 해 FLAGS_use_mkldnn=0으로 피한다
    (Windows 2026-07-25, Linux 2026-12-01 실측 — 처음엔 Windows만 피해서
    Linux CPU가 실제 그림에서 죽었다).
  - requires-python은 <3.13이다(paddlepaddle 휠이 cp312까지, D-059).
  - torch와 한 프로세스에 두면 cuDNN DLL이 충돌해 자식 프로세스(워커)로 돌린다(D-091).

PaddleOCR v3 호환:
  - v2: ocr.ocr() → [[[bbox_4pts, (text, conf)], ...]]
  - v3: ocr.predict() → 이미지마다 결과 객체의 리스트(rec_texts·rec_scores·rec_polys, D-073)
  - 이 엔진은 두 형식을 모두 처리한다.
"""

from __future__ import annotations

import io
import json
import logging
import os
import platform
import subprocess
import sys
import threading
from pathlib import Path
from typing import Optional

from .base import (
    BaseOcrEngine,
    OcrBlockResult,
    OcrCharResult,
    OcrEngineError,
    OcrEngineUnavailableError,
    OcrLineResult,
)

logger = logging.getLogger(__name__)

# PaddleOCR 지원 언어 코드 → 표시 이름
PADDLE_LANGUAGES = {
    "ch": "중국어 간체 (Chinese Simplified)",
    "chinese_cht": "중국어 번체 (Chinese Traditional)",
    "korean": "한국어 (Korean)",
    "japan": "일본어 (Japanese)",
    "en": "영어 (English)",
}


def _readline_within(proc, timeout: float) -> Optional[str]:
    """자식의 stdout에서 한 줄을 timeout초 안에 읽는다. 입력: Popen, 초. 출력: 줄(EOF면 "")
    또는 시간이 넘으면 None. 읽기 중 예외는 그대로 다시 던진다.

    왜 스레드인가: Windows에서는 파이프에 select를 쓸 수 없다. 시간이 넘어 남은 읽기 스레드는
    호출자가 자식을 끄면 EOF를 받고 끝난다(daemon이라 프로세스 종료도 막지 않는다).
    """
    box: dict = {}

    def _read() -> None:
        try:
            box["line"] = proc.stdout.readline()
        except Exception as e:  # noqa: BLE001 — 호출자 스레드에서 다시 던진다
            box["error"] = e

    t = threading.Thread(target=_read, name="paddle-worker-read", daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        return None
    if "error" in box:
        raise box["error"]
    return box.get("line", "")


def _gpu_paddle_installed() -> bool:
    """지금 파이썬에 paddle GPU판이 깔려 있는가 — 메타데이터만 본다(paddle import는 무겁다)."""
    try:
        from importlib.metadata import PackageNotFoundError, version

        try:
            version("paddlepaddle-gpu")
            return True
        except PackageNotFoundError:
            return False
    except Exception:  # noqa: BLE001
        return False


def detection_worker_engine() -> "PaddleOcrEngine | None":
    """줄 위치 검출을 자식 워커에 맡겨야 하는 환경이면 그 워커 엔진을, 아니면 None(B-085).

    왜: torch와 paddle GPU판은 cuDNN 9 DLL이 달라 한 프로세스에 함께 못 산다(D-091). 서버가
    .venv-gpu에서 NDL古典籍 Full(torch)을 올린 뒤 같은 프로세스에서 paddleocr TextDetection을 만들면
    paddle import가 WinError 127로 죽고, 반쯤 올라간 모듈이 남아 그다음부터는 《partially
    initialized module 'paddle'》로 보인다 — 글자층의 줄 검출이 늘 실패했다(2026-10-28 E2E).
    인식처럼 검출도 워커에서 돌린다.

    판정:
        1. PaddleOcrEngine이 워커 모드로 서면(CTB_PADDLE_PYTHON — start_server.bat이 .venv-gpu
           서버에 준다) 그 설정 그대로(GPU 워커 먼저, 안 뜨면 .venv CPU 워커).
        2. 설정이 없어도 이 파이썬에 paddle GPU판과 torch가 함께 깔려 있으면, 같은 파이썬을 torch를
           막은 워커로 띄운다(스크립트·CLI처럼 start_server.bat을 거치지 않은 .venv-gpu 프로세스).
           paddlex가 torch를 끌어오는 순간 같은 충돌이 나기 때문이다.
        3. 그 밖(.venv CPU, torch 없는 GPU 환경, 워커 안)은 None — 예전처럼 이 프로세스에서 돈다.
    use_gpu=False를 주는 까닭: 장치 판정(_resolve_use_gpu)은 이 프로세스에서 paddle을 import하는데,
    워커 모드에서는 그 값을 쓰지 않는다(워커가 제 장치를 고른다). 그 import가 바로 깨지는 자리다.
    """
    if os.environ.get("CTB_PADDLE_BLOCK_TORCH") == "1":
        return None  # 이미 워커 안이다
    eng = PaddleOcrEngine(use_gpu=False)
    if eng._worker_python:
        return eng
    try:
        import importlib.util

        has_torch = importlib.util.find_spec("torch") is not None
    except (ImportError, ValueError):
        has_torch = False
    if has_torch and _gpu_paddle_installed():
        eng._worker_python = sys.executable
        eng._worker_block_torch = True
        eng._worker_fallback = None
        return eng
    return None


def _same_python(a: str, b: str) -> bool:
    """두 파이썬 경로가 같은 실행 파일인가 (대소문자·상대 경로 차이 무시)."""
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return a == b


class PaddleOcrEngine(BaseOcrEngine):
    """PaddleOCR 엔진.

    초기화 시 PaddleOCR 모델을 lazy 로드한다 (첫 호출 시 모델 다운로드 발생).
    언어를 변경하면 모델을 다시 로드한다.

    사용법:
        engine = PaddleOcrEngine()
        if engine.is_available():
            result = engine.recognize(image_bytes, writing_direction="vertical_rtl")
    """

    engine_id = "paddleocr"
    display_name = "PaddleOCR (오프라인)"
    requires_network = False
    # _split_line_to_chars의 글자 상자는 줄 상자 균등 분할(짐작값) — 파이프라인이 먹 분포로 다시
    # 정한다
    char_boxes_estimated = True

    def __init__(self, lang: str | None = None, use_gpu: bool | None = None):
        """PaddleOCR 엔진 초기화.

        입력:
          lang: PaddleOCR 언어 코드 ("ch" = 중국어/한자, "chinese_cht" = 번체 등)
                None이면 환경변수 CTB_PADDLE_LANG, 그것도 없으면 "ch".
          use_gpu: GPU 사용 여부. None이면 환경변수 CTB_PADDLE_DEVICE를 본다
                   (auto | cpu | gpu, 기본 auto).

        환경변수를 두는 이유 (2026-08-12):
          registry.auto_register()가 `PaddleOcrEngine()`을 인자 없이 만든다.
          그래서 CLI로 들어오면 언어와 장치를 **바꿀 방법이 없었다** — 국한문 혼용
          한국 논문에 중국어 간체("ch") 모델이 걸려 한글이 통째로 빠진다.
          호출부를 고치지 않고 바깥에서 지정할 수 있도록 환경변수를 연다.
          CLI에서는 `ctb ocr --paddle-lang korean --paddle-device gpu`로 쓴다.

        기본을 auto로 두는 이유:
          GPU가 없는 환경이 다수다. auto는 **설치된 paddle이 CUDA 빌드이고 실제로
          장치가 보일 때만** gpu를 고르고, 그 외에는 전부 cpu로 간다. 그래서
          GPU 없는 사람은 아무것도 지정하지 않아도 예전과 똑같이 동작한다.
          GPU가 있는데도 CPU로 재보고 싶으면 `--paddle-device cpu`로 못 박는다.

        주의: 첫 호출 시 모델 자동 다운로드 (약 240MB — scripts/warmup_paddle.py가 미리 받는다).
        """
        if lang is None:
            lang = os.environ.get("CTB_PADDLE_LANG") or "ch"
        if use_gpu is None:
            use_gpu = self._resolve_use_gpu(os.environ.get("CTB_PADDLE_DEVICE"))
        self._lang = lang
        self._use_gpu = use_gpu
        # 워커 모드 (D-091): 다른 가상환경의 파이썬으로 PaddleOCR을 돌린다.
        # CTB_PADDLE_PYTHON이 지금 파이썬과 다르면(또는 CTB_PADDLE_FORCE_WORKER=1) 자식 프로세스.
        # 왜: torch와 paddlepaddle-gpu의 cuDNN DLL이 한 프로세스에 공존하지 못한다.
        worker_py = (os.environ.get("CTB_PADDLE_PYTHON") or "").strip()
        force = os.environ.get("CTB_PADDLE_FORCE_WORKER") == "1"
        self._worker_python: str | None = None
        # GPU 워커(D-091 덧붙임, 2026-09-10): 충돌은 《한 프로세스에 torch와 paddle을 같이
        # 올리는 것》이지 GPU를 같이 쓰는 것이 아니다. 지금 파이썬(.venv-gpu)에 paddle GPU판이
        # 있으면, 워커도 이 파이썬으로 띄우되 워커 안에서 torch import를 막는다(paddlex가 torch를
        # 끌어오면 cuDNN DLL이 부딪혀 죽는다). 그러면 PaddleOCR도 GPU다 — 실측 조각 하나
        # 5초 → 0.06초. 안 뜨면 CTB_PADDLE_PYTHON(.venv CPU)으로.
        self._worker_block_torch = False
        self._worker_fallback: str | None = None
        if worker_py and (force or not _same_python(worker_py, sys.executable)):
            self._worker_python = worker_py
            if (
                os.environ.get("CTB_PADDLE_GPU_WORKER", "1") != "0"
                and not _same_python(worker_py, sys.executable)
                and _gpu_paddle_installed()
            ):
                self._worker_python = sys.executable
                self._worker_block_torch = True
                self._worker_fallback = worker_py
        self._worker = None  # subprocess.Popen
        self._worker_lock = threading.Lock()
        self._worker_info: dict | None = None
        self._ocr = None  # lazy init
        self._ocr_lang = None  # 현재 로드된 모델의 언어
        self._lang_cache: dict = {}  # 언어별 PaddleOCR 인스턴스 캐시 (동시 요청 안전)
        self._available: Optional[bool] = None
        self._unavailable_reason: Optional[str] = None

    @staticmethod
    def _resolve_use_gpu(setting: str | None) -> bool:
        """ "auto" | "cpu" | "gpu" 를 실제 사용 여부로 바꾼다.

        auto는 paddle이 CUDA 빌드이고 장치가 실제로 보일 때만 True다.
        paddle import 자체가 실패해도 조용히 False로 떨어져 CPU 경로를 탄다 —
        장치 판정 때문에 엔진이 죽는 일은 없어야 한다.
        """
        value = (setting or "auto").strip().lower()
        if value in ("gpu", "cuda", "1", "true", "yes", "on"):
            return True
        if value in ("cpu", "0", "false", "no", "off"):
            return False
        try:  # auto
            # CPU판(paddlepaddle)만 깔린 환경에서는 paddle을 import하지 않고 False — 그 import가
            # 서버 기동·엔진 목록을 몇 초~몇 분 붙든다(2026-09-06 보고). GPU 꾸러미가 있을 때만
            # 실제로 장치가 보이는지 확인한다.
            from importlib.metadata import PackageNotFoundError
            from importlib.metadata import version as _v

            try:
                _v("paddlepaddle-gpu")
            except PackageNotFoundError:
                return False
            from .cuda_dlls import ensure_cu13_dll_dir

            ensure_cu13_dll_dir()  # CUDA 13 판(B-086) — paddle import 전에
            import paddle

            return bool(
                paddle.device.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0
            )
        except Exception:
            return False

    @property
    def lang(self) -> str:
        return self._lang

    @lang.setter
    def lang(self, value: str) -> None:
        """언어를 변경한다. 다음 recognize() 호출 시 모델을 다시 로드한다."""
        if value != self._lang:
            self._lang = value
            # 이미 로드된 모델과 언어가 다르면 재초기화 필요
            if self._ocr is not None and self._ocr_lang != value:
                self._ocr = None
                logger.info(f"PaddleOCR 언어 변경: {self._ocr_lang} → {value} (재초기화 예정)")

    # ── 워커 모드 (D-091) ──────────────────────────────────────

    def _worker_start(self):
        """자식 파이썬을 띄운다(이미 살아 있으면 그대로). 실패하면 예외."""
        if self._worker is not None and self._worker.poll() is None:
            return self._worker
        src_dir = str(Path(__file__).resolve().parent.parent)
        env = dict(os.environ)
        env.pop("CTB_PADDLE_PYTHON", None)
        env.pop("CTB_PADDLE_FORCE_WORKER", None)
        env["PYTHONPATH"] = src_dir + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        env["PYTHONIOENCODING"] = "utf-8"
        if self._worker_block_torch:
            # 워커가 torch를 못 불러오게(paddle_worker.py 맨 앞)
            env["CTB_PADDLE_BLOCK_TORCH"] = "1"
        else:
            env.pop("CTB_PADDLE_BLOCK_TORCH", None)
        self._worker = subprocess.Popen(
            [self._worker_python, "-m", "ocr.paddle_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=src_dir,
            env=env,
        )
        return self._worker

    def _worker_call(self, req: dict, timeout: float = 600.0) -> dict:
        """요청 하나를 보내고 응답을 받는다. 자식이 죽었으면 한 번 다시 띄운다.

        입력: 요청 dict, 응답을 기다릴 최대 초. 출력: 워커의 응답 dict.
        **timeout은 실제로 지킨다**(2026-10-11 전수 검토 — 전에는 인자만 받고 `readline()`이
        끝없이 기다려, 워커가 멈추면 엔진 목록·OCR 요청이 영영 돌아오지 않았다).
        Windows 파이프는 select로 기다릴 수 없어 읽기를 따로 띄운 스레드에서 하고 그 스레드를
        timeout만큼만 기다린다. 넘으면 멈춘 워커를 끄고(이 객체가 띄운 자식뿐이다) 다시 띄우지
        않고 실패로 돌려준다 — 다시 띄우면 같은 시간을 한 번 더 기다리게 된다.
        """
        with self._worker_lock:
            for attempt in (1, 2):
                proc = self._worker_start()
                try:
                    proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
                    proc.stdin.flush()
                    line = _readline_within(proc, timeout)
                    if line is None:
                        self._worker_stop()
                        raise OcrEngineError(
                            f"PaddleOCR 워커({self._worker_python})가 {timeout:g}초 안에 "
                            "답하지 않아 껐습니다. 다음 요청에서 새로 띄웁니다 — "
                            "계속되면 doctor.bat으로 환경을 확인하세요."
                        )
                    if not line:
                        raise BrokenPipeError("워커가 응답 없이 종료")
                    return json.loads(line)
                except (BrokenPipeError, OSError, ValueError) as e:
                    self._worker = None
                    if attempt == 2:
                        raise OcrEngineError(
                            f"PaddleOCR 워커({self._worker_python}) 통신 실패: {e}"
                        )
        raise OcrEngineError("PaddleOCR 워커 통신 실패")

    def _worker_ping(self) -> dict:
        if self._worker_info is None:
            self._worker_info = self._ping_once()
            ok = bool(self._worker_info.get("ok") and self._worker_info.get("available"))
            if not ok and self._worker_fallback:
                # GPU 워커가 안 뜨면 CPU 워커로 내려간다 — 그 사실을 이유와 함께 남긴다
                # (화면이 보인다)
                why = self._worker_info.get("reason") or self._worker_info.get("error") or "?"
                logger.warning("PaddleOCR GPU 워커 실패 — CPU 워커로 내려갑니다: %s", why)
                self._worker_stop()
                self._worker_python = self._worker_fallback
                self._worker_block_torch = False
                self._worker_fallback = None
                self._worker_info = self._ping_once()
                self._worker_info["gpu_fallback_reason"] = str(why)[:300]
        return self._worker_info

    def _ping_once(self) -> dict:
        try:
            return self._worker_call({"op": "ping"}, timeout=180)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "available": False, "reason": f"워커 시작 실패: {e}"}

    def _worker_stop(self) -> None:
        proc, self._worker = self._worker, None
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def is_available(self) -> bool:
        """PaddleOCR 패키지 + 현재 런타임 호환성을 확인."""
        if self._available is not None:
            return self._available

        if self._worker_python:
            info = self._worker_ping()
            self._available = bool(info.get("ok") and info.get("available"))
            if not self._available:
                why = info.get("reason") or info.get("error") or "사용 불가"
                self._unavailable_reason = f"PaddleOCR 워커({self._worker_python}): {why}"
            return self._available

        try:
            # import하지 않는다 — paddle import는 이 PC에서 4.6초, 느린 PC·백신 검사 중이면
            # 분 단위라 서버 기동과 엔진 목록(마법사 2단계)이 그만큼 멈춘다(2026-09-06 보고).
            # 설치 여부는 메타데이터로 보고, 실제 import는 첫 OCR 때 _get_ocr()에서 한다.
            import importlib.util
            from importlib.metadata import PackageNotFoundError
            from importlib.metadata import version as _pkg_version

            missing = (
                importlib.util.find_spec("paddle") is None
                or importlib.util.find_spec("paddleocr") is None
            )
            if missing:
                raise ImportError("paddle/paddleocr 없음")
            try:
                paddle_version = _pkg_version("paddlepaddle")
            except PackageNotFoundError:
                try:
                    paddle_version = _pkg_version("paddlepaddle-gpu")
                except PackageNotFoundError:
                    paddle_version = ""

            # Windows + Python 3.13 + PaddlePaddle 3.x 조합에서
            # OneDNN fused_conv2d 런타임 에러가 빈번히 발생한다.
            # 이 조합은 설치되어 있어도 실사용이 불안정하므로 사용 불가로 간주한다.
            is_windows = platform.system() == "Windows"
            is_py313_or_newer = sys.version_info >= (3, 13)
            major_version = paddle_version.split(".")[0]
            is_paddle3_or_newer = major_version.isdigit() and int(major_version) >= 3

            if is_windows and is_py313_or_newer and is_paddle3_or_newer and not self._use_gpu:
                self._available = False
                self._unavailable_reason = (
                    "Windows + Python 3.13 + PaddlePaddle 3.x(CPU) 조합은 "
                    "OneDNN 런타임 오류로 OCR이 실패할 수 있습니다."
                )
                logger.warning(f"PaddleOCR 사용 불가 처리: {self._unavailable_reason}")
                return self._available

            self._available = True
        except ImportError:
            self._available = False
            self._unavailable_reason = "PaddleOCR 또는 PaddlePaddle 패키지가 설치되지 않았습니다."
        except Exception as e:  # noqa: BLE001
            # import paddle이 ImportError가 아닌 예외로 죽는 경우가 실제로 있다 —
            # Windows에서 DLL 로드 실패(OSError), 공유 cv2 배포판 충돌(AttributeError) 등.
            # 이걸 밖으로 던지면 엔진 목록 API 전체가 500이 된다(D-044: 등록 실패는
            # available=False로 나타나야 한다).
            self._available = False
            self._unavailable_reason = (
                f"PaddleOCR을 불러오는 중 오류가 났습니다 ({type(e).__name__}: {e}). "
                "doctor.bat으로 어느 환경(.venv·.venv-gpu)이 뜨는지와 paddle import를 "
                "확인하세요. paddleocr는 기본 의존성이라 따로 설치할 extra가 없습니다."
            )
            logger.warning(f"PaddleOCR 사용 불가 처리: {self._unavailable_reason}")

        return self._available

    def _get_ocr(self, lang: str | None = None):
        """PaddleOCR 인스턴스를 lazy 초기화.

        입력:
          lang: 사용할 언어 코드. None이면 기본 언어(self._lang)를 사용.
                다른 언어가 지정되면 별도 인스턴스를 캐시에서 반환한다.
                공유 인스턴스(self._ocr)를 변경하지 않으므로 동시 요청 시 안전하다.

        출력: PaddleOCR 인스턴스

        초기화 실패 시 한국어 에러 메시지를 제공한다.

        왜 언어별 캐시인가:
            이전에는 요청마다 self._lang을 변경(mutation)했는데,
            동시 요청이 오면 언어가 뒤바뀌는 레이스 컨디션이 발생했다.
            언어별 인스턴스를 캐시하면 공유 상태 변경 없이 안전하게 처리된다.
            PADDLE_LANGUAGES가 5개뿐이므로 메모리 부담도 경미하다.
        """
        target_lang = lang or self._lang

        # 1. 캐시에서 조회
        cached = self._lang_cache.get(target_lang)
        if cached is not None:
            return cached

        # 2. 기존 기본 인스턴스가 같은 언어이면 캐시에 등록
        if self._ocr is not None and self._ocr_lang == target_lang:
            self._lang_cache[target_lang] = self._ocr
            return self._ocr

        # 3. 새 인스턴스 생성
        if not self.is_available():
            reason = self._unavailable_reason
            raise OcrEngineUnavailableError(
                f"PaddleOCR을 현재 환경에서 사용할 수 없습니다.\n"
                f"사유: {reason or '확인되지 않은 환경 문제'}\n"
                "확인: doctor.bat(어느 환경이 뜨는지·paddle import·지울 것을 알려 준다)\n"
                "참고: 첫 실행 때 OCR 모델 약 240MB를 받는다(scripts/warmup_paddle.py)"
            )

        try:
            from .cuda_dlls import ensure_cu13_dll_dir

            # CUDA 13 판(B-086): paddle 3.4.0이 공용 DLL 폴더(nvidia/cu13/bin/x86_64)를 못 찾는다.
            # 이 프로세스에서 paddle을 처음 읽는 자리이므로 여기서 넣는다
            # (워커는 paddle_worker.py 맨 앞).
            ensure_cu13_dll_dir()
            from paddleocr import PaddleOCR as _PaddleOCR

            # Windows + CPU 환경에서는 OneDNN(MKLDNN) 경로가 런타임 오류를 낸다.
            #
            # paddlepaddle 3.x에서는 증상이 더 분명하다 — OneDNN이 PIR 속성 변환을
            # 지원하지 않아 `ConvertPirAttribute2RuntimeAttribute not support`로
            # 추론 자체가 실패한다(실측 2026-07-25 paddlepaddle 3.3.1 + Windows,
            # 2026-12-01 같은 판 + Linux).
            # 생성자 인자만으로는 늦는 경우가 있어 환경 변수로도 못 박는다.
            # OS를 가리지 않는다 — 처음엔 Windows만 피해서 Linux CPU가 실제 그림에서 죽었다.
            cpu_path = not self._use_gpu
            if cpu_path:
                os.environ.setdefault("FLAGS_use_mkldnn", "0")
                os.environ.setdefault("FLAGS_enable_pir_api", "0")

            # PaddleOCR 3.x는 생성자 인자가 크게 바뀌었다.
            #   2.x: use_angle_cls / use_gpu / show_log
            #   3.x: use_textline_orientation / device (앞의 것들은 제거되어 오류가 난다)
            # 어느 쪽이 설치돼 있을지 모르므로 3.x 인자를 먼저 시도하고
            # TypeError·ValueError가 나면 2.x 인자로 물러난다.
            kwargs_v3 = {
                "lang": target_lang,
                "use_doc_orientation_classify": False,
                "use_doc_unwarping": False,
                "use_textline_orientation": False,
            }
            # 3.x는 use_gpu 대신 device를 받는다. 이걸 넘기지 않으면 use_gpu 설정이
            # 3.x 경로에서 조용히 무시된다(2.x kwargs에만 쓰이고 있었다).
            # paddlepaddle-gpu 설치 시 paddle이 알아서 gpu를 고르기도 하지만,
            # 의도를 코드에 남기고 CPU 강제도 가능하게 명시한다.
            # 실측 2026-08-12 (RTX 3070 Ti Laptop, 200DPI): CPU 52.1초/쪽 → GPU 1.0초/쪽.
            kwargs_v3["device"] = "gpu" if self._use_gpu else "cpu"
            kwargs_v2 = {
                "lang": target_lang,
                "use_angle_cls": True,
                "use_gpu": self._use_gpu,
                "show_log": False,
            }
            if cpu_path:
                kwargs_v3["enable_mkldnn"] = False
                kwargs_v2["enable_mkldnn"] = False

            # device를 안 받는 3.x 판본이 있을 수 있다. 그때 곧바로 2.x 인자로
            # 물러나면 3.x가 use_gpu·show_log를 거부해 생성 자체가 실패한다.
            # device만 뺀 3.x 인자를 사이에 한 단계 둔다.
            kwargs_v3_nodevice = {k: v for k, v in kwargs_v3.items() if k != "device"}

            instance = None
            last_error: Exception | None = None
            for kwargs in (kwargs_v3, kwargs_v3_nodevice, kwargs_v2):
                try:
                    instance = _PaddleOCR(**kwargs)
                    break
                except (TypeError, ValueError) as e:
                    # "Unknown argument: show_log" 처럼 버전이 안 맞는 경우다.
                    last_error = e
            if instance is None:
                raise last_error or RuntimeError("PaddleOCR 생성 실패")

            self._lang_cache[target_lang] = instance

            # 기본 언어이면 기존 필드도 갱신 (하위 호환)
            if target_lang == self._lang:
                self._ocr = instance
                self._ocr_lang = target_lang

            logger.info(f"PaddleOCR 모델 로드 완료 (lang={target_lang}, gpu={self._use_gpu})")
            return instance

        except Exception as e:
            # 모델 초기화 실패 시 구체적인 안내 제공
            err_msg = str(e)
            if "OneDNN" in err_msg or "onednn" in err_msg.lower():
                raise OcrEngineError(
                    f"PaddleOCR 모델 초기화 실패 (OneDNN 호환성 문제).\n"
                    f"Windows + PaddlePaddle 3.x에서 OneDNN이 켜져 있으면 납니다 — 이 앱은 "
                    f"FLAGS_use_mkldnn=0으로 끄는데, 환경 변수로 다시 켜 두었을 수 있습니다.\n"
                    f"해결: 환경 변수 FLAGS_use_mkldnn을 지우거나 0으로 두고, doctor.bat으로 "
                    f"어느 환경(.venv·.venv-gpu)이 뜨는지 확인하세요(파이썬은 3.12 이하).\n"
                    f"원본 에러: {e}"
                )
            raise OcrEngineError(
                f"PaddleOCR 모델 초기화 실패.\n"
                f"언어: {target_lang}, GPU: {self._use_gpu}\n"
                f"원본 에러: {e}"
            )

    def detect_boxes(self, image_bytes: bytes) -> list[list[float]]:
        """워커에서 **줄 위치 검출만** 한다(B-085). 출력: [x0, y0, x1, y1] 목록(이미지 픽셀).

        글자층 PDF의 줄 검출(ocr.line_detector)이 쓴다. 워커 모드가 아니면 부르지 않는다 — 그때는
        line_detector가 이 프로세스에서 직접 TextDetection을 돌린다.
        """
        if not self._worker_python:
            raise OcrEngineError("워커 모드가 아닌 엔진에 줄 검출을 맡겼습니다")
        if not self.is_available():
            raise OcrEngineUnavailableError(self._unavailable_reason or "PaddleOCR 워커 사용 불가")
        import base64

        resp = self._worker_call(
            {"op": "detect", "image_b64": base64.b64encode(image_bytes).decode("ascii")},
            timeout=300,
        )
        if not resp.get("ok"):
            raise OcrEngineError(f"PaddleOCR 워커 줄 검출 오류: {resp.get('error')}")
        return [[float(v) for v in b] for b in resp.get("boxes") or []]

    def recognize(
        self,
        image_bytes: bytes,
        writing_direction: str = "vertical_rtl",
        language: str = "classical_chinese",
        **kwargs,
    ) -> OcrBlockResult:
        """PaddleOCR로 텍스트를 인식한다.

        입력: 크롭된 블록 이미지 (PNG/JPEG 바이트)
        출력: OcrBlockResult

        버그 수정:
          - RGBA/L/P 모드 이미지를 RGB로 변환 (PaddleOCR은 RGB만 지원)
          - 빈 결과·잘못된 item 구조 안전 처리
          - 세로쓰기에서는 cls=False (각도 분류기가 세로쓰기를 잘못 회전시킴)

        kwargs:
          paddle_lang: PaddleOCR 언어 코드 오버라이드 (공유 인스턴스 mutation 없음).
                       지정하면 해당 언어의 캐시된 인스턴스를 사용한다.
                       PADDLE_LANGUAGES에 없는 값은 ValueError — 요청 본문에서 오는 값이라
                       아무 문자열이나 받으면 언어마다 모델을 새로 받아 캐시가 끝없이 늘었다
                       (2026-11-29 감사). 워커로 넘기기 **전에** 거른다.
        """
        lang_override = kwargs.get("paddle_lang")
        if lang_override is not None and lang_override not in PADDLE_LANGUAGES:
            raise ValueError(
                f"PaddleOCR 언어 {str(lang_override)[:20]!r}는 지원하지 않습니다 — "
                f"{', '.join(PADDLE_LANGUAGES)} 중 하나를 고르세요."
            )
        if self._worker_python:
            if not self.is_available():
                raise OcrEngineUnavailableError(
                    self._unavailable_reason or "PaddleOCR 워커 사용 불가"
                )
            import base64

            resp = self._worker_call(
                {
                    "op": "recognize",
                    "image_b64": base64.b64encode(image_bytes).decode("ascii"),
                    "writing_direction": writing_direction,
                    "language": language,
                    "kwargs": {k: v for k, v in kwargs.items() if k in ("paddle_lang",)},
                }
            )
            if not resp.get("ok"):
                raise OcrEngineError(f"PaddleOCR 워커 오류: {resp.get('error')}")
            return OcrBlockResult.from_dict(
                resp["result"],
                engine_id=self.engine_id,
                language=language,
                writing_direction=writing_direction,
            )

        import numpy as np
        from PIL import Image

        # per-request 언어 오버라이드 (공유 인스턴스를 변경하지 않음)
        paddle_lang = kwargs.pop("paddle_lang", None)
        ocr = self._get_ocr(lang=paddle_lang)

        # 이미지 열기 + 3채널 변환 (RGBA/L/P 등 → RGB) → BGR 배열
        # 왜 3채널: RGBA(투명 포함), L(흑백), P(팔레트)는 에러를 발생시킨다.
        # 왜 BGR: PaddleOCR 3.x(PaddleX)는 numpy 배열을 cv2처럼 BGR로 읽는다. PIL의 RGB를 그대로
        #   넘기면 빨강·파랑이 뒤바뀐 그림을 읽는다 — 예외 없이 결과만 달라진다(합성 한글 6쪽에서
        #   줄 상자 60개 중 5개가 달랐다, 2026-11-29 웹 판 대조). 뒤집은 보기는 음수 stride라
        #   연속 배열로 복사해 넘긴다. tests/test_paddle_bgr_20261129.py가 지킨다.
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode != "RGB":
            img = img.convert("RGB")
        img_array = np.ascontiguousarray(np.array(img)[:, :, ::-1])

        # 세로쓰기에서는 각도 분류(cls)를 끈다.
        # 왜: use_angle_cls=True로 초기화해도, 세로쓰기 이미지에서
        #      각도 분류기가 텍스트를 180° 회전시키는 오인식이 발생한다.
        use_cls = writing_direction != "vertical_rtl"

        # 호출 방식도 버전마다 다르다.
        #   2.x: ocr.ocr(img, cls=bool)
        #   3.x: ocr.predict(img)  — cls 인자가 없어지고, 각도 분류는 생성 시 정한다
        # 3.x에 2.x 방식으로 부르면 "unexpected keyword argument 'cls'"가 난다.
        try:
            if hasattr(ocr, "predict"):
                try:
                    raw_result = ocr.predict(img_array)
                except TypeError:
                    # predict가 있어도 시그니처가 다를 수 있어 한 번 더 물러난다.
                    raw_result = ocr.ocr(img_array, cls=use_cls)
            else:
                raw_result = ocr.ocr(img_array, cls=use_cls)
        except Exception as e:
            raise OcrEngineError(f"PaddleOCR 인식 실패: {e}")

        lines = self._parse_result(raw_result, writing_direction)

        # 세로쓰기: 오른쪽→왼쪽 정렬 (x좌표 내림차순)
        if writing_direction == "vertical_rtl" and lines:
            lines.sort(key=lambda ln: -(ln.bbox[0] if ln.bbox else 0))

        return OcrBlockResult(
            lines=lines,
            engine_id=self.engine_id,
            language=language,
            writing_direction=writing_direction,
            raw_engine_output={"paddle_result": str(raw_result)[:500]},
        )

    def _parse_result(self, raw_result, writing_direction: str) -> list[OcrLineResult]:
        """PaddleOCR 반환 결과를 파싱한다.

        v2 형식: [[[4점bbox, (text, conf)], ...]]
        v3 형식: result 객체 (predict 스타일, 속성 접근)

        두 형식을 자동 감지하여 처리한다.
        잘못된 item 구조는 건너뛴다 (경고 로그만 남김).
        """
        lines: list[OcrLineResult] = []

        if not raw_result:
            return lines

        # v3 result 감지.
        #
        # 예전 조건은 `not isinstance(raw_result, list)`였는데, PaddleOCR 3.x의
        # predict()는 **이미지별 결과의 리스트**를 돌려준다. 그래서 v3인데도 이
        # 조건이 거짓이 되어 v2 경로로 흘렀고, v2 파서가 dict를 순회하며 키(str)를
        # item으로 받아 《구조 이상 — 건너뜀》을 줄마다 찍고 결과가 0줄이 되었다
        # (실측 2026-08-12, paddleocr 3.7.0: 한 쪽에서 15줄 전부 유실).
        #
        # 리스트면 첫 이미지 결과를 꺼내 보고, rec_texts를 속성이든 키로든
        # 가지고 있으면 v3로 본다.
        v3_payload = self._as_v3_payload(raw_result)
        if v3_payload is not None:
            return self._parse_v3_result(v3_payload, writing_direction)

        # v2 형식: raw_result는 이미지별 리스트 (보통 1개 이미지)
        page_result = raw_result[0] if raw_result else None
        if not page_result:
            return lines

        for idx, item in enumerate(page_result):
            try:
                # item 구조 검증: [bbox_4pts, (text, confidence)]
                if not isinstance(item, (list, tuple)) or len(item) < 2:
                    logger.warning(f"PaddleOCR item[{idx}] 구조 이상 — 건너뜀: {type(item)}")
                    continue

                bbox_points = item[0]
                text_info = item[1]

                # bbox 검증: 4개의 좌표점 [[x,y], [x,y], [x,y], [x,y]]
                if not isinstance(bbox_points, (list, tuple)) or len(bbox_points) < 4:
                    logger.warning(f"PaddleOCR item[{idx}] bbox 구조 이상 — 건너뜀")
                    continue

                # 텍스트+신뢰도 검증: (text, confidence)
                if not isinstance(text_info, (list, tuple)) or len(text_info) < 2:
                    logger.warning(f"PaddleOCR item[{idx}] text_info 구조 이상 — 건너뜀")
                    continue

                text = str(text_info[0])
                confidence = float(text_info[1])

                if not text.strip():
                    continue

                # bbox 4점 → [x_min, y_min, x_max, y_max]
                xs = [float(p[0]) for p in bbox_points]
                ys = [float(p[1]) for p in bbox_points]
                line_bbox = [min(xs), min(ys), max(xs), max(ys)]

                characters = self._split_line_to_chars(
                    text, line_bbox, confidence, writing_direction
                )

                lines.append(
                    OcrLineResult(
                        text=text,
                        bbox=line_bbox,
                        characters=characters,
                    )
                )

            except (TypeError, ValueError, IndexError) as e:
                logger.warning(f"PaddleOCR item[{idx}] 파싱 실패 — 건너뜀: {e}")
                continue

        return lines

    @staticmethod
    def _v3_field(payload, name):
        """v3 결과에서 필드 하나를 꺼낸다. 속성·매핑 어느 쪽이든 받는다.

        3.7.0의 결과 객체는 dict처럼 키로 접근되고, 판본에 따라 속성으로도
        열린다. 한쪽만 가정하면 조용히 빈 결과가 된다.
        """
        value = getattr(payload, name, None)
        if value is None:
            try:
                value = payload[name]
            except Exception:
                value = None
        return value if value is not None else []

    def _as_v3_payload(self, raw_result):
        """raw_result가 v3 형식이면 파싱할 알맹이를, 아니면 None을 돌려준다."""
        candidate = raw_result
        if isinstance(raw_result, list):
            if not raw_result:
                return None
            candidate = raw_result[0]
        # 일부 판본은 실제 필드를 .res 아래에 둔다.
        for obj in (candidate, getattr(candidate, "res", None)):
            if obj is None:
                continue
            if hasattr(obj, "rec_texts"):
                return obj
            try:
                if "rec_texts" in obj:
                    return obj
            except TypeError:
                pass
        return None

    def _parse_v3_result(self, result, writing_direction: str) -> list[OcrLineResult]:
        """PaddleOCR v3 result 객체를 파싱한다.

        v3에서는 result.rec_texts, result.rec_scores, result.dt_polys 등으로
        결과에 접근한다(속성 또는 키).
        """
        lines: list[OcrLineResult] = []

        try:
            texts = self._v3_field(result, "rec_texts")
            scores = self._v3_field(result, "rec_scores")
            # rec_polys가 인식된 줄과 1:1로 맞는다. dt_polys는 검출만 된 것도
            # 포함할 수 있어 인덱스가 어긋날 수 있으므로 rec_polys를 먼저 쓴다.
            polys = self._v3_field(result, "rec_polys")
            if len(polys) == 0:
                polys = self._v3_field(result, "dt_polys")

            for idx, text in enumerate(texts):
                if not text or not str(text).strip():
                    continue

                text = str(text)
                confidence = float(scores[idx]) if idx < len(scores) else 0.0

                # dt_polys: N×2 배열 (다각형 좌표)
                if idx < len(polys) and polys[idx] is not None:
                    poly = polys[idx]
                    xs = [float(p[0]) for p in poly]
                    ys = [float(p[1]) for p in poly]
                    line_bbox = [min(xs), min(ys), max(xs), max(ys)]
                else:
                    line_bbox = [0, 0, 0, 0]

                characters = self._split_line_to_chars(
                    text, line_bbox, confidence, writing_direction
                )

                lines.append(
                    OcrLineResult(
                        text=text,
                        bbox=line_bbox,
                        characters=characters,
                    )
                )

        except Exception as e:
            logger.warning(f"PaddleOCR v3 결과 파싱 실패: {e}")

        return lines

    def _split_line_to_chars(
        self,
        text: str,
        line_bbox: list[float],
        line_confidence: float,
        writing_direction: str,
    ) -> list[OcrCharResult]:
        """줄의 텍스트를 글자별로 분할하고 bbox를 추정한다.

        PaddleOCR은 줄 단위 결과만 제공.
        글자 단위 bbox는 줄 bbox를 균등 분할하여 추정.
        """
        if not text:
            return []

        x_min, y_min, x_max, y_max = line_bbox
        n = len(text)
        chars = []

        for i, ch in enumerate(text):
            if writing_direction == "vertical_rtl":
                ch_y_min = y_min + (y_max - y_min) * i / n
                ch_y_max = y_min + (y_max - y_min) * (i + 1) / n
                char_bbox = [x_min, ch_y_min, x_max, ch_y_max]
            else:
                ch_x_min = x_min + (x_max - x_min) * i / n
                ch_x_max = x_min + (x_max - x_min) * (i + 1) / n
                char_bbox = [ch_x_min, y_min, ch_x_max, y_max]

            chars.append(
                OcrCharResult(
                    char=ch,
                    bbox=char_bbox,
                    confidence=line_confidence,
                )
            )

        return chars

    def get_info(self) -> dict:
        """엔진 정보를 딕셔너리로 반환. API 응답용.

        BaseOcrEngine.get_info()에 PaddleOCR 전용 정보를 추가한다:
          - lang: 현재 설정된 언어 코드
          - use_gpu: GPU 사용 여부
          - supported_languages: 지원 언어 목록
        """
        info = super().get_info()
        info["lang"] = self._lang
        wi = self._worker_info or {}
        info["use_gpu"] = bool(wi.get("gpu")) if self._worker_python else self._use_gpu
        info["supported_languages"] = PADDLE_LANGUAGES
        if self._worker_python:
            info["worker_python"] = self._worker_python
            where = "GPU" if wi.get("gpu") else "CPU"
            info["model_source"] = (
                f"별도 프로세스({where}, Python {wi.get('python', '?')}, "
                f"paddle {wi.get('paddle', '?')}) — torch와 한 프로세스에 두지 않기 위해 (D-091)"
            )
            if wi.get("gpu_fallback_reason"):
                info["model_source"] += f" · GPU 워커 실패로 CPU: {wi['gpu_fallback_reason'][:120]}"
        return info

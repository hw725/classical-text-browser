"""CUDA 13 공용 DLL 폴더를 paddle이 찾게 한다 (B-086, 2026-12-01).

왜 필요한가:
    CUDA 13용 NVIDIA 런타임 패키지(nvidia-cublas 등 cu13 계열)는 DLL을
    `site-packages/nvidia/cu13/bin/x86_64/` 한 곳에 깐다. 그런데 paddlepaddle-gpu 3.4.0(cu130)은
    옛 자리(`nvidia/cublas/bin/` 등)만 보고 `cublas64_13.dll`을 못 찾아 GPU 초기화에 실패한다.
    예외 메시지는 DLL 이름 하나뿐이고, 엔진은 사용 불가가 되거나 CPU로 떨어진다.
    그 폴더를 DLL 검색 경로에 넣으면 된다(2026-12-01 실측: 없으면 `cublas64_13.dll` 오류 126,
    있으면 cuBLAS·cuDNN 연산이 GPU에서 된다 — D-164).

어디서 부르는가:
    paddle을 import하기 **전**에 — `ocr/paddle_worker.py` 맨 앞(PaddleOCR 인식·줄 검출 워커가 모두
    이 모듈로 뜬다)과 `ocr/paddleocr_engine.py`에서 paddle을 처음 읽는 두 자리(워커 없이
    같은 프로세스에서 paddle을 읽는 길). torch를 올린 서버 프로세스에는 넣지 않는다.
    torch(cu130)는 DLL을 휠 안(`torch/lib`)에 들고 와 이것이 필요 없다.

무엇을 하는가:
    Windows에서 그 폴더가 있으면 `os.add_dll_directory`로 넣고 PATH **끝**에도 붙인다 — paddle은
    LoadLibrary를 PATH 검색으로 부르므로 add_dll_directory만으로는 닿지 않는다. 끝에 붙이는 까닭은
    이미 PATH에 있는 다른 CUDA 설치를 밀어내지 않으려는 것이다. 폴더가 없으면(cu12 환경·CPU판·
    Linux) 아무것도 하지 않는다.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_DONE: str | None | bool = False  # False = 아직 안 봄, None = 없음, str = 넣은 폴더


def cu13_dll_dir(search_paths: list[str] | None = None) -> Path | None:
    """`nvidia/cu13/bin/x86_64` 폴더를 sys.path 항목들에서 찾는다(없으면 None).

    입력: search_paths — 찾을 뿌리 목록(기본 sys.path). 시험이 가짜 폴더를 줄 때 쓴다.
    출력: 그 폴더의 Path 또는 None.
    """
    for root in search_paths if search_paths is not None else sys.path:
        if not root:
            continue
        cand = Path(root) / "nvidia" / "cu13" / "bin" / "x86_64"
        if cand.is_dir():
            return cand
    return None


def torch_usable_here() -> bool:
    """이 프로세스에서 torch를 쓸 수 있는가 — 깔려 있고 막혀 있지 않으면 True.

    워커는 `sys.modules["torch"] = None`으로 torch를 막는다(paddle_worker.py). 그런 프로세스와
    torch가 아예 없는 환경만 False다.
    """
    if "torch" in sys.modules:
        return sys.modules["torch"] is not None
    try:
        import importlib.util

        return importlib.util.find_spec("torch") is not None
    except (ImportError, ValueError):
        return False


def ensure_cu13_dll_dir(
    search_paths: list[str] | None = None,
    platform: str | None = None,
    torch_here: bool | None = None,
) -> str | None:
    """CUDA 13 공용 DLL 폴더를 이 프로세스의 DLL 검색 경로에 넣는다. 한 번만 한다.

    **torch를 쓸 수 있는 프로세스에서는 넣지 않는다.** 서버(.venv-gpu)는 torch(NDL古典籍 Full)를
    올리는데, 그 프로세스의 PATH에 paddle 쪽 cu13 DLL 폴더가 붙으면 onnxruntime-gpu나 torch가
    `torch/lib`이 아닌 다른 판의 cuBLAS·cuDNN을 잡을 여지가 생기고, 자식 프로세스에도 물려진다.
    서버에서도 `PaddleOcrEngine()` 생성 때 장치 판정(_resolve_use_gpu)이 이 함수를 부르므로
    호출 자리마다 조건을 다는 대신 여기서 막는다(2026-12-01 리뷰 지적). 그 프로세스에서는
    어차피 paddle을 GPU로 쓰지 않는다 — torch와 paddle GPU는 한 프로세스에 못 산다(WinError 127,
    D-091)라서 PaddleOCR·줄 검출의 GPU 경로는 torch를 막은 워커에서 돈다. torch가 **깔려만** 있어도
    막는 까닭: 서버는 torch를 늦게(엔진 첫 사용 때) 읽으므로
    《이미 읽었나》로는 서버를 가려내지 못한다.

    입력: search_paths·platform·torch_here — 시험용(기본 sys.path·sys.platform·torch_usable_here()).
    출력: 넣은 폴더 경로 문자열, 넣을 것이 없거나 넣지 않았으면 None.
    """
    global _DONE
    if _DONE is not False and search_paths is None:
        return _DONE  # type: ignore[return-value]
    if torch_here is None:
        torch_here = torch_usable_here()
    if (platform or sys.platform) != "win32" or torch_here:
        result = None
    else:
        found = cu13_dll_dir(search_paths)
        result = str(found) if found else None
        if result:
            try:
                os.add_dll_directory(result)
            except (OSError, AttributeError):
                pass  # PATH만으로도 LoadLibrary는 찾는다
            parts = os.environ.get("PATH", "").split(os.pathsep)
            if result not in parts:
                os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + result
    if search_paths is None:
        _DONE = result
    return result

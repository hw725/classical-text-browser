"""환경 진단 — 어느 가상환경이 쓰이고, 그 안에서 OCR 엔진이 왜 안 되는지 한 번에 본다.

왜 필요한가:
    이 앱은 `.venv`(CPU 정본)와 `.venv-gpu`(GPU, 별도 생성)를 둘 다 가질 수 있고
    start_server가 GPU가 보이면 `.venv-gpu`를 고른다(D-078). 사용자가 `.venv`를 새로
    만들어도 옛 `.venv-gpu`가 남아 있으면 서버는 그쪽에서 뜬다. 그때 화면에는
    「PaddleOCR (사용 불가)」만 보이고, 원인(파이썬 3.13, DLL 실패, 미설치)은 콘솔 어딘가에
    있다. 이 모듈은 환경마다 파이썬을 직접 띄워 사실을 모으고, 무엇을 지우고 무엇을 남길지
    권고한다. 파일을 지우지는 않는다 — 되돌릴 수 없는 일은 사람이 한다.

구성:
    PROBE_SOURCE — 각 환경의 파이썬 안에서 실행되는 조사 스크립트(JSON 출력)
    probe_env()  — 환경 하나를 조사
    diagnose()   — 프로젝트 전체를 조사해 보고서 dict
    recommend()  — 보고서에서 권고 목록(순수 함수, 테스트 대상)
    format_report() — 사람이 읽는 텍스트
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

ENV_NAMES = (".venv", ".venv-gpu")

# 각 환경의 파이썬 안에서 돈다. 앱 코드를 import해 엔진 등록까지 실제로 해 본다.
PROBE_PACKAGES = r"""
import json, sys, platform, importlib
out = {"python": sys.version.split()[0], "executable": sys.executable,
       "platform": platform.system(), "packages": {}, "errors": {}}
for name in ("numpy", "cv2", "onnxruntime", "torch", "paddle", "paddleocr"):
    try:
        m = importlib.import_module(name)
        out["packages"][name] = getattr(m, "__version__", "?")
    except Exception as e:  # noqa: BLE001
        out["errors"][name] = f"{type(e).__name__}: {e}"[:400]
try:
    import paddle  # noqa: F401
    out["paddle_cuda"] = bool(paddle.device.is_compiled_with_cuda())
except Exception:  # noqa: BLE001
    out["paddle_cuda"] = None
try:
    import onnxruntime  # noqa: F401
    out["ort_providers"] = list(onnxruntime.get_available_providers())
except Exception:  # noqa: BLE001
    out["ort_providers"] = None
print(json.dumps(out, ensure_ascii=False))
"""

# 한 패키지만 새 프로세스에서 import한다. torch와 paddle이 둘 다 있을 때 《함께 뜨지 않는》
# 것(cuDNN DLL 충돌)과 《혼자서도 안 뜨는》 것을 가르기 위해서다.
PROBE_ALONE = r"""
import json, sys, importlib
name = sys.argv[1] if len(sys.argv) > 1 else "paddle"
try:
    m = importlib.import_module(name)
    print(json.dumps({"ok": True, "version": getattr(m, "__version__", "?")}))
except Exception as e:  # noqa: BLE001
    print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"[:400]}))
"""

# 엔진 등록은 별도 프로세스에서 한다. 같은 프로세스에서 paddleocr을 두 번 import하면
# paddlex가 《PDX has already been initialized》를 던져 진짜 원인이 가려진다.
PROBE_ENGINES = r"""
import json, sys, os
out = {"engines": [], "errors": {}}
try:
    sys.path.insert(0, os.path.join(os.getcwd(), "src"))
    import logging; logging.disable(logging.CRITICAL)
    from ocr.registry import OcrEngineRegistry
    reg = OcrEngineRegistry(); reg.auto_register()
    for info in reg.list_engines():
        out["engines"].append({"engine_id": info.get("engine_id"),
                               "available": info.get("available"),
                               "reason": info.get("unavailable_reason")})
except Exception as e:  # noqa: BLE001
    out["errors"]["engines"] = f"{type(e).__name__}: {e}"[:300]
print(json.dumps(out, ensure_ascii=False))
"""


def env_python(root: Path, name: str) -> Optional[Path]:
    """가상환경의 파이썬 실행 파일. 없으면 None."""
    for rel in ("Scripts/python.exe", "bin/python", "bin/python3"):
        p = root / name / rel
        if p.exists():
            return p
    return None


def _run_probe(py: Path, root: Path, source: str, timeout: int) -> dict:
    try:
        proc = subprocess.run(
            [str(py), "-c", source],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        line = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.startswith("{")), None)
        if line:
            return json.loads(line)
        return {"probe_error": (proc.stderr or proc.stdout)[-600:]}
    except subprocess.TimeoutExpired:
        return {"probe_error": f"{timeout}초 안에 끝나지 않았습니다 (paddle import가 멈춤?)"}
    except Exception as e:  # noqa: BLE001
        return {"probe_error": f"{type(e).__name__}: {e}"}


def _run_probe_alone(py: Path, root: Path, module: str, timeout: int) -> dict:
    try:
        proc = subprocess.run(
            [str(py), "-c", PROBE_ALONE, module],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        line = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.startswith("{")), None)
        return json.loads(line) if line else {"ok": False, "error": (proc.stderr or "")[-300:]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def _run_worker_ping(py: Path, root: Path, timeout: int, block_torch: bool = False) -> dict:
    """PaddleOCR 워커(D-091)를 실제로 띄워 ping 한다 — 《워커 순서》로 import되는지 본다.

    왜 엔진 조사와 별도인가: 엔진 조사(PROBE_ENGINES)는 registry 등록 순서대로 NDL古典籍
    Full(torch)을 먼저 import하고 paddle을 나중에 읽는다. 그 순서는 .venv에 GPU torch가
    잘못 들어 있어도 산다(torch → paddle 순서는 뜬다). 그런데 워커는 paddle을 먼저 읽고
    paddleocr(paddlex)이 torch를 끌어오는 순서라 같은 환경에서 죽는다(shm.dll WinError 127).
    2026-09-03 실측: doctor는 .venv paddleocr ✓라고 했지만 서버에서는 PaddleOCR 사용 불가였다.
    등록 순서로 검사하면 이 실패를 못 보므로 워커 자체를 띄워 본다.
    """
    src_dir = root / "src"
    env = dict(os.environ)
    env.pop("CTB_PADDLE_PYTHON", None)
    env.pop("CTB_PADDLE_FORCE_WORKER", None)
    env["PYTHONPATH"] = str(src_dir) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    env["PYTHONIOENCODING"] = "utf-8"
    # GPU 워커(D-091 덧붙임): 서버가 .venv-gpu에서 PaddleOCR 워커를 띄울 때와 똑같이 torch를 막는다
    if block_torch:
        env["CTB_PADDLE_BLOCK_TORCH"] = "1"
    else:
        env.pop("CTB_PADDLE_BLOCK_TORCH", None)
    try:
        proc = subprocess.run(
            [str(py), "-m", "ocr.paddle_worker"],
            input='{"op": "ping"}' + chr(10) + '{"op": "quit"}' + chr(10),
            cwd=str(src_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("{")), None)
        if not line:
            tail = (proc.stderr or "")[-300:]
            return {"available": False, "reason": "워커가 응답하지 않음: " + tail}
        resp = json.loads(line)
        return {
            "available": bool(resp.get("ok") and resp.get("available")),
            "reason": resp.get("reason") or resp.get("error"),
            "paddle": resp.get("paddle"),
            # 워커가 실제로 GPU를 잡았는가 — 빠뜨리면 GPU 워커도 《CPU》로 보고된다(2026-09-10 실측)
            "gpu": bool(resp.get("gpu")),
        }
    except subprocess.TimeoutExpired:
        return {"available": False, "reason": f"{timeout}초 안에 끝나지 않았습니다"}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"{type(e).__name__}: {e}"}


def cudnn_conflict(e: dict) -> bool:
    """torch와 paddle이 각각 혼자서는 뜨는데 한 프로세스에서는 둘 중 하나가 죽는가.

    Windows에서 둘은 cuDNN 9 DLL을 따로 들고 온다(torch/lib, 그리고 paddle 쪽 nvidia/cudnn/bin —
    CUDA 13 판은 nvidia/cu13/bin/x86_64). 판이 다르면
    먼저 뜬 쪽의 DLL이 이름으로 재사용되어 뒤에 뜨는 쪽이 WinError 127로 죽는다.
    앱은 엔진 등록 때 NDL古典籍 Full(torch) → PaddleOCR(paddle) 순으로 import하므로
    이 경우 화면에서는 PaddleOCR이 사용 불가로 보인다. 실측 2026-09-02.
    """
    alone = e.get("alone") or {}
    if not alone:
        return False
    return all(alone.get(n, {}).get("ok") for n in ("torch", "paddle"))


def probe_env(root: Path, name: str, timeout: int = 180) -> dict:
    """환경 하나를 조사한다. 패키지 조사와 엔진 조사를 각각 새 프로세스로 돌려 합친다."""
    py = env_python(root, name)
    result: dict = {
        "name": name,
        "exists": (root / name).exists(),
        "python_path": str(py) if py else None,
    }
    if py is None:
        return result
    pk = _run_probe(py, root, PROBE_PACKAGES, timeout)
    if "probe_error" in pk:
        result["probe_error"] = pk["probe_error"]
        return result
    result.update(pk)
    # torch·paddle이 둘 다 있는데 하나가 죽었다 → 각각 혼자서는 뜨는지 본다 (cuDNN 충돌 판정)
    both = {"torch", "paddle"} <= (set(pk.get("packages", {})) | set(pk.get("errors", {})))
    if both and ({"torch", "paddle"} & set(pk.get("errors", {}))):
        alone = {}
        for name in ("paddle", "torch"):
            alone[name] = _run_probe_alone(py, root, name, timeout)
        result["alone"] = alone
    # .venv는 GPU 환경에서 PaddleOCR 워커로 쓰인다(D-091). 워커는 paddle을 먼저 읽으므로
    # 등록 순서(torch 먼저)의 엔진 조사와 다르게 죽을 수 있다 — 워커를 직접 띄워 본다.
    # 주의: 위 루프가 `name`을 덮어쓴다 — result["name"]으로 판정한다.
    if result["name"] == ".venv" and "paddle" in pk.get("packages", {}):
        result["worker"] = _run_worker_ping(py, root, timeout)
    # .venv-gpu에 torch와 paddle이 둘 다 있으면 서버는 PaddleOCR 워커를 이 환경의 파이썬 +
    # torch 차단으로 먼저 띄운다(D-091 덧붙임) — 그 워커가 실제로 GPU로 뜨는지 직접 본다.
    seen = set(pk.get("packages", {})) | set(pk.get("errors", {}))
    if result["name"] == ".venv-gpu" and {"torch", "paddle"} <= seen:
        result["gpu_worker"] = _run_worker_ping(py, root, timeout, block_torch=True)
    en = _run_probe(py, root, PROBE_ENGINES, timeout)
    result["engines"] = en.get("engines", [])
    if en.get("errors"):
        result.setdefault("errors", {}).update(en["errors"])
    if "probe_error" in en:
        result["engine_probe_error"] = en["probe_error"]
    return result


_GPU_RUNTIME: Optional[bool] = None


def gpu_runtime() -> bool:
    """**지금 프로세스**가 GPU 환경인가 — torch가 CUDA를 보는가 (D-126 덧붙임).

    `has_nvidia_gpu()`는 《이 PC에 GPU가 있는가》(nvidia-smi)이고, 이것은 《이 서버가 .venv-gpu로
    떴는가》다. CPU 환경(.venv)에는 torch가 없어 False. 판독 계획처럼 쪽마다 OCR을 두 번 돌리는 일은
    CPU에서 한 시간이 걸리므로(사용자 지시 2026-09-10) 이 값이 True일 때만 연다. 한 번 재고
    기억한다 — torch import는 무겁다.
    """
    global _GPU_RUNTIME
    if _GPU_RUNTIME is None:
        try:
            import torch

            _GPU_RUNTIME = bool(torch.cuda.is_available())
        except Exception:  # noqa: BLE001 — torch가 없거나 CUDA를 못 보면 CPU 환경
            _GPU_RUNTIME = False
    return _GPU_RUNTIME


GPU_ONLY_MESSAGE = (
    "판독 계획은 GPU 환경에서만 됩니다 — 쪽마다 OCR을 두 번 돌려 CPU에서는 한 시간이 걸립니다. "
    "바탕화면 아이콘(start_server.bat)으로 켠 서버는 GPU 환경(.venv-gpu)을 고릅니다. "
    "지금 서버는 CPU 환경입니다."
)


def has_nvidia_gpu() -> bool:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return False
    try:
        return subprocess.run([exe, "-L"], capture_output=True, timeout=15).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def nvidia_driver_version() -> Optional[str]:
    """NVIDIA 드라이버 판(예: "580.97"). nvidia-smi가 없거나 실패하면 None."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=driver_version", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        first = (out.stdout or "").strip().splitlines()
        return first[0].strip() if out.returncode == 0 and first else None
    except Exception:  # noqa: BLE001
        return None


# CUDA 13 판(torch +cu130·onnxruntime-gpu 1.27 이상·paddlepaddle-gpu cu130)이 요구하는
# 드라이버 최저 판(B-086·D-164).
CUDA13_MIN_DRIVER = 580


def ort_gpu_pin(env: dict) -> str:
    """이 환경에 맞는 onnxruntime-gpu 판.

    torch가 CUDA 12 판(+cu12x)이면 1.26.0, 그 밖은 1.32.0(D-164).

    1.27부터 CUDA 13용이라 옛 cu124 환경에 넣으면 예외 없이 CPU로 떨어진다(Codex 리뷰 2026-12-01).
    torch 판을 모르면 새 판을 권한다 — 새로 만드는 GPU 환경은 CUDA 13이다(user-guide 7-A.6-2).
    """
    torch_v = str((env.get("packages") or {}).get("torch") or "")
    return "1.26.0" if "+cu12" in torch_v else "1.32.0"


def cuda13_driver_too_old(env: dict, driver: Optional[str]) -> bool:
    """이 환경이 CUDA 13 판인데 드라이버가 580 미만인가 — 그러면 GPU를 못 잡고 예외 없이 CPU로 돈다.

    판 표시는 torch 판 꼬리(+cu130), 또는 CUDA를 내세우는 onnxruntime 1.27 이상(CUDA 13용 GPU판)으로
    본다 — torch가 없거나 import에 실패한 GPU 환경도 놓치지 않으려고. 드라이버 판을 모르면 False.
    """
    pk = env.get("packages") or {}
    torch_cu13 = "+cu13" in str(pk.get("torch") or "")
    ort_cu13 = False
    if "CUDAExecutionProvider" in (env.get("ort_providers") or []):
        try:
            major, minor = (int(x) for x in str(pk.get("onnxruntime") or "").split(".")[:2])
            ort_cu13 = (major, minor) >= (1, 27)
        except ValueError:
            ort_cu13 = False
    if not (torch_cu13 or ort_cu13) or not driver:
        return False
    try:
        return int(driver.split(".")[0]) < CUDA13_MIN_DRIVER
    except ValueError:
        return False


def requires_python(root: Path) -> Optional[str]:
    try:
        for ln in (root / "pyproject.toml").read_text(encoding="utf-8").splitlines():
            if ln.strip().startswith("requires-python"):
                return ln.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return None


def diagnose(root: Path) -> dict:
    """프로젝트 전체 진단 보고서."""
    envs = [probe_env(root, n) for n in ENV_NAMES]
    gpu = has_nvidia_gpu()
    # start_server가 고를 환경 (D-078): GPU가 보이고 .venv-gpu가 있으면 그것, 아니면 .venv
    gpu_env = next((e for e in envs if e["name"] == ".venv-gpu"), None)
    chosen = ".venv-gpu" if gpu_env_usable(gpu_env, gpu) else ".venv"
    return {
        "root": str(root),
        "host_python": sys.version.split()[0],
        "platform": platform.system(),
        "nvidia_gpu": gpu,
        "nvidia_driver": nvidia_driver_version() if gpu else None,
        "requires_python": requires_python(root),
        "start_server_picks": chosen,
        "envs": envs,
    }


def gpu_env_usable(gpu_env: Optional[dict], gpu: bool) -> bool:
    """start_server.bat의 선택 규칙.

    GPU가 보이고 .venv-gpu에서 torch(TrOCR)나 paddle 중 하나라도 import되면 그것(D-091),
    아니면 .venv.
    """
    if not (gpu and gpu_env and gpu_env.get("python_path")) or gpu_env.get("probe_error"):
        return False
    pk, err = gpu_env.get("packages", {}), gpu_env.get("errors", {})
    return any(name in pk and name not in err for name in ("torch", "paddle"))


def _torch_breaks_paddleocr(e: dict) -> bool:
    """paddleocr import 실패 원인이 torch DLL인가.

    paddleocr 3.x(paddlex)는 torch가 **설치돼 있으면** import한다(paddlex/utils/env.py).
    그래서 깨진 torch가 있으면 paddleocr까지 못 뜬다 — 실측 2026-09-02: .venv에 torch가
    들어 있고 shm.dll이 WinError 127, .venv-gpu는 cudnn_cnn64_9.dll이 WinError 127.
    """
    err = e.get("errors", {})
    msg = (err.get("paddleocr") or "") + " " + (err.get("torch") or "")
    # torch import 자체가 실패했거나, paddleocr 오류 문구에 torch 경로가 보이면 torch가 원인
    return "paddleocr" in err and ("torch" in err or "torch" in msg.lower())


def _py_tuple(v: Optional[str]) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in (v or "").split(".")[:2])
    except ValueError:
        return ()


def recommend(report: dict) -> list[dict]:
    """보고서에서 권고를 만든다. 각 항목: {"level": "fix"|"warn"|"ok", "text": str}.

    규칙(모두 사용자가 실제로 겪은 것):
      - start_server가 고른 환경에서 paddle import가 실패하거나 PaddleOCR이 사용 불가면 그 이유
      - .venv-gpu가 있는데 파이썬이 3.13 이상이거나 paddle이 죽으면: 지우거나 이름을 바꿔라
      - .venv-gpu가 있는데 GPU가 없으면: 쓰이지 않는다(정리 대상)
      - .venv가 없으면 install 스크립트
      - Windows + 3.13 + paddle 3.x(CPU)는 코드가 의도적으로 막는다 → 3.12로
    """
    recs: list[dict] = []
    envs = {e["name"]: e for e in report["envs"]}
    chosen = report["start_server_picks"]
    is_windows = report.get("platform") == "Windows"
    venv, gpu_env = envs.get(".venv"), envs.get(".venv-gpu")

    if not venv or not venv.get("python_path"):
        recs.append(
            {
                "level": "fix",
                "text": ".venv가 없습니다. install.bat(또는 install.sh)을 먼저 실행하세요.",
            }
        )

    for e in (venv, gpu_env):
        if not e or not e.get("python_path"):
            continue
        tag = f"{e['name']} (Python {e.get('python', '?')})"
        if e.get("probe_error"):
            recs.append({"level": "fix", "text": f"{tag}: 조사 실패 — {e['probe_error'][:200]}"})
            continue
        pyv = _py_tuple(e.get("python"))
        if pyv and pyv >= (3, 13):
            recs.append(
                {
                    "level": "fix",
                    "text": f"{tag}: paddlepaddle 휠은 3.12까지입니다"
                    f"(requires-python {report.get('requires_python')}). "
                    "이 환경은 PaddleOCR을 쓸 수 없습니다. 3.12로 다시 만드세요.",
                }
            )
        err = e.get("errors", {})
        if cuda13_driver_too_old(e, report.get("nvidia_driver")):
            recs.append(
                {
                    "level": "fix",
                    "text": f"{tag}: CUDA 13 판 GPU 환경은 NVIDIA 드라이버 "
                    f"{CUDA13_MIN_DRIVER} 이상이 필요한데 지금 드라이버는 "
                    f"{report['nvidia_driver']}입니다. "
                    "이대로면 GPU를 잡지 못해 OCR 엔진이 CPU로 돌거나 쓸 수 없게 됩니다. "
                    "NVIDIA 누리집이나 GeForce Experience·"
                    "NVIDIA 앱에서 드라이버를 올리세요.",
                }
            )
        # onnxruntime 셋(みんなで翻刻·NDL古典籍 Lite·NDLOCR)은 GPU판이어야 GPU로 돈다(2026-09-10).
        # GPU 환경에 CPU판이 남아 있으면 《GPU PC인데 みんなで翻刻이 한 쪽 22초》가 된다.
        prov = e.get("ort_providers")
        if (
            e.get("name") == ".venv-gpu"
            and prov is not None
            and "CUDAExecutionProvider" not in prov
        ):
            recs.append(
                {
                    "level": "warn",
                    "text": f"{tag}: onnxruntime이 CPU판입니다 — "
                    "みんなで翻刻·NDL古典籍 Lite·NDLOCR이 "
                    "CPU로 돕니다(みんなで翻刻 한 쪽 22초, GPU면 6초). GPU판으로 바꾸려면: "
                    "`uv pip uninstall --python .venv-gpu\\Scripts\\python.exe onnxruntime` 뒤 "
                    "`uv pip install --python .venv-gpu\\Scripts\\python.exe "
                    f"onnxruntime-gpu=={ort_gpu_pin(e)}` "
                    "(둘을 같이 두면 서로 덮어씁니다 — 반드시 빼고 넣으세요. "
                    "판은 이 환경의 CUDA 판에 맞춘 것입니다 — "
                    "CUDA 13용(1.27 이상)을 CUDA 12 환경에 넣으면 CPU로 떨어집니다).",
                }
            )
        if cudnn_conflict(e):
            # 충돌은 《한 프로세스》의 일이다 — 서버는 PaddleOCR을 이 환경의 별도 자식
            # 프로세스(torch 차단)로 GPU에서 돌린다(D-091 덧붙임). torch를 지우라는 옛 권고는
            # NDL古典籍 Full을 죽인다.
            gw = e.get("gpu_worker") or {}
            if gw.get("available") and gw.get("gpu"):
                recs.append(
                    {
                        "level": "ok",
                        "text": f"{tag}: torch와 paddle은 한 프로세스에 같이 못 올리지만"
                        "(cuDNN DLL 판이 다름), 서버는 PaddleOCR을 이 환경의 별도 자식 "
                        "프로세스(torch 차단)로 띄워 "
                        "GPU에서 돌립니다(D-091 덧붙임). 고칠 것 없음.",
                    }
                )
            else:
                why = (gw.get("reason") or "확인하지 못함")[:160]
                recs.append(
                    {
                        "level": "warn",
                        "text": f"{tag}: torch와 paddle이 각각 혼자서는 뜨지만 한 프로세스에서는 "
                        "둘 중 하나가 죽습니다(cuDNN DLL 판이 다름). "
                        "서버는 PaddleOCR을 이 환경의 자식 "
                        "프로세스(torch 차단)로 GPU에서 돌리려 하지만 그 워커가 뜨지 "
                        f"않았습니다 — {why}. "
                        "그러면 .venv(CPU) 자식 프로세스로 내려가 느립니다. torch는 지우지 마세요"
                        "(NDL古典籍 Full이 씁니다).",
                    }
                )
            continue
        if _torch_breaks_paddleocr(e):
            cause = (err.get("torch") or err.get("paddleocr") or "")[:120]
            if e["name"] == ".venv":
                recs.append(
                    {
                        "level": "fix",
                        "text": f"{tag}: 깨진 torch 때문에 paddleocr이 못 뜹니다 ({cause}). "
                        "torch는 CPU 번들에 없는 패키지입니다 — 설치 폴더에서 `uv sync`를 한 번 "
                        "돌리면 torch가 빠지고 paddleocr이 살아납니다.",
                    }
                )
            else:
                recs.append(
                    {
                        "level": "fix",
                        "text": f"{tag}: 깨진 torch(cuDNN DLL) 때문에 paddleocr이 못 뜹니다. "
                        "PaddleOCR만 GPU로 쓸 거면 `.venv-gpu\\Scripts\\python -m pip uninstall -y "
                        "torch torchvision`. NDL古典籍 TrOCR도 쓸 거면 user-guide §7-A.6-2의 "
                        "명령으로 GPU 환경을 다시 만드세요(CUDA 13 판).",
                    }
                )
            continue
        if "paddle" in err:
            recs.append({"level": "fix", "text": f"{tag}: paddle import 실패 — {err['paddle']}"})
        elif "paddleocr" in err:
            recs.append(
                {"level": "fix", "text": f"{tag}: paddleocr import 실패 — {err['paddleocr']}"}
            )
        if "cv2" in err:
            recs.append(
                {
                    "level": "fix",
                    "text": f"{tag}: cv2 import 실패 — {err['cv2']} "
                    "(opencv 배포판 충돌: contrib판 하나만 남기세요)",
                }
            )
        for eng in e.get("engines", []):
            if eng.get("engine_id") == "paddleocr" and not eng.get("available"):
                recs.append(
                    {
                        "level": "fix",
                        "text": f"{tag}: PaddleOCR 사용 불가 — {eng.get('reason') or '이유 없음'}",
                    }
                )

    worker = (venv or {}).get("worker")
    worker_dead = bool(worker) and not worker.get("available")
    if worker_dead:
        why = (worker.get("reason") or "이유 없음")[:160]
        if "torch" in venv.get("packages", {}):
            recs.append(
                {
                    "level": "fix",
                    "text": ".venv: PaddleOCR 워커(paddle → paddleocr 순서)가 죽습니다 — "
                    f"{why}. .venv에 든 GPU torch가 원인입니다(paddleocr이 torch를 끌어옴). "
                    "엔진 목록 조사는 torch를 먼저 읽어 통과하지만 서버의 워커는 이 순서라 "
                    "PaddleOCR이 사용 불가로 뜹니다. 설치 폴더에서 `uv sync`를 돌려 torch를 "
                    "빼세요.",
                }
            )
        else:
            recs.append({"level": "fix", "text": f".venv: PaddleOCR 워커 ping 실패 — {why}"})
    # Windows만 — Linux·macOS의 start_server.sh는 .venv-gpu를 쓰지 않고 .venv 하나로 돌아,
    # 그쪽의 GPU torch는 .venv에 classical-gpu extra로 들어가는 것이 정상이다(D-165).
    if is_windows and venv and venv.get("python_path") and "torch" in venv.get("packages", {}):
        recs.append(
            {
                "level": "warn",
                "text": ".venv에 torch가 들어 있습니다. CPU 번들에는 없는 패키지라 `uv sync`가 "
                "빼 버립니다. GPU 스택은 .venv-gpu에만 두세요(D-078).",
            }
        )
    if gpu_env and gpu_env.get("python_path"):
        if not report.get("nvidia_gpu"):
            recs.append(
                {
                    "level": "warn",
                    "text": ".venv-gpu가 있지만 NVIDIA GPU가 보이지 않아 start_server는 "
                    ".venv를 씁니다. .venv-gpu는 쓰이지 않으니 지워도 됩니다(디스크 수 GB).",
                }
            )
        else:
            bad = (not gpu_env_usable(gpu_env, True)) or _py_tuple(gpu_env.get("python")) >= (3, 13)
            if bad:
                recs.append(
                    {
                        "level": "fix",
                        "text": "GPU가 보이지만 .venv-gpu에서 paddle·paddleocr이 뜨지 않아 "
                        "start_server는 .venv(CPU)로 뜁니다. GPU로 OCR하려면 위 항목대로 "
                        ".venv-gpu를 고치세요. 안 쓸 거면 지워도 됩니다.",
                    }
                )
    if chosen == ".venv" and venv and venv.get("python_path") and not venv.get("probe_error"):
        pe = next((x for x in venv.get("engines", []) if x.get("engine_id") == "paddleocr"), None)
        if pe and pe.get("available") and not worker_dead:
            recs.append(
                {
                    "level": "ok",
                    "text": f".venv (Python {venv.get('python')}): PaddleOCR 사용 가능. "
                    "start_server가 이 환경을 씁니다.",
                }
            )
    if is_windows and any(
        _py_tuple(e.get("python")) >= (3, 13) for e in report["envs"] if e.get("python")
    ):
        recs.append(
            {
                "level": "warn",
                "text": "Windows + Python 3.13 + PaddlePaddle 3.x(CPU) 조합은 OneDNN 오류로 "
                "코드가 막습니다(D-059). 3.12를 쓰세요.",
            }
        )
    return recs


def _gpu_label(report: dict) -> str:
    """보고서 머리의 GPU 칸 — 드라이버 판을 알면 함께 보인다(CUDA 13은 580 이상, D-164)."""
    if report.get("nvidia_driver"):
        return f"있음(드라이버 {report['nvidia_driver']})"
    return "있음" if report.get("nvidia_gpu") else "없음"


def format_report(report: dict, recs: list[dict]) -> str:
    lines = [
        "── 환경 진단 ──",
        f"폴더: {report['root']}",
        f"OS: {report['platform']} · NVIDIA GPU: "
        f"{_gpu_label(report)} · "
        f"requires-python: {report.get('requires_python')}",
        f"start_server가 고를 환경: {report['start_server_picks']}",
        "",
    ]
    for e in report["envs"]:
        if not e.get("python_path"):
            lines.append(f"[{e['name']}] 없음")
            continue
        lines.append(f"[{e['name']}] Python {e.get('python', '?')}  ({e['python_path']})")
        if e.get("probe_error"):
            lines.append(f"    조사 실패: {e['probe_error'][:300]}")
            continue
        pk = e.get("packages", {})
        lines.append(
            "    paddle "
            + pk.get("paddle", "—")
            + (" (CUDA)" if e.get("paddle_cuda") else "")
            + " · paddleocr "
            + pk.get("paddleocr", "—")
            + " · onnxruntime "
            + pk.get("onnxruntime", "—")
            + " · torch "
            + pk.get("torch", "—")
            + " · cv2 "
            + pk.get("cv2", "—")
        )
        if e.get("ort_providers") is not None:
            lines[-1] += " · onnxruntime " + (
                "GPU판(CUDA)" if "CUDAExecutionProvider" in e["ort_providers"] else "CPU판"
            )
        for name, err in e.get("errors", {}).items():
            lines.append(f"    ✗ {name}: {err}")
        for name, res in (e.get("alone") or {}).items():
            state = (
                "혼자서는 뜸" if res.get("ok") else f"혼자서도 실패: {res.get('error', '')[:120]}"
            )
            lines.append(f"    ({name} 단독 import: {state})")
        for eng in e.get("engines", []):
            mark = "✓" if eng.get("available") else "✗"
            reason = (
                f" — {eng['reason']}" if (not eng.get("available") and eng.get("reason")) else ""
            )
            lines.append(f"    {mark} {eng['engine_id']}{reason}")
        w = e.get("worker")
        if w:
            if w.get("available"):
                lines.append(
                    f"    ✓ paddle 워커 ping (paddle→paddleocr 순서, paddle {w.get('paddle')})"
                )
            else:
                lines.append(f"    ✗ paddle 워커 ping — {(w.get('reason') or '')[:200]}")
        gw = e.get("gpu_worker")
        if gw:
            if gw.get("available"):
                dev = "GPU" if gw.get("gpu") else "CPU"
                lines.append(
                    f"    ✓ paddle GPU 워커 ping (torch 차단, paddle {gw.get('paddle')}, {dev})"
                )
            else:
                lines.append(f"    ✗ paddle GPU 워커 ping — {(gw.get('reason') or '')[:200]}")
        lines.append("")
    lines.append("── 권고 ──")
    if not recs:
        lines.append("문제를 찾지 못했습니다.")
    for r in recs:
        icon = {"fix": "▶ 고칠 것", "warn": "△ 참고", "ok": "✓"}[r["level"]]
        lines.append(f"{icon}: {r['text']}")
    return "\n".join(lines)

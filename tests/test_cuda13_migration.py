"""GPU 스택 CUDA 13 이전(B-086, 2026-12-01)의 회귀.

실제 GPU·드라이버 없이 지킬 수 있는 셋을 고정한다. 실제 GPU 동작은 `scripts/gpu_smoke.py`로 잰다
(이 시험은 그 자리를 대신하지 않는다).

1. paddle 3.4.0(cu130)은 공용 DLL 폴더 `nvidia/cu13/bin/x86_64`를 못 찾는다 —
   워커가 그 폴더를 넣는다.
2. CUDA 13 판은 드라이버 580 이상이 필요하다 — 모자라면 doctor가 고치라고 한다.
3. NDL古典籍 Full의 RTMDet 탐지기는 Lite처럼 ort_device()를 받는다 —
   빠져 있어 GPU 환경에서도 CPU로 돌았다.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

from src.core.env_doctor import cuda13_driver_too_old, recommend
from src.ocr.cuda_dlls import cu13_dll_dir, ensure_cu13_dll_dir

ROOT = Path(__file__).resolve().parent.parent


# ── 1. DLL 폴더 ─────────────────────────────────────────────────────────


def test_cu13_dll_dir_found_and_put_on_path(tmp_path, monkeypatch):
    site = tmp_path / "site-packages"
    dll_dir = site / "nvidia" / "cu13" / "bin" / "x86_64"
    dll_dir.mkdir(parents=True)
    added = []
    monkeypatch.setattr(os, "add_dll_directory", lambda p: added.append(p), raising=False)
    monkeypatch.setenv("PATH", "C:\\Windows")

    got = ensure_cu13_dll_dir(
        [str(tmp_path / "none"), str(site)], platform="win32", torch_here=False
    )

    assert got == str(dll_dir)
    assert added == [str(dll_dir)]
    # PATH 끝에 붙는다 — paddle은 LoadLibrary를 PATH 검색으로 부르고,
    # 앞의 다른 CUDA는 밀어내지 않는다
    assert os.environ["PATH"].split(os.pathsep)[-1] == str(dll_dir)
    assert os.environ["PATH"].split(os.pathsep)[0] == "C:\\Windows"


def test_cu13_dll_dir_absent_or_not_windows_does_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "X")
    assert cu13_dll_dir([str(tmp_path)]) is None
    assert ensure_cu13_dll_dir([str(tmp_path)], platform="win32", torch_here=False) is None
    (tmp_path / "nvidia" / "cu13" / "bin" / "x86_64").mkdir(parents=True)
    assert ensure_cu13_dll_dir([str(tmp_path)], platform="linux", torch_here=False) is None
    assert os.environ["PATH"] == "X"


def test_torch_process_never_gets_cu13_dir(tmp_path, monkeypatch):
    """torch를 쓸 수 있는 프로세스(서버)에는 폴더를 넣지 않는다 — 서버도 PaddleOcrEngine()을 만들 때
    장치 판정에서 이 함수를 부른다(2026-12-01 리뷰 지적: 서버 PATH에 cu13 폴더가 붙었다)."""
    (tmp_path / "nvidia" / "cu13" / "bin" / "x86_64").mkdir(parents=True)
    added = []
    monkeypatch.setattr(os, "add_dll_directory", lambda p: added.append(p), raising=False)
    monkeypatch.setenv("PATH", "X")
    assert ensure_cu13_dll_dir([str(tmp_path)], platform="win32", torch_here=True) is None
    assert added == [] and os.environ["PATH"] == "X"


def test_auto_detect_blocks_when_torch_loaded_or_installed(tmp_path, monkeypatch):
    """torch_here를 주지 않아도 스스로 판정한다 — 읽힌 torch, 깔리기만 한 torch 둘 다 막는다."""
    import importlib.util
    import sys
    import types

    import src.ocr.cuda_dlls as cd

    (tmp_path / "nvidia" / "cu13" / "bin" / "x86_64").mkdir(parents=True)
    monkeypatch.setattr(os, "add_dll_directory", lambda p: None, raising=False)
    monkeypatch.setenv("PATH", "X")
    monkeypatch.setitem(sys.modules, "torch", types.ModuleType("torch"))  # 읽힌 torch
    assert cd.ensure_cu13_dll_dir([str(tmp_path)], platform="win32") is None
    monkeypatch.delitem(sys.modules, "torch")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())  # 깔리기만 한 torch
    assert cd.ensure_cu13_dll_dir([str(tmp_path)], platform="win32") is None
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)  # torch 없음 → 넣는다
    assert cd.ensure_cu13_dll_dir([str(tmp_path)], platform="win32") is not None
    assert os.environ["PATH"].endswith("x86_64")


def test_torch_usable_here_respects_worker_block(monkeypatch):
    import sys

    from src.ocr.cuda_dlls import torch_usable_here

    monkeypatch.setitem(sys.modules, "torch", None)  # 워커가 하는 막기
    assert torch_usable_here() is False


def test_worker_adds_dll_dir_before_any_paddle_import():
    """paddle_worker.py는 paddle을 부르는 엔진을 import하기 전에 폴더를 넣어야 한다."""
    src = (ROOT / "src" / "ocr" / "paddle_worker.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    call_line = next(
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "ensure_cu13_dll_dir"
    )
    paddle_lines = [
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom))
        and (
            any(a.name.startswith("paddle") for a in n.names)
            or (getattr(n, "module", "") or "").startswith(("paddle", "ocr.paddleocr_engine"))
        )
    ]
    assert paddle_lines and call_line < min(paddle_lines)


# ── 2. 드라이버 ─────────────────────────────────────────────────────────


def _gpu_env(torch_v):
    return {
        "name": ".venv-gpu",
        "exists": True,
        "python": "3.12.13",
        "python_path": ".venv-gpu/Scripts/python.exe",
        "platform": "Windows",
        "packages": {"paddle": "3.4.0", "paddleocr": "3.7.0", "torch": torch_v},
        "errors": {},
        "engines": [{"engine_id": "paddleocr", "available": True, "reason": None}],
        "ort_providers": ["CUDAExecutionProvider", "CPUExecutionProvider"],
    }


def _report(env, driver):
    return {
        "root": "C:/ctb",
        "host_python": "3.12.13",
        "platform": "Windows",
        "nvidia_gpu": True,
        "nvidia_driver": driver,
        "requires_python": ">=3.10,<3.13",
        "start_server_picks": ".venv-gpu",
        "envs": [env],
    }


def test_old_driver_with_cuda13_env_is_a_fix():
    env = _gpu_env("2.14.1+cu130")
    assert cuda13_driver_too_old(env, "566.36")
    recs = recommend(_report(env, "566.36"))
    fix = [r["text"] for r in recs if r["level"] == "fix" and "드라이버" in r["text"]]
    assert fix and "580" in fix[0] and "566.36" in fix[0]


def test_old_driver_with_cuda13_onnxruntime_but_no_torch_is_a_fix():
    env = _gpu_env(None)
    env["packages"]["onnxruntime"] = "1.32.0"
    assert cuda13_driver_too_old(env, "566.36")
    env["packages"]["onnxruntime"] = "1.26.0"  # CUDA 12용
    assert not cuda13_driver_too_old(env, "566.36")


def test_new_driver_or_old_stack_or_unknown_driver_is_quiet():
    assert not cuda13_driver_too_old(_gpu_env("2.14.1+cu130"), "580.97")
    assert not cuda13_driver_too_old(_gpu_env("2.6.0+cu124"), "566.36")  # 옛 판은 해당 없음
    assert not cuda13_driver_too_old(_gpu_env("2.14.1+cu130"), None)  # 모르면 판정하지 않는다
    recs = recommend(_report(_gpu_env("2.14.1+cu130"), "580.97"))
    assert not any("드라이버" in r["text"] and r["level"] == "fix" for r in recs)


# ── 3. NDL古典籍 Full 탐지기 장치 ───────────────────────────────────────


def test_full_engine_rtmdet_gets_ort_device():
    """RTMDet의 device 기본값은 "CPU"다. Full 엔진이 넘기지 않아 GPU 환경에서도 CPU로 돌았다."""
    src = (ROOT / "src" / "ocr" / "ndlkotenocr_full_engine.py").read_text(encoding="utf-8")
    calls = [
        n
        for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "RTMDet"
    ]
    assert calls, "RTMDet 생성 자리를 찾지 못했다"
    for c in calls:
        dev = next((k.value for k in c.keywords if k.arg == "device"), None)
        assert isinstance(dev, ast.Call) and getattr(dev.func, "id", None) == "ort_device"


# ── 5. Linux torch의 CUDA 런타임 (D-165) ────────────────────────────────


def _linux_pins() -> dict[str, str]:
    """pyproject classical-gpu에서 `sys_platform == 'linux'` 전용 고정(==)을 {이름: 판}으로."""
    import re

    import tomllib

    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pins = {}
    for spec in data["project"]["optional-dependencies"]["classical-gpu"]:
        req, _, marker = spec.partition(";")
        if "sys_platform == 'linux'" not in marker or "win32" in marker:
            continue
        m = re.match(r"\s*([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?\s*==\s*([^\s,]+)\s*$", req)
        if m:
            pins[m.group(1)] = m.group(2)
    return pins


def test_linux_torch_runtime_pins_are_in_lock_and_match_torch():
    """Linux torch 휠의 CUDA 런타임 요구가 lock에 그대로 있는가.

    uv는 한 판의 휠 메타데이터를 하나로 보는데 torch 2.14.1+cu130의 Windows 휠에는
    Linux 요구가 없어 lock에서 통째로 빠졌다 — Linux에서 `import torch`가
    libnvshmem_host.so.3 없음으로 죽었다(2026-12-01 WSL). 그래서 pyproject에 직접 적었다.
    torch를 올리면 이 시험이 깨져 그 값도 함께 고치게 한다.
    """
    import tomllib

    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    by_name: dict[str, set[str]] = {}
    for pkg in lock["package"]:
        by_name.setdefault(pkg["name"], set()).add(pkg["version"])

    cu130_torch = {v for v in by_name.get("torch", set()) if v.endswith("+cu130")}
    assert cu130_torch == {"2.14.1+cu130"}, (
        f"cu130 torch가 {sorted(cu130_torch)}로 바뀌었다 — 그 판 Linux 휠 METADATA의 "
        "nvidia-*·cuda-toolkit·triton 요구로 pyproject classical-gpu의 linux 고정을 고친 뒤 "
        "이 값을 바꾼다"
    )
    pins = _linux_pins()
    for name in ("nvidia-cudnn-cu13", "nvidia-nvshmem-cu13", "nvidia-nccl-cu13", "cuda-toolkit"):
        assert name in pins, f"{name} Linux 고정이 pyproject에 없다"
    from packaging.version import Version

    for name, ver in pins.items():
        have = by_name.get(name, set())
        assert any(Version(v) == Version(ver) for v in have), (
            f"lock에 {name}=={ver}가 없다(있는 판: {sorted(have)})"
        )

    # `==`가 아닌 범위 고정(triton~=·cuda-bindings>=,<)도 lock에 그 범위의 판이 있어야 한다.
    # 위 _linux_pins()는 `==`만 모아 이 둘이 lock에서 빠져도 초록이었다(Codex 리뷰 2026-12-01).
    from packaging.requirements import Requirement

    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    ranged = {}
    for spec in data["project"]["optional-dependencies"]["classical-gpu"]:
        req = Requirement(spec)
        if req.marker and "linux" in str(req.marker) and "win32" not in str(req.marker):
            ranged[req.name] = req.specifier
    for name in ("triton", "cuda-bindings"):
        assert name in ranged, f"{name} Linux 고정이 pyproject에 없다"
        have = by_name.get(name, set())
        assert any(Version(v) in ranged[name] for v in have), (
            f"lock에 {name}{ranged[name]}에 맞는 판이 없다(있는 판: {sorted(have)})"
        )

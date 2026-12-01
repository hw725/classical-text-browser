#!/usr/bin/env python3
"""GPU 스모크 — 설치된 OCR 엔진마다 실제 쪽 그림 한 장을 읽혀
《어느 장치로 돌았나》와 결과 지문을 남긴다.

사용법(GPU 환경은 uv run 금지 — python 직접):
    .venv-gpu\\Scripts\\python.exe scripts/gpu_smoke.py --image 쪽.png --out before.json
    .venv-gpu\\Scripts\\python.exe scripts/gpu_smoke.py --pdf 책.pdf --page 4 --out after.json
    .venv-gpu\\Scripts\\python.exe scripts/gpu_smoke.py --compare before.json after.json

왜 있는가 (B-086):
    GPU 스택(torch·paddlepaddle-gpu·onnxruntime-gpu)을 올리면 엔진은 예외 없이 **CPU로 떨어진다** —
    onnxruntime은 CUDA DLL을 못 찾으면 경고만 내고 CPU 세션을 만들고, PaddleOCR 워커는 GPU를 못 잡아도
    CPU로 돈다. 《available》이나 get_available_providers()로는 이것이 안 보인다. 그래서 실제로 한 장을
    읽힌 뒤 **만들어진 세션의 providers**(onnxruntime), **할당된 CUDA 메모리**(torch), **워커가 보고한
    장치**(PaddleOCR)를 잰다. 결과 지문(줄 수·글자 SHA-256)은 판을 올리기 전후를 견주는 데 쓴다 —
    부동소수 차이로 한두 줄이 달라질 수 있으니 지문이 다르면 글을 직접 본다.

출력: {engine_id: {"ok", "device", "lines", "chars", "sha", "seconds", "sample", "error"}}
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from core.console import force_utf8_console  # noqa: E402

force_utf8_console()


def _page_png(args) -> bytes:
    """--image면 그 파일, --pdf면 그 쪽을 2배로 렌더한 PNG 바이트."""
    if args.image:
        return Path(args.image).read_bytes()
    import fitz

    with fitz.open(args.pdf) as doc:
        page = doc[args.page - 1]
        return page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")  # 독립 PDF라 서고 회전과 무관


def _ort_sessions() -> dict[int, tuple[str, str]]:
    """지금 살아 있는 onnxruntime 세션 {id: (모델 파일 이름, 첫 provider)} — 실제로 어느 장치에 올라갔는가."""
    try:
        import onnxruntime as ort
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for obj in gc.get_objects():
        try:
            if isinstance(obj, ort.InferenceSession):
                name = Path(str(getattr(obj, "_model_path", "") or "?")).name
                out[id(obj)] = (name, obj.get_providers()[0].replace("ExecutionProvider", ""))
        except Exception:  # noqa: BLE001
            continue
    return out


def _torch_cuda_bytes() -> int:
    if "torch" not in sys.modules or sys.modules["torch"] is None:
        return 0
    try:
        import torch

        return int(torch.cuda.memory_allocated()) if torch.cuda.is_available() else 0
    except Exception:  # noqa: BLE001
        return 0


def _device(engine, before_sessions: dict, before_torch: int) -> str:
    """엔진 하나를 돌린 뒤 새로 생긴 것으로 장치를 판정한다 — 세션마다 《모델:장치》, torch는 늘어난 CUDA 메모리."""
    info = getattr(engine, "_worker_info", None)
    if isinstance(info, dict) and "gpu" in info:
        return "gpu(paddle 워커)" if info.get("gpu") else "cpu(paddle 워커)"
    parts = [f"{n}:{p}" for k, (n, p) in _ort_sessions().items() if k not in before_sessions]
    grown = _torch_cuda_bytes() - before_torch
    if grown > 0:
        parts.append(f"torch:cuda+{grown // (1 << 20)}MB")
    if not parts and getattr(engine, "_use_gpu", None) is not None:
        parts.append("paddle:gpu" if engine._use_gpu else "paddle:cpu")
    return " ".join(parts) or "알 수 없음(cpu로 보임)"


def _reason(item: dict) -> str:
    """엔진이 사용 불가인 이유 — list_engines() 항목의 `unavailable_reason`(ocr/base.py::get_info).

    처음엔 reg.get_engine()으로 엔진을 꺼내 읽었는데, 레지스트리는 사용 불가 엔진에 예외를 던져
    이유가 언제나 《이유 없음(OcrEngineUnavailableError)》로 사라졌다(Codex 리뷰 2026-12-01).
    """
    return item.get("unavailable_reason") or "이유 없음"


def run(args) -> dict:
    # start_server.bat과 같게 PaddleOCR 워커의 CPU 대비 파이썬을 .venv로 둔다 — Windows만.
    # Linux(start_server.sh)는 워커를 쓰지 않고 한 프로세스로 돈다. 여기에 Windows 경로를 박아 두었더니
    # Linux에서 없는 파이썬을 워커로 잡아 PaddleOCR이 《사용 불가》로 나왔다(2026-12-01 WSL).
    if sys.platform == "win32":
        os.environ.setdefault("CTB_PADDLE_PYTHON", str(ROOT / ".venv" / "Scripts" / "python.exe"))
    from ocr.registry import OcrEngineRegistry

    image = _page_png(args)
    reg = OcrEngineRegistry()
    reg.auto_register()
    wanted = set(args.engines.split(",")) if args.engines else None
    report: dict = {"python": sys.executable, "image_bytes": len(image), "engines": {}}
    for item in reg.list_engines():
        eid = item["engine_id"]
        if wanted and eid not in wanted:
            continue
        # 《일부러 뺀 것》(LLM 엔진 — 바깥 호출)과 《사용 불가》를 가른다. 판을 올린 뒤 엔진이 사용 불가가
        # 되는 것이 바로 잡아야 할 회귀라, 둘을 한 문구로 묶으면 비교가 그것을 통과시킨다(Codex 리뷰 2026-12-01).
        if eid.startswith("llm"):
            report["engines"][eid] = {"ok": False, "status": "skipped", "error": "LLM 엔진(건너뜀)"}
            continue
        if not item.get("available"):
            report["engines"][eid] = {
                "ok": False,
                "status": "unavailable",
                "error": f"사용 불가: {_reason(item)}"[:300],
            }
            print(eid, report["engines"][eid], flush=True)
            continue
        eng = reg.get_engine(eid)
        n_sess, n_torch = _ort_sessions(), _torch_cuda_bytes()
        try:
            eng.recognize(image)  # 첫 호출 — 모델 올리기 포함
            t0 = time.perf_counter()
            res = eng.recognize(image)
            sec = time.perf_counter() - t0
            text = "\n".join(ln.text for ln in res.lines)
            report["engines"][eid] = {
                "ok": True,
                "status": "ok",
                "device": _device(eng, n_sess, n_torch),
                "lines": len(res.lines),
                "chars": len(text),
                "sha": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
                "seconds": round(sec, 2),
                "sample": text[:60],
                "text": text,  # 지문이 다를 때 줄 단위로 견주려고
            }
        except Exception as e:  # noqa: BLE001
            report["engines"][eid] = {
                "ok": False,
                "status": "failed",
                "error": f"{type(e).__name__}: {e}"[:300],
            }
        print(eid, report["engines"][eid], flush=True)
    return report


def _status(r: dict) -> str:
    """보고서 항목의 상태. status가 없는 옛 보고서(2026-12-01 이전)는 ok·오류 문구로 짐작한다 —
    옛 문구는 LLM과 사용 불가를 한데 묶었으므로 LLM 엔진 id만 skipped로 본다."""
    if r.get("status"):
        return r["status"]
    if r.get("ok"):
        return "ok"
    if not r:
        return "missing"
    return "unavailable" if "건너뜀" in str(r.get("error")) else "failed"


def compare(a_path: str, b_path: str) -> int:
    a = json.loads(Path(a_path).read_text(encoding="utf-8"))["engines"]
    b = json.loads(Path(b_path).read_text(encoding="utf-8"))["engines"]
    bad = 0
    for eid in sorted(set(a) | set(b)):
        x, y = a.get(eid, {}), b.get(eid, {})
        same = x.get("sha") == y.get("sha")
        dev = str(y.get("device"))
        # 하나라도 GPU에 올라갔으면 통과로 센다 — みんなで翻刻의 int8 디코더처럼 상류가 일부러 CPU에 두는
        # 세션이 있다. 어느 세션이 CPU인지는 장치 열에 그대로 보이니 사람이 읽는다.
        gpu = "CUDA" in dev or "cuda" in dev or "gpu" in dev
        # 실패로 세는 것: 뒤 실행에서 일부러 뺀 것(LLM)이 아닌데 돌지 않았거나 GPU에 안 올라감.
        # 앞에서 돌던 엔진이 뒤에 《사용 불가》가 된 것도 여기 걸린다. 앞뒤 모두 사용 불가인 엔진
        # (그 PC에 안 깐 엔진)만 넘어간다. 옛 보고서에 status가 없으면 ok로 읽는다.
        y_status, x_status = _status(y), _status(x)
        if y_status == "skipped" or (y_status == "unavailable" and x_status in ("unavailable", "missing")):
            pass
        elif not (y_status == "ok" and gpu):
            bad += 1
        print(
            f"{eid:24} 전 {x.get('device', '-')} {x.get('lines', '-')}줄 {x.get('seconds', '-')}s"
            f" → 후 {y.get('device', y.get('error', '-'))} {y.get('lines', '-')}줄 {y.get('seconds', '-')}s"
            f"  글자 {'같음' if same else '다름'}"
        )
    return 1 if bad else 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--image")
    p.add_argument("--pdf")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--engines", help="쉼표로 나눈 엔진 id (기본: 설치된 것 전부)")
    p.add_argument("--out")
    p.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"))
    args = p.parse_args()
    if args.compare:
        return compare(*args.compare)
    if not (args.image or args.pdf):
        p.error("--image 또는 --pdf 가 필요합니다")
    report = run(args)
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    # 돌리려다 예외가 난 엔진이 있으면 1 — 사용 불가·건너뜀은 비교(--compare)가 판정한다
    return 1 if any(v.get("status") == "failed" for v in report["engines"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())

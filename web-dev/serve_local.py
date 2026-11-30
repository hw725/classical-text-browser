"""웹 판을 이 PC에서 띄우는 작은 정적 서버(개발·검증용).

왜 파이썬 기본 `http.server`를 그대로 쓰지 않는가:
  wasm 다중 스레드는 《교차 출처 격리》가 있어야 켜진다 — 응답마다
  `Cross-Origin-Opener-Policy: same-origin`과
  `Cross-Origin-Embedder-Policy: require-corp`가 붙어야 한다.
  배포(Netlify)에서는 저장소 루트의 `netlify.toml`이 머리를 붙인다. 여기서는 **그 파일을 읽어**
  같은 규칙(경로 맞춤·순서)으로 똑같이 붙인다 — 로컬에서 본 것과 배포된 것이 달라지지 않게.
  머리의 정본은 `netlify.toml` 하나다.

  `--models`를 주면 이 PC의 로컬 앱 모델 캐시를 `/_local-models/…`로 내보낸다. 주소에
  `?models=local`을 붙이면 웹 판이 바깥(GitHub) 대신 여기서 모델을 받는다.

쓰는 법(PowerShell, 저장소 폴더에서):
  uv run python web-dev/serve_local.py --models
  → 브라우저에서 http://127.0.0.1:8791/?models=local

127.0.0.1에만 묶는다 — 다른 기기에서 접속하지 못한다.

이 파일이 `web/` 밖(`web-dev/`)에 있는 까닭: `web/`가 통째로 배포된다.
netlify.toml에는 publish 폴더에서 파일을 빼는 규칙이 없으므로,
개발용 파일은 배포 폴더에 두지 않는다.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import mimetypes
import sys
from pathlib import Path

import tomllib

REPO = Path(__file__).resolve().parent.parent
WEB_DIR = REPO / "web"
NETLIFY_TOML = REPO / "netlify.toml"
CACHE = Path.home() / ".cache" / "classical-text-browser"
LOCAL_MODEL_DIRS = {
    "ndlocr": CACHE / "ndlocr-models",
    "koten": CACHE / "ndlkotenocr-models",
    # PaddleOCR 한국어: 로컬 앱은 ONNX를 쓰지 않으므로 웹 판 검증용으로 따로 받아 둔 자리
    # (Hugging Face 커밋 고정 주소에서 받은 inference.onnx를 det_/rec_ 앞붙이로 저장했다)
    "paddle": CACHE / "paddle-web",
}
# 웹 판 모델 표의 파일 이름 → 위 폴더 안의 실제 이름(같으면 적지 않는다)
LOCAL_MODEL_ALIASES = {
    "paddle": {
        "PP-OCRv5_mobile_det.onnx": "det_inference.onnx",
        "korean_PP-OCRv5_mobile_rec.onnx": "rec_inference.onnx",
    },
}


def load_header_rules(path: Path = NETLIFY_TOML) -> list[tuple[str, dict[str, str]]]:
    """netlify.toml의 [[headers]] 규칙을 (for, values) 목록으로 읽는다(적힌 순서대로)."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return [(r["for"], dict(r.get("values", {}))) for r in data.get("headers", [])]


def path_matches(pattern: str, path: str) -> bool:
    """Netlify 경로 맞춤의 쓰는 부분만: 끝의 `*`는 그 아래 전부, 그 밖은 정확히 같은 경로."""
    if pattern.endswith("/*"):
        return path.startswith(pattern[:-1]) or path == pattern[:-2]
    return path == pattern


def headers_for(path: str, rules: list[tuple[str, dict[str, str]]]) -> dict[str, str]:
    """요청 경로에 맞는 규칙을 모두 모은다. 같은 이름이 둘이면 뒤 규칙이 이긴다."""
    out: dict[str, str] = {}
    for pattern, values in rules:
        if path_matches(pattern, path):
            out.update(values)
    return out


class Handler(http.server.SimpleHTTPRequestHandler):
    header_rules: list[tuple[str, dict[str, str]]] = []
    serve_models = False
    extra_mounts: dict[str, Path] = {}

    def end_headers(self) -> None:
        clean = self.path.split("?", 1)[0].split("#", 1)[0]
        for k, v in headers_for(clean, self.header_rules).items():
            self.send_header(k, v)
        super().end_headers()

    def translate_path(self, path: str) -> str:
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if self.serve_models and clean.startswith("/_local-models/"):
            parts = clean.split("/")
            # /_local-models/<엔진>/<파일> — 그 밖의 모양(../ 등)은 받지 않는다
            if (
                len(parts) == 4
                and parts[2] in LOCAL_MODEL_DIRS
                and parts[3].endswith(".onnx")
                and "\\" not in parts[3]
            ):
                name = LOCAL_MODEL_ALIASES.get(parts[2], {}).get(parts[3], parts[3])
                return str(LOCAL_MODEL_DIRS[parts[2]] / name)
            return str(WEB_DIR / "__not_found__")
        for prefix, root in self.extra_mounts.items():
            if clean.startswith(prefix + "/"):
                rel = clean[len(prefix) + 1 :]
                target = (root / rel).resolve()
                if root.resolve() in target.parents or target == root.resolve():
                    return str(target)
                return str(WEB_DIR / "__not_found__")
        return super().translate_path(path)

    def log_message(self, fmt: str, *args) -> None:  # 조용히(오류만)
        if len(args) > 1 and str(args[1]).startswith(("4", "5")):
            sys.stderr.write("%s\n" % (fmt % args))


def main() -> None:
    ap = argparse.ArgumentParser(description="웹 판 로컬 서버(127.0.0.1)")
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument(
        "--models", action="store_true", help="이 PC의 모델 캐시를 /_local-models/로 내보낸다"
    )
    ap.add_argument("--mount", action="append", default=[], help="검증용: /접두=폴더 (여러 번)")
    args = ap.parse_args()
    # Netlify처럼 글 파일에는 charset을 붙인다
    for ext, typ in {
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".mjs": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".wasm": "application/wasm",
    }.items():
        Handler.extensions_map[ext] = typ
    mimetypes.add_type("application/wasm", ".wasm")
    Handler.header_rules = load_header_rules()
    Handler.serve_models = args.models
    Handler.extra_mounts = {}
    for m in args.mount:
        prefix, folder = m.split("=", 1)
        Handler.extra_mounts["/" + prefix.strip("/")] = Path(folder)
    handler = functools.partial(Handler, directory=str(WEB_DIR))
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as httpd:
        print(
            f"웹 판: http://127.0.0.1:{args.port}/" + ("?models=local" if args.models else ""),
            flush=True,
        )
        httpd.serve_forever()


if __name__ == "__main__":
    main()

"""웹 판(`web/`) 정적 검사·배포 전 점검 — 서버 없이, 바깥 네트워크 없이 돈다.

무엇을 지키는가:
  1. 웹 판의 HTML·JS가 바깥 스크립트·CDN을 부르지 않는다(모든 import·script는 같은 사이트 경로).
  2. 화면에 글을 넣을 때 innerHTML 계열을 쓰지 않는다(파일명·OCR 결과가 HTML로 해석되지 않게).
  3. 응답 머리의 정본은 루트 `netlify.toml` 하나다(`web/_headers`는 없다).
     CSP·COOP·COEP·nosniff·Referrer·Permissions가 있고, CSP가 인라인 스크립트·eval을 열지 않는다.
     캐시는 판 번호 경로만 길게.
  4. 배포 전 점검: publish 폴더가 있고, HTML·JS가 가리키는 같은 사이트 파일이 모두
     `web/` 안에 있으며(깨진 링크 0), JS가 품은 바깥 주소는 CSP `connect-src`에 적힌 것
     (또는 사람이 누르는 링크)뿐이다.
  5. 웹 판 모델 표(`web/js/models.js`)의 해시·크기가 로컬 앱 표(`src/ocr/ndlocr/__init__.py`,
     `src/ocr/ndlkotenocr/__init__.py`)와 같다. 한쪽만 고치면 웹 판이 다른 판의 모델을 받는다.
  6. 글자표 JSON(`web/data/charset-*.json`)이 로컬 앱의 NDLmoji.yaml과 같다.
  7. `web/data/llm-providers.json`이 정본(`src/llm/providers.json`)과 같다 — 다른 작업이 만드는
     `scripts/sync_web_shared.py --check`로 본다(D-157).
  8. (node가 있으면) 전처리 — 이미지 → 텐서 모양·정규화 값,
     PIL bicubic 축소가 Pillow와 바이트까지 같은가.

모델 표는 import하지 않고 ast로 읽는다 — 빠른 계층(CI)에는 onnxruntime이 없을 수 있다.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import tomllib
import yaml

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
NETLIFY = ROOT / "netlify.toml"
OWN_JS = sorted(p for p in (WEB / "js").rglob("*.js"))
OWN_HTML = sorted(WEB.glob("*.html"))


def _strip_js_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(^|[^:\"'])//[^\n]*", r"\1", src)


def _netlify() -> dict:
    return tomllib.loads(NETLIFY.read_text(encoding="utf-8"))


def _rules() -> list[tuple[str, dict[str, str]]]:
    return [(r["for"], r.get("values", {})) for r in _netlify().get("headers", [])]


def _all_headers() -> dict[str, str]:
    return {k.lower(): v for pat, vals in _rules() if pat == "/*" for k, v in vals.items()}


def _csp() -> dict[str, list[str]]:
    csp = _all_headers().get("content-security-policy", "")
    return {d.split()[0]: d.split()[1:] for d in (x.strip() for x in csp.split(";")) if d}


def _connect_hosts() -> set[str]:
    return {re.sub(r"^https?://", "", s).split("/")[0] for s in _csp().get("connect-src", [])[1:]}


def test_web_files_exist():
    assert (WEB / "index.html").is_file()
    assert OWN_JS, "web/js 아래 JS가 없다"


def test_netlify_publish_and_single_header_source():
    cfg = _netlify()
    assert cfg["build"]["publish"] == "web"
    assert (ROOT / cfg["build"]["publish"]).is_dir()
    assert not cfg["build"].get("command"), "빌드 명령이 없어야 한다(정적 파일 그대로)"
    # 머리를 두 곳에 두면 어느 쪽이 이기는지 Netlify 규칙에 기대게 된다 — 한 곳만 쓴다
    assert not (WEB / "_headers").exists(), "머리 정본은 netlify.toml — web/_headers를 두지 않는다"


def test_publish_folder_has_no_dev_files():
    """web/ 전체가 올라간다(빼는 규칙이 없다) — 개발용 파일은 web-dev/에 둔다."""
    dev = [
        p.relative_to(WEB).as_posix()
        for p in WEB.rglob("*")
        if p.is_file() and p.suffix in (".py", ".toml", ".bat", ".ps1", ".sh")
    ]
    assert not dev, f"배포 폴더에 개발용 파일: {dev}"
    assert not (WEB / "README.md").exists(), "설계 메모는 web-dev/README.md"
    # 남는 .md는 출처·라이선스 안내와 로컬 앱 묶음 형식 설명뿐이다(배포되어도 되는 것 —
    # 형식 설명은 들이는 쪽이 읽는 공개 문서)
    mds = sorted(p.relative_to(WEB).as_posix() for p in WEB.rglob("*.md"))
    assert mds == ["data/export-format.md", "fonts/README.md", "vendor/README.md"], mds


def test_fonts_full_glyph_woff2_with_licenses():
    """글꼴은 fonts/에서만, woff2로, 각 판 폴더에 라이선스 원문과 함께. CSS가 swap으로 부른다."""
    css = (WEB / "css" / "app.css").read_text(encoding="utf-8")
    faces = re.findall(r"@font-face\s*\{([^}]*)\}", css)
    assert len(faces) == 3
    seen = set()
    for face in faces:
        assert "font-display: swap" in face
        url = re.search(r'url\("\.\./(fonts/[^"]+\.woff2)"\)', face).group(1)
        path = WEB / url
        assert path.is_file(), url
        assert path.read_bytes()[:4] == b"wOF2", url
        assert path.stat().st_size < 20 * 1024 * 1024, f"{url}: 20MB를 넘는다"
        lic = path.parent / "LICENSE.txt"
        assert "SIL OPEN FONT LICENSE" in lic.read_text(encoding="utf-8").upper(), lic
        seen.add(re.search(r'font-family:\s*"([^"]+)"', face).group(1))
    assert seen == {"Pretendard GOV Variable", "Sarasa Fixed K", "Spoqa Han Sans Neo"}
    assert "fonts.googleapis" not in css and "fonts.gstatic" not in css
    assert _csp().get("font-src") == ["'self'"]
    # 결과 글은 여러 문자가 섞이므로 Spoqa부터
    assert re.search(r'--multi:\s*"Spoqa Han Sans Neo"', css)
    # 인식 글·번역 칸(원문·번역)은 다국어 글꼴 — 셋을 한 규칙으로 묶어 둔다
    assert re.search(r"#result-text[^{]*\{[^}]*font-family:\s*var\(--multi\)", css)


def test_no_external_scripts_or_cdn():
    bad: list[str] = []
    for f in OWN_HTML:
        html = f.read_text(encoding="utf-8")
        for m in re.finditer(r"<(script|link)\b[^>]*\b(src|href)=\"([^\"]+)\"", html):
            tag, _, url = m.groups()
            if re.match(r"^(https?:)?//", url):
                bad.append(f"{f.name}: <{tag}> {url}")
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), (
            f"{f.name}: 인라인 스크립트가 있다(CSP가 막는다)"
        )
        assert not re.search(r"\son[a-z]+=\"", html), (
            f"{f.name}: 인라인 이벤트 속성(onclick= 등)이 있다"
        )
        assert 'style="' not in html, f"{f.name}: 인라인 style 속성(CSP style-src 'self'가 막는다)"
    for f in OWN_JS:
        src = _strip_js_comments(f.read_text(encoding="utf-8"))
        rel = f.relative_to(WEB)
        for m in re.finditer(r"\b(?:import|from)\s*\(?\s*[\"']([^\"']+)[\"']", src):
            if not m.group(1).startswith((".", "/")):
                bad.append(f"{rel}: import {m.group(1)}")
        for cdn in ("cdn.", "unpkg", "jsdelivr", "googleapis", "cdnjs"):
            if cdn in src:
                bad.append(f"{rel}: CDN 흔적 {cdn}")
    assert not bad, "바깥 스크립트·CDN:\n" + "\n".join(bad)


def test_external_addresses_only_in_connect_src():
    """JS가 품은 바깥 주소는 CSP connect-src의 호스트뿐이다. 예외는 사람이 누르는 링크(href)."""
    hosts = _connect_hosts()
    # 모델: NDL(GitHub raw)·PaddleOCR 한국어(Hugging Face — resolve가 *.hf.co로 넘긴다)
    assert hosts == {"raw.githubusercontent.com", "huggingface.co", "*.hf.co"} | _llm_hosts()
    pending = _pending_hosts()
    # 받기 승인 전인 엔진(PENDING_ENGINES)의 호스트는 아직 CSP에 넣지 않는다
    # — 넣으면 승인 없이 열린다
    assert not (pending & hosts), f"승인 전 엔진의 호스트가 connect-src에 있다: {pending & hosts}"
    bad = []
    for f in OWN_JS:
        for line in _strip_js_comments(f.read_text(encoding="utf-8")).splitlines():
            for m in re.finditer(r"https?://([A-Za-z0-9.-]+)", line):
                host = m.group(1)
                if host in hosts or "href" in line:
                    continue
                if f.name == "models.js" and host in pending:
                    continue
                bad.append(f"{f.relative_to(WEB)}: {m.group(0)}")
    assert not bad, "connect-src 밖의 바깥 주소:\n" + "\n".join(bad)


def _llm_hosts() -> set[str]:
    """공유 정의에서 웹 판이 쓰는(web: true) 연결의 API 호스트."""
    doc = json.loads((WEB / "data" / "llm-providers.json").read_text(encoding="utf-8"))
    return {
        re.sub(r"^https?://", "", p["api_base"]).split("/")[0]
        for p in doc["providers"]
        if p.get("web") is True and p.get("api_base")
    }


def _pending_hosts() -> set[str]:
    src = (WEB / "js" / "models.js").read_text(encoding="utf-8")
    block = src[src.index("export const PENDING_ENGINES") :]
    return set(re.findall(r"https://([A-Za-z0-9.-]+)/", block))


def test_llm_hosts_are_the_four_api_vendors():
    """웹 판 LLM 연결은 키 방식 넷뿐이다 — 로컬 데몬·프록시(ollama·oauth·CLI)는 web: false."""
    assert _llm_hosts() == {
        "api.anthropic.com",
        "generativelanguage.googleapis.com",
        "api.openai.com",
        "openrouter.ai",
    }
    for h in _llm_hosts():
        assert not h.startswith(("127.", "localhost")), h


def test_no_html_injection_sinks():
    """innerHTML·outerHTML·insertAdjacentHTML·document.write를 아예 쓰지 않는다(변수든 상수든)."""
    bad = []
    for f in OWN_JS:
        src = _strip_js_comments(f.read_text(encoding="utf-8"))
        for sink in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "eval(",
            "new Function",
        ):
            if sink in src:
                bad.append(f"{f.relative_to(WEB)}: {sink}")
    assert not bad, "\n".join(bad)


def test_headers_security_set():
    h = _all_headers()
    assert h.get("cross-origin-opener-policy") == "same-origin"
    assert h.get("cross-origin-embedder-policy") == "require-corp"
    assert h.get("x-content-type-options") == "nosniff"
    assert h.get("referrer-policy") == "no-referrer"
    assert "camera=()" in h.get("permissions-policy", "")
    csp = h.get("content-security-policy", "")
    d = _csp()
    assert d.get("default-src") == ["'self'"]
    assert d.get("script-src") == ["'self'", "'wasm-unsafe-eval'"]
    assert d.get("connect-src", [None])[0] == "'self'"
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp
    assert d.get("object-src") == ["'none'"]


def test_cache_rules():
    """판 번호 경로(vendor/<이름>/<판>/)만 immutable, index.html은 no-cache."""
    rules = _rules()
    cache = {pat: v["Cache-Control"] for pat, v in rules if "Cache-Control" in v}
    assert "immutable" in cache["/vendor/*"]
    assert "immutable" in cache["/fonts/*"]
    assert cache["/index.html"] == "no-cache" and cache["/"] == "no-cache"
    for pat, val in cache.items():
        if "immutable" in val:
            # 판 번호가 없는 경로를 길게 두면 고친 것이 안 보인다
            assert pat in ("/vendor/*", "/fonts/*"), pat
    for top in ("vendor", "fonts"):
        for lib in (WEB / top).iterdir():
            if lib.is_dir():
                for ver in lib.iterdir():
                    assert re.fullmatch(r"\d+\.\d+\.\d+", ver.name), f"{top}/{lib.name}/{ver.name}"


def test_serve_local_uses_same_headers():
    """로컬 서버가 netlify.toml을 그대로 읽어 같은 경로 규칙으로 머리를 붙인다."""
    dev = ROOT / "web-dev"
    sys.path.insert(0, str(dev))
    try:
        import serve_local
    finally:
        sys.path.remove(str(dev))
    assert serve_local.WEB_DIR == WEB and serve_local.NETLIFY_TOML == NETLIFY
    rules = serve_local.load_header_rules(NETLIFY)
    assert rules == _rules()
    idx = serve_local.headers_for("/index.html", rules)
    assert idx["Cache-Control"] == "no-cache"
    assert idx["Cross-Origin-Embedder-Policy"] == "require-corp"
    ort = serve_local.headers_for("/vendor/onnxruntime-web/1.31.1/ort.webgpu.min.mjs", rules)
    assert "immutable" in ort["Cache-Control"]
    assert "Content-Security-Policy" in ort


def test_serve_local_maps_paddle_model_names(tmp_path):
    """개발 모델 갈래: 웹 판 표의 Paddle 파일 이름이 검증용 캐시의 실제 이름으로 간다.

    엔진·확장자 밖의 모양(../·다른 엔진·.yml)은 받지 않는다."""
    dev = ROOT / "web-dev"
    sys.path.insert(0, str(dev))
    try:
        import serve_local
    finally:
        sys.path.remove(str(dev))
    src = (WEB / "js" / "models.js").read_text(encoding="utf-8")
    block = src.split("  hangul: {", 1)[1].split("\n  },", 1)[0]
    names = re.findall(r'name: "([^"]+\.onnx)"', block)
    assert sorted(names) == sorted(serve_local.LOCAL_MODEL_ALIASES["paddle"])
    assert 'localDir: "paddle"' in block

    h = serve_local.Handler.__new__(serve_local.Handler)
    h.serve_models = True
    h.extra_mounts = {}
    want = serve_local.LOCAL_MODEL_DIRS["paddle"] / "det_inference.onnx"
    assert h.translate_path("/_local-models/paddle/PP-OCRv5_mobile_det.onnx") == str(want)
    for bad in (
        "/_local-models/paddle/../ndlocr-models/x.onnx",
        "/_local-models/paddle/rec_inference.yml",
        "/_local-models/nope/PP-OCRv5_mobile_det.onnx",
    ):
        assert h.translate_path(bad) == str(serve_local.WEB_DIR / "__not_found__"), bad


def test_paddle_model_table_pinned_and_charset():
    """PaddleOCR 한국어: 주소는 커밋 해시에 고정, 해시·크기는 받은 파일로 맞춘 값,
    글자표는 같은 커밋.

    글자표 11,945자 + blank + 공백 = 모델 출력 11,947 갈래(2026-11-29 실제 모델로 확인)."""
    src = (WEB / "js" / "models.js").read_text(encoding="utf-8")
    block = src.split("  hangul: {", 1)[1].split("\n  },", 1)[0]
    files = re.findall(
        r'url: "https://huggingface\.co/PaddlePaddle/([^/]+)/resolve/([0-9a-f]{40})/inference\.onnx",'
        r'\s*sha256: "([0-9a-f]{64})",\s*size: (\d+),',
        block,
    )
    got = {repo: (commit, sha, int(size)) for repo, commit, sha, size in files}
    assert got == {
        "PP-OCRv5_mobile_det_onnx": (
            "e6f4fa85f00e168c862bc462aebca69eef9b3d3d",
            "a431985659dc921974177a95adcfbb90fd9e51989a5e04d70d0b75f597b6e61d",
            4826518,
        ),
        "korean_PP-OCRv5_mobile_rec_onnx": (
            "5c6f574b8e2230adf4287b33e736d71b9fabd28e",
            "92f0b7785e64fc9090106a241cf4c1eb97472824558272751b88a2a4476d3a08",
            13418787,
        ),
    }
    # 검출 설정은 PaddleX OCR 파이프라인 값(모델 yml의 960이 아니다)
    assert "limitSideLen: 64, limitType: \"min\", maxSideLimit: 4000" in block
    cs = json.loads((WEB / "data" / "charset-paddle-korean.json").read_text(encoding="utf-8"))
    assert cs["commit"] == got["korean_PP-OCRv5_mobile_rec_onnx"][0]
    assert cs["count"] == len(cs["character_dict"]) == 11945
    assert len(set(cs["character_dict"])) == 11945
    assert cs["use_space_char"] is True
    assert "export const PENDING_ENGINES = {};" in src


_REF_EXT = r"(?:js|mjs|json|wasm|css|svg|html|png)"


# 사이트 파일이 아니라 내보내는 zip 안의 이름인 글 — 파일마다 이름을 하나하나 적는다
# (넓게 풀지 않는다)
_ZIP_INNER_NAMES = {"js/app.js": {"manifest.json"}}


def test_no_broken_same_site_links():
    """HTML·JS가 가리키는 같은 사이트 파일이 모두 web/ 안에 실제로 있다."""
    missing = []
    for f in OWN_HTML:
        html = f.read_text(encoding="utf-8")
        for m in re.finditer(r"\b(?:src|href)=\"([^\"#]+)\"", html):
            url = m.group(1)
            if re.match(r"^(https?:|mailto:|data:|blob:)", url):
                continue
            if not (WEB / url.lstrip("/")).exists():
                missing.append(f"{f.name}: {url}")
    for f in OWN_JS:
        src = _strip_js_comments(f.read_text(encoding="utf-8"))
        # 같은 파일 안의 폴더 글(예: BASE = "vendor/pdfjs/3.11.174/")은 그 자체로 있어야 하고,
        # 뒤에 붙는 파일 이름의 후보 위치가 된다.
        dirs = [d for d in re.findall(r"[\"'`]([\w./-]+/)[\"'`]", src) if not d.startswith("http")]
        bases = [f.parent, WEB] + [(f.parent / d) for d in dirs] + [(WEB / d) for d in dirs]
        for d in dirs:
            if not ((f.parent / d).is_dir() or (WEB / d).is_dir()):
                missing.append(f"{f.relative_to(WEB)}: 폴더 {d}")
        for m in re.finditer(rf"[\"'`]((?:\.{{0,2}}/)?[\w./-]+\.{_REF_EXT})[\"'`]", src):
            ref = m.group(1)
            if ref in _ZIP_INNER_NAMES.get(f.relative_to(WEB).as_posix(), ()):
                continue
            if not any((b / ref).resolve().is_file() for b in bases):
                missing.append(f"{f.relative_to(WEB)}: {ref}")
    for ref in ("data/charset-ndlocr.json", "data/charset-koten.json", "favicon.svg"):
        if not (WEB / ref).is_file():
            missing.append(ref)
    assert not missing, "깨진 같은 사이트 링크:\n" + "\n".join(missing)


def test_llm_providers_copy_matches_source():
    """web/data/llm-providers.json은 공유 파일(D-157) — 정본과 같은지만 본다.

    웹 판은 고치지 않는다.
    """
    script = ROOT / "scripts" / "sync_web_shared.py"
    assert script.is_file(), "scripts/sync_web_shared.py가 없다(D-157)"
    r = subprocess.run(
        [sys.executable, str(script), "--check"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def _models_table(py: Path, table: str = "MODELS") -> dict[str, tuple[str, int]]:
    """모듈 맨 위의 `이름 = "문자열"`과 `MODELS = {이름: (해시, 크기)}`를 ast로 읽는다."""
    tree = ast.parse(py.read_text(encoding="utf-8"))
    names: dict[str, str] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                names[node.targets[0].id] = node.value.value
    for node in tree.body:
        target = (
            node.target
            if isinstance(node, ast.AnnAssign)
            else (node.targets[0] if isinstance(node, ast.Assign) else None)
        )
        if isinstance(target, ast.Name) and target.id == table:
            out = {}
            for k, v in zip(node.value.keys, node.value.values):
                key = names[k.id] if isinstance(k, ast.Name) else k.value
                out[key] = (v.elts[0].value, v.elts[1].value)
            return out
    raise AssertionError(f"{py}에서 {table}를 찾지 못했다")


def _web_models() -> dict[str, dict[str, tuple[str, int]]]:
    src = (WEB / "js" / "models.js").read_text(encoding="utf-8")
    out: dict[str, dict[str, tuple[str, int]]] = {}
    for eng in ("ndlocr", "koten"):
        block = src.split(f"  {eng}: {{", 1)[1].split("\n  },", 1)[0]
        out[eng] = {
            m.group(1): (m.group(2), int(m.group(3)))
            for m in re.finditer(
                r'name: "([^"]+)",\s*sha256: "([0-9a-f]{64})",\s*size: (\d+),', block
            )
        }
    return out


def test_model_table_matches_local_app():
    web = _web_models()
    assert web["ndlocr"] == _models_table(ROOT / "src" / "ocr" / "ndlocr" / "__init__.py")
    assert web["koten"] == _models_table(ROOT / "src" / "ocr" / "ndlkotenocr" / "__init__.py")


def test_model_urls_are_pinned_tags():
    src = (WEB / "js" / "models.js").read_text(encoding="utf-8")
    assert "https://raw.githubusercontent.com/ndl-lab/ndlocr-lite/2.0.0/src/model/" in src
    assert "https://raw.githubusercontent.com/ndl-lab/ndlkotenocr-lite/1.4.3/src/model/" in src
    assert "/master/" not in src and "/main/" not in src


@pytest.mark.parametrize(
    "yaml_path,json_path",
    [
        ("src/ocr/ndlocr/config/NDLmoji.yaml", "web/data/charset-ndlocr.json"),
        ("src/ocr/ndlkotenocr/config/NDLmoji.yaml", "web/data/charset-koten.json"),
    ],
)
def test_charset_matches_yaml(yaml_path, json_path):
    expect = yaml.safe_load((ROOT / yaml_path).read_text(encoding="utf-8"))["model"][
        "charset_train"
    ]
    got = json.loads((ROOT / json_path).read_text(encoding="utf-8"))
    assert got["charset_train"] == expect
    assert got["count"] == len(expect)


def test_vendor_versions_and_licenses():
    ort = WEB / "vendor" / "onnxruntime-web" / "1.31.1"
    for f in (
        "ort.webgpu.min.mjs",
        "ort-wasm-simd-threaded.asyncify.mjs",
        "ort-wasm-simd-threaded.asyncify.wasm",
        "LICENSE",
    ):
        assert (ort / f).is_file(), f
    assert (
        "ONNX Runtime Web v1.31.1" in (ort / "ort.webgpu.min.mjs").read_text(encoding="utf-8")[:300]
    )
    pdfjs = WEB / "vendor" / "pdfjs" / "3.11.174"
    for f in ("pdf.min.js", "pdf.worker.min.js", "LICENSE"):
        assert (pdfjs / f).is_file(), f
    pdflib = WEB / "vendor" / "pdf-lib" / "1.17.1"
    for f in ("pdf-lib.esm.min.js", "LICENSE"):
        assert (pdflib / f).is_file(), f
    assert "vendor/pdf-lib/1.17.1/pdf-lib.esm.min.js" in (WEB / "js" / "app.js").read_text(
        encoding="utf-8"
    )
    worker = (WEB / "js" / "ocr-worker.js").read_text(encoding="utf-8")
    assert "vendor/onnxruntime-web/1.31.1/ort.webgpu.min.mjs" in worker


# ── node로 전처리를 돌려 본다 ─────────────────────────────────────


def _node_or_skip() -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node가 없어 웹 판 JS 시험을 건너뛴다")
    return node


def _run_node(tmp_path: Path, body: str) -> dict:
    node = _node_or_skip()
    eng = (WEB / "js" / "engine").as_uri()
    driver = tmp_path / "drive.mjs"
    driver.write_text(
        f'import * as P from "{eng}/pipeline.js";\n'
        f'import * as I from "{eng}/imageops.js";\n{body}\n',
        encoding="utf-8",
    )
    r = subprocess.run(
        [node, str(driver)], capture_output=True, text=True, encoding="utf-8", timeout=120
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_preprocess_shapes_and_normalization(tmp_path):
    out = _run_node(
        tmp_path,
        """
const img = I.makeRgb(30, 20);
img.data.fill(255);
const d = P.deimPreprocess(img, 800);
const r = P.rtmdetPreprocess(img, 1024);
const crop = I.makeRgb(10, 40); crop.data.fill(0);
const pn = P.parseqNdlPreprocess(crop, 256, 24);
const pk = P.parseqKotenPreprocess(crop, 384, 32);
console.log(JSON.stringify({
  deimLen: d.tensor.length, deimMax: d.maxWh,
  deimFirst: [d.tensor[0], d.tensor[800*800], d.tensor[2*800*800]],
  deimPad: d.tensor[800*800 - 1],
  rtmLen: r.tensor.length, rtmFirst: [r.tensor[0], r.tensor[1024*1024], r.tensor[2*1024*1024]],
  pnLen: pn.length, pnFirst: pn[0], pkLen: pk.length, pkFirst: pk[0],
  dec: P.decodeArgmax(new Float32Array([0,9,0, 0,0,9, 9,0,0, 0,9,0]), 4, 3, ["가","나"]),
  punct: P.stripSpacesAroundJaPunct("一 、二 。 三"),
}));
""",
    )
    assert out["deimLen"] == 3 * 800 * 800 and out["deimMax"] == 30
    # 흰 화소: (1 − mean) / std
    for got, mean, std in zip(out["deimFirst"], (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)):
        assert got == pytest.approx((1 - mean) / std, abs=1e-5)
    # 정사각형으로 채운 자리(검정, 아래쪽): (0 − mean) / std
    assert out["deimPad"] == pytest.approx(-0.485 / 0.229, abs=1e-5)
    assert out["rtmLen"] == 3 * 1024 * 1024
    for got, mean, std in zip(out["rtmFirst"], (103.53, 116.28, 123.675), (57.375, 57.12, 58.395)):
        assert got == pytest.approx((255 - mean) / std, abs=1e-4)  # BGR 순서
    assert out["pnLen"] == 3 * 24 * 256 and out["pnFirst"] == pytest.approx(-1.0)
    assert out["pkLen"] == 3 * 32 * 384 and out["pkFirst"] == pytest.approx(-1.0)
    assert out["dec"] == "가나"  # 0에서 멈추고, 번호 k는 k−1번째 글자
    assert out["punct"] == "一、二。三"


def test_pil_bicubic_matches_pillow(tmp_path):
    """PIL bicubic(탐지기 입력)을 Pillow와 바이트까지 맞춰 본다 — 무작위 이미지, 축소·확대 둘 다."""
    np = pytest.importorskip("numpy")
    from PIL import Image

    rng = np.random.default_rng(7)
    cases = [((97, 61), (40, 40)), ((50, 120), (64, 64)), ((33, 21), (80, 50))]
    data = []
    for (w, h), (ow, oh) in cases:
        arr = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
        ref = np.asarray(Image.fromarray(arr).resize((ow, oh), Image.BICUBIC))
        data.append(
            {
                "w": w,
                "h": h,
                "ow": ow,
                "oh": oh,
                "src": arr.ravel().tolist(),
                "ref": ref.ravel().tolist(),
            }
        )
    (tmp_path / "cases.json").write_text(json.dumps(data), encoding="utf-8")
    out = _run_node(
        tmp_path,
        f"""
import {{ readFileSync }} from "node:fs";
const cases = JSON.parse(readFileSync({json.dumps(str(tmp_path / "cases.json"))}, "utf-8"));
const res = cases.map((c) => {{
  const img = {{ width: c.w, height: c.h, data: Uint8Array.from(c.src) }};
  const r = I.resizePilBicubic(img, c.ow, c.oh);
  let diff = 0; for (let i = 0; i < r.data.length; i++) if (r.data[i] !== c.ref[i]) diff++;
  return diff;
}});
console.log(JSON.stringify(res));
""",
    )
    assert out == [0, 0, 0]


# ── 여러 쪽 처리(batch.js)·LLM(llm.js)·PaddleOCR(engine/paddle.js) — node로 순수 함수를 돈다 ──


def _run_node_js(tmp_path: Path, body: str) -> object:
    """web/js의 모듈을 B(batch)·L(llm)·Pd(paddle)·Pr(proof)·Pl(pipeline)로 불러 body를 돌리고
    마지막 줄 JSON을 읽는다."""
    node = _node_or_skip()
    js = (WEB / "js").as_uri()
    driver = tmp_path / "drive_js.mjs"
    driver.write_text(
        f'import * as B from "{js}/batch.js";\n'
        f'import * as L from "{js}/llm.js";\n'
        f'import * as Pd from "{js}/engine/paddle.js";\n'
        f'import * as Pr from "{js}/proof.js";\n'
        f'import * as Pl from "{js}/engine/pipeline.js";\n{body}\n',
        encoding="utf-8",
    )
    r = subprocess.run(
        [node, str(driver)], capture_output=True, text=True, encoding="utf-8", timeout=120
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_batch_natural_sort_and_range(tmp_path):
    out = _run_node_js(
        tmp_path,
        """
const names = ["10.jpg", "2.jpg", "1.jpg", "a/3.png", "쪽 12.png", "쪽 9.png"]
  .sort(B.naturalCompare);
const ok = [["", 5], ["3-10", 12], ["1, 3,5-7", 9], ["5-", 7], ["-3", 9], ["2~4，9", 9],
            ["4,2,2-3", 9]].map(([s, n]) => B.parseRange(s, n));
const bad = ["3-1", "0", "x", "-", "20", "1-2-3"].map((s) => {
  try { B.parseRange(s, 10); return null; } catch (e) { return e.message; }
});
console.log(JSON.stringify({ names, ok, bad }));
""",
    )
    # 숫자는 수 크기대로, 글자는 한국어 사전 순서(한글이 로마자보다 앞)
    assert out["names"] == ["1.jpg", "2.jpg", "10.jpg", "쪽 9.png", "쪽 12.png", "a/3.png"]
    assert out["ok"] == [
        [1, 2, 3, 4, 5],
        [3, 4, 5, 6, 7, 8, 9, 10],
        [1, 3, 5, 6, 7],
        [5, 6, 7],
        [1, 2, 3],
        [2, 3, 4, 9],
        [2, 3, 4],
    ]
    assert all(m for m in out["bad"]), out["bad"]
    assert "10쪽까지" in out["bad"][4]


def test_batch_headers_join_and_names(tmp_path):
    out = _run_node_js(
        tmp_path,
        """
const items = [
  { name: "책.pdf", page: 3, pageCount: 120, status: "done", text: "一行\\n二行" },
  { name: "책.pdf", page: 4, pageCount: 120, status: "failed", error: "메모리 부족" },
  { name: "scan/01.jpg", page: null, status: "done", text: "글" },
  { name: "other/01.jpg", page: null, status: "pending", text: "" },
];
const header = B.pageHeader(items[0]);
console.log(JSON.stringify({ joined: B.joinAll(items), names: B.txtNames(items), header }));
""",
    )
    assert out["header"] == "=== 책.pdf p.3 ==="
    assert out["joined"] == (
        "=== 책.pdf p.3 ===\n一行\n二行\n\n"
        "=== 책.pdf p.4 ===\n[읽지 못함: 메모리 부족]\n\n"
        "=== scan/01.jpg ===\n글\n\n"
        "=== other/01.jpg ===\n[아직 읽지 않음]"
    )
    # PDF 쪽 번호는 그 PDF의 쪽 수(120) 자리에 맞추고, 겹치는 이름은 _2를 붙인다
    assert out["names"] == ["책_p003.txt", "책_p004.txt", "01.txt", "01_2.txt"]


def test_batch_zip_opens_with_python_zipfile(tmp_path):
    import zipfile

    out = _run_node_js(
        tmp_path,
        f"""
import {{ writeFileSync }} from "node:fs";
const bin = new Uint8Array(300).map((_, i) => (i * 37) & 255);
const entries = [{{ name: "책_p001.txt", text: "一行\\n둘째 줄" }}, {{ name: "b.txt", text: "" }},
  {{ name: "images/p.jpg", bytes: bin }}];
const z = B.makeZip(entries, new Date(2026, 10, 29, 12, 0, 0));
writeFileSync({json.dumps(str(tmp_path / "t.zip"))}, z);
console.log(JSON.stringify(z.length));
""",
    )
    assert out > 0
    with zipfile.ZipFile(tmp_path / "t.zip") as zf:
        assert zf.testzip() is None  # CRC가 맞다
        assert zf.namelist() == ["책_p001.txt", "b.txt", "images/p.jpg"]
        # 이진 항목(그림·PDF)
        assert zf.read("images/p.jpg") == bytes((i * 37) & 255 for i in range(300))
        assert zf.read("책_p001.txt").decode("utf-8") == "一行\n둘째 줄"
        assert zf.getinfo("책_p001.txt").flag_bits & 0x800  # UTF-8 이름 표지
        assert zf.getinfo("b.txt").date_time == (2026, 11, 29, 12, 0, 0)


def test_batch_queue_continues_after_failure_and_stops(tmp_path):
    out = _run_node_js(
        tmp_path,
        """
const items = [1, 2, 3, 4, 5].map((n) => ({ n, status: n === 2 ? "done" : "pending" }));
const log = [];
const readOne = async (it) => { if (it.n === 3) throw new Error("깨진 쪽"); return it.n * 10; };
const r1 = await B.runQueue(items, readOne, {
  onStart: (it) => log.push("s" + it.n),
  onDone: (it, r) => { it.status = "done"; log.push("d" + it.n + ":" + r); },
  onFail: (it, e) => { it.status = "failed"; log.push("f" + it.n + ":" + e.message); },
});
let calls = 0;
const more = [1, 2, 3].map((n) => ({ n, status: "pending" }));
const r2 = await B.runQueue(more, async () => { calls++; }, { shouldStop: () => calls >= 2 });
const eta = [B.etaText([2000, 4000], 10), B.etaText([], 3), B.etaText([90000], 100)];
console.log(JSON.stringify({ log, r1, r2, calls, eta }));
""",
    )
    assert out["log"] == ["s1", "d1:10", "s3", "f3:깨진 쪽", "s4", "d4:40", "s5", "d5:50"]
    assert out["r1"] == {"done": 3, "failed": 1, "stopped": False}
    assert out["r2"] == {"done": 2, "failed": 0, "stopped": True} and out["calls"] == 2
    assert out["eta"] == ["약 30초", "", "약 2시간 30분"]


def test_batch_resume_same_file(tmp_path):
    """새로 고친 뒤 같은 파일(이름·크기·쪽 수)을 다시 올리면 지난 쪽을 찾아 이어 읽는다."""
    out = _run_node_js(
        tmp_path,
        """
const q = [
  { id: "a", file: null, name: "책.pdf", size: 900, pageCount: 120, page: 1, status: "done" },
  { id: "b", file: null, name: "책.pdf", size: 900, pageCount: 120, page: 2, status: "done" },
  { id: "c", file: null, name: "책.pdf", size: 900, pageCount: 120, page: 3, status: "failed" },
  { id: "d", file: null, name: "책.pdf", size: 901, pageCount: 120, page: 1, status: "done" },
  { id: "e", file: {}, name: "책.pdf", size: 900, pageCount: 120, page: 4, status: "done" },
  { id: "f", file: null, name: "쪽.jpg", size: 50, pageCount: null, page: null, status: "done" },
];
const prior = B.findPrior(q, { name: "책.pdf", size: 900, pageCount: 120 });
const img = B.findPrior(q, { name: "쪽.jpg", size: 50, pageCount: 1 });
const other = B.findPrior(q, { name: "책.pdf", size: 900, pageCount: 121 });
const plan = B.resumePlan(prior, [1, 2, 3, 4, 5]);
const imgPlan = B.resumePlan(img, [null]);
console.log(JSON.stringify({
  prior: prior.map((x) => x.id), img: img.map((x) => x.id), other: other.length,
  sum: B.priorSummary(prior), add: plan.add, imgAdd: imgPlan.add,
}));
""",
    )
    # 크기가 다르거나(d) 원본 파일이 이미 손에 있는(e) 쪽은 「지난 쪽」이 아니다
    assert out["prior"] == ["a", "b", "c"]
    assert out["img"] == ["f"] and out["other"] == 0
    assert out["sum"] == {"done": 2, "upTo": 2, "failed": 1}
    assert out["add"] == [4, 5] and out["imgAdd"] == []


def test_batch_paste_images_and_text_targets(tmp_path):
    """붙여넣기: 이미지 항목만 쪽이 되고 이름은 붙여넣기-N.
    글 칸에 커서가 있으면 가로채지 않는다."""
    out = _run_node_js(
        tmp_path,
        """
const item = (kind, type, ok = true) => ({ kind, type, getAsFile: () => (ok ? { type } : null) });
const r = B.pastedImages([item("string", "text/plain"), item("file", "image/png"),
  item("file", "application/pdf"), item("file", "image/jpeg"),
  item("file", "image/png", false)], 3);
const t = (o) => B.isTextTarget(o);
console.log(JSON.stringify({
  names: r.files.map((f) => f.name), next: r.next,
  targets: [t({ tagName: "TEXTAREA" }), t({ tagName: "INPUT", type: "text" }),
            t({ tagName: "INPUT", type: "password" }),
            t({ tagName: "DIV", isContentEditable: true }),
            t({ tagName: "INPUT", type: "checkbox" }),
            t({ tagName: "BUTTON" }), t({ tagName: "BODY" }), t(null)],
}));
""",
    )
    assert out["names"] == ["붙여넣기-3.png", "붙여넣기-4.jpg"] and out["next"] == 5
    assert out["targets"] == [True, True, True, True, False, False, False, False]


def test_batch_bulk_note(tmp_path):
    out = _run_node_js(
        tmp_path,
        """
console.log(JSON.stringify([B.bulkNote(100, 3000), B.bulkNote(123, 3000), B.bulkNote(250, 0)]));
""",
    )
    assert out[0] == ""
    assert out[1].startswith("예상 약 6분(") and out[1].endswith("로컬 앱(GPU)이 빠릅니다.")
    assert out[2].startswith("처음 3쪽을 읽으면") and "로컬 앱(GPU)" in out[2]


# ── LLM 지시문 — 로컬 앱 원본과 같은가(같은 모델이면 같은 지시를 받는다) ──


def test_ocr_prompt_matches_local_app(tmp_path):
    """data/ocr-prompt.json과 웹 판이 조립한 사용자 프롬프트가 src/ocr/ocr_prompt.py와 같다."""
    sys.path.insert(0, str(ROOT / "src"))
    from ocr import ocr_prompt

    doc = json.loads((WEB / "data" / "ocr-prompt.json").read_text(encoding="utf-8"))
    assert doc["system"] == ocr_prompt.build_system_prompt()
    assert doc["directions"] == ocr_prompt._DIRECTION_DESC
    assert doc["languages"] == ocr_prompt._LANGUAGE_DESC
    combos = [(d, lang) for d in doc["directions"] for lang in doc["languages"]]
    out = _run_node_js(
        tmp_path,
        f"const P = {json.dumps(doc, ensure_ascii=False)};\n"
        f"const C = {json.dumps(combos)};\n"
        "console.log(JSON.stringify(C.map(([d, l]) => L.buildUserPrompt(P, d, l))));",
    )
    assert out == [ocr_prompt.build_user_prompt(d, lang) for d, lang in combos]


def test_translation_prompt_matches_local_app():
    """data/translation-prompt.json = 로컬 앱 번역 지시문(_state._LLM_PROMPTS, D-131)과 길이 셈."""
    sys.path.insert(0, str(ROOT / "src"))
    from app._state import _LLM_PROMPTS, _get_max_tokens_for_purpose

    doc = json.loads((WEB / "data" / "translation-prompt.json").read_text(encoding="utf-8"))
    assert doc["system"] == _LLM_PROMPTS["translation"]["system"]
    assert doc["user"] == _LLM_PROMPTS["translation"]["user"]
    mt = doc["max_tokens"]
    for n in (0, 10, 500, 3000, 10_000):
        want = _get_max_tokens_for_purpose("translation", n)
        got = max(mt["min"], min(mt["max"], mt["base"] + int(n * mt["per_char"])))
        assert got == want, n


def test_llm_translate_requests_and_parse(tmp_path):
    """번역: 글만 보내는 요청(이미지 없음)·답 읽기·가짜 fetch로 한 번 부르기.

    실제 회사에는 보내지 않는다."""
    doc = json.loads((WEB / "data" / "translation-prompt.json").read_text(encoding="utf-8"))
    out = _run_node_js(
        tmp_path,
        f"const TP = {json.dumps(doc, ensure_ascii=False)};\n"
        + """
const prov = (id) => ({ id, display_name: id, api_base: "https://x.test/v1/" });
const reqs = {};
for (const id of ["anthropic", "gemini", "openai", "openrouter"]) {
  const { url, init } = L.buildRequest(prov(id),
    { key: "k", model: "m", system: "S", user: "U", maxTokens: 1500 });
  reqs[id] = { url, body: JSON.parse(init.body) };
}
const parsed = [
  L.parseTranslation('```json\\n{"translation": "왕융은 간요하다.", "notes": "王戎"}\\n```'),
  L.parseTranslation('{"translation": "잘린 답이 여기서 끝', ),
  L.parseTranslation('그냥 번역문만 돌려준 답'),
  L.parseTranslation('{"translation": "", "notes": ""}'),
];
let sent = null;
const fakeFetch = async (url, init) => {
  sent = { url, body: JSON.parse(init.body), headers: init.headers };
  return { ok: true, status: 200, json: async () => ({
    content: [{ type: "text", text: '{"translation": "왕융은 간요하다.", "notes": ""}' }],
    stop_reason: "end_turn" }) };
};
const r = await L.translateText(prov("anthropic"),
  { key: "k", model: "m", prompt: TP, text: "王戎簡要𠀀" },
  { fetchImpl: fakeFetch, online: true });
console.log(JSON.stringify({
  reqs, parsed, r: { translation: r.translation, status: r.status },
  sentUser: sent.body.messages[0].content, sentSystem: sent.body.system,
  sentMax: sent.body.max_tokens,
  maxBig: L.translateMaxTokens(TP, "字".repeat(5000)),
}));
""",
    )
    rq = out["reqs"]
    # 이미지 조각 없이 글만 간다
    assert rq["anthropic"]["body"]["messages"][0]["content"] == [{"type": "text", "text": "U"}]
    assert rq["anthropic"]["body"]["max_tokens"] == 1500
    assert rq["gemini"]["body"]["contents"][0]["parts"] == [{"text": "U"}]
    assert rq["gemini"]["body"]["generationConfig"]["maxOutputTokens"] == 1500
    assert rq["openai"]["body"]["messages"][1]["content"] == "U"
    assert rq["openai"]["body"]["max_completion_tokens"] == 1500
    assert rq["openrouter"]["body"]["max_tokens"] == 1500
    p = out["parsed"]
    assert p[0] == {"translation": "왕융은 간요하다.", "notes": "王戎", "status": "ok"}
    assert p[1]["status"] == "recovered" and p[1]["translation"] == "잘린 답이 여기서 끝"
    assert p[2] == {"translation": "그냥 번역문만 돌려준 답", "notes": "", "status": "plain"}
    assert p[3]["status"] == "empty"
    assert out["r"] == {"translation": "왕융은 간요하다.", "status": "ok"}
    # 사용자 프롬프트는 로컬 앱 틀 그대로, 길이는 코드포인트로 센다(확장 한자 𠀀은 한 글자)
    want_user = doc["user"].replace("{text}", "王戎簡要𠀀")
    assert out["sentUser"] == [{"type": "text", "text": want_user}]
    assert out["sentSystem"] == doc["system"]
    assert out["sentMax"] == 1400 + int(5 * 0.8)
    assert out["maxBig"] == 4096


def test_llm_browser_access_and_gemini_key_header(tmp_path):
    """넷 다 브라우저 직접 호출 확인(2026-11-29 사전 요청 실측) — 회색으로 막힌 연결이 없다.

    Gemini 키는 주소(?key=)가 아니라 x-goog-api-key 머리로만 간다."""
    out = _run_node_js(
        tmp_path,
        """
const prov = { id: "gemini", display_name: "Gemini", api_base: "https://g.test/v1beta" };
const read = L.buildRequest(prov, { key: "SECRETKEY", model: "m", system: "S", user: "U" });
const models = L.buildModelsRequest(prov, "SECRETKEY");
console.log(JSON.stringify({
  access: Object.fromEntries(Object.entries(L.BROWSER_ACCESS).map(([k, v]) => [k, v.status])),
  sources: Object.values(L.BROWSER_ACCESS).map((v) => v.source),
  urls: [read.url, models.url],
  headers: [read.init.headers["x-goog-api-key"], models.init.headers["x-goog-api-key"]],
}));
""",
    )
    assert out["access"] == {
        "anthropic": "confirmed",
        "openai": "confirmed",
        "gemini": "confirmed",
        "openrouter": "confirmed",
    }
    assert all("2026-11-29" in s for s in out["sources"])
    assert all("SECRETKEY" not in u and "key=" not in u for u in out["urls"])
    assert out["headers"] == ["SECRETKEY", "SECRETKEY"]


def test_llm_read_image_and_errors(tmp_path):
    """판독: 이미지 조각이 실리고 줄이 나온다.

    401·429·CORS(TypeError)·끊김은 한국어 안내로 바뀐다."""
    out = _run_node_js(
        tmp_path,
        """
const prov = { id: "anthropic", display_name: "Claude", api_base: "https://x.test/v1",
  help_url: "https://h.test" };
const opts = { key: "k", model: "m", system: "S", user: "U",
  image: { mime: "image/jpeg", base64: "QUJD" } };
let sent = null;
const answer = '{"lines":[{"text":"王戎"},{"text":"簡要"}]}';
const ok = async (url, init) => { sent = JSON.parse(init.body); return { ok: true, status: 200,
  json: async () => ({ content: [{ type: "text", text: answer }], stop_reason: "end_turn" }) }; };
const r = await L.readImage(prov, opts, { fetchImpl: ok, online: true });
const status = (code, body) => async () => ({ ok: false, status: code, json: async () => body });
const fail = async (f, online = true) => {
  try { await L.readImage(prov, opts, { fetchImpl: f, online }); return ""; }
  catch (e) { return e.message; } };
const typeErr = async () => { throw new TypeError("Failed to fetch"); };
console.log(JSON.stringify({
  lines: r.lines, kinds: sent.messages[0].content.map((c) => c.type), max: sent.max_tokens,
  e401: await fail(status(401, { error: { message: "invalid x-api-key" } })),
  e429: await fail(status(429, {})),
  cors: await fail(typeErr, true),
  offline: await fail(typeErr, false),
}));
""",
    )
    assert out["lines"] == ["王戎", "簡要"]
    assert out["kinds"] == ["image", "text"] and out["max"] == 8192
    e401 = out["e401"]
    assert "(401)" in e401 and "invalid x-api-key" in e401 and "https://h.test" in e401
    assert "(429)" in out["e429"] and "한도" in out["e429"]
    assert "CORS" in out["cors"]
    assert out["offline"].startswith("인터넷에 연결되어 있지 않습니다")


def test_batch_exports_with_translation(tmp_path):
    """내보내기에 번역 넣기.

    텍스트 하나·쪽마다 파일 모두 원문 뒤에 「--- 번역 ---」 아래로 붙는다."""
    out = _run_node_js(
        tmp_path,
        """
const items = [
  { name: "a.jpg", page: null, status: "done", text: "王戎", translation: "왕융" },
  { name: "b.jpg", page: null, status: "done", text: "簡要", translation: "" },
];
console.log(JSON.stringify({
  plain: B.joinAll(items), withTr: B.joinAll(items, { translation: true }),
  body: items.map((it) => B.pageBody(it, { translation: true })),
}));
""",
    )
    assert out["plain"] == "=== a.jpg ===\n王戎\n\n=== b.jpg ===\n簡要"
    assert out["withTr"] == "=== a.jpg ===\n王戎\n\n--- 번역 ---\n왕융\n\n=== b.jpg ===\n簡要"
    assert out["body"] == ["王戎\n\n--- 번역 ---\n왕융", "簡要"]


def test_batch_queue_custom_skip(tmp_path):
    """번역처럼 다 읽은 쪽을 다시 도는 일: skip을 바꾸면 done인 쪽도 돈다."""
    out = _run_node_js(
        tmp_path,
        """
const items = [{ id: 1, status: "done" }, { id: 2, status: "done", tr: "x" }];
const seen = [];
const r = await B.runQueue(items, async (it) => seen.push(it.id), { skip: (it) => !!it.tr });
console.log(JSON.stringify({ seen, r }));
""",
    )
    assert out == {"seen": [1], "r": {"done": 1, "failed": 0, "stopped": False}}


# ── PaddleOCR 검출 후처리 — cv2·pyclipper와 비트까지 ─────────────────────────
# 왜 비트까지: unclip이 꼭짓점을 정수로 **자르므로**(pyclipper) 소수 셋째 자리 차이가
# 상자 1px 차이가 된다.
# 근사 셈일 때 합성 6쪽 60상자 중 37개만 같았고, 옮긴 뒤 60/60(2026-11-29).

_PADDLE_GEOM = Path(__file__).parent / "fixtures" / "web_paddle_geometry.json"


def test_paddle_geometry_matches_recorded_cv2(tmp_path):
    """기록값(cv2 4.10 minAreaRect·boxPoints, pyclipper 1.3 JT_ROUND)과 같다 — cv2 없이도 돈다.

    rect: findContours 윤곽선 둘(축 정렬 넓이 동점·기울어진 띠), unclip: float32 상자 셋.
    만든 식은 PaddleX 3.7.2 DBPostProcess.get_mini_boxes·unclip 그대로다.
    """
    out = _run_node_js(
        tmp_path,
        f"""
import {{ readFileSync }} from "node:fs";
const g = JSON.parse(readFileSync({json.dumps(str(_PADDLE_GEOM))}, "utf-8"));
const f = Math.fround, J = JSON.stringify;
console.log(J({{
  contour: g.rect.map((c) => J(Pd.miniBox(c.pts, "contour").box) === J(c.box.map((p) => p.map(f)))),
  input: g.rect.map((c) => J(Pd.miniBox(c.pts).box) === J(c.box.map((p) => p.map(f)))),
  unclip: g.unclip.map((c) => J(Pd.unclip(c.box, 1.5)) === J(c.unclip)),
  final: g.unclip.map((c) =>
    J(Pd.miniBox(Pd.unclip(c.box, 1.5)).box) === J(c.final.map((p) => p.map(f)))),
}}));
""",
    )
    assert out == {
        "contour": [True, True],
        "input": [True, True],
        "unclip": [True, True, True],
        "final": [True, True, True],
    }


def test_paddle_geometry_matches_live_cv2_random(tmp_path):
    """무작위 글줄 상자 120개(절반 축 정렬, 넷에 하나는 꼭짓점이 정수 ±1e-4)로
    cv2·pyclipper와 맞춘다.

    unclip은 점 목록(순서 포함), 최종 상자와 윤곽선 상자는 float32 값까지.
    """
    np = pytest.importorskip("numpy")
    cv2 = pytest.importorskip("cv2")
    pyclipper = pytest.importorskip("pyclipper")

    def mini(pts):
        b = sorted(list(cv2.boxPoints(cv2.minAreaRect(pts))), key=lambda x: x[0])
        i1, i4 = (0, 1) if b[1][1] > b[0][1] else (1, 0)
        i2, i3 = (2, 3) if b[3][1] > b[2][1] else (3, 2)
        return [[float(v) for v in b[i]] for i in (i1, i2, i3, i4)]

    rng = np.random.default_rng(5)
    quads, contours = [], []
    for k in range(120):
        w, h = rng.uniform(20, 700), rng.uniform(6, 40)
        a = 0.0 if k % 2 == 0 else np.deg2rad(rng.uniform(-6, 6))
        rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        base = np.array([[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]])
        pts = base @ rot.T + rng.uniform(50, 900, size=2)
        if k % 4 == 0:
            pts = np.round(pts) + rng.choice([-1e-4, 0, 1e-4], size=pts.shape)
        box = np.array(mini(pts.astype(np.float32)), np.float32)
        d = cv2.contourArea(box) * 1.5 / cv2.arcLength(box, True)
        off = pyclipper.PyclipperOffset()
        off.AddPath(box, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
        u = off.Execute(d)[0]
        quads.append(
            {
                "box": box.tolist(),
                "unclip": [list(map(int, p)) for p in u],
                "final": mini(np.array(u)),
            }
        )
        img = np.zeros((1000, 1000), np.uint8)
        cv2.fillPoly(img, [np.round(pts).astype(np.int32)], 255)
        cs, _ = cv2.findContours(img, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        c = max(cs, key=len).reshape(-1, 2)
        contours.append({"pts": c.tolist(), "box": mini(c)})
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps({"quads": quads, "contours": contours}), encoding="utf-8")
    out = _run_node_js(
        tmp_path,
        f"""
import {{ readFileSync }} from "node:fs";
const g = JSON.parse(readFileSync({json.dumps(str(cases))}, "utf-8"));
const f = Math.fround, J = JSON.stringify;
const bad = {{ unclip: [], final: [], contour: [] }};
g.quads.forEach((c, i) => {{
  const u = Pd.unclip(c.box, 1.5);
  if (J(u) !== J(c.unclip)) bad.unclip.push(i);
  if (J(Pd.miniBox(u).box) !== J(c.final.map((p) => p.map(f)))) bad.final.push(i);
}});
g.contours.forEach((c, i) => {{
  if (J(Pd.miniBox(c.pts, "contour").box) !== J(c.box.map((p) => p.map(f)))) bad.contour.push(i);
}});
console.log(J(bad));
""",
    )
    assert out == {"unclip": [], "final": [], "contour": []}


def test_cv_linear_resize_vertical_upscale_edge(tmp_path):
    """cv2.resize INTER_LINEAR — 세로 확대의 첫 행(원본 자리 −1)을 OpenCV처럼 붙잡지 않고 섞는다.

    2026-11-29: 692→704에서 첫 행들 929값이 1씩 달랐다(가로처럼 무게를 (2048, 0)으로 둔 탓).
    """
    np = pytest.importorskip("numpy")
    cv2 = pytest.importorskip("cv2")
    rng = np.random.default_rng(3)
    cases = []
    for (w, h), (ow, oh) in [((40, 30), (41, 31)), ((61, 23), (64, 32)), ((50, 50), (37, 71))]:
        arr = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
        ref = cv2.resize(arr, (ow, oh), interpolation=cv2.INTER_LINEAR)
        cases.append(
            {
                "w": w,
                "h": h,
                "ow": ow,
                "oh": oh,
                "src": arr.ravel().tolist(),
                "ref": ref.ravel().tolist(),
            }
        )
    (tmp_path / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    out = _run_node(
        tmp_path,
        f"""
import {{ readFileSync }} from "node:fs";
const cases = JSON.parse(readFileSync({json.dumps(str(tmp_path / "cases.json"))}, "utf-8"));
console.log(JSON.stringify(cases.map((c) => {{
  const img = {{ width: c.w, height: c.h, data: Uint8Array.from(c.src) }};
  const r = I.resizeCvLinear(img, c.ow, c.oh);
  let diff = 0; for (let i = 0; i < r.data.length; i++) if (r.data[i] !== c.ref[i]) diff++;
  return diff;
}})));
""",
    )
    assert out == [0, 0, 0]


def test_paddle_rec_batches_sort_and_pad(tmp_path):
    """인식 묶음: 가로세로비 안정 정렬 → 6개씩 → 묶음 안 가장 넓은 것에 맞춰 0 채움
    (PaddleX ToBatch)."""
    out = _run_node_js(
        tmp_path,
        """
const crop = (w, h) => ({ width: w, height: h, data: new Uint8Array(w * h * 3).fill(255) });
// 비율: 10, 2, 5, 2(같음 — 들어온 순서 유지), 20, 1, 8
const crops = [crop(480, 48), crop(96, 48), crop(240, 48), crop(48, 24), crop(960, 48),
  crop(48, 48), crop(384, 48)];
const bs = Pd.paddleRecBatches(crops);
const b0 = bs[0];
// 첫 묶음의 둘째 조각(96×48 → 너비 320, 원래 비율 2라 96까지 1, 그 뒤 0)
const row = (b, k, x) => b.data[((k * 3) * b.height) * b.width + x];
console.log(JSON.stringify({
  ids: bs.map((b) => b.ids), widths: bs.map((b) => b.width), n: bs.map((b) => b.n),
  len0: b0.data.length, lit: row(b0, 1, 95), pad: row(b0, 1, 96), padEnd: row(b0, 1, b0.width - 1),
}));
""",
    )
    assert out["ids"] == [[5, 1, 3, 2, 6, 0], [4]]
    assert out["n"] == [6, 1]
    # 묶음 0의 가장 넓은 조각은 비율 10 → 48×10 = 480, 묶음 1은 비율 20 → 960
    assert out["widths"] == [480, 960]
    assert out["len0"] == 6 * 3 * 48 * 480
    assert out["lit"] == pytest.approx(1.0) and out["pad"] == 0 and out["padEnd"] == 0


# ── 줄별 교정(proof.js)·글자별 확신도(pipeline·paddle) ──


def test_confidence_decoders_keep_text_identical(tmp_path):
    """확신도를 덧붙인 풀이가 글자를 한 글자도 바꾸지 않는다 — 무작위 로짓·확률, 공백 지우기."""
    out = _run_node_js(
        tmp_path,
        """
let seed = 7;
const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const chars = ["天", "地", " ", "、", "。", "𠀀", "a"];
let sameText = 0, lenOk = 0, inRange = 0;
const N = 200;
for (let k = 0; k < N; k++) {
  const T = 12, C = chars.length + 1;
  const lg = new Float32Array(T * C).map(() => rnd() * 10 - 5);
  const a = Pl.decodeArgmax(lg, T, C, chars);
  const b = Pl.decodeArgmaxConf(lg, T, C, chars);
  if (a === b.text) sameText++;
  if (Array.from(b.text).length === b.conf.length) lenOk++;
  if (b.conf.every((p) => p > 0 && p <= 1)) inRange++;
}
// 로짓 → softmax: [0, 2, 0] 의 1번 확률 = e^2 / (e^2 + 2)
const soft = Pl.decodeArgmaxConf(new Float32Array([0, 2, 0, 9, 0, 0]), 2, 3, ["가", "나"]);
// 이미 확률이면 그대로
const prob = Pl.decodeArgmaxConf(new Float32Array([0.1, 0.7, 0.2, 1, 0, 0]), 2, 3, ["가", "나"]);
// 공백 지우기: 글은 원본 함수와 같고, 남은 글자의 확신도는 제자리를 지킨다
let stripSame = 0;
for (let k = 0; k < N; k++) {
  const s = Array.from({ length: 10 }, () => chars[Math.floor(rnd() * chars.length)]).join("");
  const conf = Array.from(s).map((_, i) => i / 100);
  const r = Pl.stripSpacesConf({ text: s, conf });
  const ok = r.text === Pl.stripSpacesAroundJaPunct(s)
    && Array.from(r.text).length === r.conf.length;
  if (ok) stripSame++;
}
const kept = Pl.stripSpacesConf({ text: "一 、二", conf: [0.1, 0.2, 0.3, 0.4] });
// CTC: 글자마다 하나, 평균이 score
const probs = new Float32Array([0.1, 0.9, 0, 0.1, 0.9, 0, 0.8, 0.1, 0.1, 0.3, 0, 0.7]);
const ctc = Pd.ctcDecode(probs, 4, 3, ["가", "나"]);
console.log(JSON.stringify({ sameText, lenOk, inRange, N, soft, prob, stripSame, kept, ctc }));
""",
    )
    n = out["N"]
    assert out["sameText"] == n and out["lenOk"] == n and out["inRange"] == n
    import math

    assert out["soft"]["text"] == "가"
    assert out["soft"]["conf"][0] == pytest.approx(math.exp(2) / (math.exp(2) + 2), abs=1e-6)
    assert out["prob"]["text"] == "가" and out["prob"]["conf"] == [pytest.approx(0.7)]
    assert out["stripSame"] == n
    assert out["kept"] == {"text": "一、二", "conf": [0.1, 0.3, 0.4]}
    # 가(0.9) 가(이어짐 — 한 글자) 빈칸 나(0.7)
    assert out["ctc"]["text"] == "가나"
    assert out["ctc"]["conf"] == [pytest.approx(0.9), pytest.approx(0.7)]
    assert out["ctc"]["score"] == pytest.approx(0.8)


def test_koten_page_carries_confidence(tmp_path):
    """古典籍 쪽 읽기가 인식기의 확신도를 줄에 싣는다. 가짜 인식기가 글만 주면 확신도는 null."""
    out = _run_node_js(
        tmp_path,
        """
const img = { width: 300, height: 400, data: new Uint8Array(300 * 400 * 3).fill(255) };
const detect = async () => [{ classIndex: 0, confidence: 0.9, box: [100, 20, 140, 380] }];
const read = async () => ({ text: "天地", conf: [0.99, 0.41] });
const withConf = await Pl.kotenPage(img, { detect, read });
const plain = await Pl.kotenPage(img, { detect, read: async () => "天地" });
console.log(JSON.stringify({ withConf, plain }));
""",
    )
    assert [x["text"] for x in out["withConf"]] == ["天地"]
    assert out["withConf"][0]["conf"] == [0.99, 0.41]
    assert out["plain"][0]["text"] == "天地" and out["plain"][0]["conf"] is None


def test_proof_rows_edits_and_low_confidence(tmp_path):
    """줄별 교정의 셈: 줄 나누기·고친 줄·확신 낮은 글자(고치지 않은 줄만)·줄 바꾸기·
    세로쓰기 판정."""
    out = _run_node_js(
        tmp_path,
        """
const it = {
  text: "天地玄黃\\n宇宙洪荒改\\n日月",
  lines: [
    { text: "天地玄黃", bbox: [100, 10, 130, 300], conf: [0.99, 0.5, 0.99, 0.97] },
    { text: "宇宙洪荒", bbox: [60, 10, 90, 300], conf: [0.2, 0.99, 0.99, 0.99] },
    { text: "日月", bbox: [20, 10, 50, 120], conf: null },
  ],
};
const sp = { text: "가 나", lines: [{ text: "가 나", bbox: null, conf: [0.99, 0.1, 0.5] }] };
const spaced = Pr.proofRows(sp)[0].low;
const rows = Pr.proofRows(it);
const set = Pr.setRow(it.text, 1, "宇宙\\n洪荒");
const vert = Pr.isVerticalPage(it.lines);
const horiz = Pr.isVerticalPage(
  [{ bbox: [0, 0, 500, 30] }, { bbox: [0, 40, 480, 70] }, { bbox: [0, 0, 20, 90] }],
);
const none = Pr.isVerticalPage([{ text: "x", bbox: null }]);
const edited = Pr.editedCount(it);
// 글자 단위(코드포인트) 조각 — 확장 한자가 끼어도 자리가 밀리지 않는다
const segs = Pr.segments("𠀀天地", [1]);
const thr = Pr.LOW_CONF;
console.log(JSON.stringify({ rows, set, vert, horiz, none, edited, segs, spaced, thr }));
""",
    )
    rows = out["rows"]
    assert [r["text"] for r in rows] == ["天地玄黃", "宇宙洪荒改", "日月"]
    assert [r["edited"] for r in rows] == [False, True, False]
    assert rows[0]["low"] == [1]  # 0.5 < 0.95
    assert rows[1]["low"] == []  # 고친 줄은 확신도 자리가 맞지 않으므로 긋지 않는다
    assert rows[2]["low"] == []  # 확신도가 없는 줄(LLM·옛 결과)
    assert rows[0]["bbox"] == [100, 10, 130, 300]
    assert out["set"] == "天地玄黃\n宇宙洪荒\n日月"  # 줄 안의 줄바꿈은 지운다(줄 수가 바뀌지 않게)
    assert out["vert"] is True and out["horiz"] is False and out["none"] is False
    assert out["edited"] == 1
    assert out["segs"] == [
        {"t": "𠀀", "low": False},
        {"t": "天", "low": True},
        {"t": "地", "low": False},
    ]
    assert out["thr"] == 0.95
    assert out["spaced"] == [2]  # 띄어쓰기 자리에는 긋지 않는다(빈칸의 확신도는 뜻이 없다)


def test_proof_keys_next_page_and_crop_size(tmp_path):
    """줄 옮기기 키(가로·세로), 다음 교정할 쪽, 이미지 조각 크기."""
    out = _run_node_js(
        tmp_path,
        """
const base = { shift: false, composing: false, atStart: false, atEnd: false };
const k = (o) => Pr.proofKey({ ...base, ...o });
const keys = {
  enter: k({ key: "Enter", vertical: false }),
  shiftEnter: k({ key: "Enter", shift: true, vertical: false }),
  imeEnter: k({ key: "Enter", composing: true, vertical: false }),
  hDown: k({ key: "ArrowDown", vertical: false }),
  hUp: k({ key: "ArrowUp", vertical: false }),
  esc: k({ key: "Escape", vertical: false }),
  // 세로쓰기: ↑↓는 줄 안에서 글자를 옮기고, 줄 끝·처음에서만 다음·앞 줄로.
  // ←는 다음 줄(왼쪽), →는 앞 줄
  vDownMid: k({ key: "ArrowDown", vertical: true }),
  vDownEnd: k({ key: "ArrowDown", vertical: true, atEnd: true }),
  vUpStart: k({ key: "ArrowUp", vertical: true, atStart: true }),
  vLeft: k({ key: "ArrowLeft", vertical: true }),
  vRight: k({ key: "ArrowRight", vertical: true }),
  hLeft: k({ key: "ArrowLeft", vertical: false }),
  other: k({ key: "a", vertical: false }),
};
const q = [
  { id: "a", status: "done", proofed: true },
  { id: "b", status: "failed" },
  { id: "c", status: "done" },
  { id: "d", status: "done", proofed: true },
];
const next = [Pr.nextToProof(q, "a"), Pr.nextToProof(q, "c"), Pr.nextToProof(q.slice(0, 2), "a")];
const cv = Pr.cropSize([100, 10, 140, 410], true, { thick: 36, maxLen: 600 });
const cvLong = Pr.cropSize([100, 10, 140, 2010], true, { thick: 36, maxLen: 600 });
const ch = Pr.cropSize([10, 10, 410, 50], false, { thick: 36, maxLen: 300 });
console.log(JSON.stringify({ keys, next, cv, cvLong, ch }));
""",
    )
    keys = out["keys"]
    assert keys["enter"] == "next" and keys["shiftEnter"] == "prev" and keys["imeEnter"] is None
    assert keys["hDown"] == "next" and keys["hUp"] == "prev" and keys["esc"] == "revert"
    assert keys["vDownMid"] is None and keys["vDownEnd"] == "next" and keys["vUpStart"] == "prev"
    assert keys["vLeft"] == "next" and keys["vRight"] == "prev"
    assert keys["hLeft"] is None and keys["other"] is None
    # c 다음에 교정할 쪽은 없다(a·d는 교정 끝, b는 실패) → 앞으로 돌아가도 없다
    assert out["next"] == ["c", None, None]
    assert out["cv"] == {"cssW": 36, "cssH": 360}
    assert out["cvLong"] == {"cssW": 12, "cssH": 600}  # 너무 길면 줄여 넣는다(비율 유지)
    assert out["ch"] == {"cssW": 300, "cssH": 30}


def test_results_store_keeps_proof_state(tmp_path):
    """저장하는 쪽 기록에 《교정 끝》·고친 글·인식기 글(확신도 포함)이 따로 남는다."""
    out = _run_node_js(
        tmp_path,
        f"""
const S = await import({json.dumps((WEB / "js" / "results-store.js").as_uri())});
const line = {{ text: "天地", bbox: [0, 0, 10, 40], conf: [0.9, 0.2] }};
const row = S.persistable({{ id: "p1", order: 0, name: "a.png", page: null, status: "running",
  proofed: true, text: "天地改", lines: [line], file: {{}}, thumb: "data:" }});
console.log(JSON.stringify(row));
""",
    )
    assert out["proofed"] is True and out["status"] == "pending"
    assert out["text"] == "天地改"
    assert out["lines"][0] == {"text": "天地", "bbox": [0, 0, 10, 40], "conf": [0.9, 0.2]}
    assert "file" not in out and "thumb" not in out


# ── 휴대폰 사진(exif.js) — EXIF 방향 ──


def test_exif_orientation_from_real_jpegs(tmp_path):
    """Pillow가 EXIF 방향(1·3·6·8, 큰·작은 끝 둘 다)을 넣은 JPEG에서 방향을 읽고,
    돌린 뒤 크기를 셈한다.
    EXIF가 없는 JPEG·PNG는 1."""
    pil = pytest.importorskip("PIL.Image")
    names = {}
    for o in (1, 3, 6, 8):
        for order in ("II", "MM"):
            img = pil.new("RGB", (40, 30), (255, 255, 255))
            exif = pil.Exif()
            exif[0x0112] = o
            p = tmp_path / f"o{o}{order}.jpg"
            img.save(p, exif=exif.tobytes() if order == "II" else _exif_mm(o))
            names[f"{o}{order}"] = str(p)
    pil.new("RGB", (40, 30)).save(tmp_path / "plain.jpg")
    pil.new("RGB", (40, 30)).save(tmp_path / "plain.png")
    names["plain"] = str(tmp_path / "plain.jpg")
    names["png"] = str(tmp_path / "plain.png")
    out = _run_node_js(
        tmp_path,
        f"""
import {{ readFileSync }} from "node:fs";
const Ex = await import({json.dumps((WEB / "js" / "exif.js").as_uri())});
const names = {json.dumps(names)};
const read = ([k, p]) => [k, Ex.jpegOrientation(readFileSync(p))];
const got = Object.fromEntries(Object.entries(names).map(read));
const sizes = [1, 3, 6, 8].map((o) => Ex.orientedSize(o, 40, 30));
const broken = Ex.jpegOrientation(new Uint8Array([0xff, 0xd8, 0xff, 0xe1, 0x00]));
console.log(JSON.stringify({{ got, sizes, broken }}));
""",
    )
    for o in (1, 3, 6, 8):
        assert out["got"][f"{o}II"] == o and out["got"][f"{o}MM"] == o
    assert out["got"]["plain"] == 1 and out["got"]["png"] == 1
    assert out["sizes"] == [[40, 30], [40, 30], [30, 40], [30, 40]]
    assert out["broken"] == 1  # 잘린 머리는 1로(읽지 못하면 돌리지 않는다)


def _exif_mm(o: int) -> bytes:
    """큰 끝(Motorola, MM) EXIF — 아이폰 사진이 이 꼴이다.
    Pillow는 작은 끝으로만 쓰므로 손으로 짠다."""
    import struct

    ifd = struct.pack(">H", 1) + struct.pack(">HHIHH", 0x0112, 3, 1, o, 0) + struct.pack(">I", 0)
    return b"Exif\x00\x00" + b"MM\x00\x2a" + struct.pack(">I", 8) + ifd


def test_exif_orient_matrix_matches_pillow_transpose(tmp_path):
    """방향 1~8의 canvas 변환이 Pillow ImageOps.exif_transpose와 화소 자리까지 같다(3×2 그림)."""
    pil = pytest.importorskip("PIL.Image")
    ops = pytest.importorskip("PIL.ImageOps")
    w, h = 3, 2
    raw = [[(x + 1) * 10 + y for x in range(w)] for y in range(h)]
    want = {}
    for o in range(1, 9):
        img = pil.new("L", (w, h))
        img.putdata([raw[y][x] for y in range(h) for x in range(w)])
        ex = img.getexif()
        ex[0x0112] = o
        img.info["exif"] = ex.tobytes()
        t = ops.exif_transpose(img)
        want[o] = [[t.getpixel((x, y)) for x in range(t.width)] for y in range(t.height)]
    out = _run_node_js(
        tmp_path,
        f"""
const Ex = await import({json.dumps((WEB / "js" / "exif.js").as_uri())});
const raw = {json.dumps(raw)};
const res = {{}};
for (let o = 1; o <= 8; o++) {{
  const [W, H] = Ex.orientedSize(o, {w}, {h});
  const [a, b, c, d, e, f] = Ex.orientMatrix(o, {w}, {h});
  const grid = Array.from({{ length: H }}, () => new Array(W).fill(-1));
  for (let y = 0; y < {h}; y++) for (let x = 0; x < {w}; x++) {{
    const px = x + 0.5, py = y + 0.5;
    grid[Math.floor(b * px + d * py + f)][Math.floor(a * px + c * py + e)] = raw[y][x];
  }}
  res[o] = grid;
}}
console.log(JSON.stringify(res));
""",
    )
    for o in range(1, 9):
        assert out[str(o)] == want[o], o


# ── 검색되는 PDF(pdf-writer.js) — 보이지 않는 글자 층을 PyMuPDF로 뽑아 원래 글과 맞춘다 ──


PDF_LIB = (WEB / "vendor" / "pdf-lib" / "1.17.1" / "pdf-lib.esm.min.js").as_uri()


def _make_searchable_pdf(tmp_path, pages_spec):
    """pages_spec: [{w, h, gray, vertical, lines:[{text,bbox}]}] → (PDF 경로, 쪽 크기 pt)."""
    pil = pytest.importorskip("PIL.Image")
    specs = []
    for k, sp in enumerate(pages_spec):
        fill = 200 if sp["gray"] else (230, 220, 200)
        img = pil.new("L" if sp["gray"] else "RGB", (sp["w"], sp["h"]), fill)
        p = tmp_path / f"img{k}.jpg"
        img.save(p, quality=80)
        specs.append({**sp, "jpg": str(p)})
    out_pdf = tmp_path / "out.pdf"
    out = _run_node_js(
        tmp_path,
        f"""
import {{ readFileSync, writeFileSync }} from "node:fs";
const W = await import({json.dumps((WEB / "js" / "pdf-writer.js").as_uri())});
const specs = {json.dumps(specs, ensure_ascii=False)};
const PL = await import({json.dumps(PDF_LIB)});
const pages = specs.map((s) => {{
  const bytes = new Uint8Array(readFileSync(s.jpg));
  const info = W.jpegInfo(bytes);
  return {{ source: {{ kind: "jpeg", bytes, ...info }}, pxWidth: s.w, pxHeight: s.h,
    vertical: s.vertical, lines: s.lines }};
}});
const r = await W.makeSearchablePdf(pages, {{ title: "시험 文書" }}, PL);
writeFileSync({json.dumps(str(out_pdf))}, r.bytes);
const dims = (p) => [p.source.width, p.source.height,
  p.source.components, ...W.imagePageSize(p.pxWidth, p.pxHeight)];
console.log(JSON.stringify({{ size: r.bytes.length, info: pages.map(dims) }}));
""",
    )
    return out_pdf, out


def test_searchable_pdf_text_layer_extracts_horizontal_and_vertical(tmp_path):
    fitz = pytest.importorskip("fitz")
    horiz = ["산모퉁이를 돌자 바다가 한눈에", "國之大事 在祀與戎 𠀀字", "짧은 줄"]
    vert = ["天地玄黃宇宙洪荒", "日月盈昃辰宿列張", "寒來暑往"]
    spec = [
        {
            "w": 1200, "h": 900, "gray": False, "vertical": False,
            "lines": [{"text": t, "bbox": [100, 100 + 120 * i, 100 + 60 * len(t), 160 + 120 * i]}
                      for i, t in enumerate(horiz)],
        },
        {
            "w": 900, "h": 1200, "gray": True, "vertical": True,
            "lines": [{"text": t, "bbox": [700 - 120 * i, 100, 760 - 120 * i, 100 + 110 * len(t)]}
                      for i, t in enumerate(vert)],
        },
    ]
    pdf_path, out = _make_searchable_pdf(tmp_path, spec)
    assert out["info"][0][:3] == [1200, 900, 3] and out["info"][1][:3] == [900, 1200, 1]
    # 300dpi로 본다: 1200px = 4인치 = 288pt
    assert out["info"][0][3:] == [288, 216]
    doc = fitz.open(pdf_path)
    assert doc.page_count == 2
    assert doc.metadata["title"] == "시험 文書"
    for page, want, sp in zip(doc, (horiz, vert), spec):
        assert len(page.get_images()) == 1
        got = [ln for ln in page.get_text("text").split("\n") if ln.strip()]
        assert got == want, (got, want)
        # 글자 층이 줄 상자 자리에 있다: 뽑은 줄마다 가운데 점이 원래 상자(pt로 바꾼) 안
        s = 72 / 300
        blocks = page.get_text("dict")["blocks"]
        spans = [sp_ for b in blocks for ln in b.get("lines", []) for sp_ in ln["spans"]]
        for line in sp["lines"]:
            x1, y1, x2, y2 = (v * s for v in line["bbox"])
            hit = [
                q for q in spans
                if q["text"].strip() and x1 <= (q["bbox"][0] + q["bbox"][2]) / 2 <= x2
                and y1 <= (q["bbox"][1] + q["bbox"][3]) / 2 <= y2
            ]
            assert "".join(q["text"] for q in hit).replace(" ", "") == line["text"].replace(" ", "")
    # 검색: 한자·한글 모두 찾는다
    assert doc[0].search_for("바다가") and doc[0].search_for("𠀀字")
    assert doc[1].search_for("宇宙洪荒")


def test_searchable_pdf_keeps_original_image_quality(tmp_path):
    """검색되는 PDF는 쪽 그림을 다시 압축하지 않는다(2026-12-01 사용자 지적 — 화질을 낮춰도 된다고
    한 적이 없다).

    - JPEG: 원본 바이트가 그대로 들어간다.
      EXIF로 돌린 사진(6 = 시계 방향 90°)도 바이트는 그대로, 쪽에서만 선다.
    - PNG: 무손실 — 화소가 하나도 바뀌지 않는다.
    """
    fitz = pytest.importorskip("fitz")
    from PIL import Image

    jpg = tmp_path / "a.jpg"
    im = Image.new("RGB", (400, 300), (255, 255, 255))
    for x in range(0, 60):
        for y in range(0, 40):
            im.putpixel((x, y), (255, 0, 0))  # 원본 왼쪽 위에 빨간 네모
    im.save(jpg, quality=70)
    png = tmp_path / "b.png"
    pim = Image.new("RGB", (300, 200), (250, 250, 250))
    for x in range(300):
        pim.putpixel((x, 100), (x % 256, (3 * x) % 256, 7))  # 압축하면 뭉개질 줄무늬
    pim.save(png)
    out_pdf = tmp_path / "q.pdf"
    _run_node_js(
        tmp_path,
        f"""
import {{ readFileSync, writeFileSync }} from "node:fs";
const W = await import({json.dumps((WEB / "js" / "pdf-writer.js").as_uri())});
const PL = await import({json.dumps(PDF_LIB)});
const j = new Uint8Array(readFileSync({json.dumps(str(jpg))}));
const p = new Uint8Array(readFileSync({json.dumps(str(png))}));
const pages = [
  {{ source: {{ kind: "jpeg", bytes: j, ...W.jpegInfo(j) }}, pxWidth: 400, pxHeight: 300,
     lines: [{{ text: "가나", bbox: [10, 10, 100, 50] }}] }},
  {{ source: {{ kind: "jpeg", bytes: j, ...W.jpegInfo(j), orient: 6 }}, pxWidth: 300, pxHeight: 400,
     lines: [{{ text: "다라", bbox: [10, 10, 100, 50] }}] }},
  {{ source: {{ kind: "png", bytes: p }}, pxWidth: 300, pxHeight: 200,
     lines: [{{ text: "마바", bbox: [10, 10, 100, 50] }}] }},
];
const r = await W.makeSearchablePdf(pages, {{ title: "q" }}, PL);
writeFileSync({json.dumps(str(out_pdf))}, r.bytes);
console.log(JSON.stringify(r.fallback));
""",
    )
    doc = fitz.open(out_pdf)
    raw = jpg.read_bytes()
    for i in (0, 1):
        xref = doc[i].get_images()[0][0]
        assert doc.xref_stream_raw(xref) == raw  # 원본 JPEG 바이트 그대로
    assert [doc[i].get_text().strip() for i in range(3)] == ["가나", "다라", "마바"]
    # 돌린 사진: 쪽은 세로(300×400 비율), 원본 왼쪽 위 빨간 네모가 오른쪽 위에 온다(시계 방향 90°)
    r1 = doc[1].rect
    assert r1.height > r1.width
    pix = doc[1].get_pixmap(dpi=72)
    red = pix.pixel(pix.width - 3, 3)
    white = pix.pixel(3, 3)
    assert red[0] > 200 and red[1] < 80 and white[1] > 200, (red, white)
    # PNG: 화소가 그대로
    info = doc.extract_image(doc[2].get_images()[0][0])
    from io import BytesIO

    back = Image.open(BytesIO(info["image"])).convert("RGB")
    assert back.size == (300, 200) and back.tobytes() == pim.tobytes()


def test_searchable_pdf_copies_original_pdf_page(tmp_path):
    """PDF 쪽은 원본 PDF의 그 쪽을 그대로 옮기고 글자 층만 얹는다 — 원래 그림 바이트·원래 글자가
    남는다.

    줄 상자는 PDF.js가 그린 그림의 좌표라, 잘라 낸 쪽(CropBox)·돌린 쪽(/Rotate 90)에서도
    PDF.js 뷰포트 행렬로 제자리에 놓여야 한다(PDF.js 3.11 PageViewport와 같은 셈으로 행렬을 만든다).
    """
    fitz = pytest.importorskip("fitz")
    from PIL import Image

    jpg = tmp_path / "scan.jpg"
    Image.new("RGB", (600, 800), (240, 235, 220)).save(jpg, quality=85)
    src = fitz.open()
    for rot in (0, 90):
        pg = src.new_page(width=300, height=400)
        pg.insert_image(pg.rect, filename=str(jpg))
        pg.insert_text((20, 30), "orig", fontsize=10)
        if rot == 0:
            pg.set_cropbox(fitz.Rect(20, 10, 280, 390))  # 왼쪽 20·위 10pt 잘라 냄
        else:
            pg.set_rotation(90)
    src_pdf = tmp_path / "src.pdf"
    src.save(src_pdf)
    src.close()

    def viewport(page):
        # PDF.js PageViewport(scale 1): 사용자 좌표 → 화면(왼쪽 위 원점)
        mb = page.mediabox
        cb = page.cropbox
        x0, y0 = cb.x0, mb.y1 - cb.y1  # PyMuPDF cropbox는 위쪽 원점 → PDF 좌표로
        x1, y1 = cb.x1, mb.y1 - cb.y0
        rot = page.rotation
        if rot == 0:
            return [1, 0, 0, -1, -x0, y1], x1 - x0, y1 - y0
        return [0, 1, 1, 0, -y0, -x0], y1 - y0, x1 - x0

    srcdoc = fitz.open(src_pdf)
    specs = []
    for i, pg in enumerate(srcdoc):
        T, vw, vh = viewport(pg)
        pxw, pxh = round(vw * 2), round(vh * 2)
        specs.append({"T": T, "vw": vw, "vh": vh, "pxw": pxw, "pxh": pxh,
                      "box": [40, 60, 240, 100], "text": f"글자층{i}"})
    out_pdf = tmp_path / "out.pdf"
    _run_node_js(
        tmp_path,
        f"""
import {{ readFileSync, writeFileSync }} from "node:fs";
const W = await import({json.dumps((WEB / "js" / "pdf-writer.js").as_uri())});
const PL = await import({json.dumps(PDF_LIB)});
const bytes = new Uint8Array(readFileSync({json.dumps(str(src_pdf))}));
const specs = {json.dumps(specs, ensure_ascii=False)};
const pages = specs.map((s, i) => ({{
  source: {{ kind: "pdf", key: "f", bytes, pageIndex: i, transform: s.T,
    vpWidth: s.vw, vpHeight: s.vh }},
  pxWidth: s.pxw, pxHeight: s.pxh, vertical: false, lines: [{{ text: s.text, bbox: s.box }}],
}}));
const r = await W.makeSearchablePdf(pages, {{ title: "p" }}, PL);
writeFileSync({json.dumps(str(out_pdf))}, r.bytes);
console.log(JSON.stringify(r.fallback));
""",
    )
    out = fitz.open(out_pdf)
    raw = jpg.read_bytes()
    for i, pg in enumerate(out):
        assert out.xref_stream_raw(pg.get_images()[0][0]) == raw  # 원본 그림 바이트 그대로
        assert pg.rotation == srcdoc[i].rotation and pg.cropbox == srcdoc[i].cropbox
        words = pg.get_text()
        assert "orig" in words and f"글자층{i}" in words  # 원래 글자 + 얹은 글자 층
        # 얹은 글자의 자리: 화면(보이는 쪽) 좌표에서 줄 상자(px/2 = pt) 안
        hits = pg.search_for(f"글자층{i}")
        assert hits
        c = (hits[0].tl + hits[0].br) / 2 * pg.rotation_matrix
        x1, y1, x2, y2 = (v / 2 for v in specs[i]["box"])
        assert x1 - 3 <= c.x <= x2 + 3 and y1 - 3 <= c.y <= y2 + 3, (i, c, (x1, y1, x2, y2))


def test_searchable_pdf_missing_boxes_and_line_direction(tmp_path):
    """상자가 없는 줄(LLM 판독)은 쪽 위에 고르게 놓아 검색은 되게 하고,
    줄 방향은 상자 꼴로 정한다."""
    out = _run_node_js(
        tmp_path,
        f"""
const W = await import({json.dumps((WEB / "js" / "pdf-writer.js").as_uri())});
const two = [{{ text: "가", bbox: null }}, {{ text: "나", bbox: null }}];
const filled = W.fillMissingBoxes(two, 1000, 800, false);
const half = [{{ text: "가", bbox: null }}, {{ text: "나", bbox: [1, 2, 3, 4] }}];
const filledV = W.fillMissingBoxes(half, 1000, 800, true);
const dir = [W.lineVertical([0, 0, 10, 100], false), W.lineVertical([0, 0, 100, 10], true),
  W.lineVertical([0, 0, 50, 52], true), W.lineVertical([0, 0, 50, 52], false)];
console.log(JSON.stringify({{ filled, filledV, dir }}));
""",
    )
    f = out["filled"]
    assert len(f) == 2 and all(x["bbox"] for x in f)
    assert f[0]["bbox"][1] < f[1]["bbox"][1]  # 가로쓰기: 위에서 아래로
    v = out["filledV"]
    assert v[1]["bbox"] == [1, 2, 3, 4] and v[0]["bbox"][0] > 500  # 세로쓰기: 오른쪽부터
    assert out["dir"] == [True, False, True, False]  # 정사각형에 가까우면 쪽 방향을 따른다


def test_searchable_pdf_uses_corrected_text_on_recognizer_boxes(tmp_path):
    """PDF 글자 층은 사람이 고친 글을 쓰고, 줄 수가 같을 때만 인식기 상자에 놓는다."""
    out = _run_node_js(
        tmp_path,
        f"""
const W = await import({json.dumps((WEB / "js" / "pdf-writer.js").as_uri())});
const lines = [{{ text: "天地", bbox: [0, 0, 10, 20] }}, {{ text: "玄皇", bbox: [20, 0, 30, 20] }}];
const a = W.pageTextLines(["天地", "玄黃"].join(String.fromCharCode(10)), lines);
const b = W.pageTextLines(["天地", "玄", "黃"].join(String.fromCharCode(10)), lines);
console.log(JSON.stringify([a, b]));
""",
    )
    same, more = out
    assert same["placed"] and same["lines"][1] == {"text": "玄黃", "bbox": [20, 0, 30, 20]}
    assert not more["placed"] and [x["bbox"] for x in more["lines"]] == [None, None, None]


# ── 로컬 앱으로 이어 작업(local-export.js) — L2·L3는 로컬 앱 스키마로 검증한다 ──


def _local_export(tmp_path, items):
    return _run_node_js(
        tmp_path,
        f"""
const X = await import({json.dumps((WEB / "js" / "local-export.js").as_uri())});
const items = {json.dumps(items, ensure_ascii=False)};
for (const it of items) if (it.file) it.file = {{ fake: true }};
const r = X.buildExport(items, {{ created: "2026-11-29T00:00:00Z" }});
const brief = (f) => (f.need ? {{ name: f.name, need: f.need.kind, item: f.need.item.name }}
  : {{ name: f.name, text: f.text }});
const files = r.files.map(brief);
// 그림·PDF의 sha256은 브라우저가 바이트를 채운 뒤 셈한다 — 여기서는 이름마다 가짜 값
const needs = r.files.filter((f) => f.need);
const hashes = Object.fromEntries(needs.map((f) => [f.name, "h:" + f.name]));
const manifest = X.withHashes(r.manifest, hashes);
console.log(JSON.stringify({{ manifest, files }}));
""",
    )


def _validator(name):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((ROOT / "schemas" / "source_repo" / name).read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema)


IVS_LINE = "葛" + chr(0xE0100) + "城"  # 葛 + 이체자 선택자 VS17 + 城 (세 코드포인트, 두 글자)
COMB_LINE = "가" + chr(0x0301) + "나"  # 가 + 결합 예음 부호 + 나 (NFC로 합쳐지지 않는 조합)


def test_local_export_l2_l3_validate_against_local_schemas(tmp_path):
    nl = chr(10)
    items = [
        {  # PDF 3쪽째 — 세로, 엔진 판독, 한 줄 고침
            "name": "책.pdf", "kind": "pdf", "fileKey": "k1", "page": 3, "pageCount": 9,
            "file": True,
            "imgW": 1200, "imgH": 1600, "status": "done", "proofed": True,
            "engine": {"id": "koten", "name": "NDL古典籍OCR-Lite 1.4.3", "version": "1.4.3"},
            "lines": [
                {"text": "天地玄", "bbox": [900, 100, 960, 400], "conf": [0.99, 0.5, 1.0]},
                {"text": "𠀀字", "bbox": [800, 100, 860, 300], "conf": [0.9, 0.97]},
            ],
            "text": "天地玄" + nl + "𠀀子",
            "translation": "하늘과 땅", "trMeta": "Claude · m", "trSource": "다른 원문",
        },
        {  # 같은 PDF 5쪽째 — 같은 권
            "name": "책.pdf", "kind": "pdf", "fileKey": "k1", "page": 5, "pageCount": 9,
            "file": True, "imgW": 1200, "imgH": 1600, "status": "done",
            "engine": {"id": "koten", "version": "1.4.3"},
            # 이체자 선택자(IVS)·결합 문자가 붙은 글자가 있는 줄
            # — 글은 정규화 없이 그대로, characters는 null
            "text": "黃" + nl + IVS_LINE + nl + COMB_LINE,
            "lines": [
                {"text": "黃", "bbox": [900, 100, 960, 160], "conf": [0.9]},
                {"text": IVS_LINE, "bbox": [800, 100, 860, 300], "conf": [0.9, 0.9, 0.9]},
                {"text": COMB_LINE, "bbox": [700, 100, 760, 300], "conf": [0.9, 0.9, 0.9]},
            ],
        },
        {  # 돌린 사진 — LLM 판독(상자 없음), 줄을 하나 더함
            "name": "사진-1.jpg", "kind": "image", "ext": "jpg", "orient": 6, "file": True,
            "imgW": 800, "imgH": 1000, "status": "done",
            "engine": {"id": "llm", "provider": "openai", "model": "gpt-x"},
            "lines": [{"text": "가나", "bbox": None}],
            "text": "가나" + nl + "다",
        },
        {  # 새로 고친 뒤(원본 파일 없음), 옛 결과라 그림 크기도 없음
            "name": "옛.png", "kind": "image", "ext": "png", "status": "done",
            "lines": [{"text": "라", "bbox": None}], "text": "라",
        },
    ]
    out = _local_export(tmp_path, items)
    m = out["manifest"]
    files = {f["name"]: f for f in out["files"]}
    assert m["format"] == "ctb-web-export" and m["format_version"] == 1
    assert [p["part_id"] for p in m["parts"]] == ["vol1", "vol2"]
    assert m["parts"][0]["source"] == "pdf/vol1_책.pdf"
    assert files["pdf/vol1_책.pdf"]["need"] == "pdf"
    got = [(p["part_id"], p["page_number"]) for p in m["pages"]]
    assert got == [("vol1", 3), ("vol1", 5), ("vol2", 1), ("vol2", 2)]
    p0, p1, p2, p3 = m["pages"]
    assert p0["edited_lines"] == 1 and p0["proofed"] and p0["translation_stale"]
    assert p2["image"] == "images/vol2_p0001.jpg" and p2["exif_orientation"] == 6
    # 돌린 사진은 원본 바이트도 함께(다시 인코딩한 것만 남기면 되돌릴 수 없다)
    assert p2["image_original"] == "images/orig/vol2_p0001.jpg"
    assert files["images/orig/vol2_p0001.jpg"]["need"] == "image_orig"
    assert p2["line_count_mismatch"]
    assert p2["edited_lines"] is None
    assert p3["image"] is None and p3["missing_image"] and p3["layout"] is None
    # 무결성: 권의 PDF와 쪽 그림마다 sha256
    assert m["parts"][0]["sha256"] == "h:pdf/vol1_책.pdf"
    assert p2["image_sha256"] == "h:images/vol2_p0001.jpg"
    assert p2["image_original_sha256"] == "h:images/orig/vol2_p0001.jpg"
    assert p3["image_sha256"] is None
    # 고친 글: 교정한 쪽만 corrected_text(인식 글은 L2에 있으니 겹쳐 두지 않는다)
    assert p0["corrected_text"] == "text/vol1_p0003.txt"
    assert p1["corrected_text"] is None and "text/vol1_p0005.txt" not in files
    assert p2["corrected_text"] == "text/vol2_p0001.txt"
    assert all("text" not in p for p in m["pages"])
    assert files["text/vol1_p0003.txt"]["text"] == "天地玄" + nl + "𠀀子"
    assert files["translation/vol1_p0003.txt"]["text"] == "하늘과 땅"
    l2 = _validator("ocr_page.schema.json")
    l3 = _validator("layout_page.schema.json")
    n2 = n3 = 0
    for name, f in files.items():
        if name.startswith("ocr/"):
            doc = json.loads(f["text"])
            assert not list(l2.iter_errors(doc)), (name, [e.message for e in l2.iter_errors(doc)])
            n2 += 1
        if name.startswith("layout/"):
            doc = json.loads(f["text"])
            assert not list(l3.iter_errors(doc)), (name, [e.message for e in l3.iter_errors(doc)])
            n3 += 1
    assert (n2, n3) == (4, 3)
    first = json.loads(files["ocr/vol1_p0003.json"]["text"])
    assert first["ocr_engine"] == "ndlkotenocr-lite-web@1.4.3"
    assert first["ocr_config"]["direction"] == "vertical_rtl"
    # ocr_config는 스키마가 이름을 적은 키만
    cfg_schema = _validator("ocr_page.schema.json").schema["properties"]["ocr_config"]
    allowed = set(cfg_schema["oneOf"][1]["properties"])
    assert set(first["ocr_config"]) <= allowed
    line = first["ocr_results"][0]["lines"][1]
    assert line["text"] == "𠀀字"  # L2는 인식기 원문(고친 글은 text/)
    assert [c["char"] for c in line["characters"]] == ["𠀀", "字"]
    p5 = json.loads(files["ocr/vol1_p0005.json"]["text"])["ocr_results"][0]["lines"]
    assert [x["text"] for x in p5] == ["黃", IVS_LINE, COMB_LINE]  # 정규화하지 않았다
    assert p5[0]["characters"] and p5[1]["characters"] is None and p5[2]["characters"] is None
    assert json.loads(files["ocr/vol2_p0001.json"]["text"])["ocr_engine"] == "llm:openai/gpt-x"
    lay = json.loads(files["layout/vol1_p0003.json"]["text"])
    assert lay["blocks"][0]["bbox"] == [800, 100, 960, 400]


def test_searchable_pdf_font_glyphs_have_area(tmp_path):
    """글자 층 글꼴의 모든 글자가 넓이 있는 모양(글자 칸 네모)을 가진다.

    빈 모양이면 Chrome(PDFium)이 글자 상자를 0 크기로 잡아, 돌려 쓴 세로 줄을 고르지도 찾지도 못했다
    (2026-11-29 headless Chrome 실측 — 가로 줄은 됐다).
    글자 층은 Tr 3(보이지 않음)이라 모양이 화면에 나오지 않는다.
    글자가 많아 짧은 loca가 넘치면 긴 loca로 바뀌는 자리도 본다.
    """
    import struct

    out = _run_node_js(
        tmp_path,
        f"""
const W = await import({json.dumps((WEB / "js" / "pdf-writer.js").as_uri())});
console.log(JSON.stringify([5, 6000].map((n) => Array.from(W.glyphlessFont(n)))));
""",
    )
    for n, raw in zip((5, 6000), out):
        font = bytes(raw)
        k = struct.unpack(">H", font[4:6])[0]
        tabs = {}
        for i in range(k):
            tag, _, off, ln = struct.unpack(">4sIII", font[12 + 16 * i : 28 + 16 * i])
            tabs[tag.decode()] = font[off : off + ln]
        long_loca = struct.unpack(">h", tabs["head"][50:52])[0] == 1
        assert long_loca == (n == 6000)
        num = struct.unpack(">H", tabs["maxp"][4:6])[0]
        assert num == n
        fmt, size = (">I", 4) if long_loca else (">H", 2)
        mul = 1 if long_loca else 2
        raw_loca = tabs["loca"]
        loca = [
            struct.unpack(fmt, raw_loca[size * i : size * (i + 1)])[0] * mul for i in range(n + 1)
        ]
        assert loca[-1] == len(tabs["glyf"])
        for i in range(n):
            g = tabs["glyf"][loca[i] : loca[i + 1]]
            assert len(g) >= 10, (n, i)
            contours, x0, y0, x1, y1 = struct.unpack(">hhhhh", g[:10])
            assert contours == 1 and x1 > x0 and y1 > y0, (n, i)


_GEMINI_MODELS = [
    "gemini-4-hydrogen", "gemini-4-carbon", "gemini-3.8-flash", "gemini-3-flash-preview",
    "gemini-3-pro-preview", "gemini-3.1-pro-preview", "gemini-2.5-flash", "gemini-2.5-pro",
    "gemini-2.0-flash", "models/gemini-4-hydrogen", "나중-모델",
]


def test_web_gemini_thinking_matches_local_provider(tmp_path):
    """웹 판이 Gemini를 부를 때의 사고 설정이 로컬 앱과 같다
    (gemini_provider._build_thinking_config, D-159).

    웹 판은 사고를 끈다(D-074 — 판독·번역은 사고 없이).
    3 세대 이후는 thinkingLevel(끌 수 없어 최저 단계), 2.5 이하는 thinkingBudget 0,
    Pro 2.5는 0을 거부하므로 보내지 않는다.
    사고를 안 끄면 사고 토큰이 maxOutputTokens를 먹어 JSON 답이 잘린다.
    """
    import types as _types

    from llm.providers.gemini_provider import GeminiProvider

    fake = _types.SimpleNamespace(ThinkingConfig=lambda **kw: kw)
    want = {}
    for m in _GEMINI_MODELS:
        short = m.split("/", 1)[1] if m.startswith("models/") else m
        cfg = GeminiProvider._build_thinking_config(fake, short, False, 0)
        # REST 이름으로 옮긴다(파이썬 SDK는 thinking_level·thinking_budget)
        rest = {"thinking_level": "thinkingLevel", "thinking_budget": "thinkingBudget"}
        want[m] = None if cfg is None else {rest[k]: v for k, v in cfg.items()}
    out = _run_node_js(
        tmp_path,
        f"""
const models = {json.dumps(_GEMINI_MODELS)};
const got = Object.fromEntries(models.map((m) => [m, L.geminiThinkingConfig(m)]));
const prov = {{ id: "gemini", api_base: "https://g.example/v1beta" }};
const req = (m) => L.buildRequest(prov, {{ key: "k", model: m, system: "s", user: "u" }});
const body = (m) => JSON.parse(req(m).init.body);
console.log(JSON.stringify({{ got, hyd: body("gemini-4-hydrogen"), pro: body("gemini-2.5-pro") }}));
""",
    )
    assert out["got"] == want
    assert want["gemini-4-hydrogen"] == {"thinkingLevel": "low"}
    assert want["gemini-2.5-flash"] == {"thinkingBudget": 0}
    assert out["hyd"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert "thinkingConfig" not in out["pro"]["generationConfig"]


def test_hangul_kind_warns_hanja_is_dropped():
    """「순한글 문헌」 카드가 한자는 빠진다고 미리 말한다.

    그 엔진(korean_PP-OCRv5_mobile_rec)의 글자표에 한자가 0자라, 국한문 쪽을 읽으면
    한자가 아무 표시 없이 빠지고 앞뒤 글이 붙는다
    (국한문 논문 15쪽 실측: 한글 CER 3.2%, 한자 100% 누락). 가리키는 카드도 있어야 한다.
    """
    src = (WEB / "js" / "app.js").read_text(encoding="utf-8")
    m = re.search(r'id: "hangul",[^}]*?note: "([^"]*)"', src, re.S)
    assert m, "순한글 카드 정의를 찾지 못했다"
    assert "한자는 읽지 못하고 빠집니다 — 한자가 섞이면 「한자가 섞인 논문·그 밖」" in m.group(1)
    assert 'title: "한자가 섞인 논문·그 밖"' in src


# ── 깔끔한 마크다운(js/mdclean.js) — 줄 상자로만 판정한다(AI 없음) ──


def _md_line(text, x0, y0, x1, h=22):
    return {"text": text, "bbox": [x0, y0, x1, y0 + h]}


def _md_page(page_no, body, head="玄同 李安中硏究", foot=None, w=1000, h=1400):
    """머리말·꼬리(쪽 번호)·본문 줄로 쪽 하나.

    body: [(글, x0, x1, 위쪽 띄움)] — 띄움은 앞 줄 아래와의 간격.
    """
    lines = []
    if head is not None:
        lines.append(_md_line(head, 420, 200, 580, 20))
    y = 260
    for text, x0, x1, gap in body:
        y += gap
        lines.append(_md_line(text, x0, y, x1))
        y += 22
    if foot is not None:
        lines.append(_md_line(foot, 460, 1290, 540, 20))
    return {"pageNo": page_no, "imgW": w, "imgH": h, "lines": lines, "text": None}


def _mdclean(tmp_path, pages, opts=None):
    return _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const pages = {json.dumps(pages, ensure_ascii=False)};
const r = M.buildCleanMarkdown(pages, {json.dumps(opts or {})});
console.log(JSON.stringify({{ ...r, plain: M.plainOf(r.markdown) }}));
""",
    )


_FULL, _L, _R = 900, 150, 900  # 본문 단: 왼쪽 150, 오른쪽 끝 900


def _md_book():
    """4쪽: 매 쪽 머리말, 꼬리에 「- 93 -」 꼴 쪽 번호, 2쪽 첫머리 가운데 제목,
    쪽을 넘어 이어지는 문단."""
    return [
        _md_page(1, [
            ("Ⅰ. 머리말", 400, 600, 20),
            ("이안중은 조선 후기의 문인으로 그 문학은 아직 충분히", 170, _FULL, 30),
            ("검토되지 않았다. 이 글은 그의 시세계를 살핀다.", 150, 640, 10),
            ("그는 젊어서 과거에 여러 번 응시했으나 낙방하고", 170, _FULL, 10),
            ("문학에 전념하게 된다. 그 과정을 차례로 본다", 150, _FULL, 10),
        ], foot="- 93 -"),
        _md_page(2, [
            ("면 다음과 같다.", 150, 400, 0),
            ("1. 생애", 440, 560, 30),
            ("天地玄黃宇宙洪荒日月盈昃辰宿列張寒來暑往秋收冬", 150, _FULL, 30),
            ("藏閏餘成歲", 150, _FULL, 10),  # 끝까지 찼지만 다음 줄과 간격이 벌어져 문단이 끝난다
            ("그의 집안은 명문이었지만 점차 몰락하여 벼슬길이", 150, _FULL, 40),
            ("막히게 된다.", 150, 330, 10),
        ], foot="— 94 —"),
        _md_page(3, [
            ("2. 교유", 440, 560, 0),
            ("그는 김려와 가까이 지냈다. 함께 시를 짓고 술을 마시며", 170, _FULL, 30),
            ("세월을 보냈다.", 150, 400, 10),
            ("3) 김려, 같은 책.", 160, 420, 400),
        ], foot="--95-"),
        _md_page(4, [
            ("Ⅱ. 시세계", 410, 590, 0),
            ("마지막 문단이다. 그의 시는 현실을 비판하고 서민의 삶을", 170, _FULL, 30),
            ("그렸다.", 150, 300, 10),
        ], foot="- 96 -"),
    ]


def test_mdclean_removes_running_heads_and_page_numbers(tmp_path):
    out = _mdclean(tmp_path, _md_book())
    rep = out["report"]
    assert [h["page"] for h in rep["headers"]] == [1, 2, 3, 4]
    assert [p["value"] for p in rep["pageNumbers"]] == ["93", "94", "95", "96"]
    md = out["markdown"]
    assert "玄同" not in md and "93" not in md and "96" not in md
    # [p.N] 표지: 읽은 쪽 번호를 쓴다. 쪽을 넘어 이어지는 문단 안에서는 글 사이에 들어간다
    mk = _mdclean(tmp_path, _md_book(), {"pageNumbers": "mark"})["markdown"]
    assert "[p.93]" in mk and "[p.96]" in mk
    # 「면」은 조사·어미 조각이라 앞 줄에 붙고, 쪽 표지는 낱말을 가르지 않게 그 낱말 뒤에 선다
    assert "차례로 본다면 [p.94] 다음과 같다." in mk
    keep = _mdclean(tmp_path, _md_book(), {"pageNumbers": "keep"})["markdown"]
    assert "- 93 -" in keep and "玄同" not in keep  # 쪽 번호만 남기고 머리말은 지운다


def test_mdclean_paragraphs_join_and_split_by_geometry(tmp_path):
    md = _mdclean(tmp_path, _md_book())["markdown"]
    paras = md.split("\n\n")
    # 끝까지 찬 줄은 다음 줄과 잇는다 — 한글끼리는 공백, 한자끼리는 붙인다
    assert (
        "이안중은 조선 후기의 문인으로 그 문학은 아직 충분히 검토되지 않았다. "
        "이 글은 그의 시세계를 살핀다."
    ) in paras
    assert "天地玄黃宇宙洪荒日月盈昃辰宿列張寒來暑往秋收冬藏閏餘成歲" in paras
    # 짧게 끝난 줄 뒤는 새 문단, 들여쓴 줄도 새 문단. 쪽을 넘어 이어진다(쪽 번호·머리말은 빠진 채)
    assert (
        "그는 젊어서 과거에 여러 번 응시했으나 낙방하고 문학에 전념하게 된다. "
        "그 과정을 차례로 본다면 다음과 같다."
    ) in paras
    # 줄 간격이 벌어진 자리도 새 문단
    assert "그의 집안은 명문이었지만 점차 몰락하여 벼슬길이 막히게 된다." in paras
    # 각주는 본문으로 두되 문단은 나눈다(마크다운 목록으로 읽히지 않게 막는다)
    assert "3\\) 김려, 같은 책." in paras


def test_mdclean_headings_by_position_and_numbering(tmp_path):
    out = _mdclean(tmp_path, _md_book())
    heads = [(h["level"], h["text"]) for h in out["report"]["headings"]]
    assert heads == [(1, "Ⅰ. 머리말"), (2, "1. 생애"), (2, "2. 교유"), (1, "Ⅱ. 시세계")]
    assert "# Ⅰ. 머리말" in out["markdown"].split("\n")
    assert "## 1. 생애" in out["markdown"].split("\n")
    assert out["report"]["paragraphs"] == 7


def test_mdclean_vertical_and_text_only_pages_are_judged_not_kept(tmp_path):
    """세로쓰기·줄 상자 없음(LLM 판독)·교정으로 줄 수가 바뀐 쪽도 잇는다(2026-12-01 바꿈 — 전에는
    줄바꿈을 그대로 두고 알리기만 했고, 사용자가 일본어 논문 12쪽을 「  」투성이로 받았다).
    세로쓰기는 열 좌표를 돌려 상자로, 나머지 둘은 글 길이로 판정하고
    그 쪽을 보고(textOnly)에 적는다."""
    vert = {"pageNo": 1, "imgW": 1000, "imgH": 1400, "text": None, "lines": [
        {"text": "天地玄黃", "bbox": [800, 100, 840, 600]},
        {"text": "宇宙洪荒", "bbox": [740, 100, 780, 600]},
    ]}
    llm = {"pageNo": 2, "imgW": 1000, "imgH": 1400, "text": None,
           "lines": [{"text": "가나", "bbox": None}, {"text": "다라", "bbox": None}]}
    edited = _md_page(3, [("첫 줄", 150, _FULL, 0), ("둘째 줄", 150, 400, 10)], head=None)
    edited["text"] = "첫 줄\n끼운 줄\n둘째 줄"  # 사람이 줄을 하나 더했다
    proofed = _md_page(4, [("오타 있는 줄", 150, _FULL, 0), ("끝.", 150, 300, 10)], head=None)
    proofed["text"] = "오타 고친 줄\n끝."  # 줄 수가 같으면 고친 글로 잇는다
    out = _mdclean(tmp_path, [vert, llm, edited, proofed])
    md = out["markdown"]
    assert "  \n" not in md
    assert "天地玄黃宇宙洪荒" in md  # 꽉 찬 두 열(오른쪽 열부터)
    assert "오타 고친 줄 끝." in md
    assert out["report"]["keptBreaks"] == []
    assert out["report"]["vertical"] == [1]
    text_only = {k["page"]: k["reason"] for k in out["report"]["textOnly"]}
    assert set(text_only) == {2, 3}
    assert "줄 상자" in text_only[2] and "줄 수" in text_only[3]
    want = "天地玄黃宇宙洪荒가나다라첫줄끼운줄둘째줄오타고친줄끝."
    assert out["plain"] == want


def test_mdclean_plain_text_is_unchanged(tmp_path):
    """규칙 결과의 글자열(공백·마크다운 기호 빼고)은 지운 머리말·쪽 번호만 뺀
    원래 글과 같다 — 글자를 바꾸지 않는다."""
    pages = _md_book()
    out = _mdclean(tmp_path, pages, {"pageNumbers": "mark"})
    rep = out["report"]
    removed = {(h["page"], h["text"]) for h in rep["headers"] + rep["pageNumbers"]}
    want = "".join(
        ln["text"] for p in pages for ln in p["lines"] if (p["pageNo"], ln["text"]) not in removed
    )
    assert out["plain"] == re.sub(r"\s+", "", want)


def test_mdclean_ai_polish_diff_and_request(tmp_path):
    """「AI로 다듬기」: 글자를 바꾸지 말라는 지시를 보내고,
    돌아온 글자열을 규칙 결과와 견준다(가짜 응답)."""
    out = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const rule = "# 제목\\n\\n가나다 라마\\n\\n바사 [p.3] 아자";
const good = "# 제목\\n\\n가나다 라마 바사 [p.3] 아자";
const bad = "## 제목\\n\\n가나 라마바사 아자차";
const sent = [];
const fakeFetch = async (url, init) => {{
  sent.push(JSON.parse(init.body));
  const body = sent.length === 1 ? good : bad;
  const text = JSON.stringify({{ markdown: body }});
  const reply = {{ content: [{{ type: "text", text }}], stop_reason: "end_turn" }};
  return {{ ok: true, status: 200, json: async () => reply }};
}};
const prov = {{ id: "anthropic", display_name: "Claude", api_base: "https://a.example/v1" }};
const req = {{ key: "k", model: "m", markdown: rule }};
const ask = () => L.polishMarkdown(prov, req, {{ fetchImpl: fakeFetch }});
const a = await ask();
const b = await ask();
console.log(JSON.stringify({{
  a: a.markdown, b: b.markdown,
  da: M.compareMarkdown(rule, a.markdown), db: M.compareMarkdown(rule, b.markdown),
  system: sent[0].system, user: sent[0].messages[0].content.at(-1).text,
  chunks: M.splitForPolish(["가".repeat(50), "나".repeat(50), "다".repeat(10)].join("\\n\\n"), 70),
}}));
""",
    )
    assert out["a"].startswith("# 제목")
    assert out["da"] == {"same": True, "diff": 0}
    # 「다」가 빠지고 「차」가 붙었다 — 2자. 제목 수준·공백·[p.3] 표지는 견주지 않는다
    assert out["db"]["same"] is False and out["db"]["diff"] == 2
    assert "글자" in out["system"] and "바꾸지" in out["system"]
    assert "가나다 라마" in out["user"]
    assert [len(c) for c in out["chunks"]] == [50, 62]


def test_clean_md_menu_name():
    """내보내기 메뉴의 정리본 항목 이름·설명(사용자가 정한 말)."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    m = re.search(r'id="ex-md">([^<]*)<small>([^<]*)</small>', html)
    assert m and m.group(1) == "정리본 (.md)"
    assert m.group(2) == "레이아웃 개행·머리말·쪽 번호를 걷고 제목은 살린 마크다운"
    assert "AI로 다듬기" in html


def test_mdclean_line_join_spacing_uses_document_evidence(tmp_path):
    """줄 이음 자리의 띄어쓰기를 같은 문서 안의 증거로 정한다(AI 없음).

    한글 조판은 낱말 가운데서도 줄을 바꾸므로 늘 띄우면 「아 직」「문인 들의」가 된다. 순서:
    ① 증거 — 문서 안에 붙인 꼴(아직)이 많으면 붙이고 띄운 꼴(그 과정)이 많으면 띄운다
    ② 조사·어미 — 증거가 없고 다음 조각이 1~2자 조사·어미 꼴(들의)이면 붙인다
    ③ 기본 — 그 밖은 띄운다. 판정 종류를 센다(목록 규칙은 틀릴 수 있어 얼마나 기댔는지 보이려고).
    """
    out = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const corpus = [
  "아직 이루어지지 않았다", "아직도 모른다", "그 과정을 본다", "그 과정은 길다", "天地",
];
const J = M.makeJoiner(corpus);
const r = (a, b) => {{
  const o = J.join(a, b);
  return {{ text: o.text, kind: o.kind }};
}};
console.log(JSON.stringify({{
  ev_join: r("연구는 아", "직 이루어지지"),
  ev_space: r("차례로 그", "과정을 본다"),
  particle: r("주위 문인", "들의 문집"),
  dflt: r("명문", "학자가 되었다"),
  cjk: r("天地玄", "黃宇"),
  punct: r("끝났다.", "다음"),
  counts: J.counts,
}}));
""",
    )
    assert out["ev_join"] == {"text": "연구는 아직 이루어지지", "kind": "evidence"}
    assert out["ev_space"] == {"text": "차례로 그 과정을 본다", "kind": "evidence"}
    assert out["particle"] == {"text": "주위 문인들의 문집", "kind": "particle"}
    assert out["dflt"] == {"text": "명문 학자가 되었다", "kind": "default"}
    assert out["cjk"]["text"] == "天地玄黃宇"
    assert out["punct"]["text"] == "끝났다. 다음"
    assert out["counts"]["evidence"] == 2 and out["counts"]["particle"] == 1


def test_mdclean_reports_join_kinds(tmp_path):
    """buildCleanMarkdown이 이음 자리마다 판정 종류를 세고, 이음 자리를 보고에 남긴다(실측용)."""
    page = _md_page(1, [
        ("이 글은 아직 다루지 않은 문인의 시를 살핀다. 그 주위 문인", 150, _FULL, 0),
        ("들의 문집도 함께 본다. 연구는 아", 150, _FULL, 10),
        ("직 이루어지지 않았다.", 150, 400, 10),
    ], head=None)
    out = _mdclean(tmp_path, [page])
    assert "주위 문인들의 문집도" in out["markdown"]
    assert "연구는 아직 이루어지지" in out["markdown"]
    rep = out["report"]
    assert rep["joins"]["evidence"] == 1 and rep["joins"]["particle"] == 1
    sites = [(s["a"], s["b"], s["joined"], s["kind"]) for s in rep["joinSites"]]
    assert sites == [("문인", "들의", True, "particle"), ("아", "직", True, "evidence")]


def test_mdclean_ai_polish_fixes_join_spacing_and_space_only_is_same(tmp_path):
    """AI 다듬기 지시문은 줄 이음 자리의 띄어쓰기도 고치라고 한다.
    대조는 공백을 빼고 하므로 띄어쓰기만 바꾼 답은 「같음」이다
    (글자가 바뀐 답만 고르기 창을 띄운다)."""
    out = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const a = "연구는 아 직 이루어지지 않았다. 주위 문인 들의 문집";
const b = "연구는 아직 이루어지지 않았다. 주위 문인들의 문집";
console.log(JSON.stringify({{ sys: L.POLISH_SYSTEM, cmp: M.compareMarkdown(a, b) }}));
""",
    )
    assert "줄을 이은 자리" in out["sys"] and "띄어쓰기" in out["sys"]
    assert out["cmp"]["same"] is True


def test_anthropic_request_turns_thinking_off_per_model(tmp_path):
    """Anthropic 현행 모델은 thinking 필드가 없으면 adaptive 사고가 켜진다(기본 effort high).
    사고 토큰이 max_tokens·요금을 먹어 판독 글이 잘릴 수 있다. 모델마다 끄는 방법이 달라
    (공식 문서 thinking 「Configuring thinking」 표, 2026-11-30 team-lead 전달) 이름으로 고른다.
    모르는 이름에는 아무것도 보내지 않는다(400 방지)."""
    out = _run_node_js(
        tmp_path,
        """
const names = [
  "claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5", "claude-sonnet-5", "claude-opus-4-8",
  "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6", "claude-opus-4-5", "claude-sonnet-4-5",
  "claude-haiku-4-5-20251001", "claude-opus-5-5", "claude-fable-5-2", "claude-mythos-5",
  "claude-3-5-sonnet-20241022", "something-else",
];
const off = Object.fromEntries(names.map((n) => [n, L.anthropicThinkingOff(n)]));
const prov = { id: "anthropic", api_base: "https://api.anthropic.com/v1" };
const body = (m) => JSON.parse(
  L.buildRequest(prov, { key: "k", model: m, system: "s", user: "u" }).init.body,
);
const req = L.buildRequest(prov, { key: "k", model: "claude-sonnet-5-5", system: "s", user: "u" });
console.log(JSON.stringify({ off, s55: body("claude-sonnet-5-5"), o55: body("claude-opus-5-5"),
  unk: body("something-else"), ver: req.init.headers["anthropic-version"] }));
""",
    )
    off = out["off"]
    assert off["claude-sonnet-5-5"] == {"thinking": {"type": "between_tools"}}
    for n in ("claude-haiku-5-5", "claude-opus-5", "claude-sonnet-5", "claude-opus-4-8",
              "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6", "claude-opus-4-5",
              "claude-sonnet-4-5", "claude-haiku-4-5-20251001"):
        assert off[n] == {"thinking": {"type": "disabled"}}, n
    for n in ("claude-opus-5-5", "claude-fable-5-2", "claude-mythos-5"):
        assert off[n] == {"output_config": {"effort": "low"}}, n
    assert off["claude-3-5-sonnet-20241022"] == {} and off["something-else"] == {}
    assert out["s55"]["thinking"] == {"type": "between_tools"}
    assert out["o55"]["output_config"] == {"effort": "low"} and "thinking" not in out["o55"]
    assert "thinking" not in out["unk"] and "output_config" not in out["unk"]
    # SDK(2.14.0)와 같은 API 판. 2026-10-21에서 Messages가 막는 것(temperature·top_p·top_k,
    # assistant의 document, 인용 달린 user text)은 웹 판이 보내지 않는다 — 본문에 없음을 함께 본다
    assert out["ver"] == "2026-10-21"
    for k in ("temperature", "top_p", "top_k"):
        assert k not in out["s55"]


def _md_free_page(page_no, rows, w=1000, h=1400):
    """줄마다 높이를 주는 쪽: rows = [(글, x0, y0, x1, 높이)]."""
    return {"pageNo": page_no, "imgW": w, "imgH": h, "text": None,
            "lines": [_md_line(t, x0, y0, x1, hh) for t, x0, y0, x1, hh in rows]}


def _md_body(y, n, text="본문 줄이 끝까지 차서 다음 줄로 이어진다 본문 줄이 끝까지 차서 이어진다"):
    """y부터 끝까지 찬 본문 줄 n개(높이 22, 간격 10)."""
    return [(text, 150, y + i * 32, _FULL, 22) for i in range(n)]


def test_mdclean_heading_rules_title_block_numbered_caption_toc(tmp_path):
    """제목 보강(일반 조판 관례) — 2026-11-30 한컴 자료집·김미선(개발용)에서 놓치거나 잘못 잡은 꼴:
    ① 1쪽 위쪽 가장 큰 줄 덩어리(두 줄로 꺾인 가운데 제목)는 문서 제목 # 하나,
       장·절은 한 단계 내려간다
    ② 제목 바로 아래 짧은 줄(지은이)은 제목이 아니다
    ③ 번호 꼴 + 위아래 벌어짐 + 짧은 홀로 줄이면 왼쪽 정렬·1.2배여도 제목
    ④ 「<표 n>」 캡션은 가운데 놓여도 제목이 아니다 ⑤ 「<목차>」와 그 아래 붙은 줄은 제목이 아니다
    ⑥ 「[참고문헌]」은 홀로 서 있으면 본문 크기여도 제목이다."""
    p1 = _md_free_page(1, [
        ("양적 분석 방법을 통한 한국 문학", 300, 120, 700, 34),
        # 둘째 줄이 조금 더 크다 — 가장 큰 줄에서 위로도 덩어리를 넓혀야 한다
        ("연구의 확장과 과제", 360, 162, 640, 36),
        ("홍길동", 470, 230, 530, 22),
        ("<목차>", 470, 300, 530, 22),
        ("1. 머리말", 420, 332, 580, 22),
        ("2. 맺음말", 420, 364, 580, 22),
        ("1. 머리말", 150, 440, 300, 27),
        *_md_body(500, 3),
        ("<표 1> 분석 대상", 400, 640, 600, 22),
        *_md_body(700, 3),
        ("2. 맺음말", 150, 840, 300, 27),
        *_md_body(900, 3),
        ("[참고문헌]", 440, 1040, 560, 22),
        *_md_body(1100, 3),
    ])
    out = _mdclean(tmp_path, [p1])
    heads = [(h["level"], h["text"]) for h in out["report"]["headings"]]
    assert heads == [
        (1, "양적 분석 방법을 통한 한국 문학 연구의 확장과 과제"),
        (2, "1. 머리말"),
        (2, "2. 맺음말"),
        (2, "[참고문헌]"),
    ], heads
    assert "홍길동" in out["markdown"] and "<목차>" in out["markdown"]


def test_mdclean_running_heads_on_wide_margins_and_split_digits_are_not_page_numbers(tmp_path):
    """(a) 여백이 넓은 판면(머리말이 쪽 높이 30% 자리, 쪽 번호가 75% 자리)도 쪽의 맨 위·맨 아래
    줄로 띠를 잡는다 — 쪽 높이 고정 비율(22%/80%)로는 놓쳤다(2026-11-30 신상후: 짝수 쪽 6/9 남음).
    (b) 쪽 번호는 한 덩어리 숫자(「- 12 -」·로마 숫자 허용)만이다.
    「42 30」(「42 漢文古典硏究第30輯」에서 한자가 빠진 꼴)은 쪽 번호가 아니라
    되풀이되는 머리말로 빠진다."""
    def page(no, head, foot):
        rows = [(head, 300, 420, 700, 22)]
        # 본문은 쪽·줄마다 다르다(띠 둘째 줄로 잡혀도 되풀이가 아니므로 남아야 한다).
        # 머리말 열쇠는 숫자를 #로 바꾸므로 숫자가 아니라 글자로 다르게 한다
        for i in range(8):
            text = f"{'가나다라마바'[no - 1]}쪽 {'갑을병정무기경신'[i]}째 본문 줄이 이어진다"
            rows.append((text, 150, 480 + i * 32, _FULL, 22))
        rows.append((foot, 480, 1050, 520, 20))
        return _md_free_page(no, rows)

    # 짝수·홀수 쪽 머리말이 번갈아 — 각각 세 번씩 되풀이된다
    pages = [page(1, "42 30", "12"), page(2, "論文 제목 43", "- 13 -"), page(3, "44 30", "14"),
             page(4, "論文 제목 45", "15"), page(5, "46 30", "XVI"), page(6, "論文 제목 47", "17")]
    out = _mdclean(tmp_path, pages)
    rep = out["report"]
    assert [p["value"] for p in rep["pageNumbers"]] == ["12", "13", "14", "15", "XVI", "17"]
    assert sorted(h["page"] for h in rep["headers"]) == [1, 2, 3, 4, 5, 6]
    assert "42 30" not in out["markdown"] and "제목 43" not in out["markdown"]
    assert "가쪽 갑째" in out["markdown"] and "바쪽 신째" in out["markdown"]
    nums = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const cases = ["42 30", "- 12 -", "(7)", "Ⅻ", "4 2", "93"];
console.log(JSON.stringify(cases.map((t) => M.pageNumberOf(t))));
""",
    )
    assert nums == [None, "12", "7", "Ⅻ", None, "93"]


def test_mdclean_table_row_at_page_bottom_is_not_a_page_number(tmp_path):
    """맨 아래 줄이 표의 한 행(상자 셋 이상이 같은 높이)이면 그 안의 숫자 칸은 쪽 번호가 아니다.
    띠를 맨 아래 1~2줄로 넓힌 뒤 김미선 12쪽에서 표 칸 「101」을 쪽 번호로 지웠다(2026-11-30)."""
    rows = [(f"{'갑을병정무기'[i]}째 본문 줄이 끝까지 차서 이어진다", 150, 300 + i * 32, _FULL, 22)
            for i in range(6)]
    rows += [("4급", 150, 560, 250, 22), ("101", 400, 560, 450, 22), ("271", 600, 560, 650, 22)]
    out = _mdclean(tmp_path, [_md_free_page(1, rows)])
    assert out["report"]["pageNumbers"] == []
    assert "101" in out["markdown"]


def test_mdclean_footnote_above_page_number_is_not_a_running_head(tmp_path):
    """띠는 맨 아래 「줄」(가장 바깥 상자와 같은 높이) 하나다. 쪽 번호 바로 위 각주
    (「14) 같은 책.」)는 숫자를 #로 바꾸면 쪽마다 같은 꼴이라, 띠를 둘째 줄까지 넓혔을 때
    머리말로 지워졌다(현동 실측)."""
    def page(no):
        rows = []
        for i in range(6):
            text = f"{'갑을병정'[no - 1]}쪽 {'가나다라마바'[i]}째 본문 줄이 이어진다"
            rows.append((text, 150, 300 + i * 32, _FULL, 22))
        rows.append((f"{10 + no}) 같은 책.", 150, 1000, 400, 20))
        rows.append((f"- {90 + no} -", 470, 1100, 530, 20))
        return _md_free_page(no, rows)

    out = _mdclean(tmp_path, [page(n) for n in (1, 2, 3, 4)])
    assert [p["value"] for p in out["report"]["pageNumbers"]] == ["91", "92", "93", "94"]
    assert out["report"]["headers"] == []
    for n in (11, 12, 13, 14):
        assert f"{n}" in out["markdown"]


def test_mdclean_punctuation_only_edge_line_is_not_a_running_head(tmp_path):
    """글자·숫자가 없는 맨 아래 줄(인용 끝 「.”」)이 세 쪽에 우연히 되풀이돼도 머리말이 아니다
    (2026-11-30 신상후 실측 — 띠를 맨 아래 줄로 잡은 뒤 본문 끝 줄이 지워졌다)."""
    def page(no):
        rows = []
        for i in range(6):
            text = f"{'갑을병정'[no - 1]}쪽 {'가나다라마바'[i]}째 본문 줄이 이어진다"
            rows.append((text, 150, 300 + i * 32, _FULL, 22))
        rows.append((".”", 150, 500, 180, 22))
        return _md_free_page(no, rows)

    out = _mdclean(tmp_path, [page(n) for n in (1, 2, 3)])
    assert out["report"]["headers"] == []
    assert out["markdown"].count(".”") == 3


def test_web_anthropic_thinking_off_matches_local_table(tmp_path):
    """웹 판 `anthropicThinkingOff`가 로컬 앱의 표(`src/llm/anthropic_thinking_off.json`, D-160)와
    이름마다 같은 값을 내는가(D-161). 표의 이름 전부를 그대로·날짜 접미·대문자·앞뒤 공백으로 넣고,
    표에 없는 가까운 이름(다른 판·접두어·꼬리)은 둘 다 아무것도 보내지 않아야 한다 —
    표에 없는 모델에 끄는 값을 보내면 400으로 호출이 통째로 죽는다."""
    src = ROOT / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from llm.providers.anthropic_provider import AnthropicProvider

    raw = json.loads((src / "llm" / "anthropic_thinking_off.json").read_text(encoding="utf-8"))
    table = [n for names in raw["models"].values() for n in names]
    near = [
        "claude-mythos-1", "claude-mythos-6", "claude-fable-6", "claude-fable-5-3",
        "claude-opus-5-6", "claude-opus-4", "claude-opus-4-9", "claude-haiku-5",
        "claude-sonnet-4", "claude-sonnet-5-5-x", "claude-sonnet-5-55", "claude-mythos",
        "claude-3-5-sonnet-20241022", "gpt-6", "",
    ]
    names = []
    for n in table:
        names += [n, n + "-20260101", n.upper(), "  " + n + " "]
    names += near
    out = _run_node_js(
        tmp_path,
        "const names = " + json.dumps(names) + ";\n"
        "console.log(JSON.stringify(names.map((n) => L.anthropicThinkingOff(n))));\n",
    )
    bad = [
        (n, web, AnthropicProvider.thinking_off_config(n))
        for n, web in zip(names, out)
        if web != AnthropicProvider.thinking_off_config(n)
    ]
    assert not bad, bad
    assert len(table) == 19
    assert all(AnthropicProvider.thinking_off_config(n) == {} for n in near)


def test_mdclean_two_page_spread_is_split_at_a_clear_gutter(tmp_path):
    """두 쪽 펼침 스캔(한 장에 왼쪽·오른쪽 쪽)은 가운데 세로 골이 분명할 때만
    두 쪽으로 나눠 왼쪽 쪽을 다 읽고 오른쪽으로 간다. 줄 상자는 OCR이 높이 순으로
    섞어 내놓는다(위경천전 교감 실측: L R L R …). 쪽 번호·머리말 판정도 쪽마다 한다.
    골이 없는 한 단 쪽은 나누지 않는다."""
    def sheet(no, left_no, right_no):
        lines = []
        for i in range(8):
            y = 200 + i * 40
            nth = "갑을병정무기경신"[i]
            jang = "가나다라"[no - 1]
            lines.append(_md_line(f"{jang}장 왼쪽 {nth}째 줄이 끝까지 찬다", 100, y, 900, 24))
            lines.append(_md_line(f"{jang}장 오른쪽 {nth}째 줄이 끝까지 찬다", 1100, y, 1900, 24))
        lines.insert(0, _md_line(str(left_no), 100, 100, 160, 22))
        lines.insert(1, _md_line(str(right_no), 1840, 100, 1900, 22))
        return {"pageNo": no, "imgW": 2000, "imgH": 1400, "text": None, "lines": lines}

    out = _mdclean(tmp_path, [sheet(1, 270, 271), sheet(2, 272, 273), sheet(3, 274, 275)])
    md = out["markdown"]
    assert md.index("가장 왼쪽 신째") < md.index("가장 오른쪽 갑째")
    assert md.index("가장 오른쪽 신째") < md.index("나장 왼쪽 갑째")
    assert "왼쪽 갑째" not in md[md.index("가장 오른쪽 갑째"):md.index("나장 왼쪽 갑째")]
    values = [p["value"] for p in out["report"]["pageNumbers"]]
    assert values == ["270", "271", "272", "273", "274", "275"]
    assert out["report"]["spreads"] == [1, 2, 3]


def test_mdclean_page_number_edges_separator_bar_and_unbalanced_bracket(tmp_path):
    """쪽 번호 옆의 구분 막대(「266 | 書名」에서 한자 書名이 엔진에서 빠진
    「266|」)는 떼고 읽는다. 짝 없는 닫는 괄호(「1994)」 — 인용 꼬리, 「14)」 —
    각주 번호)는 쪽 번호가 아니다(위경천전 교감 실측, 2026-11-30: 글이 쪽
    가운데서 끝난 왼쪽 쪽의 맨 아래 줄 「1994)」가 쪽 번호로 잡혔다)."""
    names = ["266|", "｜ 12", "| 270", "1994)", "14)", "(12)", "- 93 -", "[3]", "iv", "(7", "12|3"]
    out = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
console.log(JSON.stringify({json.dumps(names, ensure_ascii=False)}.map((t) => M.pageNumberOf(t))));
""",
    )
    assert dict(zip(names, out)) == {
        "266|": "266", "｜ 12": "12", "| 270": "270", "1994)": None, "14)": None, "(12)": "12",
        "- 93 -": "93", "[3]": "3", "iv": "iv", "(7": None, "12|3": None,
    }


def test_mdclean_punctuation_only_big_line_is_not_a_document_title(tmp_path):
    """글자가 없는 큰 줄(한자 원문 줄에서 한자가 엔진에서 빠지고 문장부호만 남은
    「“ —?」)은 문서 제목이 아니다."""
    rows = [("“ —?", 100, 200, 300, 40)]
    rows += [(f"본문 {'가나다라마바사아자차'[i]}째 줄이 여기 끝까지 이어진다",
              100, 260 + i * 34, 900, 22) for i in range(10)]
    out = _mdclean(tmp_path, [_md_free_page(1, rows)])
    assert out["report"]["headings"] == []
    assert not out["markdown"].lstrip().startswith("#")


def test_mdclean_full_width_big_lines_are_not_a_title_block_and_never_lost(tmp_path):
    """단 끝까지 찬 큰 줄(한자가 빠져 상자만 큰 본문 줄)은 문서 제목 덩어리가 아니다.
    덩어리 첫 줄이 앞 쪽 문단에 이어 붙으면 나머지 줄(덩어리 둘째 줄부터)이 통째로
    사라졌다(위경천전 교감 268쪽 8줄, 2026-11-30)."""
    first = [(f"앞쪽 {'가나다라마바사아자차'[i]}째 본문 줄이 단 끝까지 이어진다",
              100, 200 + i * 34, 900, 22) for i in range(10)]
    # 둘째 큰 줄은 들여 쓴 새 문단 첫 줄이다
    # (이어 붙지 않으므로 덩어리 둘째 줄 건너뛰기에 걸린다)
    big = [(f"큰 상자 {'갑을병정'[i]}째 줄이 단 끝까지 이어진다",
            140 if i == 1 else 100, 200 + i * 38, 900, 30) for i in range(4)]
    rest = [(f"뒤쪽 {'가나다라마바'[i]}째 본문 줄이 단 끝까지 이어진다",
             100, 360 + i * 34, 900, 22) for i in range(6)]
    out = _mdclean(tmp_path, [_md_free_page(1, first), _md_free_page(2, big + rest)])
    for k in "갑을병정":
        assert f"큰상자{k}째줄이" in out["plain"], k
    assert out["report"]["headings"] == []


def test_mdclean_join_rule_by_script_cjk_latin_hangul(tmp_path):
    """줄 이음 문자 규칙: 앞뒤가 모두 CJK(한자·가나·전각 문장부호)면 붙이고, 라틴끼리는 띄우고,
    한글이 끼면 지금 규칙(증거·조사). 전각 「。」「」」은 Common 문자라 전에는 CJK로 안 보아
    「である。 「千字文」」처럼 띄웠다(일본어 논문, 2026-12-01 사용자 보고)."""
    pairs = [["である。", "「千字文」とある"], ["見え", "る。"], ["」と", "見える"],
             ["Leang.", "La preface"], ["(St-", "ein5471)"], ["漢文", "日記"],
             ["学문의", "연구"], ["연구", "에서"]]
    out = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const J = M.makeJoiner([]);
const pairs = {json.dumps(pairs, ensure_ascii=False)};
console.log(JSON.stringify(pairs.map(([a, b]) => J.join(a, b).text)));
""",
    )
    assert out == ["である。「千字文」とある", "見える。", "」と見える", "Leang. La preface",
                   "(St- ein5471)", "漢文日記", "学문의 연구", "연구에서"]


def _md_text_page(no, lines):
    """줄 상자 없는 쪽(LLM 판독) — 글만 있다."""
    return {"pageNo": no, "imgW": 1000, "imgH": 1400, "text": "\n".join(lines), "lines": []}


def test_mdclean_text_only_pages_flow_by_line_length(tmp_path):
    """줄 상자 없는 쪽도 잇는다: 이웃 줄보다 짧게(85% 미만) 끝난 줄 뒤가 문단 끝, 전각 공백·공백으로
    시작하는 줄은 새 문단. 쪽 첫·끝 줄이 되풀이되면 머리말, 숫자 한 덩어리면 쪽 번호.
    전에는 모든 줄에 「  」(강제 줄바꿈)를 남겼다(일본어 논문 12쪽, 2026-12-01 사용자 보고)."""
    a = "あいうえおかきくけこさしすせそたちつてと"  # 20자
    p1 = ["日記研究の方法", a, a, "なにぬね。", "　" + a[:19], a, a, "12"]
    p2 = ["日記研究の方法", a, a, "はひふへほ。", a, a, "まみ。", "13"]
    p3 = ["日記研究の方法", a, a, a, "やゆよ。", "14"]
    out = _mdclean(tmp_path, [_md_text_page(1, p1), _md_text_page(2, p2), _md_text_page(3, p3)])
    md = out["markdown"]
    rep = out["report"]
    assert "  \n" not in md
    assert rep["keptBreaks"] == []
    assert [p["value"] for p in rep["pageNumbers"]] == ["12", "13", "14"]
    assert [h["text"] for h in rep["headers"]] == ["日記研究の方法"] * 3
    paras = [p for p in md.strip().split("\n\n")]
    assert len(paras) == 4, paras
    # 문단 2는 1쪽 끝에서 2쪽으로 이어진다(쪽 끝 줄이 꽉 찼으므로)
    assert paras[1] == "　" + a[:19] + a + a + a + a + "はひふへほ。"
    assert paras[0] == a + a + "なにぬね。"
    body = [ln for p in (p1, p2, p3) for ln in p[1:-1]]
    assert out["plain"] == "".join(body).replace("　", "")


def test_mdclean_text_only_when_correction_changed_line_count(tmp_path):
    """교정으로 줄 수가 바뀐 쪽(줄 상자는 있지만 짝지을 수 없음)도 글만으로 잇는다."""
    a = "あいうえおかきくけこさしすせそたちつてと"
    text = "\n".join([a, a, "なに。", a, "ぬね。"])
    page = {"pageNo": 1, "imgW": 1000, "imgH": 1400, "text": text,
            "lines": [_md_line("x", 100, 200, 900), _md_line("y", 100, 240, 900)]}
    out = _mdclean(tmp_path, [page])
    assert out["markdown"].strip().split("\n\n") == [a + a + "なに。", a + "ぬね。"]
    assert out["report"]["keptBreaks"] == []


def _vcol(text, x0, y0, y1, w=30):
    """세로 열 하나(위→아래)."""
    return {"text": text, "bbox": [x0, y0, x0 + w, y1]}


def _vpage(no, cols, w=1000, h=1400, foot=None, head="日記研究"):
    """세로쓰기 쪽: cols = [(글, 위 y, 아래 y)] 오른쪽 열부터.
    머리말은 위 가로줄, 쪽 번호는 아래 가로줄."""
    lines = []
    if head:
        lines.append({"text": head, "bbox": [400, 100, 600, 125]})
    for i, (t, y0, y1) in enumerate(cols):
        lines.append(_vcol(t, 850 - i * 40, y0, y1))
    if foot:
        lines.append({"text": foot, "bbox": [470, 1300, 530, 1325]})
    return {"pageNo": no, "imgW": w, "imgH": h, "text": None, "lines": lines}


def test_mdclean_vertical_columns_flow_right_to_left(tmp_path):
    """세로쓰기: 열을 오른쪽→왼쪽으로 읽고, 열 위 끝이 본문 열 위 끝보다
    내려가 있으면(들여쓰기) 새 문단,
    아래 끝이 본문 아래 끝보다 위에서 끝난 열 뒤는 문단 끝. 위·아래 가로줄은 머리말·쪽 번호 띠다.
    전에는 세로쓰기 쪽을 모두 그대로 두었다(줄마다 「  」)."""
    k = "日記文学研究史料"
    def cols(n):
        return [(f"{k}{n}一", 200, 1200), (f"{k}{n}二", 200, 1200), (f"{k}{n}三", 200, 700),
                (f"{k}{n}四", 240, 1200), (f"{k}{n}五", 200, 1200), (f"{k}{n}六", 200, 1200)]
    pages = [_vpage(i + 1, cols("甲乙丙"[i]), foot=str(21 + i)) for i in range(3)]
    out = _mdclean(tmp_path, pages)
    md = out["markdown"]
    rep = out["report"]
    assert "  \n" not in md and rep["keptBreaks"] == []
    assert [p["value"] for p in rep["pageNumbers"]] == ["21", "22", "23"]
    assert len(rep["headers"]) == 3
    paras = md.strip().split("\n\n")
    assert paras[0] == f"{k}甲一{k}甲二{k}甲三"
    assert paras[1] == f"{k}甲四{k}甲五{k}甲六{k}乙一{k}乙二{k}乙三"
    assert len(paras) == 4, paras


def test_mdclean_vertical_two_tiers_read_upper_then_lower(tmp_path):
    """세로쓰기 2단 조판(위 단·아래 단): 위 단 열을 오른쪽→왼쪽으로 다 읽고 아래 단으로 간다
    (中丸貴史 2023 판면 실측: 위 단 y 205~1205, 아래 단 1321~2323)."""
    lines = []
    for i in range(8):
        lines.append(_vcol(f"上段{'一二三四五六七八'[i]}の列が下まで続く", 850 - i * 40, 150, 650))
        lines.append(_vcol(f"下段{'一二三四五六七八'[i]}の列が下まで続く", 850 - i * 40, 760, 1260))
    page = {"pageNo": 1, "imgW": 1000, "imgH": 1400, "text": None, "lines": lines}
    out = _mdclean(tmp_path, [page])
    md = out["markdown"]
    assert md.index("上段八") < md.index("下段一")
    assert md.index("上段一") < md.index("上段二")
    # 한 쪽의 두 단이다 — [p.N] 표지는 한 번만(아래 단에서 다시 넣지 않는다)
    page = {"pageNo": 1, "imgW": 1000, "imgH": 1400, "text": None, "lines": lines}
    marked = _mdclean(tmp_path, [page], {"pageNumbers": "mark"})["markdown"]
    assert marked.count("[p.1]") == 1, marked


def test_mdclean_vertical_spread_reads_right_page_first(tmp_path):
    """세로쓰기 두 쪽 펼침은 가운데 골에서 나누고 오른쪽 쪽부터 읽는다.
    단 사이의 보통 열 간격은 골이 아니다
    (골은 열 폭의 두 배 이상이어야 한다)."""
    lines = []
    for i in range(6):
        n = "一二三四五六"[i]
        lines.append(_vcol(f"右頁{n}の列が下まで続く", 1850 - i * 60, 200, 1200, w=40))
        lines.append(_vcol(f"左頁{n}の列が下まで続く", 850 - i * 60, 200, 1200, w=40))
    sheet = {"pageNo": 1, "imgW": 2000, "imgH": 1400, "text": None, "lines": lines}
    out = _mdclean(tmp_path, [sheet])
    md = out["markdown"]
    assert md.index("右頁六") < md.index("左頁一")
    assert out["report"]["spreads"] == [1]
    # 한 쪽짜리 세로 판면(열 간격 20, 열 폭 40)은 나누지 않는다
    one = [_vcol(f"列{i}の文字が下まで続く", 1850 - i * 60, 200, 1200, w=40) for i in range(30)]
    single = {"pageNo": 2, "imgW": 2000, "imgH": 1400, "text": None, "lines": one}
    out2 = _mdclean(tmp_path, [single])
    assert out2["report"]["spreads"] == []


def test_mdclean_summary_puts_unjudged_pages_first_and_warns(tmp_path):
    """정리본 저장 알림은 두 줄까지만 보인다(.run-status line-clamp 2).
    잇지 못한 쪽 알림이 문장 끝에 붙어 잘려 보이지 않았다(2026-12-01 사용자 보고).
    그 알림을 맨 앞에 두고 경고 꼴로, 글 길이로 판정한 쪽도 앞에 알린다."""
    base = {"headers": [], "pageNumbers": [], "headings": [], "paragraphs": 3,
            "keptBreaks": [], "textOnly": []}
    kept = dict(base, keptBreaks=[{"page": 4, "reason": "세로쓰기 — 열 좌표를 돌리지 못함"}])
    text = dict(base, textOnly=[{"page": 1, "reason": "줄 상자 없음(LLM 판독) — 글 길이로 판정"},
                                {"page": 2, "reason": "줄 상자 없음(LLM 판독) — 글 길이로 판정"}])
    out = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const reps = {json.dumps([base, kept, text], ensure_ascii=False)};
console.log(JSON.stringify(reps.map((r) => M.summarizeReport(r, "remove"))));
""",
    )
    plain, k, t = out
    assert plain["warn"] is False and plain["text"].startswith("머리말")
    assert k["warn"] is True and k["text"].startswith("줄을 잇지 못하고 줄바꿈을 그대로 둔 쪽: p.4")
    assert t["warn"] is False
    assert t["text"].startswith("줄 상자 없이 글 길이로 문단을 나눈 쪽: p.1, p.2")
    app = (WEB / "js" / "app.js").read_text(encoding="utf-8")
    assert "summarizeReport(" in app and "function mdSummary" not in app


# ── 정리본 쓸기(2026-12-01, 표본 A~I 9개): 원인 묶음 G1~G10 ──
# 모든 시험은 세 모드(지우기·표지·그대로)에서 글자 보존을 함께 본다(보장 ①):
# 정리본의 글자 + 지운 머리말·쪽 번호 = 원래 글자(다중집합).
# 「# 각주」 묶음 머리와 [p.N] 표지는 plainOf()가 뺀다.


def _md_modes(tmp_path, pages, opts=None):
    """세 모드로 정리하고 글자 보존을 단언한다.

    출력: {mode: {markdown, report, plain, kept}}
    """
    js_opts = json.dumps(opts or {})
    out = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const pages = {json.dumps(pages, ensure_ascii=False)};
const res = {{}};
const lines = pages.flatMap((p) => (p.text != null ? String(p.text).split("\\n")
  : p.lines.map((l) => l.text)));
const src = M.plainOf(lines.join(""));
for (const mode of ["remove", "mark", "keep"]) {{
  const o = {{ ...{js_opts}, pageNumbers: mode }};
  const r = M.buildCleanMarkdown(structuredClone(pages), o);
  const pn = r.report.pageNumbers.filter((p) => mode !== "keep" && !p.inHeader);
  const gone = r.report.headers.map((h) => h.text).join("") +
    pn.map((p) => p.text).join("") + (r.report.footnoteMarks || []).join("");
  // 할주 괄호 〔〕는 정리본이 더한 글자다 — 할주 수만큼 한 쌍씩 뺀다
  // (글자 모둠 비교라 어느 것을 빼도 같다)
  let s = M.plainOf(r.markdown) + M.plainOf(gone);
  const nIn = (r.report.inlineNotes || []).length;
  for (let k = 0; k < nIn; k++) s = s.replace("〔", "").replace("〕", "");
  const a =[...s].sort().join("");
  const kept = a === [...src].sort().join("");
  res[mode] = {{ ...r, plain: M.plainOf(r.markdown), kept }};
}}
console.log(JSON.stringify(res));
""",
    )
    for mode, r in out.items():
        assert r["kept"], (mode, r["markdown"])
    return out


def _pg(no, lines):
    return {"pageNo": no, "imgW": 1000, "imgH": 1400, "text": None, "lines": lines}


def _rows(rows, y0=200, step=40):
    """[(글, x0, x1)] → 줄 상자들(위에서부터 step 간격)."""
    return [_md_line(t, x0, y0 + step * i, x1) for i, (t, x0, x1) in enumerate(rows)]


def _summary(tmp_path, rep):
    return _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const rep = {json.dumps(rep, ensure_ascii=False)};
console.log(JSON.stringify(M.summarizeReport(rep, "remove")));
""",
    )


def test_mdclean_right_edge_from_justified_lines_when_whole_page_is_indented(tmp_path):
    """G1: 단 오른쪽 끝을 「쪽 왼쪽 끝 + 문서 단 폭」으로만 잡으면, 쪽 전체가
    들여 쓴 인용일 때 끝이 판면 밖으로 나가 꽉 찬 줄이 하나도 없게 된다 —
    줄마다 문단이 됐다(钱玄 校勘学 14~15쪽, 2026-12-01). 여러 줄이 같은
    오른쪽 끝에 가지런히 닿으면 그 끝이 단의 끝이다."""
    a = "先秦古籍中同音通借特別多両辺著述里通借字也不少"
    p1 = _pg(1, [_md_line(a + str(i), 150, 200 + 40 * i, 900) for i in range(6)])
    rows = [("(9)" + a, 300, 860), (a, 250, 860), (a, 250, 860),
            ("弊邑之君所謂也。", 250, 500),
            ("(10)" + a, 300, 860), (a, 250, 860), ("正也。", 250, 380)]
    out = _md_modes(tmp_path, [p1, _pg(2, _rows(rows))])["remove"]
    paras = out["markdown"].strip().split("\n\n")
    assert paras[-2] == "(9)" + a + a + a + "弊邑之君所謂也。", paras
    assert paras[-1] == "(10)" + a + a + "正也。"


def test_mdclean_hanging_indent_after_numbered_line_continues(tmp_path):
    """G2: 번호 줄(「①」「7)」) 다음 줄이 번호 폭만큼 들어가 있는 것은
    내어쓰기다 — 새 문단이 아니다. 전에는 들여쓰기로 보아 각주·목록 항목이
    첫 줄에서 끊겼다(정구복 1996 각주, 묶음스캔 ①~④)."""
    a = "政治の目的は安民にあるが日韓併合より十年民を安じたとは"
    head = "本文の段落が始まり右端まで続いていて次の行へ流れる"
    rows = [(head + a, 150, 900), ("ここで本文の段落が終わる。", 150, 500),
            ("①" + a, 150, 900), (a, 172, 900), ("言えない。", 172, 400),
            ("②" + a, 150, 900), ("根本が解決されない。", 172, 450),
            ("　新しい段落は一字下げで始まり右端まで続いて次の行へ", 172, 900),
            ("ここで終わる。", 150, 400)]
    out = _md_modes(tmp_path, [_pg(1, _rows(rows))])["remove"]
    paras = out["markdown"].strip().split("\n\n")
    assert paras[1] == "①" + a + a + "言えない。", paras
    assert paras[2] == "②" + a + "根本が解決されない。"
    # 번호 없는 줄 다음의 들여 쓴 줄은 그대로 새 문단이다
    assert paras[3].lstrip("　").startswith("新しい段落")
    assert "新しい" not in paras[2]


def test_mdclean_footnote_zone_goes_after_body_with_page_marks(tmp_path):
    """G3: 쪽 아래 작은 글씨 각주 구역(번호 줄부터 쪽 끝까지, 본문보다 작은
    글자)은 본문에서 빼서 본문 뒤 「각주」 묶음에 쪽 표지와 함께 둔다 —
    어느 쪽 각주인지 잃지 않게. 본문은 각주를 건너 다음 쪽 본문과 잇는다.
    전에는 각주가 본문 사이에 끼어 쪽을 넘는 문단이 끊겼다
    (정구복 1996·송재용 1996)."""
    full = "조선 후기 일기는 개인의 생활을 자세히 적은 기록으로서 사료 가치가"
    last = "16세기 이후 개인의 일기가 보편화된 것은 역사기록을 중시하는 분위기가 조성"
    n7a = "7) 이는 문집에도 실려 있으나 문집의 일기는 편집 시에 일상생활의"
    n7b = "구체적 기록이 많이 생략되어 사료로서의 가치가 없다."
    p1 = [_md_line(full, 150, 200, 900), _md_line(full, 150, 240, 900),
          _md_line(last, 150, 280, 900),
          _md_line(n7a, 150, 900, 900, h=16), _md_line(n7b, 172, 925, 600, h=16),
          _md_line("8) 이는 초고본과 다르다.", 150, 950, 500, h=16),
          _md_line("5", 490, 1300, 510)]
    p2 = [_md_line("되었기 때문이다. 일기는 우선 쓰여진 글에 따라 나눌 수 있다.", 150, 200, 700),
          _md_line(full, 172, 240, 900), _md_line("끝났다.", 150, 280, 300),
          _md_line("9) 국사편찬위원회에서 출판된 판본이 있다.", 150, 900, 700, h=16),
          _md_line("6", 490, 1300, 510)]
    out = _md_modes(tmp_path, [_pg(1, p1), _pg(2, p2)])
    md = out["remove"]["markdown"]
    body, _, notes = md.partition("# 각주")
    assert notes, md
    assert "분위기가 조성 되었기 때문이다" in body or "분위기가 조성되었기 때문이다" in body
    assert "7)" not in body and "9)" not in body
    # 각주: 쪽 표지 → 그 쪽 각주들. 내어쓴 둘째 줄은 첫 줄에 잇는다
    order = ["[p.5]", "7\\) 이는", "8\\) 이는", "[p.6]", "9\\)"]
    assert [notes.index(s) for s in order] == sorted(notes.index(s) for s in order)
    assert "일상생활의 구체적 기록이" in notes
    mk = out["mark"]["markdown"]
    # 본문 표지 하나 + 각주 표지 하나
    assert mk.count("[p.5]") == 2 and mk.count("[p.6]") == 2
    assert out["remove"]["report"]["footnotes"] == 3


def test_mdclean_speck_above_band_does_not_hide_page_number(tmp_path):
    """G4: 맨 위에 글자 없는 티끌 상자(「:」, 높이가 본문의 절반도 안 됨)가
    있으면 그것이 맨 윗줄이 되어 머리말·쪽 번호를 놓쳤다(권오돈 1960 43·44쪽).
    티끌은 띠 줄 고르기에서 뺀다(글은 본문에 남는다)."""
    body = "이 글은 근조의 한문학을 살핀 것으로서 창강과 운양을 중심으로 한다"
    pages = []
    for i, n in enumerate(["[42]", "[43]", "[44]"]):
        ls = [_md_line(n, 100, 120, 170), _md_line("人文科學", 420, 120, 580)]
        if i:
            ls.insert(0, _md_line(":", 600, 95, 606, h=8))
        for k in range(6):
            t = body + "갑을병"[i] + "가나다라마바"[k]
            ls.append(_md_line(t, 150, 200 + 40 * k, 900))
        pages.append(_pg(i + 1, ls))
    rep = _md_modes(tmp_path, pages)["remove"]["report"]
    assert [p["value"] for p in rep["pageNumbers"]] == ["42", "43", "44"]
    assert len(rep["headers"]) == 3


def test_mdclean_page_number_fused_with_running_head(tmp_path):
    """G5: 머리말과 쪽 번호가 한 상자로 읽힌 줄(「6 정신문화연구 1996」
    「의 [43]」)에서 줄 머리·꼬리의 숫자 토막을 쪽 번호로 읽는다 — 앞뒤 쪽
    번호와 차례가 맞을 때만. 전에는 머리말과 함께 지워져 [p.1]로 표시됐다."""
    body = "일기는 무엇인가를 기록하고자 하는 인간의 근원적 욕구에서 비롯된 것"

    def page(no, head, x0, x1):
        ls = [_md_line(head, x0, 120, x1)]
        ls += [_md_line(body, 150, 200 + 40 * k, 900) for k in range(6)]
        return _pg(no, ls)

    pages = [page(1, "6 정신문화연구 1996", 150, 600), page(2, "7", 490, 510),
             page(3, "8정신문화연구1996", 150, 600)]
    out = _md_modes(tmp_path, pages)
    nums = [p["value"] for p in out["remove"]["report"]["pageNumbers"]]
    assert nums == ["6", "7", "8"]
    mk = out["mark"]["markdown"]
    assert "[p.6]" in mk and "[p.8]" in mk and "[p.1]" not in mk
    # 되풀이되지 않는 머리말에 붙은 번호: 번호만 떼고 남은 글은 본문에 둔다
    pages2 = [page(i + 1, hd, 100, 220) for i, hd in enumerate(["[42]", "의 [43]", "[44]"])]
    out2 = _md_modes(tmp_path, pages2)
    nums2 = [p["value"] for p in out2["remove"]["report"]["pageNumbers"]]
    assert nums2 == ["42", "43", "44"]
    assert "[43]" not in out2["remove"]["markdown"]
    assert "[43]" in out2["keep"]["markdown"]
    # 차례가 맞지 않는 숫자(쪽마다 같은 「1996년」)는 쪽 번호가 아니다
    pages3 = [page(i + 1, "1996년 연구", 150, 400) for i in range(3)]
    assert _md_modes(tmp_path, pages3)["remove"]["report"]["pageNumbers"] == []


def test_mdclean_numbered_lone_line_with_gap_above_is_heading(tmp_path):
    """G6: 제목 놓침 넷.
    (a) 번호 꼴 + 홀로 줄 + 위 간격이 줄 높이 이상이면 글자 크기가 본문과
        같아도 제목(묶음스캔 「二、独立請願書の提出」). 셋 중 하나라도 없으면
        제목이 아니다 — 번호 없는 짧은 줄, 위가 붙은 번호 줄.
    (b) 「第二章」「第一節」(일·중 표기).
    (c) 「Ⅲ」은 글자다(Nl) — 「Ⅲ.의」(한자가 빠진 제목)도 글자 둘.
    (d) 글만 있는 쪽: 문단이 끝난 뒤 홀로 선 한자 숫자 줄(「一」「二」)은 절 제목."""
    a = "金允植の胸中には常に愛国の至情が流れていたのであり右端まで続く"
    rows = [(a, 150, 900, 200), ("限界を乗り越えたのである。", 150, 500, 240),
            ("二、独立請願書の提出", 200, 450, 310),
            (a, 172, 900, 380), ("ここで終わる。", 150, 400, 420),
            ("短い一行だけの段落", 150, 400, 490),
            (a, 172, 900, 530), ("終わる。", 150, 300, 570),
            ("1. 위가 붙은 번호 줄", 150, 400, 600),
            ("第二章 伊藤博文の詩", 200, 500, 680),
            (a, 172, 900, 750), ("終わる。", 150, 300, 790),
            ("Ⅲ.의", 470, 530, 860),
            (a, 172, 900, 930), ("終わる。", 150, 300, 970)]
    page = _pg(1, [_md_line(t, x0, y, x1) for t, x0, x1, y in rows])
    rep = _md_modes(tmp_path, [page])["remove"]["report"]
    heads = [h["text"] for h in rep["headings"]]
    assert heads == ["二、独立請願書の提出", "第二章 伊藤博文の詩", "Ⅲ.의"], heads
    t = "千字文は梁の周興嗣の編著であって我国には古くから伝わっている"
    tp = _md_text_page(1, [t, t, "見を述べることとしたい。", "二", t, t, "終わる。"])
    out = _md_modes(tmp_path, [tp])["remove"]
    assert [h["text"] for h in out["report"]["headings"]] == ["二"]
    assert "\n二" + t not in out["markdown"]


def test_mdclean_wide_punct_and_half_bracket_join_without_space(tmp_path):
    """G7: 한쪽이 한자·가나·전각 부호이고 다른 쪽이 반각 괄호·숫자면 붙인다 —
    일본어·중국어 조판은 띄우지 않는다. 「「胡粛注」 (年代不詳)」처럼 공백이
    끼었다(사용자 파일). 한글·라틴끼리는 그대로."""
    out = _run_node_js(
        tmp_path,
        f"""
const M = await import({json.dumps((WEB / "js" / "mdclean.js").as_uri())});
const j = M.makeJoiner([]);
console.log(JSON.stringify([
  j.join("「胡粛注」", "(年代不詳)").text, j.join("巻十一)", "天平").text,
  j.join("大日本古文書", "11").text, j.join("see", "(1994)").text,
  M.joinText("「胡粛注」", "(年代")]));
""",
    )
    assert out == ["「胡粛注」(年代不詳)", "巻十一)天平", "大日本古文書11",
                   "see (1994)", "「胡粛注」(年代"]


def test_mdclean_text_only_note_number_after_sentence_end_starts_paragraph(tmp_path):
    """G8: 글만 있는 쪽에서 「。」로 끝난 줄 다음 「(6)」「(18)」로 시작하는
    줄은 각주·항목 머리다 — 새 문단. 줄 길이만 보면 둘 다 꽉 차서 앞 문단에
    붙었다(사용자 파일 4곳)."""
    t = "千字文は梁の周興嗣の編著であって我国には古くから伝わって"
    n6 = "(6)蕭梁の世に千字文を撰ぶことが流行った。南史"
    tp = _md_text_page(1, [t, t + "いる。", n6, t, "終わる。"])
    paras = _md_modes(tmp_path, [tp])["remove"]["markdown"].strip().split("\n\n")
    assert paras[0] == t + t + "いる。"
    assert paras[1].startswith("(6)蕭梁"), paras


def test_mdclean_vertical_tiers_split_despite_thick_spine_title(tmp_path):
    """G9: 책등 큰 세로 제목 상자 하나(열 폭의 두 배)가 위·아래 단 사이 골을
    가로질러 단을 못 나눴다 — 두 단의 열이 섞였다(木下隆男 2023 67쪽).
    골은 굵기가 튀는 상자를 빼고 찾고, 그 상자는 따로 한 문단으로 둔다."""
    lines = []
    for i in range(8):
        n = "一二三四五六七八"[i]
        lines.append(_vcol(f"上段{n}の列が下まで続く", 850 - i * 40, 150, 650))
        lines.append(_vcol(f"下段{n}の列が下まで続く", 850 - i * 40, 760, 1260))
    lines.append(_vcol("近代朝鮮史における日記", 60, 150, 1260, w=62))
    out = _md_modes(tmp_path, [_pg(1, lines)])
    md = out["remove"]["markdown"]
    assert md.index("上段八") < md.index("下段一"), md
    assert out["remove"]["report"]["tiers"] == [1]
    assert "\n\n近代朝鮮史における日記\n" in md
    assert out["mark"]["markdown"].count("[p.1]") == 1


def test_mdclean_paragraph_trailing_spaces_are_not_hard_breaks(tmp_path):
    """G10: 문단 끝 공백(한자가 빠진 줄에 남은 공백)이 마크다운 강제 개행
    「  \\n」이 됐다(권오돈 1960)."""
    rows = [("이 글은 창강과 운양을 중심으로 근조의 한문학을 살핀다", 150, 900),
            ("라 하였다.    ", 150, 400), ("다음 문단이 이어진다.", 172, 600)]
    for r in _md_modes(tmp_path, [_pg(1, _rows(rows))]).values():
        assert "  \n" not in r["markdown"] and " \n" not in r["markdown"]


def test_mdclean_sparse_pages_get_upfront_warning_with_ai_suggestion(tmp_path):
    """보장 ②: 판정하지 못하거나 글이 거의 빈 쪽(넓은 상자에 글자가 몇 없다 —
    국한문을 순한글 카드로 읽어 한자 줄이 빈 권오돈 1960)은 조용히 두지
    않는다. 알림 맨 앞에 쪽 번호와 「AI로 다듬기」 권유를 둔다."""
    ls = []
    for k in range(10):
        t = "이 글은 근조의 한문학을 살핀 것으로서 창강과 운양" if k % 2 else "( )  ()"
        ls.append(_md_line(t, 150, 200 + 40 * k, 900))
    rep = _md_modes(tmp_path, [_pg(1, ls)])["remove"]["report"]
    assert [s["page"] for s in rep["sparse"]] == [1]
    out = _summary(tmp_path, rep)
    assert out["warn"] is True
    assert out["text"].startswith("글이 거의 빈 줄이 많은 쪽: p.1")
    assert "AI로 다듬기" in out["head"]
    kept = dict(rep, sparse=[],
                keptBreaks=[{"page": 4, "reason": "세로쓰기 — 열 좌표를 돌리지 못함"}])
    assert "AI로 다듬기" in _summary(tmp_path, kept)["head"]


# ── 정리본 각주를 마크다운 각주로(2026-12-01) ──
# 각주 묶음의 번호 머리(「7)」「(7)」「7.」「注7」)는 [^7]: 정의로,
# 본문의 붙은 「7)」은 [^7] 참조로 바꾼다.
# 바꾼 원래 토막은 report.footnoteMarks에 두고 _md_modes가 지운 글자로 함께 센다(보장 ①).

_FN_FULL = "조선 후기 일기는 개인의 생활을 자세히 적은 기록으로서 사료 가치가 높다"


def _fn_page(no, body_rows, notes, foot):
    """본문 줄(꽉 참·짧음)과 쪽 아래 작은 글씨 각주 줄, 꼬리 쪽 번호로 쪽 하나.

    body_rows: [(글, x1)], notes: [(글, x0, x1)].
    각주 구역은 위에 본문 줄이 셋 이상일 때만 찾으므로 꽉 찬 줄 둘을 앞에 둔다.
    """
    body_rows = [(_FN_FULL, 900), (_FN_FULL, 900)] + list(body_rows)
    ls =[_md_line(t, 150, 200 + 40 * i, x1) for i, (t, x1) in enumerate(body_rows)]
    ls += [_md_line(t, x0, 900 + 25 * i, x1, h=16) for i, (t, x0, x1) in enumerate(notes)]
    ls.append(_md_line(foot, 490, 1300, 510))
    return _pg(no, ls)


def test_mdclean_footnotes_become_markdown_footnotes(tmp_path):
    """각주 구역 머리 「1)」「2)」는 [^1]: 정의, 본문에 공백 없이 붙은 「1)」은 [^1] 참조가 된다.
    번호 없는 다음 문단은 4칸 들여 같은 각주에 붙인다. 공백 뒤 「1) 2)」 목록은 건드리지 않는다.
    쪽 표지는 각주에서 빼되 「표시」 모드에서는 정의 앞에 (p.5)로 남긴다."""
    body = [(_FN_FULL, 900), ("역사기록을 중시하는 분위기가 조성되었다1) 그래서", 900),
            (_FN_FULL, 900), ("적은 것이다.2)", 500),
            ("목록은 다음과 같다. 1) 하나 2) 둘이다.", 600)]
    notes = [("1) 이는 문집에도 실려 있으나 문집의 일기는 편집 시에 일상생활의", 150, 900),
             ("구체적 기록이 생략되었다.", 172, 500),
             ("더 자세한 것은 따로 다룬다.", 150, 500),
             ("2) 국사편찬위원회에서 출판된 판본이 있다.", 150, 700)]
    out = _md_modes(tmp_path, [_fn_page(1, body, notes, "5")])
    md = out["remove"]["markdown"]
    assert "조성되었다[^1] 그래서" in md, md
    assert "것이다.[^2]" in md
    assert "다음과 같다. 1) 하나 2) 둘이다." in md
    assert "[^1]: 이는 문집에도 실려 있으나 문집의 일기는 편집 시에 일상생활의 구체적 기록이" in md
    assert "\n\n    더 자세한 것은 따로 다룬다." in md
    assert "[^2]: 국사편찬위원회에서" in md
    assert "[p.5]" not in md and "# 각주" not in md
    assert md.index("[^1]:") > md.index("둘이다.")
    assert "[^1]: (p.5) 이는" in out["mark"]["markdown"]
    rep = out["remove"]["report"]
    assert rep["footnotes"] == 2 and rep["footnotesLinked"] == 2


def test_mdclean_unpaired_footnotes_stay_plain_and_are_reported(tmp_path):
    """본문 참조를 못 찾은 각주는 평문 「N) …」으로 남긴다(참조 없는 정의는 렌더되지 않는다).
    참조는 앞 참조보다 큰 번호만 짝짓는다 — 「3)」 다음의 「2)」는 짝이 아니다.
    알림에 「각주 k개 중 m개만 본문과 짝지음」."""
    body = [(_FN_FULL, 900), ("첫째 근거이다1) 셋째 근거이다3) 둘째는2) 뒤에 온다.", 700)]
    notes = [("1) 첫 각주.", 150, 400), ("2) 둘째 각주.", 150, 400), ("3) 셋째 각주.", 150, 400)]
    out = _md_modes(tmp_path, [_fn_page(1, body, notes, "5")])
    md = out["remove"]["markdown"]
    assert "근거이다[^1]" in md and "근거이다[^3]" in md, md
    assert "둘째는2) 뒤에" in md
    assert "[^1]: 첫 각주." in md and "[^3]: 셋째 각주." in md
    assert "\n\n2\\) 둘째 각주." in md and "[^2]" not in md
    rep = out["remove"]["report"]
    assert rep["footnotes"] == 3 and rep["footnotesLinked"] == 2
    assert "각주 3개 중 2개만 본문과 짝지음" in _summary(tmp_path, rep)["text"]
    # 짝이 하나도 없으면 지금처럼 「각주」 묶음 평문
    body0 = [(_FN_FULL, 900), ("참조가 없는 본문이다.", 400)]
    md0 = _md_modes(tmp_path, [_fn_page(1, body0, notes, "5")])["remove"]["markdown"]
    assert "# 각주" in md0 and "[^" not in md0 and "[p.5]" in md0


def test_mdclean_footnote_numbers_restarting_per_page_get_page_keys(tmp_path):
    """쪽마다 1부터 다시 시작하는 각주는 키에 쪽을 붙여 겹치지 않게 한다([^p5-1], [^p6-1])."""
    p1 = _fn_page(1, [(_FN_FULL, 900), ("앞쪽 근거이다1) 이어진다.", 500)],
                  [("1) 앞쪽 각주.", 150, 400)], "5")
    p2 = _fn_page(2, [(_FN_FULL, 900), ("뒤쪽 근거이다1) 이어진다.", 500)],
                  [("1) 뒤쪽 각주.", 150, 400)], "6")
    md = _md_modes(tmp_path, [p1, p2])["remove"]["markdown"]
    assert "앞쪽 근거이다[^p5-1]" in md and "뒤쪽 근거이다[^p6-1]" in md, md
    assert "[^p5-1]: 앞쪽 각주." in md and "[^p6-1]: 뒤쪽 각주." in md


def test_mdclean_footnote_heads_of_other_forms(tmp_path):
    """머리 꼴 「(7)」「7.」「注7」도 각주 번호다. 본문 참조는 붙은 「7)」 꼴로 찾는다."""
    body = [(_FN_FULL, 900), ("가이다7) 나이다8) 다이다9) 끝.", 600)]
    notes = [("(7) 일곱째.", 150, 400), ("8. 여덟째.", 150, 400), ("注9 아홉째.", 150, 400)]
    md = _md_modes(tmp_path, [_fn_page(1, body, notes, "5")])["remove"]["markdown"]
    assert "[^7]: 일곱째." in md and "[^8]: 여덟째." in md and "[^9]: 아홉째." in md, md
    assert "가이다[^7] 나이다[^8] 다이다[^9] 끝." in md


def test_mdclean_small_number_box_on_same_row_is_footnote_reference(tmp_path):
    """위첨자 각주 번호가 따로 읽힌 작은 숫자 상자(높이가 본문의 0.7배 미만, 같은 줄)는
    참조 후보다 —
    각주 머리가 있으면 [^7]로, 없으면 글자 그대로 붙여 둔다(띄우지 않는다)."""
    ls = [_md_line(_FN_FULL, 150, 200 + 40 * i, 900) for i in range(3)]
    ls += [_md_line("분위기가 조성되었다.", 150, 320, 400), _md_line("7", 402, 316, 412, h=12),
           _md_line("다음 문장이 이어진다.", 172, 360, 500)]
    ls += [_md_line("7) 이는 문집에도 실려 있다.", 150, 900, 500, h=16),
           _md_line("5", 490, 1300, 510)]
    md = _md_modes(tmp_path, [_pg(1, ls)])["remove"]["markdown"]
    assert "조성되었다.[^7]" in md and "[^7]: 이는 문집에도" in md, md
    ls2 = [dict(r) for r in ls]
    ls2[-2] = _md_line("8) 다른 각주다.", 150, 900, 500, h=16)
    md2 = _md_modes(tmp_path, [_pg(1, ls2)])["remove"]["markdown"]
    assert "조성되었다.7" in md2 and "" not in md2, md2


# ── 미주(글 끝 「註」 아래 (1)~(N))와 괄호 참조 「(N)」(2026-12-01) ──
_EN = "千字文は梁の周興嗣の編著であって我国には古くから伝わっている"


def test_mdclean_endnotes_under_chu_heading_link_paren_refs(tmp_path):
    """「註」 홀로 줄 뒤 (1)부터 차례로 이어지는 문단은 미주 정의다.
    본문의 글자 바로 뒤 「(2)」는 참조다.
    줄 머리 「(1)恩頼堂…」 개요 번호와, 꽉 찬 줄에 이어 붙은 줄 머리 「(3)宮内庁…」는 참조가 아니다.
    앞 미주가 문장 끝 없이 끝나 다음 미주가 이어 붙은 자리도 나눈다.
    짝 못 지은 미주는 제자리에 평문."""
    lines = [_EN, _EN + "。", "(1)恩頼堂蔵延慶庵旧蔵註" + _EN, "(2)宮内庁書陵部蔵纂図付" + _EN,
             "これは小川環樹博士の説である(2)。" + _EN, _EN, "終わる。", "註",
             "(1)小川環樹「千字文について』(平凡社『書道全集』所収。後に同題で" + _EN,
             "(2)須羽源一「歴代の千字文考察」(『書苑』3巻1号)",
             "(3)那波利貞「唐鈔本雑抄」(『支那学』所収。"]
    out = _md_modes(tmp_path, [_md_text_page(1, lines)])
    md = out["remove"]["markdown"]
    # 꽉 찬 개요 줄 「(1)…」에 이어 붙은 「(2)宮内庁」은 줄 머리였으므로 참조가 아니다
    # — 참조였다면 뒤 「(2)」가 짝을 못 얻는다
    assert "伝わっている(2)宮内庁" in md, md
    assert "説である[^2]。" in md
    assert "\n(1)恩頼堂蔵" in md and "[^1]" not in md and "[^3]" not in md
    assert "[^2]: 須羽源一「歴代の千字文考察」(『書苑』3巻1号)" in md
    # 꽉 찬 미주 (1)에 이어 붙은 (2)를 나눠 냈다
    assert "\n(1)小川環樹" in md and "\n(3)那波利貞" in md
    assert "# 註" in md or "## 註" in md
    rep = out["remove"]["report"]
    assert rep["endnotes"] == 3 and rep["footnotesLinked"] == 1
    assert "각주 3개 중 1개만 본문과 짝지음" in _summary(tmp_path, rep)["text"]


def test_mdclean_paren_refs_exclude_years_ranges_and_words(tmp_path):
    """「(年代不詳)」 같은 숫자 아닌 괄호, 네 자리 해 「(1998)」, 범위 「(1513~1577)」,
    공백 뒤 「(2)」는 참조가 아니다.
    번호가 1부터 차례로 이어지지 않으면 「註」 아래 문단도 미주로 보지 않는다."""
    lines = [_EN, "胡粛注(年代不詳)と李遍(1513~1577)および論文(1998)が見える。",
             "列挙は (2) のとおり。" + _EN,
             _EN, "終わる。", "註", "(1)第一の注。", "(2)第二の注。", "(3)第三の注。"]
    md = _md_modes(tmp_path, [_md_text_page(1, lines)])["remove"]["markdown"]
    assert "[^" not in md, md
    bad = ["註", "(3)第三の注。", "(1)第一の注。", "(7)第七の注。"]
    body = [_EN, "説である(1)。" + _EN, _EN, "終わる。"]
    md2 = _md_modes(tmp_path, [_md_text_page(1, body + bad)])
    assert "[^" not in md2["remove"]["markdown"]
    assert md2["remove"]["report"]["endnotes"] == 0


# ── 작업 화면 칸 폭 조절(2026-12-01) ──


def test_work_columns_have_two_draggable_separators():
    """쪽 목록 | 그림 | 글 세 칸 사이에 끌 수 있는 구분선 둘.
    접근성 속성(role=separator·aria-valuenow·aria-valuemin·tabindex)을 갖고,
    칸 폭은 CSS 변수(--w-list·--w-text)로 바뀐다. 좁은 화면(760px 이하)은
    한 칸씩 보이므로 구분선을 숨긴다."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    grid = html[html.index('id="work-grid"'):html.index('class="col text"')]
    seps = re.findall(r"<div[^>]*class=\"splitter\"[^>]*>", grid)
    assert len(seps) == 2, seps
    for s in seps:
        for attr in ('role="separator"', 'aria-orientation="vertical"', 'tabindex="0"',
                     "aria-valuenow=", "aria-valuemin=", "aria-label="):
            assert attr in s, (attr, s)
    # 차례: 목록 → 구분선 → 그림 → 구분선 → 글
    order = [grid.index('class="col list"'), grid.index('id="split-list"'),
             grid.index('class="col view"'), grid.index('id="split-text"')]
    assert order == sorted(order)
    css = (WEB / "css" / "app.css").read_text(encoding="utf-8")
    work = re.search(r"\n\.work \{[^}]*\}", css).group(0)
    assert "var(--w-list, 250px)" in work and "var(--w-text," in work, work
    narrow = css[css.index("@media (max-width: 760px)"):]
    assert ".splitter" in narrow and "display: none" in narrow[narrow.index(".splitter"):][:80]
    wide = css[css.index("@media (max-width: 1100px)"):css.index("@media (max-width: 760px)")]
    assert "var(--w-list, 220px)" in wide


def test_work_splitter_script_limits_keys_memory_and_redraw():
    """끌기 규칙: 최소 폭(목록 160·그림 300·글 280), ←→ 키, 두 번 눌러 기본값, localStorage 기억,
    그림은 끌기가 끝난 뒤 한 번 다시 그린다(끄는 동안은 크기 감시의 다시 그리기를 멈춘다)."""
    src = _strip_js_comments((WEB / "js" / "app.js").read_text(encoding="utf-8"))
    assert "function initSplitters" in src
    body = src[src.index("function initSplitters"):]
    body = body[:body.index("\nfunction ")]
    for pat in (r"list:\s*160", r"view:\s*300", r"text:\s*280"):
        assert re.search(pat, body), pat
    for needle in ("ArrowLeft", "ArrowRight", "dblclick", "pointerdown", "pointerup",
                   "setPointerCapture",
                   "aria-valuenow", "prefSet(", "prefGet(", "drawPage()"):
        assert needle in body, needle
    # 크기 감시: 끄는 동안은 다시 그리지 않는다
    obs = src[src.index("new ResizeObserver"):][:200]
    assert "splitDragging" in obs, obs
    assert "initSplitters()" in src


# ── 인용 블록(2026-12-01): 들여 쓴 두 줄 이상 덩어리는 「> 」, 그 줄은 제목 후보가 아니다 ──
_QF = "本文の段落が始まり右端まで続いていて次の行へ流れる長い文である"


def _q_page(quote_rows, tail_gap=60):
    """본문 꽉 찬 줄 셋 + 짧은 끝 줄, 위아래가 벌어진 인용 줄들, 다시 본문 둘.

    quote_rows: [(글, x0, x1, h)]
    """
    ls = [_md_line(_QF, 150, 200 + 40 * i, 900) for i in range(3)]
    ls.append(_md_line("と述べている。", 150, 320, 400))
    y = 320 + 22 + 50
    for t, x0, x1, h in quote_rows:
        ls.append(_md_line(t, x0, y, x1, h=h))
        y += h + 18
    y += tail_gap - 18
    ls += [_md_line(_QF, 172, y, 900), _md_line("ここで終わる。", 150, y + 40, 400)]
    return _pg(1, ls)


def test_mdclean_indented_narrow_block_is_blockquote_not_heading(tmp_path):
    """본문 단 왼쪽보다 1.5자 이상 들여 쓰고 줄이 좁은 연속 두 줄 이상은 인용 블록 「> 」이다.

    첫 줄이 가운데쯤 놓여 홀로 선 줄로 보여도 제목(##)이 되지 않는다(사용자 보고).
    인용 안 줄은 문단 규칙대로 잇는다(꽉 찬 줄 → 이음, 인용 오른쪽 끝 기준).
    """
    q1 = "孔子曰く学びて時に之を習ふ亦説ばしからずや朋有り"
    q2 = "遠方より来たる亦楽しからずや。"
    out = _md_modes(tmp_path, [_q_page([(q1, 300, 740, 22), (q2, 300, 520, 22)])])
    md = out["remove"]["markdown"]
    rep = out["remove"]["report"]
    assert rep["headings"] == [], rep["headings"]
    assert f"\n\n> {q1}{q2}\n\n" in md, md
    assert len(rep["quotes"]) == 1
    # 작은 글자 인용(폭은 넓어도 글자가 0.92배 미만)도 인용이다
    q3 = "これは小さな活字で組まれた引用文であって右の端まで続いていく"
    rows = [(q3, 200, 900, 18), (q3, 200, 900, 18), ("終わり。", 200, 400, 18)]
    md2 = _md_modes(tmp_path, [_q_page(rows)])["remove"]["markdown"]
    assert f"\n\n> {q3}{q3}終わり。\n\n" in md2, md2


def test_mdclean_verse_quote_keeps_line_breaks(tmp_path):
    """시구처럼 짧고 고른 줄의 인용은 줄바꿈을 지킨다(마크다운 강제 개행)."""
    verse = ["春眠不覚暁処処聞啼鳥", "夜来風雨声花落知多少",
             "白日依山尽黄河入海流", "欲窮千里目更上一層楼"]
    rows = [(v, 300, 640 + 5 * (k % 2), 22) for k, v in enumerate(verse)]
    md = _md_modes(tmp_path, [_q_page(rows)])["remove"]["markdown"]
    assert "  \n".join(f"> {v}" for v in verse) + "\n" in md, md


def test_mdclean_single_inset_line_is_not_blockquote(tmp_path):
    """들여 쓴 줄 하나(절 제목·짧은 줄)는 인용이 아니다 — 두 줄 이상일 때만."""
    md = _md_modes(tmp_path, [_q_page([("二、独立請願書の提出", 200, 450, 22)])])["remove"]
    assert "> " not in md["markdown"]
    assert md["report"]["quotes"] == []


def test_mdclean_inset_numbered_list_and_hanging_entries_are_not_blockquotes(tmp_path):
    """들여 쓴 번호 목록(목차)은 인용이 아니다.

    같은 쪽에 셋 이상 되풀이되는 내어쓰기 둘째 줄(참고문헌)도 인용이 아니다.
    """
    toc = [("1. 들어가며 연구사 정리", 300, 640, 22), ("2. 자료와 방법의 검토", 300, 620, 22),
           ("3. 분석 결과와 논의", 300, 600, 22)]
    md = _md_modes(tmp_path, [_q_page(toc)])["remove"]
    assert "> " not in md["markdown"] and md["report"]["quotes"] == []
    # 참고문헌: 첫 줄은 왼쪽 끝, 둘째·셋째 줄은 2자 들임(크기·오른쪽 끝은 본문과 같다) — 항목 넷
    first = "저자, 「어느 논문의 제목과 부제」, 학회지 제1호, 학회 이름, 연도, 쪽수가 이어진다"
    second = "둘째 줄은 내어 써서 들여 놓았고 오른쪽 끝까지 꽉 차서 다음 줄로 이어진다"
    ls = []
    y = 200
    for _ in range(4):
        ls.append(_md_line(first, 150, y, 900))
        ls.append(_md_line(second, 194, y + 40, 900))
        ls.append(_md_line("셋째 줄도 마찬가지로 들여 놓았고 끝까지 간다", 194, y + 80, 900))
        y += 130
    md2 = _md_modes(tmp_path, [_pg(1, ls)])["remove"]
    assert "> " not in md2["markdown"] and md2["report"]["quotes"] == []


def test_mdclean_centered_small_or_sentence_line_is_not_heading(tmp_path):
    """가운데 놓였을 뿐 크지 않은 홀로 줄이 작거나 마침표로 끝나면 제목이 아니다(옮긴 한 줄 인용).

    마침표 없이 본문 크기면 지금처럼 제목이다.
    """
    def page(t, h):
        ls = [_md_line(_QF, 150, 200 + 40 * i, 900) for i in range(3)]
        ls.append(_md_line("と述べている。", 150, 320, 400))
        ls.append(_md_line(t, 430, 400, 620, h=h))
        ls += [_md_line(_QF, 150, 480, 900), _md_line("ここで終わる。", 150, 520, 400)]
        return _pg(1, ls)
    for t, h in (("大星忽墜山河震動。", 22), ("大星忽墜山河震動", 18)):
        rep = _md_modes(tmp_path, [page(t, h)])["remove"]["report"]
        assert rep["headings"] == [], (t, h, rep["headings"])
    rep = _md_modes(tmp_path, [page("日記文学の問題性", 22)])["remove"]["report"]
    assert [h["text"] for h in rep["headings"]] == ["日記文学の問題性"]


def test_mdclean_inset_block_without_left_neighbour_is_not_blockquote(tmp_path):
    """덩어리 앞뒤 줄이 덩어리와 거의 같은 자리(한 자 안)에서 시작하면 인용이 아니다.

    왼쪽 끝 L이 흔들려 보통 문단이 들어가 보인 것이다(신상후 2015 2쪽).
    """
    small = "小さな字で組んだ段落の続きで右の端まで続いていく長い文である"
    ls = [_md_line(_QF, 150, 200, 900), _md_line(_QF, 150, 240, 900)]
    ls += [_md_line(_QF, 176, 280 + 40 * k, 900) for k in range(3)]
    ls += [_md_line(small, 190, 400 + 36 * k, 900, h=19) for k in range(3)]
    ls += [_md_line(_QF, 176, 510, 900), _md_line("終わる。", 176, 550, 400)]
    md = _md_modes(tmp_path, [_pg(1, ls)])["remove"]
    assert "> " not in md["markdown"] and md["report"]["quotes"] == []



# ── 엔진 줄 종류로 구조 정하기(세로쓰기·일본어 판면, 2026-12-01) ──────────────
# 실물: 사용자 파일 「right_page 합치기.pdf」(本邦旧伝注千字文攷, 세로 2단·표·할주·미주).
# 좌표 규칙은 한국어 가로 논문에 맞춰져 있어 이 판면에서 표가 638자 제목, 본문 개요 목록이
# 「각주」, 제목이 본문 뒤로 갔다. NDLOCR 엔진이 주는 줄 종류(タイトル本文·割注·キャプション,
# 표 안 줄은 웹 판이 表組로 표시)와 읽기 차례(ORDER)를 쓴다.


def test_ndlocr_page_carries_line_type_and_engine_order(tmp_path):
    """NDLOCR 쪽 읽기가 줄마다 엔진 줄 종류(type)와 읽기 차례(order)를 싣는다.
    표 상자 안 줄은 「表組」."""
    out = _run_node_js(
        tmp_path,
        """
const img = { width: 400, height: 400, data: new Uint8Array(400 * 400 * 3).fill(255) };
const detect = async () => [
  { classIndex: 15, confidence: 0.9, box: [10, 10, 150, 390] },
  { classIndex: 1, confidence: 0.9, box: [20, 20, 40, 380] },
  { classIndex: 0, confidence: 0.9, box: [200, 10, 390, 390] },
  { classIndex: 1, confidence: 0.9, box: [210, 20, 230, 380] },
  { classIndex: 16, confidence: 0.9, box: [340, 20, 370, 200] },
];
const lines = await Pl.ndlocrPage(img, { detect, read: async () => "字" });
console.log(JSON.stringify(lines.map((l) => ({ type: l.type, order: l.order }))));
""",
    )
    types = [x["type"] for x in out]
    assert "表組" in types and "本文" in types and "タイトル本文" in types, out
    assert all(isinstance(x["order"], int) for x in out), out


def _tline(text, x0, y0, y1, typ="本文", order=0, w=30):
    """엔진 줄 종류·차례가 붙은 세로 열."""
    return {"text": text, "bbox": [x0, y0, x0 + w, y1], "type": typ, "order": order}


def _typed_two_tiers(upper, lower, no=1):
    """세로 2단 쪽(위 단 y 150~650, 아래 단 760~1260).
    upper·lower = [(글, x, 종류, 차례, (y0, y1)|None, 굵기)]."""
    lines = []
    for items, (ty0, ty1) in ((upper, (150, 650)), (lower, (760, 1260))):
        for t, x, typ, o, yy, w in items:
            y0, y1 = yy or (ty0, ty1)
            lines.append(_tline(t, x, y0, y1, typ, o, w))
    return {"pageNo": no, "imgW": 1000, "imgH": 1400, "text": None, "lines": lines}


_TB = "列が下までずっと続いて次の列へ渡る"
_TT = "タイトル本文"


def _cols(prefix, x, order, n, step=40):
    """본문 열 n개(오른쪽 x부터 왼쪽으로, 엔진 차례 order부터)."""
    return [(f"{prefix}{k}{_TB}", x - step * k, "本文", order + k, None, 30) for k in range(n)]


def test_mdclean_engine_types_title_author_heading_order(tmp_path):
    """엔진 차례로 단 사이를 오간다: 위 단 큰 제목(タイトル本文, 차례 0) → 아래 단 저자(차례 1)
    → 위 단 절 제목 「一」(차례 2) → 본문. 좌표 순서(위 단을 다 읽고 아래 단)로는 저자가 본문
    뒤로 갔고, 굵은 제목 열은 단 밖으로 떨어져 문서 끝에 붙었다(right_page 1쪽)."""
    upper = [("本邦旧伝注千字文攷", 900, _TT, 0, None, 50), ("一", 860, _TT, 2, (150, 180), 30)]
    upper += _cols("上", 820, 3, 8)
    lower = [("山崎誠", 900, "本文", 1, (900, 1100), 30)] + _cols("下", 820, 11, 8)
    md = _md_modes(tmp_path, [_typed_two_tiers(upper, lower)])["remove"]["markdown"]
    paras = md.strip().split("\n\n")
    assert paras[:3] == ["# 本邦旧伝注千字文攷", "山崎誠", "# 一"], paras[:4]
    assert md.index("上7") < md.index("下0")


def test_mdclean_engine_long_or_sentence_title_and_table_cells(tmp_path):
    """タイトル本文이라도 40자를 넘거나 문장부호로 끝나면 제목이 아니다(표 덩어리가 638자 제목이
    됐다). 表組 줄은 인용 블록(줄바꿈 유지)이고, 위 칸·아래 칸이 있는 표는 칸마다 오른쪽 열부터
    읽는다 — 엔진 차례는 두 칸 열을 섞었다(right_page 8쪽 비교표)."""
    upper = [("表題" * 25, 900, _TT, 0, None, 30), ("C蓋此身髪四大五常。", 860, _TT, 1, None, 30)]
    upper += _cols("上", 820, 2, 8)
    lower = []
    for k in range(3):
        lower.append((f"表上{k}の欄", 900 - 40 * k, "表組", 20 + 2 * k, (760, 990), 30))
        lower.append((f"表下{k}の欄", 900 - 40 * k, "表組", 21 + 2 * k, (1010, 1260), 30))
    lower += _cols("下", 760, 30, 6)
    out = _md_modes(tmp_path, [_typed_two_tiers(upper, lower)])["remove"]
    md = out["markdown"]
    assert out["report"]["headings"] == [], out["report"]["headings"]
    quoted = [ln[2:].strip() for ln in md.splitlines() if ln.startswith("> ")]
    want = [f"表上{k}の欄" for k in range(3)] + [f"表下{k}の欄" for k in range(3)]
    assert quoted == want, quoted


def test_mdclean_inline_note_branches_read_right_first_on_vertical_pages(tmp_path):
    """할주(割注) 두 갈래는 본문 줄 끝에 〔…〕로 붙고, 세로쓰기는 오른쪽 갈래가 먼저다 — 엔진
    차례는 「戌」을 「壬」보다 먼저 내어 〔戌 壬〕가 됐다(right_page 2쪽 「建仁二年〔壬戌〕」)."""
    upper = [("本云建仁二年", 900, "本文", 0, (150, 330), 30),
             ("壬", 915, "割注", 2, (335, 365), 15), ("戌", 900, "割注", 1, (335, 365), 15)]
    upper += _cols("上", 860, 3, 8)
    lower = _cols("下", 860, 20, 8)
    md = _md_modes(tmp_path, [_typed_two_tiers(upper, lower)])["remove"]["markdown"]
    assert "本云建仁二年〔壬 戌〕" in md, md


def test_mdclean_vertical_typed_tier_reads_right_column_first(tmp_path):
    """같은 단 안의 차례는 좌표(오른쪽 열부터)다 — 엔진은 아래 단 오른쪽 끝 본문
    「そ以下の通り。」를 왼쪽 본문 뒤로 보내 위 단 끝 「…比較してみると凡」과 떨어졌다
    (right_page 8쪽). 단끼리 오가는 차례는 엔진 것을 그대로 쓴다."""
    upper = _cols("上", 900, 0, 7) + [(f"比較してみると凡{_TB}", 620, "本文", 7, None, 30)]
    lower = [("そ以下の通り。", 900, "本文", 30, (760, 900), 30)] + _cols("下", 860, 20, 7)
    md = _md_modes(tmp_path, [_typed_two_tiers(upper, lower)])["remove"]["markdown"]
    assert f"比較してみると凡{_TB}そ以下の通り。" in md, md


def test_mdclean_typed_narrow_tier_endnotes_and_ocr_bracket_heads_join(tmp_path):
    """미주 구역: 아래 단이 위 단보다 좁아도 꽉 찬 줄은 꽉 찬 줄이다(문서 단 폭으로 재면 미주가
    줄마다 끊겼다 — right_page 10쪽). 번호 머리를 OCR이 「〔6)」로 읽어도, 가타카나 「(イ)」여도
    내어쓴 둘째 줄은 그 항목의 이어짐이다."""
    body = _cols("上", 900, 0, 3)
    body += [("次の如く例示する。", 780, "本文", 3, (150, 400), 30),
             ("(イ)唐書房玄齢善始以終大宗十漸不克", 740, "本文", 4, None, 30),
             ("終。則未為尽善也。", 700, "本文", 5, (180, 400), 30),
             ("(ロ)唐書曰。弁以鹿皮為之。", 660, "本文", 6, (150, 500), 30),
             ("註", 620, _TT, 7, (150, 175), 30)]
    heads = ["(1)", "〔2)", "(3)", "(4)"]
    notes = []
    for k, head in enumerate(heads):
        x = 900 - 80 * k
        notes.append((f"{head}第一行の注が端まで達す", x, "本文", 10 + 2 * k, (760, 1150), 30))
        notes.append((f"{head}の続きの行。", x - 40, "本文", 11 + 2 * k, (790, 1000), 30))
    p1 = _typed_two_tiers(body, notes, no=2)
    p0 = _typed_two_tiers(_cols("P1上", 900, 0, 8), _cols("P1下", 900, 10, 8), no=1)
    md = _md_modes(tmp_path, [p0, p1])["remove"]["markdown"]
    for head in heads:
        assert f"{head}第一行の注が端まで達す{head}の続きの行。" in md, md
    assert "(イ)唐書房玄齢善始以終大宗十漸不克終。則未為尽善也。" in md, md

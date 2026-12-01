"""웹 판 묶음(zip) 들이기 — 웹 판 「로컬 앱으로 이어 작업 (zip)」을 로컬 앱이 새 문헌으로 연다.

왜: 웹 판에 단추와 형식 문서만 있고 로컬 앱에 들이는 코드가 없었다(2026-12-01 사용자 지적).
묶음은 웹 판의 내보내기 코드(web/js/local-export.js buildExport)를 node 로 돌려 만든다 —
손으로 짠 가짜 묶음이면 두 판이 어긋나도 시험이 모른다.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
LOCAL_EXPORT = (ROOT / "web" / "js" / "local-export.js").as_uri()

# 웹 판 좌표계(그린 크기 400×600) 안 세로 줄 상자와 그 안 글자 넷의 위아래
LINE_A = [300, 40, 340, 360]  # 웹 판이 글자 상자를 정한 줄
LINE_B = [200, 40, 240, 360]  # 옛 결과처럼 글자 상자가 없는 줄 — 들일 때 먹 분포로 채운다
BLOBS = [(50, 110), (130, 180), (210, 300), (320, 345)]
WEB_CB = [[300, 40, 340, 120], [300, 120, 340, 200], [300, 200, 340, 280], [300, 280, 340, 360]]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.setenv("HOME", str(fake_home))

    from app._state import get_library_path, set_library_path
    from app.server import app

    saved = get_library_path()
    set_library_path(None)
    try:
        with TestClient(app) as c:
            c.post("/api/library/quick-start")
            yield c
    finally:
        set_library_path(str(saved) if saved else None)


def _pdf_bytes() -> bytes:
    """두 쪽 PDF(200×300pt). 2쪽에 LINE_B 자리의 글자 덩어리 넷(웹 판 좌표 = pt × 2)."""
    doc = fitz.open()
    doc.new_page(width=200, height=300)
    page = doc.new_page(width=200, height=300)
    for a, b in BLOBS:
        page.draw_rect(fitz.Rect(102.5, a / 2, 117.5, b / 2), color=(0, 0, 0), fill=(0, 0, 0))
    data = doc.tobytes()
    doc.close()
    return data


def _png_bytes() -> bytes:
    """가로 줄 그림 300×200 — 글자 셋(가운데가 넓다)."""
    im = Image.new("RGB", (300, 200), "white")
    d = ImageDraw.Draw(im)
    for a, b in [(20, 60), (80, 190), (210, 260)]:
        d.rectangle([a, 85, b - 1, 114], fill=(20, 20, 20))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _build(tmp_path, items) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    drv = tmp_path / "export.mjs"
    drv.write_text(
        f'const X = await import("{LOCAL_EXPORT}");\n'
        f"const items = {json.dumps(items, ensure_ascii=False)};\n"
        "for (const it of items) if (it.file) it.file = { fake: true };\n"
        'const r = X.buildExport(items, { created: "2026-12-01T00:00:00Z" });\n'
        "const files = r.files.map((f) => (f.need ? { name: f.name, need: f.need.kind } "
        ": { name: f.name, text: f.text }));\n"
        "console.log(JSON.stringify({ manifest: r.manifest, files }));\n",
        encoding="utf-8",
    )
    r = subprocess.run(
        [node, str(drv)], capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def _zip(out, blobs=None, tamper=None, extra=None) -> bytes:
    """buildExport 결과 + 그림·PDF 바이트 → zip.
    sha256 은 실제 바이트로(웹 판 withHashes 와 같다)."""
    blobs = blobs or {"pdf": _pdf_bytes(), "image": _png_bytes()}
    man = out["manifest"]
    data = {}
    for f in out["files"]:
        data[f["name"]] = blobs[f["need"]] if "need" in f else f["text"].encode("utf-8")
    sha = {k: hashlib.sha256(v).hexdigest() for k, v in data.items()}
    for p in man["parts"]:
        p["sha256"] = sha.get(p["source"]) if p["source"] else None
    for p in man["pages"]:
        p["image_sha256"] = sha.get(p["image"]) if p["image"] else None
    if tamper:
        tamper(man, data)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(man, ensure_ascii=False))
        for k, v in data.items():
            zf.writestr(k, v)
        for k, v in (extra or {}).items():
            zf.writestr(k, v)
    return buf.getvalue()


ITEMS = [
    {  # PDF 2쪽째 — 세로 두 줄, 교정·번역 있음. 첫 줄은 웹 판이 글자 상자를 정했고 둘째 줄은 없다
        "name": "책.pdf", "kind": "pdf", "fileKey": "k1", "page": 2, "pageCount": 2, "file": True,
        "imgW": 400, "imgH": 600, "status": "done", "proofed": True,
        "engine": {"id": "koten", "name": "NDL古典籍OCR-Lite 1.4.3", "version": "1.4.3"},
        "lines": [
            {"text": "天地玄黃", "bbox": LINE_A, "conf": [0.9, 0.8, 0.7, 0.6],
             "cb": WEB_CB, "cbm": "ink"},
            {"text": "宇宙洪荒", "bbox": LINE_B, "conf": [0.9, 0.9, 0.9, 0.9]},
        ],
        "text": "天地玄黃\n宇宙洪荒。",
        "translation": "하늘은 검고 땅은 누렇다", "trMeta": "Claude · m", "trSource": "다른 원문",
    },
    {  # 사진 한 장 — 가로 줄, 글자 상자 없음
        "name": "사진.png", "kind": "image", "ext": "png", "file": True,
        "imgW": 300, "imgH": 200, "status": "done", "engine": {"id": "hangul", "version": "v5"},
        "lines": [{"text": "가나다", "bbox": [10, 80, 290, 120]}],
        "text": "가나다",
    },
    {  # 원본 파일이 이 창에 없는 다른 PDF — 권을 만들 수 없다
        "name": "없는.pdf", "kind": "pdf", "fileKey": "k2", "page": 1, "pageCount": 1,
        "status": "done", "lines": [{"text": "無", "bbox": [1, 1, 5, 5]}], "text": "無",
    },
]


def _post(client, data: bytes, name="책_web.zip"):
    return client.post(
        "/api/documents/import-web-bundle",
        files=[("file", (name, data, "application/zip"))],
    )


def test_import_web_bundle_end_to_end(client, tmp_path):
    """웹 판 묶음 → 새 문헌: 권 둘(PDF·사진), L2 글자 상자(웹 판 것은 그대로, 빈 줄은 먹 분포),
    L3, L4 고친 글, 번역은 비고. 원본 PDF 가 없는 권은 들이지 않고 알린다."""
    from app._state import get_library_path

    r = _post(client, _zip(_build(tmp_path, ITEMS)))
    assert r.status_code == 200, r.text
    j = r.json()
    assert [p["page_count"] for p in j["parts"]] == [2, 1]
    assert j["imported"] == {"pages": 2, "ocr": 2, "layout": 2, "text": 1, "notes": 1}
    assert any("없는" in w and "들이지 않았" in w for w in j["warnings"]), j["warnings"]
    doc = Path(get_library_path()) / "documents" / j["document_id"]

    l2 = json.loads((doc / "L2_ocr" / "vol1_page_002.json").read_text(encoding="utf-8"))
    a, b = l2["ocr_results"][0]["lines"]
    assert [c["bbox"] for c in a["characters"]] == WEB_CB  # 웹 판이 정한 상자는 그대로
    assert [c["confidence"] for c in b["characters"]] == [0.9] * 4  # 확신도는 이어받는다
    tops = [c["bbox"][1] for c in b["characters"]] + [b["characters"][-1]["bbox"][3]]
    for k in range(1, 4):  # 빈 줄은 이 PC 의 쪽 그림 먹 분포로 — 자름이 글자 사이 틈에 있다
        assert BLOBS[k - 1][1] - 2 <= tops[k] <= BLOBS[k][0] + 2, tops
    assert l2["image_width"] == 400 and l2["part_id"] == "vol1"
    assert l2["ocr_config"]["char_boxes"]["ink"] == 2  # 웹 판 ink 1 + 들일 때 ink 1
    assert l2["ocr_config"]["char_boxes"]["line_only"] == 0

    img_l2 = json.loads((doc / "L2_ocr" / "vol2_page_001.json").read_text(encoding="utf-8"))
    chars = img_l2["ocr_results"][0]["lines"][0]["characters"]
    assert [c["char"] for c in chars] == ["가", "나", "다"] and all(c["bbox"] for c in chars)
    assert 60 <= chars[1]["bbox"][0] <= 80 and 190 <= chars[2]["bbox"][0] <= 210, chars

    assert (doc / "L3_layout" / "vol1_page_002.json").exists()
    assert (doc / "L4_text" / "pages" / "vol1_page_002.txt").read_text(encoding="utf-8") == (
        "天地玄黃\n宇宙洪荒。"
    )
    lib = Path(get_library_path())
    notes = json.loads(
        (lib / "interpretations" / j["interpretation_id"] / "_notes" / "vol1" / "page_002.json")
        .read_text(encoding="utf-8")
    )
    text = notes["entries"][0]["text"]
    assert text.startswith("[웹 판 번역 · Claude · m]") and "다시 확인" in text
    assert text.endswith("하늘은 검고 땅은 누렇다")
    # 사진 권 PDF 의 쪽 크기가 사진과 같은 비율이다(좌표계가 맞는다)
    pdf = next((doc / "L1_source").glob("*_vol2.pdf"))
    with fitz.open(pdf) as d:
        assert (d[0].rect.width, d[0].rect.height) == (300, 200)


def test_import_rejects_damaged_or_foreign_bundles(client, tmp_path):
    """손상(SHA-256 불일치)·모르는 판·폴더를 벗어나는 이름·zip 아님은 거부하고
    문헌을 만들지 않는다."""
    from app._state import get_library_path

    out = _build(tmp_path, ITEMS[:1])
    docs = Path(get_library_path()) / "documents"
    before = sorted(p.name for p in docs.iterdir()) if docs.exists() else []

    def bad_hash(man, data):
        man["parts"][0]["sha256"] = "0" * 64

    def bad_version(man, data):
        man["format_version"] = 99

    cases = [
        (_zip(out, tamper=bad_hash), "SHA-256"),
        (_zip(out, tamper=bad_version), "판"),
        (_zip(out, extra={"../evil.txt": b"x"}), "안전하지 않"),
        (b"not a zip", "zip"),
    ]
    for data, word in cases:
        r = _post(client, data)
        assert r.status_code == 400, r.text
        assert word in r.json()["error"], r.json()
    after = sorted(p.name for p in docs.iterdir()) if docs.exists() else []
    assert after == before

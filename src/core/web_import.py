"""웹 판 묶음(zip) 들이기 — 웹 판 「로컬 앱으로 이어 작업 (zip)」이 만든 파일을 새 문헌으로 연다.

형식 정본: `web/data/export-format.md`(`ctb-web-export` 1판). 만드는 쪽: `web/js/local-export.js`.

무엇을 어디로(새 저장 형식을 만들지 않고 이미 있는 층에 둔다):
  - PDF 권      → L1_source 의 PDF 그대로(권 하나씩)
  - 이미지 권   → 쪽 그림을 차례대로 PDF 한 권으로 묶는다(「파일로 새 문헌」과 같은 방식)
  - ocr/*.json  → L2(인식기 원문·줄 상자·글자 상자). 글자 상자가 빈 줄은 이 PC의 쪽 그림
                  먹 분포로 채운다(ocr/char_boxes.py — 《가능한 한 글자 단위》). 좌표계는 웹 판
                  그림 크기(image_width)째로 둔다 — 로컬 앱은 L2 의 image_width 로
                  배율을 맞춘다(D-087).
  - layout/*.json → L3
  - text/*.txt  → L4 확정본(사람이 고친 글). 교정하지 않은 쪽은 L2 만 둔다
  - translation/*.txt → 해석 저장소 쪽 「비고」. 로컬 앱의 번역(L6)은 편성 단위에 묶이고 편성
                  경계는 사람이 정하는 자리라(판정자가 없는 작업은 제안만), 들이기가 경계를 만들지
                  않는다. 비고는 《아직 어느 층으로 갈지 정하지 않은 내용》을 두는 기존 자리다.

망가진 묶음을 조용히 들이지 않는다: 모르는 형식·판, 경로를 벗어나는 이름, SHA-256 불일치,
PDF 가 아닌 PDF 는 거부한다. 쪽 하나의 L2·L3 가 스키마에 맞지 않으면 그 쪽만 건너뛰고 보고한다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from core.document import save_page_layout, save_page_text, write_json_atomic
from core.safe_path import check_part_id as _safe_part

logger = logging.getLogger(__name__)

FORMAT = "ctb-web-export"
SUPPORTED_VERSIONS = {1}
MAX_ENTRIES = 20000
MAX_TOTAL_BYTES = 8 * 1024**3  # 풀었을 때 합계 — 웹 판 묶음은 PDF·그림이 대부분이다
MAX_JSON_BYTES = 64 * 1024**2

_SCHEMAS = Path(__file__).resolve().parent.parent.parent / "schemas" / "source_repo"


class WebBundleError(ValueError):
    """묶음을 들일 수 없을 때. 메시지는 한국어로 원인과 해결을 담는다."""


def _safe_member(name: str) -> bool:
    """zip 안 이름이 묶음 폴더를 벗어나지 않는가(절대 경로·드라이브·..·역슬래시 거부)."""
    if not name or name.startswith("/") or "\\" in name or ":" in name:
        return False
    parts = PurePosixPath(name).parts
    return bool(parts) and all(p not in ("", ".", "..") for p in parts)


def _validator(name: str):
    import jsonschema

    schema = json.loads((_SCHEMAS / name).read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema)


class Bundle:
    """열린 묶음 하나. `with Bundle(path) as b:` 로 쓴다."""

    def __init__(self, zip_path: str | Path):
        try:
            self.zf = zipfile.ZipFile(zip_path)
        except zipfile.BadZipFile as e:
            raise WebBundleError(
                f"zip 파일이 아니거나 손상되었습니다: {e}\n"
                "→ 웹 판에서 「로컬 앱으로 이어 작업 (zip)」으로 다시 내보내세요."
            ) from e
        try:
            self._check_entries()
            self.manifest = self._read_manifest()
        except Exception:
            self.zf.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.zf.close()

    def _check_entries(self) -> None:
        infos = self.zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise WebBundleError(f"묶음 안 파일이 너무 많습니다({len(infos)}개 > {MAX_ENTRIES}).")
        total = 0
        for info in infos:
            if not _safe_member(info.filename):
                raise WebBundleError(
                    f"묶음 안 파일 이름이 안전하지 않습니다: {info.filename!r}\n"
                    "→ 웹 판이 만든 zip만 들일 수 있습니다."
                )
            total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise WebBundleError(
                f"묶음을 풀면 {total / 1024**3:.1f}GB로 너무 큽니다("
                f"한도 {MAX_TOTAL_BYTES // 1024**3}GB)."
            )
        self.names = {i.filename for i in infos}

    def _read_manifest(self) -> dict:
        if "manifest.json" not in self.names:
            raise WebBundleError(
                "manifest.json이 없습니다 — 웹 판 「로컬 앱으로 이어 작업 ("
                "zip)」이 만든 묶음이 아닙니다."
            )
        m = json.loads(self.read("manifest.json").decode("utf-8"))
        if not isinstance(m, dict) or m.get("format") != FORMAT:
            raise WebBundleError(
                f"모르는 묶음 형식입니다: {m.get('format') if isinstance(m, dict) else m!r}"
            )
        if m.get("format_version") not in SUPPORTED_VERSIONS:
            raise WebBundleError(
                f"이 로컬 앱이 모르는 묶음 판입니다(format_version={m.get('format_version')}).\n"
                "→ 로컬 앱을 새 판으로 올리세요."
            )
        if not isinstance(m.get("parts"), list) or not isinstance(m.get("pages"), list):
            raise WebBundleError("manifest.json에 parts·pages 목록이 없습니다.")
        return m

    def has(self, name) -> bool:
        return bool(name) and name in self.names

    def read(self, name: str, sha256: str | None = None, limit: int | None = None) -> bytes:
        """이름의 바이트. sha256 이 있으면 맞춰 보고 다르면 거부한다."""
        if name not in self.names:
            raise WebBundleError(f"묶음에 {name}이(가) 없습니다.")
        if limit is not None and self.zf.getinfo(name).file_size > limit:
            raise WebBundleError(f"{name}이(가) 너무 큽니다.")
        data = self.zf.read(name)
        if sha256 and hashlib.sha256(data).hexdigest() != sha256.lower():
            raise WebBundleError(
                f"{name}의 SHA-256이 manifest와 다릅니다 — 묶음이 손상됐습니다.\n"
                "→ 웹 판에서 다시 내보내세요."
            )
        return data

    def read_json(self, name: str) -> dict:
        return json.loads(self.read(name, limit=MAX_JSON_BYTES).decode("utf-8"))


def _blank_png(w: int, h: int) -> bytes:
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (max(1, int(w)), max(1, int(h))), "white").save(buf, format="PNG")
    return buf.getvalue()


def prepare_parts(bundle: Bundle, tmp_dir: Path) -> tuple[list[dict], list[str]]:
    """권마다 L1 에 넣을 PDF 를 임시 폴더에 만든다.

    출력: ([{web_part_id, label, path, page_count, pages}], 경고 목록).
          pages 는 그 권의 manifest 쪽(쪽 번호 차례).
    PDF 가 묶음에 없는 PDF 권은 들이지 않고 경고한다(글·상자만으로는 문헌 그림이 없다).
    """
    import fitz

    tmp_dir = Path(tmp_dir)
    prepared: list[dict] = []
    warnings: list[str] = []
    pages_all = bundle.manifest["pages"]
    for i, part in enumerate(bundle.manifest["parts"], start=1):
        pid = part.get("part_id")
        pages = sorted(
            (p for p in pages_all if p.get("part_id") == pid), key=lambda p: int(p["page_number"])
        )
        if not pages:
            continue
        if part.get("kind") == "pdf":
            src = part.get("source")
            if not bundle.has(src):
                warnings.append(
                    f"{part.get('name') or pid}: 원본 PDF가 묶음에 없어 "
                    f"이 권({len(pages)}쪽)은 들이지 않았습니다 — "
                    ""
                    "웹 판에서 그 PDF를 다시 올린 뒤 내보내면 함께 들어갑니다."
                )
                continue
            data = bundle.read(src, part.get("sha256"))
            if not data.startswith(b"%PDF"):
                raise WebBundleError(f"{src}이(가) PDF가 아닙니다(첫 바이트 {data[:8]!r}).")
            path = tmp_dir / f"web_part{i}.pdf"
            path.write_bytes(data)
            with fitz.open(path) as pdf:
                page_count = pdf.page_count
            bad = [p["page_number"] for p in pages if int(p["page_number"]) > page_count]
            if bad:
                raise WebBundleError(
                    f"{src}은(는) {page_count}쪽인데 manifest가 {bad}쪽을 가리킵니다."
                )
            # 권 이름(표시용). 파일 이름이 아니다 — 원본 이름이 없으면 웹 판 권 id 를 그대로
            label = Path(part.get("name") or "").stem or str(pid)
        else:
            # 이미지 권 — 쪽 번호 1..n 차례대로 한 권의 PDF 로.
            # 그림이 빠진 쪽은 빈 쪽으로 자리를 지킨다
            # (빼면 뒤쪽 번호가 밀려 L2·L3 가 엉뚱한 그림에 붙는다)
            path = tmp_dir / f"web_part{i}.pdf"
            pdf_doc = fitz.open()
            try:
                for n_expect, p in enumerate(pages, start=1):
                    if int(p["page_number"]) != n_expect:
                        raise WebBundleError(
                            f"이미지 권 {pid}의 쪽 번호가 1부터 이어지지 않습니다("
                            f"{p['page_number']})."
                        )
                    if bundle.has(p.get("image")):
                        img = bundle.read(p["image"], p.get("image_sha256"))
                    else:
                        img = _blank_png(
                            p.get("image_width") or 1000, p.get("image_height") or 1400
                        )
                        warnings.append(
                            f"{p.get('name') or pid} {n_expect}쪽: "
                            "그림이 묶음에 없어 빈 쪽으로 넣었습니다("
                            "글·상자는 들였습니다)."
                        )
                    pix = fitz.Pixmap(img)
                    if pix.colorspace and pix.colorspace.n >= 4:
                        pix = fitz.Pixmap(fitz.csRGB, pix)
                    page = pdf_doc.new_page(width=pix.width, height=pix.height)
                    page.insert_image(page.rect, pixmap=pix)
                pdf_doc.save(str(path))
            finally:
                pdf_doc.close()
            page_count = len(pages)
            label = Path(pages[0].get("name") or "이미지").stem if len(pages) == 1 else "이미지"
        prepared.append(
            {
                "web_part_id": pid,
                "label": label,
                "path": path,
                "page_count": page_count,
                "pages": pages,
            }
        )
    return prepared, warnings


def _scaled_page_image(doc_path: Path, part_id: str, page: int, w, h):
    """이 PC 에서 그린 쪽 그림을 웹 판 좌표계 크기(w×h)로 맞춘다.

    못 그리거나 좌표계 크기를 모르면 None.

    크기 기록이 없는 옛 결과는 좌표계를 알 수 없으니 그림으로 재지 않는다(균등 분할로 내려간다) —
    엉뚱한 배율의 그림에서 먹을 재면 균등 분할보다 나쁘다.
    """
    if not (w and h):
        return None
    try:
        from ocr.image_utils import load_page_image_from_pdf

        img = load_page_image_from_pdf(
            str(doc_path.parent.parent), doc_path.name, page, part_id=part_id
        )
    except Exception as e:  # noqa: BLE001 — 그림이 없으면 균등 분할로 내려간다
        logger.warning(f"쪽 그림을 그리지 못했습니다({part_id} {page}쪽): {e}")
        return None
    if img is None:
        return None
    if img.size != (int(w), int(h)):
        img = img.resize((int(w), int(h)))
    return img


def _merge_char_box_counts(cfg: dict | None, filled: dict) -> dict:
    """웹 판이 적은 방법별 줄 수에, 이번에 채운 줄을 옮겨 적는다("
    "웹이 줄 단위로 둔 줄 → ink/even)."""
    from ocr.char_boxes import METHODS

    web = dict((cfg or {}).get("char_boxes") or {})
    moved = filled.get("ink", 0) + filled.get("even", 0)
    if web:
        out = {m: int(web.get(m, 0)) for m in METHODS}
        out["ink"] += filled.get("ink", 0)
        out["even"] += filled.get("even", 0)
        out["line_only"] = max(0, out["line_only"] - moved)
        return out
    # 옛 묶음(방법 기록 없음) — 이번 채움이 전부다. 묶음에 이미 상자가 있던 줄은 engine 으로 센다
    return {k: int(v) for k, v in filled.items()}


def write_pages(
    bundle: Bundle, prepared: list[dict], part_map: dict, doc_path: Path, interp_path: Path | None
) -> dict:
    """쪽마다 L2·L3·L4·비고를 쓴다. 출력: 들인 수와 경고."""
    from ocr.char_boxes import fill_char_boxes

    doc_path = Path(doc_path)
    l2v = _validator("ocr_page.schema.json")
    l3v = _validator("layout_page.schema.json")
    rep = {
        "pages": 0,
        "ocr": 0,
        "layout": 0,
        "text": 0,
        "notes": 0,
        "char_boxes": {},
        "warnings": [],
    }
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for prep in prepared:
        local = part_map[prep["web_part_id"]]
        for pg in prep["pages"]:
            n = int(pg["page_number"])
            rep["pages"] += 1
            where = f"{prep['label']} {n}쪽"
            if bundle.has(pg.get("ocr")):
                data = bundle.read_json(pg["ocr"])
                errs = [e.message for e in l2v.iter_errors(data)]
                if errs:
                    rep["warnings"].append(
                        f"{where}: OCR 결과가 형식에 맞지 않아 넣지 않았습니다 — {errs[0]}"
                    )
                else:
                    data["part_id"] = local
                    data["page_number"] = n
                    img = _scaled_page_image(
                        doc_path, local, n, data.get("image_width"), data.get("image_height")
                    )
                    filled = fill_char_boxes(data.get("ocr_results") or [], img)
                    data["ocr_config"] = {
                        **(data.get("ocr_config") or {}),
                        "char_boxes": _merge_char_box_counts(data.get("ocr_config"), filled),
                    }
                    for k, v in data["ocr_config"]["char_boxes"].items():
                        rep["char_boxes"][k] = rep["char_boxes"].get(k, 0) + v
                    l2 = doc_path / "L2_ocr" / f"{_safe_part(local)}_page_{n:03d}.json"
                    l2.parent.mkdir(parents=True, exist_ok=True)
                    write_json_atomic(l2, data)
                    rep["ocr"] += 1
            if bundle.has(pg.get("layout")):
                lay = bundle.read_json(pg["layout"])
                errs = [e.message for e in l3v.iter_errors(lay)]
                if errs:
                    rep["warnings"].append(
                        f"{where}: 레이아웃이 형식에 맞지 않아 넣지 않았습니다 — {errs[0]}"
                    )
                else:
                    lay["part_id"] = local
                    lay["page_number"] = n
                    save_page_layout(doc_path, local, n, lay)
                    rep["layout"] += 1
            if bundle.has(pg.get("corrected_text")):
                text = bundle.read(pg["corrected_text"], limit=MAX_JSON_BYTES).decode("utf-8")
                save_page_text(doc_path, local, n, text)
                rep["text"] += 1
            if bundle.has(pg.get("translation")) and interp_path is not None:
                from core.interpretation import get_page_notes, save_page_notes

                tr = bundle.read(pg["translation"], limit=MAX_JSON_BYTES).decode("utf-8")
                head = "[웹 판 번역"
                if pg.get("translation_meta"):
                    head += f" · {pg['translation_meta']}"
                head += "]"
                if pg.get("translation_stale"):
                    head += " (번역한 뒤 원문을 고쳤습니다 — 다시 확인하세요)"
                entries = get_page_notes(interp_path, local, n)["entries"]
                entries.append({"text": f"{head}\n{tr}", "created_at": now, "updated_at": now})
                save_page_notes(interp_path, local, n, entries)
                rep["notes"] += 1
    return rep

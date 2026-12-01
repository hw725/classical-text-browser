/**
 * 「로컬 앱으로 이어 작업」 zip의 내용 — DOM을 모른다(node 시험에서 그대로 돈다).
 *
 * 왜 이 꼴인가: 로컬 앱(고전서지 통합 브라우저)의 원본 저장소가 쪽마다 두는 L2(ocr_page)·L3(layout_page)
 * 스키마를 그대로 따른다 — 들이는 쪽이 새 형식을 배우지 않고 schemas/source_repo/의 검증기로 바로 확인할 수 있게.
 * 웹에만 있는 것(사람이 고친 글·번역·엔진 판·사진 방향)은 manifest.json과 text/·translation/에 둔다.
 * 형식 설명과 예: web/data/export-format.md
 *
 * 그림·PDF 바이트는 여기서 만들지 않는다(브라우저 일이다). files에 { name, need } 자리만 두고 app.js가 채운다.
 */

import { isVerticalPage } from "./proof.js";

export const FORMAT = "ctb-web-export";
export const FORMAT_VERSION = 1;

/** 웹 엔진 id → ocr_page.ocr_engine 값. 로컬 앱의 엔진 이름과 섞이지 않게 「-web」을 붙인다(같은 모델이라도 실행기가 다르다) */
const ENGINE_IDS = { ndlocr: "ndlocr-lite-web", koten: "ndlkotenocr-lite-web", hangul: "paddleocr-korean-web" };
const ENGINE_LANG = { ndlocr: "japanese", koten: "classical_japanese_chinese", hangul: "korean" };

const pad = (n, w) => String(n).padStart(w, "0");

/** 줄 상자들의 합집합. 없으면 null */
export function unionBox(lines) {
  const boxes = (lines || []).map((l) => l.bbox).filter(Boolean);
  if (!boxes.length) return null;
  return [
    Math.min(...boxes.map((b) => b[0])),
    Math.min(...boxes.map((b) => b[1])),
    Math.max(...boxes.map((b) => b[2])),
    Math.max(...boxes.map((b) => b[3])),
  ];
}

/** 엔진 이름@판(예 ndlkotenocr-lite-web@1.4.3). LLM은 llm:<회사>/<모델> */
function engineId(eng) {
  if (!eng) return null;
  if (eng.id === "llm") return `llm:${eng.provider || "unknown"}/${eng.model || "unknown"}`;
  const base = ENGINE_IDS[eng.id] || eng.id;
  return eng.version ? `${base}@${eng.version}` : base;
}

// 앞 글자에 붙어 한 글자를 이루는 코드포인트 — 이체자 선택자(IVS VS17~256, VS1~16)와 결합 부호(Mn·Mc·Me)
const JOINS_PREVIOUS = /[\u{E0100}-\u{E01EF}︀-️\p{M}]/u;

/**
 * 글자별 기록(characters). 스키마의 char는 한 코드포인트(maxLength 1)라, 두 코드포인트로 된 글자
 * (이체자 선택자·결합 문자)가 있는 줄은 글자를 나눌 수 없어 null로 둔다 — 글은 text에 그대로 있다.
 * 글자 상자(boxes, engine/charbox.js)와 확신도(conf) 가운데 글자 수와 맞는 것만 싣는다. 둘 다 없으면 null.
 */
export function lineCharacters(text, conf, boxes) {
  const chars = Array.from(text || "");
  if (!chars.length || chars.some((c) => JOINS_PREVIOUS.test(c))) return null;
  const okConf = Array.isArray(conf) && conf.length === chars.length;
  const okBox = Array.isArray(boxes) && boxes.length === chars.length;
  if (!okConf && !okBox) return null;
  return chars.map((c, i) => ({
    char: c,
    bbox: okBox ? boxes[i] : null,
    confidence: okConf ? Math.min(1, Math.max(0, conf[i])) : null,
  }));
}

/** 쪽의 글자 상자 방법별 줄 수 — ocr_config.char_boxes. 로컬 앱이 《짐작한 자리》와 《본 자리》를 가릴 수 있게 */
export function charBoxSummary(lines) {
  const out = { ctc: 0, ink: 0, even: 0, line_only: 0 };
  for (const l of lines || []) {
    if (l.cbm && out[l.cbm] !== undefined) out[l.cbm]++;
    else out.line_only++;
  }
  return out;
}

/** 쪽 하나의 L2 ocr_page. 글은 인식기가 읽은 그대로(lines[i].text) — 사람이 고친 글은 text/에 따로 둔다 */
export function ocrPageJson(it, partId, pageNumber) {
  const blockId = `p${pad(pageNumber, 2)}_b01`;
  const vertical = isVerticalPage(it.lines);
  const id = engineId(it.engine);
  const out = { part_id: partId, page_number: pageNumber };
  if (it.imgW && it.imgH) {
    out.image_width = it.imgW;
    out.image_height = it.imgH;
  }
  out.rotation = 0;
  out.ocr_engine = id;
  out.ocr_config = {
    engine: id,
    language: (it.engine && ENGINE_LANG[it.engine.id]) || null,
    direction: vertical ? "vertical_rtl" : "horizontal_ltr",
    // 글자 상자를 어떻게 정했는지 줄 수로(ctc: 인식기가 본 자리, ink: 먹 분포, even: 균등 분할, line_only: 줄 단위만)
    char_boxes: charBoxSummary(it.lines),
  };
  out.ocr_results = [
    {
      layout_block_id: blockId,
      // 글은 인식기가 낸 그대로 — 어떤 정규화(NFC 등)도 하지 않는다
      lines: (it.lines || []).map((l) => ({
        text: l.text || "",
        bbox: l.bbox || null,
        // 글자마다 상자(engine/charbox.js — CTC 자리 > 먹 분포 > 균등 분할)와 확신도(엔진 판독)
        characters: lineCharacters(l.text, l.conf, l.cb),
      })),
    },
  ];
  return out;
}

/** 쪽 하나의 L3 layout_page. 웹 판은 레이아웃을 따로 나누지 않으므로 본문 블록 하나(줄 상자의 합집합)다 */
export function layoutPageJson(it, partId, pageNumber) {
  const box = unionBox(it.lines) || (it.imgW && it.imgH ? [0, 0, it.imgW, it.imgH] : null);
  if (!box) return null;
  const out = { part_id: partId, page_number: pageNumber };
  out.image_width = it.imgW || null;
  out.image_height = it.imgH || null;
  out.rotation = 0;
  out.analysis_method = "auto_detect";
  out.blocks = [
    {
      block_id: `p${pad(pageNumber, 2)}_b01`,
      block_type: "main_text",
      bbox: box,
      reading_order: 0,
      writing_direction: isVerticalPage(it.lines) ? "vertical_rtl" : "horizontal_ltr",
    },
  ];
  return out;
}

/** zip 안 이름에 쓸 수 있게 — 경로 구분자·제어 문자·Windows 금지 글자를 밑줄로 */
export function safeName(name) {
  const s = String(name || "file").replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_").trim();
  return s.replace(/^\.+/, "_") || "file";
}

/**
 * zip의 차림표. 입력: 다 읽은 쪽들(화면 순서), opts { created: ISO 문자열 }.
 * 출력: { manifest, files: [{ name, text } | { name, need: { kind: "image"|"pdf", item } }] }
 * - PDF 한 개 = 권(part) 하나. page_number = PDF의 원래 쪽 번호. 원본 PDF를 pdf/에 한 번 넣는다.
 * - 이미지들은 함께 권 하나. page_number = 넣은 차례(1부터). 그림은 images/에 쪽마다.
 */
export function buildExport(items, opts = {}) {
  const parts = [];
  const byKey = new Map();
  const files = [];
  const pages = [];
  items.forEach((it, idx) => {
    const isPdf = it.kind === "pdf";
    const key = isPdf ? `pdf:${it.fileKey || it.name}` : "images";
    let part = byKey.get(key);
    if (!part) {
      const partId = `vol${parts.length + 1}`;
      part = {
        part_id: partId,
        kind: isPdf ? "pdf" : "images",
        name: isPdf ? it.name : null,
        source: isPdf ? `pdf/${partId}_${safeName(it.name)}` : null,
        page_count: isPdf ? it.pageCount || null : 0,
        _n: 0,
        _hasFile: false,
      };
      parts.push(part);
      byKey.set(key, part);
    }
    const pageNumber = isPdf ? it.page : ++part._n;
    if (!isPdf) part.page_count = part._n;
    const stem = `${part.part_id}_p${pad(pageNumber, 4)}`;
    if (isPdf && it.file && !part._hasFile) {
      files.push({ name: part.source, need: { kind: "pdf", item: it } });
      part._hasFile = true;
    }
    let image = null;
    let imageOrig = null;
    const turned = !isPdf && (it.orient || 1) !== 1;
    if (!isPdf && it.file) {
      // 바로 선 그림은 원본 형식 그대로. 돌린 사진은 바로 세운 JPEG(줄 상자가 바로 선 좌표계에 있다)와
      // 원본 바이트를 함께 — 사진 원본은 연구 자료라, 다시 인코딩한 것만 남기면 되돌릴 수 없다
      image = `images/${stem}.${turned ? "jpg" : it.ext || "jpg"}`;
      files.push({ name: image, need: { kind: "image", item: it } });
      if (turned) {
        imageOrig = `images/orig/${stem}.${it.ext || "jpg"}`;
        files.push({ name: imageOrig, need: { kind: "image_orig", item: it } });
      }
    }
    const ocr = `ocr/${stem}.json`;
    files.push({ name: ocr, text: JSON.stringify(ocrPageJson(it, part.part_id, pageNumber), null, 2) });
    const lay = layoutPageJson(it, part.part_id, pageNumber);
    const layout = lay ? `layout/${stem}.json` : null;
    if (lay) files.push({ name: layout, text: JSON.stringify(lay, null, 2) });
    const textRows = String(it.text || "").split("\n");
    const rows = textRows.length;
    const mismatch = rows !== (it.lines || []).length;
    // 고친 글은 교정한 쪽만 둔다(인식 글은 L2에 있다). 로컬 앱 corrections의 corrected_text와 같은 이름
    const recognized = (it.lines || []).map((l) => l.text || "").join("\n");
    const corrected = it.proofed || (it.text || "") !== recognized ? `text/${stem}.txt` : null;
    if (corrected) files.push({ name: corrected, text: it.text || "" });
    const translation = it.translation ? `translation/${stem}.txt` : null;
    if (translation) files.push({ name: translation, text: it.translation });
    pages.push({
      order: idx + 1,
      part_id: part.part_id,
      page_number: pageNumber,
      name: it.name,
      image,
      image_sha256: null,
      image_original: imageOrig,
      image_original_sha256: null,
      image_width: it.imgW || null,
      image_height: it.imgH || null,
      rotation: 0,
      exif_orientation: turned ? it.orient : null,
      ocr,
      layout,
      corrected_text: corrected,
      proofed: !!it.proofed,
      // 줄 수가 같을 때만 줄마다 견줄 수 있다 — 다르면 null
      edited_lines: mismatch ? null : (it.lines || []).filter((l, i) => textRows[i] !== l.text).length,
      line_count_mismatch: mismatch,
      translation,
      translation_meta: it.translation ? it.trMeta || null : null,
      translation_stale: !!(it.translation && it.trSource && it.trSource !== it.text),
      engine: it.engine || null,
      missing_image: !it.file,
    });
  });
  const manifest = {
    format: FORMAT,
    format_version: FORMAT_VERSION,
    created: opts.created || new Date().toISOString(),
    app: "ctb-web",
    parts: parts.map(({ _n, _hasFile, ...p }) => ({ ...p, source: _hasFile ? p.source : null, sha256: null })),
    pages,
  };
  // manifest.json은 아직 files에 없다 — 그림·PDF의 sha256을 채운 뒤(withHashes) app.js가 맨 앞에 넣는다
  return { manifest, files };
}

/**
 * 그림·PDF의 sha256(16진)을 manifest에 채운다. 들이는 쪽이 zip 손상을 가린다.
 * 입력: buildExport의 manifest, { zip 안 이름: sha256 }. 출력: 새 manifest
 */
export function withHashes(manifest, hashes) {
  const h = (name) => (name && hashes[name]) || null;
  return {
    ...manifest,
    parts: manifest.parts.map((p) => ({ ...p, sha256: h(p.source) })),
    pages: manifest.pages.map((p) => ({ ...p, image_sha256: h(p.image), image_original_sha256: h(p.image_original) })),
  };
}

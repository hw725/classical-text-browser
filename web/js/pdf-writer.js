/**
 * 검색되는 PDF — 쪽 그림 위에 보이지 않는 글자 층을 얹는다. DOM을 모른다(node 시험에서 그대로 돈다).
 *
 * 쪽 그림은 원본 그대로 담는다(아래 makeSearchablePdf). 원본 PDF 쪽을 옮기는 일은 pdf-lib(vendor/pdf-lib)가 한다 —
 * 처음 판은 라이브러리 없이 JPEG로 다시 담아 화질을 잃었다(2026-12-01 고침).
 *
 * 글자 층의 방식(OCRmyPDF·Tesseract가 쓰는 것과 같은 꼴):
 * - 글꼴은 《모양 없는 글꼴》(GlyphLessFont)을 직접 만들어 넣는다. 글자 모양이 하나도 없는 TrueType이라
 *   몇 KB뿐이다. 글자는 그리기 방식 3(보이지 않음)으로 쓰므로 모양이 필요 없다.
 *   한자·한글 전체 글꼴(수 MB)을 넣지 않아도 복사·검색이 되는 까닭은 ToUnicode 표 — 글자 번호 → 유니코드 —
 *   가 있기 때문이다. 확장 한자(𠀀 같은 CJK 확장 B)도 이 표로 옮겨진다.
 * - 글자 번호(CID)는 문서에 나온 글자마다 1부터 매긴다(유니코드를 그대로 쓰면 BMP 밖 글자가 2바이트에 안 들어간다).
 * - 가로 줄은 그대로, 세로 줄은 글줄을 90° 돌려 위에서 아래로 쓴다(까닭은 아래 세로 갈래의 주석).
 *   줄 상자에 맞게 글자 크기와 늘림(텍스트 행렬)을 정해, 뽑아낸 글자가 그림의 그 줄 자리에 오게 한다 —
 *   검색 결과가 그림 위 제자리에 칠해진다.
 */

const enc = new TextEncoder();
const DPI = 300; // 그림 화소를 PDF 크기(pt)로 바꿀 때 본 해상도 — 스캔에서 흔한 값. 실제 쪽 크기를 몰라 고정한다

/** JPEG 머리(SOF)에서 크기와 색 성분 수를 읽는다. 출력: {width, height, components} | null */
export function jpegInfo(bytes) {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (b.length < 4 || b[0] !== 0xff || b[1] !== 0xd8) return null;
  let i = 2;
  while (i + 9 < b.length) {
    if (b[i] !== 0xff) return null;
    const m = b[i + 1];
    if (m === 0xff) {
      i += 1;
      continue;
    }
    const len = (b[i + 2] << 8) | b[i + 3];
    const sof = m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc;
    if (sof) {
      return { height: (b[i + 5] << 8) | b[i + 6], width: (b[i + 7] << 8) | b[i + 8], components: b[i + 9] };
    }
    if (m === 0xd9 || m === 0xda) return null;
    i += 2 + len;
  }
  return null;
}

/** 그림 크기(px) → PDF 쪽 크기(pt). 300dpi로 본다. */
export function imagePageSize(w, h) {
  const r = (v) => Math.round(((v * 72) / DPI) * 100) / 100;
  return [r(w), r(h)];
}

/**
 * 줄이 세로쓰기인가. 상자가 뚜렷이 세로로 길면 세로, 가로로 길면 가로, 정사각형에 가까우면(글자 하나) 쪽의 방향을 따른다.
 */
export function lineVertical(bbox, pageVertical) {
  if (!bbox) return !!pageVertical;
  const w = bbox[2] - bbox[0];
  const h = bbox[3] - bbox[1];
  if (h > w * 1.2) return true;
  if (w > h * 1.2) return false;
  return !!pageVertical;
}

/**
 * 상자가 없는 줄(LLM 판독 등)에 자리를 준다 — 쪽 안쪽(여백 6%)을 줄 수만큼 고르게 나눠,
 * 가로쓰기는 위에서 아래로, 세로쓰기는 오른쪽에서 왼쪽으로. 그림 위 자리는 맞지 않지만 검색·복사는 된다.
 * 입력: lines [{text, bbox|null}], 쪽 크기(px), 세로쓰기 여부. 출력: 새 배열(상자 있는 줄은 그대로).
 */
export function fillMissingBoxes(lines, W, H, vertical) {
  const n = lines.length;
  if (!n) return [];
  const mx = W * 0.06;
  const my = H * 0.06;
  const iw = W - 2 * mx;
  const ih = H - 2 * my;
  return lines.map((ln, i) => {
    if (ln.bbox) return { ...ln };
    let bbox;
    if (vertical) {
      const cw = iw / n;
      const x2 = W - mx - cw * i;
      bbox = [x2 - cw * 0.8, my, x2, my + ih];
    } else {
      const rh = ih / n;
      const y1 = my + rh * i;
      bbox = [mx, y1, mx + iw, y1 + rh * 0.8];
    }
    return { ...ln, bbox };
  });
}

/**
 * PDF에 넣을 줄 — 사람이 고친 글(text, 줄마다 \n)을 인식기 줄 상자(lines[i].bbox)에 짝짓는다.
 * 줄 수가 같으면 i번째 줄 글 ↔ i번째 상자. 다르면(줄을 더하거나 지움) 자리를 믿을 수 없어 상자 없이 넘긴다 —
 * 그러면 fillMissingBoxes가 고르게 놓는다(검색·복사는 되고, 그림 위 자리만 맞지 않는다).
 * 출력: { lines:[{text, bbox|null}], placed: 상자에 놓인 줄이 맞는가 }
 */
export function pageTextLines(text, lines) {
  const rows = String(text ?? "").split("\n");
  const src = lines || [];
  if (rows.length === src.length) return { lines: rows.map((t, i) => ({ text: t, bbox: src[i].bbox || null })), placed: true };
  return { lines: rows.map((t) => ({ text: t, bbox: null })), placed: false };
}

// ── 모양 없는 TrueType 글꼴 ──

/** 글자 numGlyphs개(모두 글자 칸 네모, 폭 1000)의 TrueType 바이트. 보이지 않게 그리는 글자 층 전용. */
export function glyphlessFont(numGlyphs) {
  const n = Math.max(2, Math.min(65535, numGlyphs));
  const tables = {};
  const be = (size) => {
    const a = new Uint8Array(size);
    return { a, dv: new DataView(a.buffer) };
  };
  {
    const { a, dv } = be(54); // head
    dv.setUint32(0, 0x00010000);
    dv.setUint32(4, 0x00010000);
    dv.setUint32(12, 0x5f0f3cf5);
    dv.setUint16(16, 0x000b);
    dv.setUint16(18, 1000);
    dv.setInt16(36, 0);
    dv.setInt16(38, -120);
    dv.setInt16(40, 1000);
    dv.setInt16(42, 880);
    dv.setUint16(46, 8);
    dv.setInt16(48, 2);
    dv.setInt16(50, (26 * n) / 2 > 0xffff ? 1 : 0); // indexToLocFormat: 글자가 많으면 긴 꼴(아래 loca와 같은 셈)
    tables.head = a;
  }
  {
    const { a, dv } = be(36); // hhea
    dv.setUint32(0, 0x00010000);
    dv.setInt16(4, 880);
    dv.setInt16(6, -120);
    dv.setUint16(10, 1000);
    dv.setInt16(16, 1000);
    dv.setInt16(18, 1);
    dv.setUint16(34, 1);
    tables.hhea = a;
  }
  {
    const { a, dv } = be(32); // maxp 1.0
    dv.setUint32(0, 0x00010000);
    dv.setUint16(4, n);
    dv.setUint16(6, 4); // maxPoints
    dv.setUint16(8, 1); // maxContours
    dv.setUint16(14, 2);
    tables.maxp = a;
  }
  {
    const { a, dv } = be(4 + 2 * (n - 1)); // hmtx: 첫 글자만 폭을 적고 나머지는 같은 폭을 잇는다
    dv.setUint16(0, 1000);
    tables.hmtx = a;
  }
  // 글자 모양: 글자 칸을 채우는 네모 하나. 글자 층은 보이지 않게(Tr 3) 그리므로 화면에는 안 나온다.
  // 빈 모양이면 Chrome(PDFium)이 글자 상자를 0 크기로 잡아 돌린 글줄(세로 줄)을 고르지도 찾지도 못했다(실측)
  const G = Uint8Array.of(
    0, 1, 0xff, 0x88, 0, 0, 0x03, 0xe8, 0x03, 0x70, // 윤곽 1, 상자 (0,-120)~(1000,880)
    0, 3, 0, 0, // 마지막 점 번호 3, 명령 없음
    0x15, 0x21, 0x11, 0x21, // 점 넷의 표지(곡선 위·짧은 값·같은 값)
    0x03, 0xe8, 0xfc, 0x18, // x: +1000, -1000
    120, 0x03, 0xe8, 0, // y: -120(짧은 음수), +1000 — 끝 0은 짝수 길이 맞춤
  );
  const longLoca = (G.length * n) / 2 > 0xffff;
  tables.loca = new Uint8Array((longLoca ? 4 : 2) * (n + 1));
  {
    const dv = new DataView(tables.loca.buffer);
    for (let i = 0; i <= n; i++) {
      if (longLoca) dv.setUint32(4 * i, G.length * i);
      else dv.setUint16(2 * i, (G.length * i) / 2);
    }
  }
  tables.glyf = new Uint8Array(G.length * n);
  for (let i = 0; i < n; i++) tables.glyf.set(G, G.length * i);
  {
    const { a, dv } = be(4 + 8 + 24); // cmap: 빈 꼴 4 하나(일부 읽개가 cmap을 요구한다)
    dv.setUint16(2, 1);
    dv.setUint16(4, 3);
    dv.setUint16(6, 1);
    dv.setUint32(8, 12);
    const s = 12;
    dv.setUint16(s, 4);
    dv.setUint16(s + 2, 24);
    dv.setUint16(s + 6, 2);
    dv.setUint16(s + 8, 2);
    dv.setUint16(s + 14, 0xffff);
    dv.setUint16(s + 18, 0xffff);
    dv.setUint16(s + 20, 1);
    tables.cmap = a;
  }
  {
    const { a, dv } = be(6); // name: 기록 없음
    dv.setUint16(4, 6);
    tables.name = a;
  }
  {
    const { a, dv } = be(32); // post 3.0
    dv.setUint32(0, 0x00030000);
    dv.setInt16(8, -100);
    dv.setInt16(10, 50);
    dv.setUint32(12, 1);
    tables.post = a;
  }
  const tags = Object.keys(tables).sort();
  const pad = (len) => (len + 3) & ~3;
  let off = 12 + 16 * tags.length;
  const total = tags.reduce((s, t) => s + pad(tables[t].length), off);
  const out = new Uint8Array(total);
  const dv = new DataView(out.buffer);
  const k = tags.length;
  const es = Math.floor(Math.log2(k));
  dv.setUint32(0, 0x00010000);
  dv.setUint16(4, k);
  dv.setUint16(6, 16 * 2 ** es);
  dv.setUint16(8, es);
  dv.setUint16(10, 16 * k - 16 * 2 ** es);
  const sum = (arr) => {
    const p = new Uint8Array(pad(arr.length));
    p.set(arr);
    const d = new DataView(p.buffer);
    let s = 0;
    for (let i = 0; i < p.length; i += 4) s = (s + d.getUint32(i)) >>> 0;
    return s;
  };
  let headOff = 0;
  tags.forEach((t, i) => {
    const e = 12 + 16 * i;
    for (let j = 0; j < 4; j++) out[e + j] = t.charCodeAt(j);
    dv.setUint32(e + 4, sum(tables[t]));
    dv.setUint32(e + 8, off);
    dv.setUint32(e + 12, tables[t].length);
    out.set(tables[t], off);
    if (t === "head") headOff = off;
    off += pad(tables[t].length);
  });
  dv.setUint32(headOff + 8, (0xb1b0afba - sum(out)) >>> 0);
  return out;
}

// ── PDF 쓰기 ──

const num = (v) => {
  const s = (Math.round(v * 1000) / 1000).toFixed(3);
  return s.replace(/\.?0+$/, "") || "0";
};

function utf16Hex(str) {
  let h = "FEFF";
  for (let i = 0; i < str.length; i++) h += str.charCodeAt(i).toString(16).padStart(4, "0").toUpperCase();
  return `<${h}>`;
}

function unicodeHex(ch) {
  let h = "";
  for (let i = 0; i < ch.length; i++) h += ch.charCodeAt(i).toString(16).padStart(4, "0").toUpperCase();
  return h;
}

const cidHex = (c) => c.toString(16).padStart(4, "0").toUpperCase();

/* ── 행렬(PDF 행벡터 규약: x' = a·x + c·y + e, y' = b·x + d·y + f) ── */

/** A 다음 B를 적용하는 행렬. */
export function matMul(A, B) {
  return [
    A[0] * B[0] + A[1] * B[2],
    A[0] * B[1] + A[1] * B[3],
    A[2] * B[0] + A[3] * B[2],
    A[2] * B[1] + A[3] * B[3],
    A[4] * B[0] + A[5] * B[2] + B[4],
    A[4] * B[1] + A[5] * B[3] + B[5],
  ];
}

export function matInv(T) {
  const [a, b, c, d, e, f] = T;
  const det = a * d - b * c;
  return [d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det];
}

/**
 * 원본 PDF 쪽에 글자 층을 얹을 때 쓰는 행렬 — 《보이는 쪽》 좌표(왼쪽 아래 원점, 폭 W·높이 H pt)를 그 쪽의 사용자 좌표로.
 * 입력 T: PDF.js `page.getViewport({ scale: 1 }).transform`(사용자 좌표 → 화면 좌표, 회전·잘라 냄 포함), H: 그 화면 높이.
 * 쪽에 /Rotate·CropBox가 있어도 OCR이 본 그림(PDF.js가 그린 것)과 같은 자리에 글자가 간다.
 */
export function displayToUser(T, H) {
  return matMul([1, 0, 0, -1, 0, H], matInv(T));
}

/**
 * EXIF 방향(1~8)대로 바로 세운 쪽(W×H pt)에 원본 JPEG(돌리지 않은 바이트)을 그리는 행렬.
 * 그림을 다시 압축하지 않으려고 돌림을 PDF 행렬로 한다. 입력 w·h: 원본 그림 화소 크기.
 */
export function jpegPlaceMatrix(orient, w, h, W, H) {
  const swap = orient >= 5;
  const ow = swap ? h : w;
  const oh = swap ? w : h;
  // 원본 화소(x, y — 왼쪽 위 원점) → 바로 세운 화소(X, Y)
  const disp = (x, y) => {
    switch (orient) {
      case 2: return [w - x, y];
      case 3: return [w - x, h - y];
      case 4: return [x, h - y];
      case 5: return [y, x];
      case 6: return [h - y, x];
      case 7: return [h - y, w - x];
      case 8: return [y, w - x];
      default: return [x, y];
    }
  };
  // PDF 그림 공간(u, v ∈ 0..1, v=1이 그림 첫 줄) → 쪽 pt
  const at = (u, v) => {
    const [X, Y] = disp(u * w, (1 - v) * h);
    return [(X * W) / ow, H - (Y * H) / oh];
  };
  const o = at(0, 0);
  const pu = at(1, 0);
  const pv = at(0, 1);
  return [pu[0] - o[0], pu[1] - o[1], pv[0] - o[0], pv[1] - o[1], o[0], o[1]];
}

const mat = (m) => m.map(num).join(" ");

/** 글자 층 그리기 명령(BT…ET). 좌표는 《보이는 쪽》 pt(왼쪽 아래 원점). */
function textLayerOps(p, W, H, cids) {
  const s = W / p.pxWidth; // px → pt
  const sy = H / p.pxHeight;
  const lines = fillMissingBoxes(
    (p.lines || []).filter((l) => l.text && l.text.trim()),
    p.pxWidth,
    p.pxHeight,
    p.vertical,
  );
  if (!lines.length) return "";
  let content = "BT\n3 Tr\n";
  for (const ln of lines) {
    const chars = Array.from(ln.text);
    const [x1, y1, x2, y2] = ln.bbox;
    const bw = (x2 - x1) * s;
    const bh = (y2 - y1) * sy;
    if (!(bw > 0 && bh > 0)) continue;
    const hex = chars.map((ch) => cidHex(cids.get(ch))).join("");
    if (lineVertical(ln.bbox, p.vertical)) {
      // 세로: 가로 글줄을 시계 방향으로 90° 돌려 위에서 아래로 쓴다(Tesseract가 세로 줄에 쓰는 방식).
      // 세로쓰기 글꼴(Identity-V)은 쓰지 않는다 — 모양 없는 글꼴의 세로 전진을 PyMuPDF가 엉뚱하게 읽어
      // 글자마다 줄을 끊어 뽑았다(실측). 글자 크기 = 상자 폭, n자가 상자 높이를 채우게 늘린다.
      // 기준선은 상자 왼쪽에서 12% 안 — 글자 몸(-0.12~0.88)이 상자 폭을 덮는다
      const size = bw;
      const k = bh / (chars.length * size);
      content += `/CtbF1 ${num(size)} Tf 0 ${num(-k)} 1 0 ${num(x1 * s + size * 0.12)} ${num(H - y1 * sy)} Tm <${hex}> Tj\n`;
    } else {
      // 가로: 글자 크기 = 상자 높이, n자가 상자 폭을 채우게 가로로 늘린다. 밑줄(기준선)은 상자 아래에서 12% 위
      const size = bh;
      const k = bw / (chars.length * size);
      content += `/CtbF1 ${num(size)} Tf ${num(k)} 0 0 1 ${num(x1 * s)} ${num(H - y2 * sy + size * 0.12)} Tm <${hex}> Tj\n`;
    }
  }
  return content + "ET\n";
}

/** 모양 없는 글꼴(Type0, Identity-H)과 ToUnicode를 문서에 넣고 그 참조를 낸다. */
function addGlyphlessFont(L, doc, cids) {
  const ctx = doc.context;
  const S = (v) => L.PDFString.of(v);
  const font = glyphlessFont(cids.size + 1);
  const ff = ctx.register(ctx.flateStream(font, { Length1: font.length }));
  // ToUnicode: 글자 번호 → 유니코드(UTF-16BE). 100개씩 묶는다(CMap 규칙의 한도)
  const entries = [...cids.entries()];
  let cmap =
    "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n" +
    "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n" +
    "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n";
  for (let i = 0; i < entries.length; i += 100) {
    const part = entries.slice(i, i + 100);
    cmap += `${part.length} beginbfchar\n`;
    for (const [ch, c] of part) cmap += `<${cidHex(c)}> <${unicodeHex(ch)}>\n`;
    cmap += "endbfchar\n";
  }
  cmap += "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend";
  const tu = ctx.register(ctx.flateStream(enc.encode(cmap)));
  const desc = ctx.register(
    ctx.obj({
      Type: "FontDescriptor", FontName: "GlyphLessFont", Flags: 5, FontBBox: [0, -120, 1000, 880],
      ItalicAngle: 0, Ascent: 880, Descent: -120, CapHeight: 880, StemV: 80, FontFile2: ff,
    }),
  );
  const cid = ctx.register(
    ctx.obj({
      Type: "Font", Subtype: "CIDFontType2", BaseFont: "GlyphLessFont",
      CIDSystemInfo: { Registry: S("Adobe"), Ordering: S("Identity"), Supplement: 0 },
      FontDescriptor: desc, DW: 1000, CIDToGIDMap: "Identity",
    }),
  );
  return ctx.register(
    ctx.obj({
      Type: "Font", Subtype: "Type0", BaseFont: "GlyphLessFont", Encoding: "Identity-H",
      DescendantFonts: [cid], ToUnicode: tu,
    }),
  );
}

/**
 * 검색되는 PDF를 만든다 — 쪽 그림은 **원본 그대로**, 그 위에 보이지 않는 글자 층만 얹는다.
 *
 * 왜 원본 그대로인가(2026-12-01 사용자 지적): 처음 판은 라이브러리 없이 쓰려고 PNG·PDF 쪽을 JPEG(0.95)로
 * 다시 담았다 — 화질이 떨어지고, PDF 쪽은 웹 판이 그린 해상도(긴 변 4,000px 한도)로 줄었다. 화질을 낮춰도 된다고
 * 한 적이 없다. 지금은:
 * - JPEG: 원본 바이트 그대로. EXIF로 돌린 사진도 다시 압축하지 않고 PDF 행렬로 세운다.
 * - PNG: pdf-lib가 무손실(Flate)로 넣는다(투명은 SMask).
 * - PDF 쪽: 원본 PDF에서 그 쪽을 그대로 옮기고(copyPages) 글자 층을 덧붙인다. 원래 그림·글꼴·글자가 그대로다.
 *   원래 내용은 q…Q로 감싸 그 쪽이 남긴 좌표 변환에 글자 층이 끌려가지 않게 한다(로컬 앱 D-068과 같은 까닭).
 * - raster: 원본을 쓸 수 없을 때(암호 걸린 PDF 등)만 — 읽은 그림을 PNG(무손실)로.
 *
 * 입력 pages: [{ source, pxWidth, pxHeight, vertical, lines:[{text, bbox:[x1,y1,x2,y2](px)|null}] }]
 *   source — { kind: "jpeg", bytes, width, height, components, orient }
 *          | { kind: "png", bytes }  (pxWidth×pxHeight가 PNG 크기)
 *          | { kind: "pdf", key, bytes, pageIndex(0부터), transform(PDF.js 뷰포트 scale 1), vpWidth, vpHeight }
 *          | { kind: "raster", png(PNG 바이트), ptWidth, ptHeight }
 *   opts: { title }, L: pdf-lib 모듈(브라우저는 vendor/pdf-lib, 시험은 같은 파일을 node로)
 * 출력: Promise<{ bytes: Uint8Array, fallback: [쪽 번호(1부터)…] }> — fallback은 원본 PDF를 못 열어 그림으로 담은 쪽
 */
export async function makeSearchablePdf(pages, opts, L) {
  // 글자마다 번호(CID)를 매긴다 — 코드포인트 단위
  const cids = new Map();
  for (const p of pages) {
    for (const ln of p.lines || []) {
      for (const ch of Array.from(ln.text || "")) if (!cids.has(ch)) cids.set(ch, cids.size + 1);
    }
  }
  if (cids.size > 65534) throw new Error("글자 종류가 너무 많아 PDF 한 권에 담을 수 없습니다. 쪽을 나눠 내보내세요.");

  const doc = await L.PDFDocument.create();
  doc.setTitle(opts?.title || "");
  doc.setProducer("고전서지 글자 읽기(웹)");
  doc.setCreator("고전서지 글자 읽기(웹)");
  const ctx = doc.context;
  const fontRef = addGlyphlessFont(L, doc, cids);
  const sources = new Map(); // 원본 PDF 한 파일은 한 번만 연다
  const fallback = [];
  const stream = (s) => ctx.register(ctx.flateStream(enc.encode(s)));

  for (let i = 0; i < pages.length; i++) {
    const p = pages[i];
    const src = p.source;
    if (src.kind === "pdf") {
      let srcDoc = sources.get(src.key);
      if (srcDoc === undefined) {
        try {
          srcDoc = await L.PDFDocument.load(src.bytes, { updateMetadata: false });
        } catch {
          srcDoc = null; // 암호·손상 — 아래 raster로
        }
        sources.set(src.key, srcDoc);
      }
      if (srcDoc) {
        const [page] = await doc.copyPages(srcDoc, [src.pageIndex]);
        doc.addPage(page);
        const node = page.node;
        node.normalize();
        node.wrapContentStreams(stream("q\n"), stream("\nQ\n"));
        node.setFontDictionary(L.PDFName.of("CtbF1"), fontRef);
        const W = src.vpWidth;
        const H = src.vpHeight;
        const ops = textLayerOps(p, W, H, cids);
        if (ops) node.addContentStream(stream(`q ${mat(displayToUser(src.transform, H))} cm\n${ops}Q\n`));
        continue;
      }
      if (!src.raster) throw new Error("원본 PDF를 열지 못했고 대신 넣을 그림도 없습니다.");
      fallback.push(i + 1);
    }
    let W;
    let H;
    let imgRef;
    let drawM;
    if (src.kind === "jpeg") {
      const orient = src.orient || 1;
      const swap = orient >= 5;
      [W, H] = imagePageSize(swap ? src.height : src.width, swap ? src.width : src.height);
      const cs = src.components === 1 ? "DeviceGray" : src.components === 4 ? "DeviceCMYK" : "DeviceRGB";
      const dict = {
        Type: "XObject", Subtype: "Image", Width: src.width, Height: src.height,
        ColorSpace: cs, BitsPerComponent: 8, Filter: "DCTDecode",
      };
      // Adobe가 만든 CMYK JPEG은 값이 뒤집혀 있다 — 그때만 Decode로 되돌린다
      if (src.components === 4 && src.adobeInverted) dict.Decode = [1, 0, 1, 0, 1, 0, 1, 0];
      imgRef = ctx.register(ctx.stream(src.bytes, dict));
      drawM = jpegPlaceMatrix(orient, src.width, src.height, W, H);
    } else {
      const raster = src.kind === "png" ? src.bytes : (src.raster || src).png;
      const img = await doc.embedPng(raster);
      if (src.kind === "png") [W, H] = imagePageSize(img.width, img.height);
      else [W, H] = [(src.raster || src).ptWidth, (src.raster || src).ptHeight];
      imgRef = img.ref;
      drawM = [W, 0, 0, H, 0, 0];
    }
    const page = doc.addPage([W, H]);
    page.node.setXObject(L.PDFName.of("CtbIm0"), imgRef);
    page.node.setFontDictionary(L.PDFName.of("CtbF1"), fontRef);
    page.node.addContentStream(stream(`q ${mat(drawM)} cm /CtbIm0 Do Q\n${textLayerOps(p, W, H, cids)}`));
  }
  const bytes = await doc.save({ useObjectStreams: false });
  return { bytes, fallback };
}

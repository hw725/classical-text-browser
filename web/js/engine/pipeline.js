/**
 * 쪽 한 장 읽기 — 탐지 → 쪽 구조 → 읽기 순서 → 행 인식.
 *
 * 정본(파이썬, 이 저장소):
 *   NDLOCR-Lite   `src/ocr/ndlocr_engine.py`의 `_process_page`·`_cascade_recognize`
 *                 + `src/ocr/ndlocr/deim.py`·`parseq.py`(원본 2.0.0)
 *   古典籍OCR-Lite `src/ocr/ndlkotenocr_engine.py`의 `_process_detections`
 *                 + `src/ocr/ndlkotenocr/rtmdet.py`·`parseq.py`(원본 1.4.3)
 *
 * 두 엔진의 전처리는 서로 다르고, 섞으면 예외 없이 틀린 글자가 나온다(AGENTS.md 의존성 표):
 *   NDLOCR 탐지   : 정사각형 패딩 → PIL bicubic 800×800 → RGB → ImageNet 평균·표준편차
 *   NDLOCR 인식   : 세로 행(h > w×0.8)은 반시계 90° → OpenCV 쌍선형 → **BGR** → /127.5 − 1
 *   古典籍 탐지   : 정사각형 패딩 → PIL bicubic 1024×1024 → **BGR** → 고유 평균·표준편차
 *   古典籍 인식   : 세로 행(h > w)은 반시계 90° → PIL bicubic 384×32 → **BGR** → /255 → ×2 − 1
 *
 * 이 모듈은 onnxruntime을 모른다. 모델 실행은 호출하는 쪽(ocr-worker.js)이 함수로 넘긴다 —
 * 그래서 node에서 가짜 실행기로 시험할 수 있다.
 */

import { convertToTree, findAll, el } from "./ndl-layout.js";
import { evalXml } from "./reading-order.js";
import { cropPy, padToSquare, resizeCvLinear, resizePilBicubic, rotate90ccw } from "./imageops.js";

/** ndl.yaml(NDLOCR-Lite 2.0.0)의 names 순서 — 17개 */
export const NDL_CLASSES = [
  "text_block", "line_main", "line_caption", "line_ad", "line_note", "line_note_tochu",
  "block_fig", "block_ad", "block_pillar", "block_folio", "block_rubi", "block_chart",
  "block_eqn", "block_cfm", "block_eng", "block_table", "line_title",
];
/** 古典籍 ndl.yaml의 names 순서 — 16개(line_title 없음) */
export const KOTEN_CLASSES = NDL_CLASSES.slice(0, 16);

const f32 = Math.fround;

// ── 탐지기 전처리·후처리 ─────────────────────────────────────────

/**
 * DEIM 전처리. 입력: RGB 이미지. 출력: { tensor(Float32Array, 1×3×S×S), maxWh }
 * 셈 순서까지 float32로 따른다: (v × float32(1/255) − mean) × float32(1/std)
 */
export function deimPreprocess(img, size = 800) {
  const sq = padToSquare(img);
  const r = resizePilBicubic(sq, size, size);
  const mean = [f32(0.485), f32(0.456), f32(0.406)];
  const inv = [f32(1 / f32(0.229)), f32(1 / f32(0.224)), f32(1 / f32(0.225))];
  const k = f32(1 / 255);
  const plane = size * size;
  const t = new Float32Array(3 * plane);
  for (let i = 0; i < plane; i++) {
    for (let c = 0; c < 3; c++) {
      t[c * plane + i] = f32(f32(f32(r.data[i * 3 + c] * k) - mean[c]) * inv[c]);
    }
  }
  return { tensor: t, maxWh: sq.width };
}

/**
 * DEIM 후처리(출력 넷: labels·boxes·scores·char_count).
 * 입력: 각 출력의 평평한 배열(숫자), maxWh, size, confThr.
 * 출력: [{classIndex, confidence, box:[x1,y1,x2,y2], predCharCount, predMarkdown}]
 */
export function deimPostprocess({ labels, boxes, scores, charCounts }, maxWh, size = 800, confThr = 0.25) {
  const sx = f32(maxWh / size);
  const sy = f32(maxWh / size); // 원본: image_height / input_width (정사각형이라 같다)
  const dets = [];
  for (let i = 0; i < scores.length; i++) {
    if (!(scores[i] > confThr)) continue;
    const box = [
      Math.trunc(f32(f32(boxes[i * 4]) * sx)),
      Math.trunc(f32(f32(boxes[i * 4 + 1]) * sy)),
      Math.trunc(f32(f32(boxes[i * 4 + 2]) * sx)),
      Math.trunc(f32(f32(boxes[i * 4 + 3]) * sy)),
    ];
    box[0] = Math.min(Math.max(box[0], 0), maxWh);
    box[2] = Math.min(Math.max(box[2], 0), maxWh);
    box[1] = Math.min(Math.max(box[1], 0), maxWh);
    box[3] = Math.min(Math.max(box[3], 0), maxWh);
    dets.push({
      classIndex: Number(labels[i]) - 1,
      confidence: scores[i],
      box,
      predCharCount: charCounts ? Number(charCounts[i]) : 100,
      predMarkdown: 0,
    });
  }
  return suppressOverlapping(dets, 0.9);
}

/** 같은 클래스에서 큰 상자에 90% 넘게 덮인 작은 상자를 버린다(원본 _suppress_overlapping_regions). */
function suppressOverlapping(dets, thr) {
  const areas = dets.map((d) => Math.max(0, d.box[2] - d.box[0]) * Math.max(0, d.box[3] - d.box[1]));
  const order = dets.map((_, i) => i).sort((a, b) => areas[b] - areas[a] || a - b);
  const keptBy = new Map();
  const suppressed = new Set();
  for (const i of order) {
    const area = areas[i];
    if (area <= 0) continue;
    const [x1, y1, x2, y2] = dets[i].box;
    const kept = keptBy.get(dets[i].classIndex) || [];
    keptBy.set(dets[i].classIndex, kept);
    let hit = false;
    for (const o of kept) {
      if (areas[o] <= area) continue;
      const [ox1, oy1, ox2, oy2] = dets[o].box;
      const inter =
        Math.max(0, Math.min(x2, ox2) - Math.max(x1, ox1)) * Math.max(0, Math.min(y2, oy2) - Math.max(y1, oy1));
      if (inter / area >= thr) {
        suppressed.add(i);
        hit = true;
        break;
      }
    }
    if (!hit) kept.push(i);
  }
  return dets.filter((_, i) => !suppressed.has(i));
}

/** RTMDet 전처리: 패딩 → PIL bicubic → BGR → (v − mean) / std (float32) */
export function rtmdetPreprocess(img, size = 1024) {
  const sq = padToSquare(img);
  const r = resizePilBicubic(sq, size, size);
  const mean = [f32(103.53), f32(116.28), f32(123.675)]; // B, G, R 순서
  const std = [f32(57.375), f32(57.12), f32(58.395)];
  const plane = size * size;
  const t = new Float32Array(3 * plane);
  for (let i = 0; i < plane; i++) {
    for (let c = 0; c < 3; c++) {
      const v = r.data[i * 3 + (2 - c)]; // BGR: 채널 0 = 파랑
      t[c * plane + i] = f32(f32(v - mean[c]) / std[c]);
    }
  }
  return { tensor: t, maxWh: sq.width };
}

/**
 * RTMDet 후처리. dets: 평평한 N×5(x1,y1,x2,y2,점수), labels: N.
 * 상자를 위아래로 2%씩 늘리고 정수로 버린다(원본 그대로 — y가 음수가 될 수 있다).
 */
export function rtmdetPostprocess(dets, labels, maxWh, size = 1024, confThr = 0.3) {
  const out = [];
  const n = labels.length;
  const k002 = f32(0.02);
  for (let i = 0; i < n; i++) {
    const score = dets[i * 5 + 4];
    if (!(score > confThr)) continue;
    const b = [0, 1, 2, 3].map((j) => f32(f32(f32(dets[i * 5 + j]) / size) * maxWh));
    const dh = f32(f32(b[3] - b[1]) * k002);
    const box = [b[0], f32(b[1] - dh), b[2], f32(b[3] + dh)].map((v) => Math.trunc(v));
    out.push({ classIndex: Number(labels[i]), confidence: score, box });
  }
  return out;
}

// ── 인식기 전처리·글자 풀기 ──────────────────────────────────────

/** NDLOCR PARSeq 전처리: 세로 행 회전 → cv2 쌍선형 → BGR → v/127.5 − 1 (float32) */
export function parseqNdlPreprocess(crop, inW, inH) {
  let im = crop;
  if (im.height > im.width * 0.8) im = rotate90ccw(im);
  const r = resizeCvLinear(im, inW, inH);
  const plane = inW * inH;
  const t = new Float32Array(3 * plane);
  for (let i = 0; i < plane; i++) {
    for (let c = 0; c < 3; c++) {
      t[c * plane + i] = f32(f32(r.data[i * 3 + (2 - c)] / 127.5) - 1);
    }
  }
  return t;
}

/** 古典籍 PARSeq 전처리: 세로 행(h > w) 회전 → PIL bicubic → BGR → 2·(v/255 − 0.5) */
export function parseqKotenPreprocess(crop, inW, inH) {
  let im = crop;
  if (im.height > im.width) im = rotate90ccw(im);
  const r = resizePilBicubic(im, inW, inH);
  const plane = inW * inH;
  const t = new Float32Array(3 * plane);
  for (let i = 0; i < plane; i++) {
    for (let c = 0; c < 3; c++) {
      t[c * plane + i] = f32(2.0 * (r.data[i * 3 + (2 - c)] / 255.0 - 0.5));
    }
  }
  return t;
}

/**
 * 인식기 출력(1×T×C 점수) → 글자. 자리마다 가장 큰 점수의 번호를 고르고 0(끝)에서 멈춘다.
 * 번호 k는 글자표의 k−1번째 글자다.
 */
export function decodeArgmax(logits, T, C, charlist) {
  let s = "";
  for (let t = 0; t < T; t++) {
    let best = 0;
    let bv = logits[t * C];
    for (let c = 1; c < C; c++) {
      const v = logits[t * C + c];
      if (v > bv) {
        bv = v;
        best = c;
      }
    }
    if (best === 0) break;
    s += charlist[best - 1];
  }
  return s;
}

/** NDLOCR 원본: 「、」「。」 앞뒤의 ASCII 공백을 지운다. */
export function stripSpacesAroundJaPunct(text) {
  for (const p of ["、", "。"]) {
    text = text.split(` ${p}`).join(p);
    text = text.split(`${p} `).join(p);
  }
  return text;
}

const cpLen = (s) => Array.from(s).length; // 파이썬 len()은 코드포인트를 센다

// ── 쪽 읽기 ──────────────────────────────────────────────────────

function lineBoxes(root) {
  return findAll(root, "LINE").map((l) => {
    const x = parseInt(l.attrs.X, 10);
    const y = parseInt(l.attrs.Y, 10);
    const w = parseInt(l.attrs.WIDTH, 10);
    const h = parseInt(l.attrs.HEIGHT, 10);
    return { el: l, x, y, w, h };
  });
}

/**
 * NDLOCR-Lite로 쪽 한 장을 읽는다.
 * 입력:
 *   img: RGB 이미지
 *   run: { detect(img) → detections, read(modelKey, crop) → 글자 }  modelKey ∈ "p30"|"p50"|"p100"
 *   onProgress(done, total): 행 인식 진행
 * 출력: [{ text, bbox:[x1,y1,x2,y2] }] — 읽는 차례(문서 순서)
 */
export async function ndlocrPage(img, run, onProgress) {
  const dets = await run.detect(img);
  const textboxes = [];
  const resBbox = NDL_CLASSES.map(() => []);
  for (const d of dets) {
    if (d.classIndex < 0 || d.classIndex >= NDL_CLASSES.length) continue;
    const [x1, y1, x2, y2] = d.box;
    if (d.classIndex === 0) textboxes.push([x1, y1, x2, y2]);
    resBbox[d.classIndex].push([x1, y1, x2, y2, d.confidence, d.predCharCount ?? 100, d.predMarkdown ?? 0]);
  }
  const root = convertToTree(img.width, img.height, NDL_CLASSES, [textboxes, resBbox]);
  evalXml(root);
  let lines = lineBoxes(root).map((l, idx) => {
    const pc = Number(l.el.attrs.PRED_CHAR_CNT ?? "100");
    return { ...l, idx, pcc: Number.isNaN(pc) ? 100 : pc };
  });
  // 행 클래스가 없고 탐지만 있는 쪽: 탐지 상자를 그대로 행으로 읽는다(원본의 폴백)
  if (!lines.length && dets.length) {
    const page = root.children[0];
    for (const d of dets) {
      const [xmin, ymin, xmax, ymax] = d.box.map((v) => Math.trunc(v));
      const w = xmax - xmin;
      const h = ymax - ymin;
      if (w <= 0 || h <= 0) continue;
      page.children.push(
        el("LINE", { TYPE: "本文", X: String(xmin), Y: String(ymin), WIDTH: String(w), HEIGHT: String(h) }),
      );
      lines.push({ x: xmin, y: ymin, w, h, idx: lines.length, pcc: Number(d.predCharCount ?? 100) });
    }
  }
  const crops = lines.map((l) => cropPy(img, l.x, l.y, l.x + l.w, l.y + l.h));
  const texts = await cascadeRecognize(lines, crops, run.read, onProgress);
  return lines.map((l, i) => ({ text: texts[i], bbox: [l.x, l.y, l.x + l.w, l.y + l.h] }));
}

/**
 * 30·50·100자 캐스케이드(원본 process_cascade·이 저장소 _cascade_recognize와 같은 규칙).
 *   등급 3 → 30자 모델, 25자 이상이면 50자로 다시
 *   등급 2 → 50자 모델, 45자 이상이면 100자로 다시
 *   그 외  → 100자 모델. 98자 이상이고 가로 행이면 반으로 잘라 따로 읽어 잇는다.
 */
async function cascadeRecognize(lines, crops, read, onProgress) {
  const out = new Array(lines.length).fill("");
  let done = 0;
  const total = lines.length;
  const tick = () => onProgress && onProgress(++done, total);
  const safeRead = async (key, crop) => {
    if (crop.width === 0 || crop.height === 0) return "";
    return stripSpacesAroundJaPunct((await read(key, crop)) || "");
  };
  for (let i = 0; i < lines.length; i++) {
    const crop = crops[i];
    let level = lines[i].pcc === 3 ? 30 : lines[i].pcc === 2 ? 50 : 100;
    let text = "";
    if (level === 30) {
      text = await safeRead("p30", crop);
      if (cpLen(text) >= 25) level = 50;
    }
    if (level === 50) {
      text = await safeRead("p50", crop);
      if (cpLen(text) >= 45) level = 100;
    }
    if (level === 100) {
      text = await safeRead("p100", crop);
      if (cpLen(text) >= 98 && crop.height < crop.width) {
        const mid = Math.floor(crop.width / 2);
        const left = cropPy(crop, 0, 0, mid, crop.height);
        const right = cropPy(crop, mid, 0, crop.width, crop.height);
        text = (await safeRead("p100", left)) + (await safeRead("p100", right));
      }
    }
    out[i] = text;
    tick();
  }
  return out;
}

/**
 * NDL古典籍OCR-Lite로 쪽 한 장을 읽는다.
 * 원본처럼 모든 탐지를 본문 행(class 1)으로 넣고, 행 순서는 ORDER 속성으로 정렬한다.
 * 입력: run: { detect(img), read(crop) }
 */
export async function kotenPage(img, run, onProgress) {
  const dets = await run.detect(img);
  const resBbox = KOTEN_CLASSES.map(() => []);
  for (const d of dets) {
    const [x1, y1, x2, y2] = d.box;
    resBbox[1].push([x1, y1, x2, y2, d.confidence]);
  }
  const root = convertToTree(img.width, img.height, KOTEN_CLASSES, [[], resBbox], {
    useBlockAd: false,
    scoreThr: 0.3,
    minBboxSize: 5,
  });
  evalXml(root);
  const lines = lineBoxes(root);
  const res = [];
  let done = 0;
  for (let idx = 0; idx < lines.length; idx++) {
    const l = lines[idx];
    const crop = cropPy(img, l.x, l.y, l.x + l.w, l.y + l.h);
    if (crop.width === 0 || crop.height === 0) {
      onProgress && onProgress(++done, lines.length);
      continue;
    }
    const text = (await run.read(crop)) || "";
    const ord = l.el.attrs.ORDER;
    res.push({ text, bbox: [l.x, l.y, l.x + l.w, l.y + l.h], order: ord === undefined ? idx : parseInt(ord, 10) });
    onProgress && onProgress(++done, lines.length);
  }
  // 안정 정렬(파이썬 list.sort와 같다)
  return res
    .map((r, i) => [r, i])
    .sort((a, b) => a[0].order - b[0].order || a[1] - b[1])
    .map(([r]) => ({ text: r.text, bbox: r.bbox }));
}

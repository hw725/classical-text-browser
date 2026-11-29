/**
 * PaddleOCR PP-OCRv5(한국어) 한 쪽 읽기 — DB 검출 → 정렬 → 잘라 내기 → CTC 인식.
 *
 * 정본(파이썬): 로컬 앱이 쓰는 PaddleOCR 3.7 / PaddleX 3.7.2의 OCR 파이프라인
 *   paddlex/inference/models/text_detection/processors.py   DetResizeForTest·NormalizeImage·DBPostProcess
 *   paddlex/inference/pipelines/components/common/sort_boxes.py          SortQuadBoxes
 *   paddlex/inference/pipelines/components/common/crop_image_regions.py  CropByPolys(quad)
 *   paddlex/inference/models/text_recognition/processors.py OCRReisizeNormImg·CTCLabelDecode
 *   설정값은 paddlex/configs/pipelines/OCR.yaml(limit_side_len 64·limit_type min·max_side_limit 4000,
 *   thresh 0.3·box_thresh 0.6·unclip 1.5, score_thresh 0) — 모델 yml의 resize_long 960이 아니라
 *   파이프라인 값이 이긴다(파이프라인이 limit_side_len을 넘기므로).
 *
 * 셈을 맞춘 자리와 못 맞춘 자리:
 *   - 크기 조정은 OpenCV 쌍선형(resizeCvLinear, 11비트 계수)으로 바이트까지 같다.
 *   - 정규화는 float32 셈 순서(×alpha 다음 +beta, /255 −0.5 /0.5)를 Math.fround로 따른다.
 *   - 상자: 축에 나란한 상자(가로쓰기 대부분)는 minAreaRect·pyclipper 둥근 넓히기·반올림까지 같은 정수가 나온다.
 *     기울어진 상자는 넓히기를 해석식(직사각형을 사방 d만큼)으로 셈한다 — pyclipper의 정수 꼭짓점과 1px 안팎 다를 수 있다.
 *   - 윤곽선: cv2.findContours(RETR_LIST)는 구멍 안쪽 윤곽선도 후보로 내지만 여기서는 바깥 덩어리만 본다
 *     (구멍 윤곽선은 안쪽 확률이 낮아 box_thresh에서 대개 떨어진다).
 *   - 잘라 내기: 축에 나란한 상자는 화소를 그대로 옮긴다(파이썬의 정수 이동 원근 변환과 같다). 기울어진 상자는
 *     3차 보간을 직접 셈한다 — OpenCV warpPerspective의 고정소수점 표와는 다르다.
 *
 * 이 모듈도 onnxruntime을 모른다 — run.detect / run.read를 호출하는 쪽이 넘긴다(node 가짜 모델 시험).
 */

import { resizeCvLinear, rotate90ccw } from "./imageops.js";

const f32 = Math.fround;

/** 파이썬 round() — 반은 짝수로 */
export function pyRound(x) {
  const r = Math.round(x);
  if (Math.abs(x % 1) === 0.5) return 2 * Math.round(x / 2);
  return r;
}

/** Clipper의 Round — 반은 0에서 먼 쪽으로 */
function clipperRound(x) {
  return x < 0 ? Math.ceil(x - 0.5) : Math.floor(x + 0.5);
}

export const PADDLE_DET_DEFAULTS = {
  limitSideLen: 64,
  limitType: "min",
  maxSideLimit: 4000,
  thresh: 0.3,
  boxThresh: 0.6,
  unclipRatio: 1.5,
  maxCandidates: 1000,
};

// ── 검출 전처리 ──────────────────────────────────────────────────

/** DetResizeForTest.resize_image_type0 의 크기 계산. 출력: { resizeW, resizeH } */
export function detResizeShape(w, h, { limitSideLen, limitType, maxSideLimit } = PADDLE_DET_DEFAULTS) {
  let ratio;
  if (limitType === "max") ratio = Math.max(h, w) > limitSideLen ? limitSideLen / (h > w ? h : w) : 1.0;
  else if (limitType === "min") ratio = Math.min(h, w) < limitSideLen ? limitSideLen / (h < w ? h : w) : 1.0;
  else ratio = limitSideLen / Math.max(h, w);
  let rh = Math.trunc(h * ratio);
  let rw = Math.trunc(w * ratio);
  if (Math.max(rh, rw) > maxSideLimit) {
    const r2 = maxSideLimit / Math.max(rh, rw);
    rh = Math.trunc(rh * r2);
    rw = Math.trunc(rw * r2);
  }
  rh = Math.max(Math.trunc(pyRound(rh / 32) * 32), 32);
  rw = Math.max(Math.trunc(pyRound(rw / 32) * 32), 32);
  return { resizeW: rw, resizeH: rh };
}

/**
 * 쪽 이미지(RGB) → 검출 입력 [1,3,H,W] float32. 모델은 BGR을 받는다(DecodeImage img_mode BGR).
 * 출력: { data, width, height }
 */
export function paddleDetPreprocess(img, cfg = PADDLE_DET_DEFAULTS) {
  let src = img;
  if (img.width + img.height < 64) {
    // image_padding: 짧은 쪽을 32까지 0으로 채운다
    const pw = Math.max(32, img.width);
    const ph = Math.max(32, img.height);
    const data = new Uint8Array(pw * ph * 3);
    for (let y = 0; y < img.height; y++) data.set(img.data.subarray(y * img.width * 3, (y + 1) * img.width * 3), y * pw * 3);
    src = { width: pw, height: ph, data };
  }
  const { resizeW, resizeH } = detResizeShape(src.width, src.height, cfg);
  const r = resizeW === src.width && resizeH === src.height ? src : resizeCvLinear(src, resizeW, resizeH);
  const mean = [0.485, 0.456, 0.406];
  const std = [0.229, 0.224, 0.225];
  const scale = 1.0 / 255.0;
  const alpha = std.map((s) => f32(scale / s));
  const beta = mean.map((m, i) => f32(-m / std[i]));
  const n = resizeW * resizeH;
  const out = new Float32Array(3 * n);
  // 입력 채널 c는 BGR의 c번째 — RGB 화소의 (2 − c)번째
  for (let c = 0; c < 3; c++) {
    const sc = 2 - c;
    const a = alpha[c];
    const b = beta[c];
    const base = c * n;
    for (let i = 0; i < n; i++) out[base + i] = f32(f32(r.data[i * 3 + sc] * a) + b);
  }
  return { data: out, width: resizeW, height: resizeH };
}

// ── 기하 도우미 ──────────────────────────────────────────────────

function cross(o, a, b) {
  return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
}

/** 볼록 껍질(반시계, 일직선 점 제거) */
export function convexHull(points) {
  const pts = points.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (pts.length < 3) return pts;
  const lower = [];
  for (const p of pts) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper = [];
  for (let i = pts.length - 1; i >= 0; i--) {
    const p = pts[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  upper.pop();
  lower.pop();
  return lower.concat(upper);
}

/**
 * 최소 넓이 사각형. 출력: { corners: [[x,y]×4](float32), w, h }
 * 축에 나란한 답이 다른 각도와 넓이가 같으면 축에 나란한 쪽을 고른다 — cv2가 축 정렬 사각형에 내는 답과 맞춘다.
 */
export function minAreaRect(points) {
  const hull = convexHull(points);
  if (hull.length === 0) return { corners: [[0, 0], [0, 0], [0, 0], [0, 0]], w: 0, h: 0 };
  if (hull.length < 3) {
    const xs = hull.map((p) => p[0]);
    const ys = hull.map((p) => p[1]);
    return axisRect(Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys));
  }
  const xs = hull.map((p) => p[0]);
  const ys = hull.map((p) => p[1]);
  const ax = axisRect(Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys));
  let best = { area: ax.w * ax.h, rect: ax };
  for (let i = 0; i < hull.length; i++) {
    const p = hull[i];
    const q = hull[(i + 1) % hull.length];
    const dx = q[0] - p[0];
    const dy = q[1] - p[1];
    const len = Math.hypot(dx, dy);
    if (len === 0 || dx === 0 || dy === 0) continue; // 축에 나란한 변은 위의 축 정렬 답과 같다
    const ux = dx / len;
    const uy = dy / len;
    let minU = Infinity;
    let maxU = -Infinity;
    let minV = Infinity;
    let maxV = -Infinity;
    for (const r of hull) {
      const u = r[0] * ux + r[1] * uy;
      const v = -r[0] * uy + r[1] * ux;
      if (u < minU) minU = u;
      if (u > maxU) maxU = u;
      if (v < minV) minV = v;
      if (v > maxV) maxV = v;
    }
    const area = (maxU - minU) * (maxV - minV);
    if (area < best.area - 1e-9) {
      const pt = (u, v) => [f32(u * ux - v * uy), f32(u * uy + v * ux)];
      best = {
        area,
        rect: {
          corners: [pt(minU, minV), pt(maxU, minV), pt(maxU, maxV), pt(minU, maxV)],
          w: maxU - minU,
          h: maxV - minV,
        },
      };
    }
  }
  return best.rect;
}

function axisRect(x0, y0, x1, y1) {
  return {
    corners: [
      [f32(x0), f32(y0)],
      [f32(x1), f32(y0)],
      [f32(x1), f32(y1)],
      [f32(x0), f32(y1)],
    ],
    w: x1 - x0,
    h: y1 - y0,
  };
}

/** get_mini_boxes의 꼭짓점 순서(왼위·오위·오아래·왼아래). 출력: { box, sside } */
export function miniBox(points) {
  const r = minAreaRect(points);
  const p = r.corners.slice().sort((a, b) => a[0] - b[0]); // 파이썬 sorted(key=x)는 안정 정렬
  let i1;
  let i2;
  let i3;
  let i4;
  if (p[1][1] > p[0][1]) {
    i1 = 0;
    i4 = 1;
  } else {
    i1 = 1;
    i4 = 0;
  }
  if (p[3][1] > p[2][1]) {
    i2 = 2;
    i3 = 3;
  } else {
    i2 = 3;
    i3 = 2;
  }
  return { box: [p[i1], p[i2], p[i3], p[i4]], sside: f32(Math.min(r.w, r.h)) };
}

function polyArea(b) {
  let s = 0;
  for (let i = 0; i < b.length; i++) {
    const p = b[i];
    const q = b[(i + 1) % b.length];
    s += p[0] * q[1] - q[0] * p[1];
  }
  return Math.abs(s) / 2;
}

function polyLength(b) {
  let s = 0;
  for (let i = 0; i < b.length; i++) {
    const p = b[i];
    const q = b[(i + 1) % b.length];
    s += Math.hypot(q[0] - p[0], q[1] - p[1]);
  }
  return s;
}

function isAxisRect(b) {
  const xs = new Set(b.map((p) => p[0]));
  const ys = new Set(b.map((p) => p[1]));
  return xs.size <= 2 && ys.size <= 2;
}

/**
 * unclip: 상자를 d = 넓이×비율/둘레 만큼 둥글게 넓힌 뒤 다시 최소 사각형. 출력은 넓힌 점 목록.
 * pyclipper는 좌표를 정수로 잘라(버림) 받고 결과 꼭짓점을 반올림한다.
 */
export function unclip(box, ratio) {
  const d = (polyArea(box) * ratio) / polyLength(box);
  const ib = box.map((p) => [Math.trunc(p[0]), Math.trunc(p[1])]);
  if (isAxisRect(ib)) {
    const xs = ib.map((p) => p[0]);
    const ys = ib.map((p) => p[1]);
    const x0 = clipperRound(Math.min(...xs) - d);
    const y0 = clipperRound(Math.min(...ys) - d);
    const x1 = clipperRound(Math.max(...xs) + d);
    const y1 = clipperRound(Math.max(...ys) + d);
    return [
      [x0, y0],
      [x1, y0],
      [x1, y1],
      [x0, y1],
    ];
  }
  // 기울어진 상자: 중심에서 두 변 방향으로 d만큼씩 넓힌 직사각형(근사)
  const [a, b, , dd] = ib;
  const ux = [b[0] - a[0], b[1] - a[1]];
  const vx = [dd[0] - a[0], dd[1] - a[1]];
  const lu = Math.hypot(...ux) || 1;
  const lv = Math.hypot(...vx) || 1;
  const eu = [(ux[0] / lu) * d, (ux[1] / lu) * d];
  const ev = [(vx[0] / lv) * d, (vx[1] / lv) * d];
  const c = ib;
  return [
    [clipperRound(c[0][0] - eu[0] - ev[0]), clipperRound(c[0][1] - eu[1] - ev[1])],
    [clipperRound(c[1][0] + eu[0] - ev[0]), clipperRound(c[1][1] + eu[1] - ev[1])],
    [clipperRound(c[2][0] + eu[0] + ev[0]), clipperRound(c[2][1] + eu[1] + ev[1])],
    [clipperRound(c[3][0] - eu[0] + ev[0]), clipperRound(c[3][1] - eu[1] + ev[1])],
  ];
}

/** box_score_fast: 상자를 채운 마스크 안의 확률 평균 */
export function boxScoreFast(pred, w, h, box) {
  const xmin = Math.max(0, Math.min(Math.floor(Math.min(...box.map((p) => p[0]))), w - 1));
  const xmax = Math.max(0, Math.min(Math.ceil(Math.max(...box.map((p) => p[0]))), w - 1));
  const ymin = Math.max(0, Math.min(Math.floor(Math.min(...box.map((p) => p[1]))), h - 1));
  const ymax = Math.max(0, Math.min(Math.ceil(Math.max(...box.map((p) => p[1]))), h - 1));
  const poly = box.map((p) => [Math.trunc(p[0] - xmin), Math.trunc(p[1] - ymin)]);
  let sum = 0;
  let n = 0;
  if (isAxisRect(poly)) {
    const px0 = Math.min(...poly.map((p) => p[0]));
    const px1 = Math.max(...poly.map((p) => p[0]));
    const py0 = Math.min(...poly.map((p) => p[1]));
    const py1 = Math.max(...poly.map((p) => p[1]));
    for (let y = Math.max(0, py0); y <= Math.min(ymax - ymin, py1); y++) {
      for (let x = Math.max(0, px0); x <= Math.min(xmax - xmin, px1); x++) {
        sum += pred[(y + ymin) * w + (x + xmin)];
        n++;
      }
    }
  } else {
    for (let y = 0; y <= ymax - ymin; y++) {
      for (let x = 0; x <= xmax - xmin; x++) {
        if (insideOrOn(poly, x, y)) {
          sum += pred[(y + ymin) * w + (x + xmin)];
          n++;
        }
      }
    }
  }
  return n ? sum / n : 0;
}

function insideOrOn(poly, x, y) {
  let sign = 0;
  for (let i = 0; i < poly.length; i++) {
    const c = cross(poly[i], poly[(i + 1) % poly.length], [x, y]);
    if (c === 0) continue;
    const s = c > 0 ? 1 : -1;
    if (sign === 0) sign = s;
    else if (s !== sign) return false;
  }
  return true;
}

/** 이진 지도에서 8방향 연결 덩어리마다 행별 양끝 화소(볼록 껍질 재료)를 모은다. */
export function components(bitmap, w, h) {
  const label = new Int32Array(w * h).fill(-1);
  const out = [];
  const stack = [];
  for (let y0 = 0; y0 < h; y0++) {
    for (let x0 = 0; x0 < w; x0++) {
      const i0 = y0 * w + x0;
      if (!bitmap[i0] || label[i0] >= 0) continue;
      const id = out.length;
      const rows = new Map(); // y → [minX, maxX]
      label[i0] = id;
      stack.push(i0);
      while (stack.length) {
        const i = stack.pop();
        const x = i % w;
        const y = (i - x) / w;
        const r = rows.get(y);
        if (!r) rows.set(y, [x, x]);
        else {
          if (x < r[0]) r[0] = x;
          if (x > r[1]) r[1] = x;
        }
        for (let dy = -1; dy <= 1; dy++) {
          const yy = y + dy;
          if (yy < 0 || yy >= h) continue;
          for (let dx = -1; dx <= 1; dx++) {
            const xx = x + dx;
            if (xx < 0 || xx >= w || (dx === 0 && dy === 0)) continue;
            const j = yy * w + xx;
            if (bitmap[j] && label[j] < 0) {
              label[j] = id;
              stack.push(j);
            }
          }
        }
      }
      const pts = [];
      for (const [y, [a, b]] of rows) {
        pts.push([a, y]);
        if (b !== a) pts.push([b, y]);
      }
      out.push(pts);
    }
  }
  return out;
}

/**
 * DBPostProcess(quad). 입력: 확률 지도(pred, pw×ph), 원본 크기. 출력: [{ box: [[x,y]×4](정수), score }]
 */
export function dbPostprocess(pred, pw, ph, srcW, srcH, cfg = PADDLE_DET_DEFAULTS) {
  const bitmap = new Uint8Array(pw * ph);
  for (let i = 0; i < bitmap.length; i++) bitmap[i] = pred[i] > cfg.thresh ? 1 : 0;
  const comps = components(bitmap, pw, ph).slice(0, cfg.maxCandidates);
  const sx = f32(srcW / pw);
  const sy = f32(srcH / ph);
  const res = [];
  for (const pts of comps) {
    const { box, sside } = miniBox(pts);
    if (sside < 3) continue;
    const score = boxScoreFast(pred, pw, ph, box);
    if (cfg.boxThresh > score) continue;
    const ex = unclip(box, cfg.unclipRatio);
    const m = miniBox(ex);
    if (m.sside < 3 + 2) continue;
    const out = m.box.map((p) => [
      Math.max(0, Math.min(pyRound(f32(p[0] * sx)), srcW)),
      Math.max(0, Math.min(pyRound(f32(p[1] * sy)), srcH)),
    ]);
    res.push({ box: out, score });
  }
  return res;
}

/** SortQuadBoxes: 위→아래, 같은 줄(10px 안)이면 왼→오 */
export function sortQuadBoxes(items) {
  const b = items.slice().sort((p, q) => p.box[0][1] - q.box[0][1] || p.box[0][0] - q.box[0][0]);
  for (let i = 0; i < b.length - 1; i++) {
    for (let j = i; j >= 0; j--) {
      if (Math.abs(b[j + 1].box[0][1] - b[j].box[0][1]) < 10 && b[j + 1].box[0][0] < b[j].box[0][0]) {
        const t = b[j];
        b[j] = b[j + 1];
        b[j + 1] = t;
      } else break;
    }
  }
  return b;
}

// ── 잘라 내기 ────────────────────────────────────────────────────

function cubicW(t) {
  const A = -0.75;
  const x = Math.abs(t);
  if (x <= 1) return ((A + 2) * x - (A + 3)) * x * x + 1;
  if (x < 2) return ((A * x - 5 * A) * x + 8 * A) * x - 4 * A;
  return 0;
}

/** get_minarea_rect_crop → get_rotate_crop_image. 출력: RGB 이미지(세로로 길면 반시계 90°) */
export function cropQuad(img, box) {
  const { box: p } = miniBox(box.map((q) => [Math.trunc(q[0]), Math.trunc(q[1])]));
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const cw = Math.trunc(Math.max(dist(p[0], p[1]), dist(p[2], p[3])));
  const ch = Math.trunc(Math.max(dist(p[0], p[3]), dist(p[1], p[2])));
  const W = Math.max(1, cw);
  const H = Math.max(1, ch);
  const out = new Uint8Array(W * H * 3);
  const iw = img.width;
  const ih = img.height;
  const clampX = (x) => (x < 0 ? 0 : x >= iw ? iw - 1 : x);
  const clampY = (y) => (y < 0 ? 0 : y >= ih ? ih - 1 : y);
  const axis =
    p[0][1] === p[1][1] && p[0][0] === p[3][0] && Number.isInteger(p[0][0]) && Number.isInteger(p[0][1]);
  if (axis) {
    // 정수 이동만 있는 원근 변환 — 화소를 그대로 옮긴다(가장자리는 BORDER_REPLICATE)
    const x0 = p[0][0];
    const y0 = p[0][1];
    for (let y = 0; y < H; y++) {
      const sy = clampY(y0 + y);
      for (let x = 0; x < W; x++) {
        const s = (sy * iw + clampX(x0 + x)) * 3;
        const d = (y * W + x) * 3;
        out[d] = img.data[s];
        out[d + 1] = img.data[s + 1];
        out[d + 2] = img.data[s + 2];
      }
    }
  } else {
    // 대상 (x, y) → 원본: p0 + x·(p1−p0)/W + y·(p3−p0)/H, 3차 보간
    const ux = [(p[1][0] - p[0][0]) / W, (p[1][1] - p[0][1]) / W];
    const vy = [(p[3][0] - p[0][0]) / H, (p[3][1] - p[0][1]) / H];
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const fx = p[0][0] + x * ux[0] + y * vy[0];
        const fy = p[0][1] + x * ux[1] + y * vy[1];
        const ix = Math.floor(fx);
        const iy = Math.floor(fy);
        const d = (y * W + x) * 3;
        for (let c = 0; c < 3; c++) {
          let s = 0;
          for (let m = -1; m <= 2; m++) {
            const wy = cubicW(fy - (iy + m));
            const row = clampY(iy + m) * iw;
            for (let n = -1; n <= 2; n++) s += wy * cubicW(fx - (ix + n)) * img.data[(row + clampX(ix + n)) * 3 + c];
          }
          out[d + c] = s < 0 ? 0 : s > 255 ? 255 : Math.round(s);
        }
      }
    }
  }
  const crop = { width: W, height: H, data: out };
  return H / W >= 1.5 ? rotate90ccw(crop) : crop;
}

// ── 인식 ─────────────────────────────────────────────────────────

/**
 * OCRReisizeNormImg.resize(한 장씩). 출력: { data [1,3,48,W] float32, width }
 */
export function paddleRecPreprocess(crop, { height = 48, baseWidth = 320, maxWidth = 3200 } = {}) {
  const maxWh = Math.max(baseWidth / height, crop.width / crop.height);
  let imgW = Math.trunc(height * maxWh);
  let resizedW;
  let r;
  if (imgW > maxWidth) {
    r = resizeCvLinear(crop, maxWidth, height);
    resizedW = maxWidth;
    imgW = maxWidth;
  } else {
    const ratio = crop.width / crop.height;
    const c = Math.ceil(height * ratio);
    resizedW = c > imgW ? imgW : c;
    r = resizeCvLinear(crop, resizedW, height);
  }
  const n = height * imgW;
  const out = new Float32Array(3 * n); // 오른쪽 나머지는 0으로 채운다
  for (let c = 0; c < 3; c++) {
    const sc = 2 - c; // BGR
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < resizedW; x++) {
        const v = r.data[(y * resizedW + x) * 3 + sc];
        out[c * n + y * imgW + x] = f32(f32(f32(v / 255) - 0.5) / 0.5);
      }
    }
  }
  return { data: out, width: imgW, height };
}

/**
 * CTC 탐욕 풀이. 입력: probs [T, C], 글자표(사전, blank·공백 제외).
 * 글자 번호: 0 = blank, 1..N = 사전, N+1 = 공백(use_space_char). 출력: { text, score }
 */
export function ctcDecode(probs, T, C, dict) {
  let text = "";
  let sum = 0;
  let n = 0;
  let prev = -1;
  for (let t = 0; t < T; t++) {
    let best = 0;
    let bv = probs[t * C];
    for (let c = 1; c < C; c++) {
      const v = probs[t * C + c];
      if (v > bv) {
        bv = v;
        best = c;
      }
    }
    if (best !== 0 && best !== prev) {
      text += best <= dict.length ? dict[best - 1] : " ";
      sum += bv;
      n++;
    }
    prev = best;
  }
  return { text, score: n ? sum / n : 0 };
}

/**
 * 한 쪽. run.detect({data,width,height}) → { data(pred), width, height }
 *       run.read({data,width,height}) → { data(probs), T, C }
 * 출력: [{ text, score, box, bbox }] — 파이프라인 순서(SortQuadBoxes).
 */
export async function paddlePage(img, run, dict, onProgress, cfg = PADDLE_DET_DEFAULTS) {
  const det = paddleDetPreprocess(img, cfg);
  if (onProgress) onProgress({ stage: "detect" });
  const pred = await run.detect(det);
  const boxes = sortQuadBoxes(dbPostprocess(pred.data, pred.width, pred.height, img.width, img.height, cfg));
  const lines = [];
  for (let i = 0; i < boxes.length; i++) {
    if (onProgress) onProgress({ stage: "read", done: i, total: boxes.length });
    const crop = cropQuad(img, boxes[i].box);
    const x = paddleRecPreprocess(crop);
    const out = await run.read(x);
    const { text, score } = ctcDecode(out.data, out.T, out.C, dict);
    const xs = boxes[i].box.map((p) => p[0]);
    const ys = boxes[i].box.map((p) => p[1]);
    lines.push({
      text,
      score,
      box: boxes[i].box,
      bbox: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)],
    });
  }
  if (onProgress) onProgress({ stage: "read", done: boxes.length, total: boxes.length });
  return lines;
}

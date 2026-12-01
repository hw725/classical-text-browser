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
import { ctcCuts } from "./charbox.js";

const f32 = Math.fround;

/** 파이썬 round() — 반은 짝수로 */
export function pyRound(x) {
  const r = Math.round(x);
  if (Math.abs(x % 1) === 0.5) return 2 * Math.round(x / 2);
  return r;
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

// ── OpenCV 4.10 cv::minAreaRect · RotatedRect::points 옮김 ─────────────
// 원본: modules/imgproc/src/rotcalipers.cpp(rotatingCalipers·minAreaRect), modules/core/src/types.cpp(points).
// C++의 float 셈을 한 단계마다 f32로 자르고, double로 하는 셈은 그대로 둔다 — 그래야 꼭짓점이 비트까지 같다.
// 왜 이렇게까지 하는가: 다음 단계(unclip)가 꼭짓점을 정수로 **자른다**(pyclipper). 글줄 상자 꼭짓점은
// 91.97·92.005처럼 정수 바로 옆에 붙는 일이 흔해, 소수 셋째 자리 차이가 1px 차이로 커진다(2026-11-29 실측:
// 근사 셈일 때 60상자 중 36개만 비트 일치, 최종 상자 37/60 일치).
// 볼록 껍질은 이 파일의 convexHull을 쓴다 — 시작점·방향이 cv2와 달라도 결과가 같았다(910가지 순환·역순 실측).

const FLT_MAX = 3.4028234663852886e38;

/**
 * cv::convexHull(clockwise=false)이 내는 **순서**까지 맞춘 볼록 껍질.
 * 방향: 화면 좌표(y 아래)로 시계 방향(cv2 Sklansky와 같다 — 2026-11-29 cv2 4.10 실측).
 * 시작점: cv2는 껍질 꼭짓점의 입력 번호가 차례로 오르거나 내리게 순환 이동한다.
 *   order "contour": 입력이 cv2.findContours 윤곽선이라고 본다 — 윤곽선은 맨 위·맨 왼 화소에서 시작해
 *     화면 반시계로 돈다. 그래서 껍질은 그 꼭짓점(v0)의 시계 방향 다음에서 시작해 v0로 끝난다.
 *     (이 파일의 components()는 윤곽선 대신 행 양끝 점을 주므로 번호 대신 이 규칙을 쓴다.)
 *   order "input": 입력 순서의 번호로 cv2의 순환 이동을 그대로 한다.
 * 왜 순서까지: 넓이가 같은 후보가 여럿이면(축에 나란한 상자에서 흔하다) 회전 캘리퍼스가 마지막 것을 고르는데,
 * 어느 것이 마지막인지가 시작점에 달렸고, 고른 변에 따라 꼭짓점이 781과 780.99988로 갈린다.
 */
export function cvHull(points, order = "input") {
  const n = points.length;
  const idx = points.map((_, i) => i).sort((a, b) => points[a][0] - points[b][0] || points[a][1] - points[b][1] || a - b);
  const cr = (o, a, b) =>
    (points[a][0] - points[o][0]) * (points[b][1] - points[o][1]) - (points[a][1] - points[o][1]) * (points[b][0] - points[o][0]);
  // 같은 점은 하나만(cv2도 겹친 점을 껍질에 두 번 넣지 않는다)
  const uniq = idx.filter((v, i) => i === 0 || points[v][0] !== points[idx[i - 1]][0] || points[v][1] !== points[idx[i - 1]][1]);
  if (uniq.length < 3) return uniq.map((i) => points[i]);
  const lower = [];
  for (const p of uniq) {
    while (lower.length >= 2 && cr(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper = [];
  for (let i = uniq.length - 1; i >= 0; i--) {
    const p = uniq[i];
    while (upper.length >= 2 && cr(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  upper.pop();
  lower.pop();
  let h = lower.concat(upper); // 화면 시계 방향
  if (h.length < 3) return h.map((i) => points[i]);
  if (order === "contour") {
    let v0 = 0;
    for (let i = 1; i < h.length; i++) {
      const p = points[h[i]];
      const q = points[h[v0]];
      if (p[1] < q[1] || (p[1] === q[1] && p[0] < q[0])) v0 = i;
    }
    const s = (v0 + 1) % h.length;
    h = h.slice(s).concat(h.slice(0, s));
  } else {
    // convhull.cpp 끝의 순환 이동을 그대로
    const m = h.length;
    let minI = 0;
    let maxI = 0;
    let lt = 0;
    let broke = false;
    for (let i = 1; i < m; i++) {
      lt += h[i - 1] < h[i] ? 1 : 0;
      if (lt > 1 && lt <= i - 2) {
        broke = true;
        break;
      }
      if (h[i] < h[minI]) minI = i;
      if (h[i] > h[maxI]) maxI = i;
    }
    const mm = Math.abs(maxI - minI);
    if (!broke && (mm === 1 || mm === m - 1) && (lt <= 1 || lt >= m - 2)) {
      const asc = (maxI + 1) % m === minI;
      const i0 = asc ? minI : maxI;
      if (i0 > 0) {
        const r = h.slice(i0).concat(h.slice(0, i0));
        let ok = true;
        for (let i = 0; i < m - 1; i++) if (asc !== r[i] < r[i + 1]) ok = false;
        if (ok) h = r;
      }
    }
  }
  return h.map((i) => points[i]);
}

/** 입력: 점 목록(정수 또는 float32). 출력: { cx, cy, w, h, angle(도) } — 모두 float32 값 */
export function cvMinAreaRect(points, order = "input") {
  const P = cvHull(points, order).map((p) => [f32(p[0]), f32(p[1])]);
  const n = P.length;
  if (n === 0) return { cx: 0, cy: 0, w: 0, h: 0, angle: 0 };
  if (n === 1) return { cx: P[0][0], cy: P[0][1], w: 0, h: 0, angle: 0 };
  if (n === 2) {
    const dx = f32(P[1][0] - P[0][0]);
    const dy = f32(P[1][1] - P[0][1]);
    const a = f32(Math.atan2(dy, dx));
    return {
      cx: f32(f32(P[0][0] + P[1][0]) * 0.5),
      cy: f32(f32(P[0][1] + P[1][1]) * 0.5),
      w: f32(Math.sqrt(dx * dx + dy * dy)),
      h: 0,
      angle: f32(f32(a * 180) / Math.PI),
    };
  }
  // rotatingCalipers(CALIPERS_MINAREARECT)
  const vx = new Array(n);
  const vy = new Array(n);
  const inv = new Array(n);
  let left = 0;
  let bottom = 0;
  let right = 0;
  let top = 0;
  let pt0 = P[0];
  let leftX = pt0[0];
  let rightX = pt0[0];
  let topY = pt0[1];
  let bottomY = pt0[1];
  for (let i = 0; i < n; i++) {
    if (pt0[0] < leftX) (leftX = pt0[0]), (left = i);
    if (pt0[0] > rightX) (rightX = pt0[0]), (right = i);
    if (pt0[1] > topY) (topY = pt0[1]), (top = i);
    if (pt0[1] < bottomY) (bottomY = pt0[1]), (bottom = i);
    const pt = P[i + 1 < n ? i + 1 : 0];
    const dx = f32(pt[0] - pt0[0]);
    const dy = f32(pt[1] - pt0[1]);
    vx[i] = dx;
    vy[i] = dy;
    inv[i] = f32(1 / Math.sqrt(dx * dx + dy * dy));
    pt0 = pt;
  }
  let orientation = 0;
  {
    let ax = vx[n - 1];
    let ay = vy[n - 1];
    for (let i = 0; i < n; i++) {
      const c = ax * vy[i] - ay * vx[i];
      if (c !== 0) {
        orientation = c > 0 ? 1 : -1;
        break;
      }
      ax = vx[i];
      ay = vy[i];
    }
  }
  let baseA = orientation;
  let baseB = 0;
  const seq = [bottom, right, top, left];
  let minarea = FLT_MAX;
  let buf = null;
  // firstVecIsRight(v1, v2): rotate90CW(v1)·v2 < 0 (float)
  const isRight = (a, b) => f32(f32(a[1] * b[0]) + f32(-a[0] * b[1])) < 0;
  for (let k = 0; k < n; k++) {
    const rot = [
      [vx[seq[0]], vy[seq[0]]],
      [vy[seq[1]], -vx[seq[1]]],
      [-vx[seq[2]], -vy[seq[2]]],
      [-vy[seq[3]], vx[seq[3]]],
    ];
    let main = 0;
    for (let i = 1; i < 4; i++) if (isRight(rot[i], rot[main])) main = i;
    const pi = seq[main];
    const lx = f32(vx[pi] * inv[pi]);
    const ly = f32(vy[pi] * inv[pi]);
    if (main === 0) (baseA = lx), (baseB = ly);
    else if (main === 1) (baseA = ly), (baseB = -lx);
    else if (main === 2) (baseA = -lx), (baseB = -ly);
    else (baseA = -ly), (baseB = lx);
    seq[main] = seq[main] + 1 === n ? 0 : seq[main] + 1;
    let dx = f32(P[seq[1]][0] - P[seq[3]][0]);
    let dy = f32(P[seq[1]][1] - P[seq[3]][1]);
    const width = f32(f32(dx * baseA) + f32(dy * baseB));
    dx = f32(P[seq[2]][0] - P[seq[0]][0]);
    dy = f32(P[seq[2]][1] - P[seq[0]][1]);
    const height = f32(f32(-dx * baseB) + f32(dy * baseA));
    const area = f32(width * height);
    if (area <= minarea) {
      minarea = area;
      buf = { left: seq[3], a: baseA, w: width, b: baseB, h: height, bottom: seq[0] };
    }
  }
  const A1 = buf.a;
  const B1 = buf.b;
  const A2 = -buf.b;
  const B2 = buf.a;
  const pl = P[buf.left];
  const pb = P[buf.bottom];
  const C1 = f32(f32(A1 * pl[0]) + f32(pl[1] * B1));
  const C2 = f32(f32(A2 * pb[0]) + f32(pb[1] * B2));
  const idet = f32(1 / f32(f32(A1 * B2) - f32(A2 * B1)));
  const px = f32(f32(f32(C1 * B2) - f32(C2 * B1)) * idet);
  const py = f32(f32(f32(A1 * C2) - f32(A2 * C1)) * idet);
  const o1x = f32(A1 * buf.w);
  const o1y = f32(B1 * buf.w);
  const o2x = f32(A2 * buf.h);
  const o2y = f32(B2 * buf.h);
  const a = f32(Math.atan2(o1y, o1x));
  return {
    cx: f32(px + f32(f32(o1x + o2x) * 0.5)),
    cy: f32(py + f32(f32(o1y + o2y) * 0.5)),
    w: f32(Math.sqrt(o1x * o1x + o1y * o1y)),
    h: f32(Math.sqrt(o2x * o2x + o2y * o2y)),
    angle: f32(f32(a * 180) / Math.PI),
  };
}

/** cv2.boxPoints(RotatedRect::points). 출력: [[x,y]×4] float32 */
export function cvBoxPoints({ cx, cy, w, h, angle }) {
  const t = (angle * Math.PI) / 180;
  const b = f32(f32(Math.cos(t)) * 0.5);
  const a = f32(f32(Math.sin(t)) * 0.5);
  const p0 = [f32(f32(cx - f32(a * h)) - f32(b * w)), f32(f32(cy + f32(b * h)) - f32(a * w))];
  const p1 = [f32(f32(cx + f32(a * h)) - f32(b * w)), f32(f32(cy - f32(b * h)) - f32(a * w))];
  const p2 = [f32(f32(2 * cx) - p0[0]), f32(f32(2 * cy) - p0[1])];
  const p3 = [f32(f32(2 * cx) - p1[0]), f32(f32(2 * cy) - p1[1])];
  return [p0, p1, p2, p3];
}

/** get_mini_boxes의 꼭짓점 순서(왼위·오위·오아래·왼아래). 출력: { box, sside } */
export function miniBox(points, order = "input") {
  const r = cvMinAreaRect(points, order);
  const p = cvBoxPoints(r).sort((a, b) => a[0] - b[0]); // 파이썬 sorted(key=x)는 안정 정렬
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

/** cv2.contourArea(float32 점) — double로 모은다 */
function cvContourArea(b) {
  let a = 0;
  let prev = b[b.length - 1];
  for (const p of b) {
    a += prev[0] * p[1] - prev[1] * p[0];
    prev = p;
  }
  return Math.abs(a * 0.5);
}

/** cv2.arcLength(float32 점, 닫힘) — 변마다 float로 셈하고 double로 모은다 */
function cvArcLength(b) {
  let s = 0;
  let prev = b[b.length - 1];
  for (const p of b) {
    const dx = f32(p[0] - prev[0]);
    const dy = f32(p[1] - prev[1]);
    s += f32(Math.sqrt(f32(f32(dx * dx) + f32(dy * dy))));
    prev = p;
  }
  return s;
}

/**
 * Clipper 6.4.2 ClipperOffset(JT_ROUND, ET_CLOSEDPOLYGON) 옮김 — AddPath·FixOrientations·DoOffset·OffsetPoint·DoRound.
 * 원본: pyclipper가 품은 clipper.cpp(Angus Johnson, Boost Software License). 끝의 합집합(정리) 단계는 옮기지 않는다:
 * 그 단계는 겹친 점·한 줄 위의 점을 지울 뿐이라, 뒤따르는 최소 사각형(볼록 껍질)에는 영향이 없다.
 * 입력: 정수 꼭짓점, 출력: 정수 점 목록.
 */
export function clipperOffsetRound(path, delta) {
  const same = (p, q) => p[0] === q[0] && p[1] === q[1];
  let highI = path.length - 1;
  if (highI < 0) return [];
  while (highI > 0 && same(path[0], path[highI])) highI--;
  const c = [path[0]];
  for (let i = 1; i <= highI; i++) if (!same(c[c.length - 1], path[i])) c.push(path[i]);
  if (c.length < 3) return [];
  // FixOrientations: Area(poly) < 0 이면 뒤집는다
  let area = 0;
  for (let i = 0, j = c.length - 1; i < c.length; j = i++) area += (c[j][0] + c[i][0]) * (c[j][1] - c[i][1]);
  if (!(-area * 0.5 >= 0)) c.reverse();
  if (delta > -1e-20 && delta < 1e-20) return c;
  const ad = Math.abs(delta);
  const y = 0.25 > ad * 0.25 ? ad * 0.25 : 0.25; // ArcTolerance 0.25(기본)
  let steps = Math.PI / Math.acos(1 - y / ad);
  if (steps > ad * Math.PI) steps = ad * Math.PI;
  let sin = Math.sin((2 * Math.PI) / steps);
  const cos = Math.cos((2 * Math.PI) / steps);
  const stepsPerRad = steps / (2 * Math.PI);
  if (delta < 0) sin = -sin;
  const round = (v) => (v < 0 ? Math.trunc(v - 0.5) : Math.trunc(v + 0.5));
  const len = c.length;
  const nx = new Array(len);
  const ny = new Array(len);
  for (let j = 0; j < len; j++) {
    const a = c[j];
    const b = c[j + 1 < len ? j + 1 : 0];
    if (a[0] === b[0] && a[1] === b[1]) {
      nx[j] = 0;
      ny[j] = 0;
      continue;
    }
    let dx = b[0] - a[0];
    let dy = b[1] - a[1];
    const f = 1 / Math.sqrt(dx * dx + dy * dy);
    dx *= f;
    dy *= f;
    nx[j] = dy;
    ny[j] = -dx;
  }
  const out = [];
  let k = len - 1;
  for (let j = 0; j < len; j++) {
    const s = c[j];
    let sinA = nx[k] * ny[j] - nx[j] * ny[k];
    if (Math.abs(sinA * delta) < 1.0) {
      const cosA = nx[k] * nx[j] + ny[j] * ny[k];
      if (cosA > 0) {
        out.push([round(s[0] + nx[k] * delta), round(s[1] + ny[k] * delta)]);
        continue; // 원본도 여기서 k를 바꾸지 않고 돌아간다
      }
    } else if (sinA > 1.0) sinA = 1.0;
    else if (sinA < -1.0) sinA = -1.0;
    if (sinA * delta < 0) {
      out.push([round(s[0] + nx[k] * delta), round(s[1] + ny[k] * delta)]);
      out.push([s[0], s[1]]);
      out.push([round(s[0] + nx[j] * delta), round(s[1] + ny[j] * delta)]);
    } else {
      // DoRound
      const a = Math.atan2(sinA, nx[k] * nx[j] + ny[k] * ny[j]);
      const n = Math.max(round(stepsPerRad * Math.abs(a)), 1);
      let X = nx[k];
      let Y = ny[k];
      for (let i = 0; i < n; i++) {
        out.push([round(s[0] + X * delta), round(s[1] + Y * delta)]);
        const X2 = X;
        X = X * cos - sin * Y;
        Y = X2 * sin + Y * cos;
      }
      out.push([round(s[0] + nx[j] * delta), round(s[1] + ny[j] * delta)]);
    }
    k = j;
  }
  // 끝의 합집합 단계가 하는 일 둘을 따른다(규칙은 pyclipper 출력에서 잰 것 — tests/test_web_static.py가
  // 무작위 상자로 pyclipper와 대조한다):
  //  ① 겹친 점과 한 직선 위의 가운데 점을 지운다(Clipper FixupOutPolygon, PreserveCollinear 끔).
  //  ② 시작점을 y가 가장 작은 꼭짓점(같으면 x가 큰 쪽) 다음으로 돌린다. 시작점이 뒤따르는 최소 사각형
  //     (cv2 볼록 껍질의 입력 순서)에서 넓이 동점 판정을 가르므로 맞춘다.
  for (let changed = true; changed && out.length >= 3; ) {
    changed = false;
    for (let i = 0; i < out.length && out.length >= 3; i++) {
      const p = out[(i + out.length - 1) % out.length];
      const c = out[i];
      const q = out[(i + 1) % out.length];
      if ((p[0] - c[0]) * (q[1] - c[1]) - (p[1] - c[1]) * (q[0] - c[0]) === 0) {
        out.splice(i, 1);
        changed = true;
        i--;
      }
    }
  }
  let top = 0;
  for (let i = 1; i < out.length; i++) {
    if (out[i][1] < out[top][1] || (out[i][1] === out[top][1] && out[i][0] > out[top][0])) top = i;
  }
  const s = (top + 1) % out.length;
  return out.slice(s).concat(out.slice(0, s));
}

/**
 * unclip: 상자를 d = 넓이×비율/둘레 만큼 둥글게 넓힌다(DBPostProcess.unclip). 출력은 넓힌 점 목록(정수).
 * pyclipper는 좌표를 정수로 잘라(버림, 0 쪽으로) 받는다.
 */
export function unclip(box, ratio) {
  const d = (cvContourArea(box) * ratio) / cvArcLength(box);
  return clipperOffsetRound(
    box.map((p) => [Math.trunc(p[0]), Math.trunc(p[1])]),
    d,
  );
}

function isAxisRect(b) {
  const xs = new Set(b.map((p) => p[0]));
  const ys = new Set(b.map((p) => p[1]));
  return xs.size <= 2 && ys.size <= 2;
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
    const { box, sside } = miniBox(pts, "contour"); // 파이썬은 윤곽선을 넣는다 — 껍질 순서를 윤곽선 규칙으로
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
  // np.linalg.norm(float32 차) — float32로 셈한다(꼭짓점이 float32라 결과도 float32)
  const dist = (a, b) => {
    const dx = f32(a[0] - b[0]);
    const dy = f32(a[1] - b[1]);
    return f32(Math.sqrt(f32(f32(dx * dx) + f32(dy * dy))));
  };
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
  // textWidth: 글이 실제로 놓인 폭(나머지는 0 채움) — CTC 시점을 조각 안 자리로 바꿀 때 쓴다
  return { data: out, width: imgW, height, textWidth: resizedW };
}

/**
 * CTC 탐욕 풀이. 입력: probs [T, C], 글자표(사전, blank·공백 제외).
 * 글자 번호: 0 = blank, 1..N = 사전, N+1 = 공백(use_space_char).
 * 출력: { text, score, conf } — conf는 글자마다(코드포인트 하나에 하나) 그 자리의 가장 큰 확률.
 *   score(PaddleX rec_score)는 그 평균이다. 줄별 교정에서 확신 낮은 글자에 밑줄을 긋는 데 쓴다.
 */
export function ctcDecode(probs, T, C, dict) {
  let text = "";
  let sum = 0;
  let n = 0;
  let prev = -1;
  const conf = [];
  // 글자마다 [첫 시점, 끝 시점] — 글자 상자의 자리(charbox.js ctcCuts). 코드포인트마다 하나
  const spans = [];
  let open = null;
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
      const ch = best <= dict.length ? dict[best - 1] : " ";
      text += ch;
      // 사전 항목 하나가 코드포인트 여럿일 수 있다(드물다) — 코드포인트마다 같은 값을 둔다
      open = [];
      for (let k = Array.from(ch).length; k > 0; k--) {
        conf.push(bv);
        const sp = [t, t];
        spans.push(sp);
        open.push(sp);
      }
      sum += bv;
      n++;
    } else if (best !== 0 && open) for (const sp of open) sp[1] = t;
    if (best === 0) open = null;
    prev = best;
  }
  return { text, score: n ? sum / n : 0, conf, spans };
}

/** PaddleX OCR.yaml의 인식 묶음 크기 */
export const PADDLE_REC_BATCH = 6;

/**
 * 인식 묶음 짜기 — PaddleX OCR 파이프라인을 따른다: 조각을 가로세로비(너비/높이)로 안정 정렬해 6개씩 묶고,
 * 묶음 안의 조각은 각자 크기를 맞춘 뒤 가장 넓은 조각에 맞춰 오른쪽을 0으로 채운다(ToBatch).
 * 왜 따르는가: 인식 모델은 채운 자리까지 보고 답한다 — 한 줄씩 읽으면 같은 줄도 확신도·글이 조금 달라진다.
 * 입력: crops [{width,height,data}], 출력: [{ ids: [원래 번호…], data [n,3,48,W], width, height, n }]
 */
export function paddleRecBatches(crops, batchSize = PADDLE_REC_BATCH, recCfg = {}) {
  const order = crops.map((c, i) => ({ i, r: c.width / c.height })).sort((a, b) => a.r - b.r);
  const out = [];
  for (let s = 0; s < order.length; s += batchSize) {
    const ids = order.slice(s, s + batchSize).map((o) => o.i);
    const xs = ids.map((i) => paddleRecPreprocess(crops[i], recCfg));
    const W = Math.max(...xs.map((x) => x.width));
    const H = xs[0].height;
    const data = new Float32Array(ids.length * 3 * H * W);
    xs.forEach((x, b) => {
      for (let c = 0; c < 3; c++)
        for (let y = 0; y < H; y++) {
          const src = (c * H + y) * x.width;
          data.set(x.data.subarray(src, src + x.width), ((b * 3 + c) * H + y) * W);
        }
    });
    out.push({ ids, data, width: W, height: H, n: ids.length, textWidths: xs.map((x) => x.textWidth) });
  }
  return out;
}

/**
 * 한 쪽. run.detect({data,width,height}) → { data(pred), width, height }
 *       run.read({data,width,height,n}) → { data(probs [n,T,C]), T, C }
 * 출력: [{ text, score, box, bbox }] — 파이프라인 순서(SortQuadBoxes).
 */
export async function paddlePage(img, run, dict, onProgress, cfg = PADDLE_DET_DEFAULTS) {
  const det = paddleDetPreprocess(img, cfg);
  if (onProgress) onProgress({ stage: "detect" });
  const pred = await run.detect(det);
  const boxes = sortQuadBoxes(dbPostprocess(pred.data, pred.width, pred.height, img.width, img.height, cfg));
  const crops = boxes.map((b) => cropQuad(img, b.box));
  const res = new Array(boxes.length);
  let done = 0;
  for (const batch of paddleRecBatches(crops)) {
    if (onProgress) onProgress({ stage: "read", done, total: boxes.length });
    const out = await run.read(batch);
    const per = out.T * out.C;
    batch.ids.forEach((id, b) => {
      res[id] = ctcDecode(out.data.subarray(b * per, (b + 1) * per), out.T, out.C, dict);
      // 시점 하나의 폭 = 묶음 입력 폭 / 시점 수. 조각을 돌렸으면(세로 줄) 조각의 가로가 원래 위→아래다
      res[id].ctc = ctcCuts(res[id].spans, batch.width / out.T, batch.textWidths[b]);
    });
    done += batch.n;
  }
  if (onProgress) onProgress({ stage: "read", done: boxes.length, total: boxes.length });
  return boxes.map((b, i) => {
    const xs = b.box.map((p) => p[0]);
    const ys = b.box.map((p) => p[1]);
    return {
      text: res[i].text,
      score: res[i].score,
      conf: res[i].conf,
      ctc: res[i].ctc,
      box: b.box,
      bbox: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)],
    };
  });
}

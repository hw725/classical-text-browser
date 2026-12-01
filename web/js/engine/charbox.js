/**
 * 글자 상자 — 줄 상자 안에서 글자 하나하나의 자리를 정한다.
 *
 * 왜: 사용자 지시(2026-12-01 재확인) — 《가능한 한 글자 단위까지, 도저히 안 될 때만 줄 단위》. 판정 차례:
 *   1. ctc   — 인식기가 글자를 낸 자리(PaddleOCR CTC 시점). 실제로 그 글자를 본 위치다.
 *   2. ink   — 줄 그림의 먹 분포. 글자 수만큼 고르게 나눈 자리 근처에서 먹이 가장 적은 곳(글자 사이 틈)을 자른다.
 *              NDL 엔진(PARSeq)은 글자 위치를 내지 않으므로 이것이 최선이다.
 *   3. even  — 그림이 없거나 먹 대비가 없으면 줄 상자를 글자 수로 똑같이 나눈다(로컬 앱 옛 PaddleOCR 방식).
 *   4. null  — 글자를 나눌 수 없는 줄(이체자 선택자·결합 문자)은 줄 단위로 둔다.
 * 로컬 앱 `src/ocr/char_boxes.py`가 같은 규칙을 파이썬으로 갖는다 — 한쪽을 바꾸면 다른 쪽도 바꾼다
 * (`tests/test_char_boxes.py`가 같은 합성 그림으로 두 쪽 결과를 맞춰 본다).
 */

// 앞 글자에 붙어 한 글자를 이루는 코드포인트 — 이체자 선택자(IVS VS17~256, VS1~16)와 결합 부호(Mn·Mc·Me)
const JOINS_PREVIOUS = /[\u{E0100}-\u{E01EF}\u{FE00}-\u{FE0F}\p{M}]/u;

/** 줄이 세로인가 — 상자가 폭의 1.5배 넘게 길면 세로(PaddleOCR이 조각을 돌리는 기준과 같다) */
export function lineIsVertical(bbox) {
  return bbox[3] - bbox[1] >= 1.5 * (bbox[2] - bbox[0]);
}

/** 균등 분할 자리(0~1 비율). n+1개 */
export function evenCuts(n) {
  return Array.from({ length: n + 1 }, (_, k) => k / n);
}

/**
 * CTC 시점으로 자른 자리(0~1, 조각 안 글 폭 기준). spans: 글자마다 [첫 시점, 끝 시점](끝 포함).
 * frameW: 시점 하나가 모델 입력에서 차지하는 폭(px), textW: 조각 글이 모델 입력에서 차지하는 폭(px).
 * 글자 사이는 앞 글자 끝과 뒷 글자 시작의 가운데, 양 끝은 글자 간격의 절반만큼 넓힌다.
 */
export function ctcCuts(spans, frameW, textW) {
  const n = spans.length;
  if (!n || !(textW > 0)) return null;
  const centers = spans.map(([s, e]) => ((s + e + 1) / 2) * frameW);
  const gaps = [];
  for (let k = 1; k < n; k++) gaps.push(centers[k] - centers[k - 1]);
  gaps.sort((a, b) => a - b);
  const half = n > 1 ? gaps[Math.floor((gaps.length - 1) / 2)] / 2 : textW / 2;
  const px = [Math.max(0, centers[0] - half)];
  for (let k = 1; k < n; k++) px.push(((spans[k - 1][1] + 1) * frameW + spans[k][0] * frameW) / 2);
  px.push(Math.min(textW, centers[n - 1] + half));
  const cuts = px.map((v) => Math.min(1, Math.max(0, v / textW)));
  for (let k = 1; k < cuts.length; k++) if (cuts[k] < cuts[k - 1]) cuts[k] = cuts[k - 1];
  return cuts;
}

/** Otsu 문턱(256칸 막대그림). 대비가 없으면(최대−최소 < 40) null */
export function otsu(hist, total) {
  let lo = 0;
  while (lo < 256 && !hist[lo]) lo++;
  let hi = 255;
  while (hi >= 0 && !hist[hi]) hi--;
  if (hi - lo < 40) return null;
  let sumAll = 0;
  for (let i = 0; i < 256; i++) sumAll += i * hist[i];
  let wB = 0;
  let sumB = 0;
  let best = -1;
  let thr = lo;
  for (let t = 0; t < 256; t++) {
    wB += hist[t];
    if (!wB) continue;
    const wF = total - wB;
    if (!wF) break;
    sumB += t * hist[t];
    const mB = sumB / wB;
    const mF = (sumAll - sumB) / wF;
    const v = wB * wF * (mB - mF) * (mB - mF);
    if (v > best) {
      best = v;
      thr = t;
    }
  }
  return thr;
}

/**
 * 먹 분포(읽는 축을 따라 칸마다 어두운 화소 수). 입력 img {width,height,data RGB}, 정수로 자른 줄 상자.
 * 출력: { profile: Int32Array(L), cross } 또는 대비가 없으면 null.
 */
export function inkProfile(img, bbox, vertical) {
  const x0 = Math.max(0, Math.floor(bbox[0]));
  const y0 = Math.max(0, Math.floor(bbox[1]));
  const x1 = Math.min(img.width, Math.ceil(bbox[2]));
  const y1 = Math.min(img.height, Math.ceil(bbox[3]));
  if (x1 - x0 < 1 || y1 - y0 < 1) return null;
  const w = x1 - x0;
  const h = y1 - y0;
  const gray = new Uint8Array(w * h);
  const hist = new Int32Array(256);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const s = ((y0 + y) * img.width + x0 + x) * 3;
      const g = Math.floor((img.data[s] + img.data[s + 1] + img.data[s + 2]) / 3);
      gray[y * w + x] = g;
      hist[g]++;
    }
  const thr = otsu(hist, w * h);
  if (thr === null) return null;
  const L = vertical ? h : w;
  const profile = new Int32Array(L);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) if (gray[y * w + x] <= thr) profile[vertical ? y : x]++;
  return { profile, cross: vertical ? w : h };
}

/**
 * 먹 분포로 자른 자리(0~1). n 글자. 글이 줄 상자 한쪽에 몰려 있으면 먹이 있는 구간(extent) 안에서 나눈다.
 * 각 자름은 고른 자리 ±0.4칸 안에서 《부드럽게 한 먹 + 고른 자리에서 멀어진 만큼의 벌점》이 가장 작은 곳이다.
 */
export function inkCuts(profile, cross, n) {
  const L = profile.length;
  if (!L || n < 1) return null;
  const minInk = Math.max(1, Math.round(0.05 * cross));
  let a = 0;
  while (a < L && profile[a] < minInk) a++;
  let b = L;
  while (b > a && profile[b - 1] < minInk) b--;
  if (b - a < 0.25 * L) {
    a = 0;
    b = L;
  }
  const pitch = (b - a) / n;
  const cuts = [a];
  if (n > 1) {
    const r = Math.max(1, Math.round(pitch * 0.08));
    const sm = new Float64Array(L);
    let maxS = 0;
    for (let i = 0; i < L; i++) {
      let s = 0;
      let c = 0;
      for (let j = Math.max(0, i - r); j <= Math.min(L - 1, i + r); j++) {
        s += profile[j];
        c++;
      }
      sm[i] = s / c;
      if (sm[i] > maxS) maxS = sm[i];
    }
    for (let k = 1; k < n; k++) {
      const c = a + k * pitch;
      const lo = Math.max(cuts[k - 1] + 0.3 * pitch, c - 0.4 * pitch);
      const hi = c + 0.4 * pitch;
      let best = Infinity;
      let at = c;
      for (let i = Math.ceil(lo); i <= Math.floor(hi) && i < L; i++) {
        const cost = sm[i] + (0.15 * maxS * Math.abs(i - c)) / pitch;
        if (cost < best - 1e-9) {
          best = cost;
          at = i;
        }
      }
      cuts.push(at);
    }
  }
  cuts.push(b);
  return cuts.map((v) => v / L);
}

/** 비율 자리 → 글자 상자들. 세로는 위→아래, 가로는 왼쪽→오른쪽 */
export function boxesFromCuts(bbox, vertical, cuts) {
  const [x0, y0, x1, y1] = bbox;
  const out = [];
  for (let k = 0; k + 1 < cuts.length; k++) {
    const r = (v) => Math.round(v * 10) / 10;
    if (vertical) out.push([r(x0), r(y0 + (y1 - y0) * cuts[k]), r(x1), r(y0 + (y1 - y0) * cuts[k + 1])]);
    else out.push([r(x0 + (x1 - x0) * cuts[k]), r(y0), r(x0 + (x1 - x0) * cuts[k + 1]), r(y1)]);
  }
  return out;
}

/**
 * 줄 하나의 글자 상자. line {text, bbox, ctc?: {cuts}}, img(없어도 된다).
 * 출력: { boxes: [[x0,y0,x1,y1]…] (코드포인트마다), method: "ctc"|"ink"|"even" } 또는 null(줄 단위로 둔다).
 */
export function lineCharBoxes(line, img) {
  const chars = Array.from(line.text || "");
  const bbox = line.bbox;
  if (!chars.length || !Array.isArray(bbox) || bbox.length !== 4) return null;
  if (chars.some((c) => JOINS_PREVIOUS.test(c))) return null;
  if (!(bbox[2] > bbox[0] && bbox[3] > bbox[1])) return null;
  const vertical = lineIsVertical(bbox);
  const n = chars.length;
  if (line.ctc && Array.isArray(line.ctc) && line.ctc.length === n + 1)
    return { boxes: boxesFromCuts(bbox, vertical, line.ctc), method: "ctc" };
  if (img) {
    const ink = inkProfile(img, bbox, vertical);
    const cuts = ink && inkCuts(ink.profile, ink.cross, n);
    if (cuts) return { boxes: boxesFromCuts(bbox, vertical, cuts), method: "ink" };
  }
  return { boxes: boxesFromCuts(bbox, vertical, evenCuts(n)), method: "even" };
}

/** 쪽의 모든 줄에 글자 상자(cb)와 방법(cbm)을 단다. 줄 객체를 바꿔서 돌려준다 */
export function addCharBoxes(lines, img) {
  return lines.map((l) => {
    const r = lineCharBoxes(l, img);
    const { ctc, ...rest } = l;
    return r ? { ...rest, cb: r.boxes, cbm: r.method } : rest;
  });
}

/**
 * 이미지 다루기 — 파이썬 엔진이 쓰는 PIL·OpenCV 연산을 같은 셈으로 옮긴 것.
 *
 * 왜 브라우저의 canvas 축소(drawImage)를 쓰지 않는가:
 *   인식 모델은 학습 때 본 전처리와 《같은 값》을 받아야 같은 글자를 낸다. 브라우저마다
 *   canvas 축소 방식이 다르고(쌍선형·박스·Lanczos 등) 무엇인지 알려 주지도 않는다.
 *   파이썬 엔진은 두 가지를 쓴다:
 *     - PIL `Image.resize()` 기본값(BICUBIC, 축소할 때 필터 폭을 늘리는 안티에일리어싱)
 *       → NDLOCR 탐지기(DEIM)·古典籍 탐지기(RTMDet)·古典籍 인식기(PARSeq)
 *     - OpenCV `cv2.resize(..., INTER_LINEAR)` → NDLOCR 인식기(PARSeq)
 *   둘 다 8비트 고정소수점 셈이라 반올림 자리까지 옮겨야 값이 같다. 아래 함수들은
 *   Pillow `libImaging/Resample.c`와 OpenCV `imgproc/src/resize.cpp`의 셈을 따른다
 *   (코드를 복사하지 않고 셈법만 옮겼다). 맞는지는 `tests/test_web_static.py`가
 *   실제 PIL·cv2 출력과 바이트 단위로 대조한다.
 *
 * 이미지 표현: { width, height, data: Uint8Array(width*height*3) } — RGB, 행 우선.
 */

/** RGB 이미지를 하나 만든다(검은색으로 채워진다). */
export function makeRgb(width, height) {
  return { width, height, data: new Uint8Array(width * height * 3) };
}

/**
 * canvas의 RGBA(ImageData)를 RGB로 바꾼다.
 * 입력: ImageData 비슷한 것 {width, height, data: Uint8ClampedArray(RGBA)}
 * 출력: RGB 이미지. 알파는 버린다(파이썬 엔진도 `.convert("RGB")`로 버린다 — JPEG·PNG 스캔에는 알파가 없다).
 */
export function rgbaToRgb(imageData) {
  const { width, height, data } = imageData;
  const out = makeRgb(width, height);
  const o = out.data;
  for (let i = 0, j = 0; i < data.length; i += 4, j += 3) {
    o[j] = data[i];
    o[j + 1] = data[i + 1];
    o[j + 2] = data[i + 2];
  }
  return out;
}

/**
 * 파이썬 슬라이스 `a[start:stop]`가 고르는 범위를 돌려준다(음수는 뒤에서 센다).
 * 왜: 古典籍 탐지기는 상자를 위아래로 2% 늘려 y가 음수가 될 수 있고, 파이썬 엔진은
 * 그 값으로 그대로 numpy 슬라이스를 한다. 음수 시작은 《뒤에서 센 자리》가 되므로 같은 규칙을 따라야
 * 같은 조각을 얻는다.
 */
export function pySliceRange(start, stop, length) {
  let s = start < 0 ? Math.max(start + length, 0) : Math.min(start, length);
  let e = stop < 0 ? Math.max(stop + length, 0) : Math.min(stop, length);
  if (e < s) e = s;
  return [s, e];
}

/**
 * numpy `img[y0:y1, x0:x1, :]`와 같은 잘라 내기. 범위가 비면 0×0이 나온다.
 */
export function cropPy(img, x0, y0, x1, y1) {
  const [ys, ye] = pySliceRange(y0, y1, img.height);
  const [xs, xe] = pySliceRange(x0, x1, img.width);
  const w = xe - xs;
  const h = ye - ys;
  const out = makeRgb(w, h);
  for (let y = 0; y < h; y++) {
    const src = ((ys + y) * img.width + xs) * 3;
    out.data.set(img.data.subarray(src, src + w * 3), y * w * 3);
  }
  return out;
}

/**
 * 오른쪽·아래를 0(검정)으로 채워 정사각형으로 만든다 — 두 탐지기의 전처리 첫 단계.
 * 파이썬: `paddedimg = np.zeros((max_wh, max_wh, 3)); paddedimg[:h, :w] = img`
 */
export function padToSquare(img) {
  const s = Math.max(img.width, img.height);
  const out = makeRgb(s, s);
  for (let y = 0; y < img.height; y++) {
    out.data.set(img.data.subarray(y * img.width * 3, (y + 1) * img.width * 3), y * s * 3);
  }
  return out;
}

/**
 * 반시계 방향 90도 회전. cv2.ROTATE_90_COUNTERCLOCKWISE와 PIL Image.ROTATE_90은 같은 결과다.
 * 새 (x, y)의 화소 = 옛 (W-1-y, x). 결과 크기는 H×W.
 */
export function rotate90ccw(img) {
  const W = img.width;
  const H = img.height;
  const out = makeRgb(H, W);
  const s = img.data;
  const d = out.data;
  for (let ny = 0; ny < W; ny++) {
    const sx = W - 1 - ny;
    for (let nx = 0; nx < H; nx++) {
      const si = (nx * W + sx) * 3;
      const di = (ny * H + nx) * 3;
      d[di] = s[si];
      d[di + 1] = s[si + 1];
      d[di + 2] = s[si + 2];
    }
  }
  return out;
}

// ── PIL BICUBIC (Pillow Resample.c와 같은 셈) ─────────────────────

const PRECISION_BITS = 32 - 8 - 2; // Pillow가 8비트 영상에 쓰는 고정소수점 자릿수(22)

/** Pillow의 bicubic 필터(a = -0.5). */
function bicubicFilter(x) {
  const a = -0.5;
  if (x < 0) x = -x;
  if (x < 1) return ((a + 2) * x - (a + 3)) * x * x + 1;
  if (x < 2) return (((x - 5) * x + 8) * x - 4) * a;
  return 0;
}

/**
 * 출력 화소마다 원본의 어느 범위를 어떤 무게로 섞을지 미리 센다.
 * 축소할 때는 필터 폭을 배율만큼 넓힌다(이것이 PIL의 안티에일리어싱이다).
 * 무게는 정수(2^22 배)로 바꾸되, Pillow처럼 0에서 멀어지는 쪽으로 반올림한다.
 */
function pilCoeffs(inSize, outSize) {
  const support0 = 2.0; // bicubic 필터의 반폭
  const scale = inSize / outSize;
  const filterscale = scale < 1 ? 1 : scale;
  const support = support0 * filterscale;
  const ksize = Math.ceil(support) * 2 + 1;
  const kk = new Int32Array(outSize * ksize);
  const bounds = new Int32Array(outSize * 2);
  const tmp = new Float64Array(ksize);
  for (let xx = 0; xx < outSize; xx++) {
    const center = (xx + 0.5) * scale;
    const ss = 1 / filterscale;
    let xmin = Math.trunc(center - support + 0.5);
    if (xmin < 0) xmin = 0;
    let xmax = Math.trunc(center + support + 0.5);
    if (xmax > inSize) xmax = inSize;
    xmax -= xmin;
    let ww = 0;
    for (let x = 0; x < xmax; x++) {
      const w = bicubicFilter((x + xmin - center + 0.5) * ss);
      tmp[x] = w;
      ww += w;
    }
    for (let x = 0; x < xmax; x++) {
      const k = ww !== 0 ? tmp[x] / ww : tmp[x];
      const v = k * (1 << PRECISION_BITS);
      kk[xx * ksize + x] = v < 0 ? Math.trunc(-0.5 + v) : Math.trunc(0.5 + v);
    }
    bounds[xx * 2] = xmin;
    bounds[xx * 2 + 1] = xmax;
  }
  return { ksize, kk, bounds };
}

/** Pillow clip8: 고정소수점 합을 0~255로 자른다. */
function clip8(v) {
  const r = v >> PRECISION_BITS;
  return r < 0 ? 0 : r > 255 ? 255 : r;
}

/**
 * PIL `Image.resize((outW, outH))`(기본 BICUBIC)와 같은 결과를 낸다.
 *
 * 두 단계(가로·세로) 사이에서 8비트로 한 번 반올림하므로 **순서가 바뀌면 값이 달라진다**(최대 ±28).
 * Pillow(이 PC 13.0.0)는 《높이를 너비보다 두 배 넘게 줄일 때만》 세로를 먼저 한다:
 *   horizontal_first = !((inH - outH) > 0 && (inH - outH) > (inW - outW) * 2)
 * 가로를 먼저 할 때는 세로 단계가 쓰는 행만 가로로 줄인다(결과는 같고 셈이 준다).
 */
export function resizePilBicubic(img, outW, outH) {
  if (outW === img.width && outH === img.height) {
    return { width: outW, height: outH, data: img.data.slice() };
  }
  const dy = img.height - outH;
  const dx = img.width - outW;
  const horizontalFirst = !(dy > 0 && dy > dx * 2);
  if (horizontalFirst) {
    let cur = img;
    let vc = null;
    if (outH !== img.height) vc = pilCoeffs(img.height, outH);
    if (outW !== img.width) {
      let yFirst = 0;
      let yLast = img.height;
      if (vc) {
        yFirst = vc.bounds[0];
        yLast = vc.bounds[outH * 2 - 2] + vc.bounds[outH * 2 - 1];
        for (let i = 0; i < outH; i++) vc.bounds[i * 2] -= yFirst;
      }
      cur = pilHorizontal(img, outW, yFirst, yLast - yFirst);
    }
    return vc ? pilVertical(cur, outH, vc) : cur;
  }
  const cur = pilVertical(img, outH, pilCoeffs(img.height, outH));
  return outW !== cur.width ? pilHorizontal(cur, outW, 0, cur.height) : cur;
}

/** 세로 단계: 열마다 위아래 화소를 무게로 섞는다. */
function pilVertical(img, outH, vc) {
  const half = 1 << (PRECISION_BITS - 1);
  const tmp = makeRgb(img.width, outH);
  const s = img.data;
  const d = tmp.data;
  const { ksize, kk, bounds } = vc;
  const rowLen = img.width * 3;
  for (let yy = 0; yy < outH; yy++) {
    const ymin = bounds[yy * 2];
    const ymax = bounds[yy * 2 + 1];
    const kb = yy * ksize;
    for (let c = 0; c < rowLen; c++) {
      let acc = half;
      for (let y = 0; y < ymax; y++) {
        acc += s[(y + ymin) * rowLen + c] * kk[kb + y];
      }
      d[yy * rowLen + c] = clip8(acc);
    }
  }
  return tmp;
}

/** 가로 단계: 원본의 yFirst행부터 rows행만 가로로 줄인다. */
function pilHorizontal(cur, outW, yFirst, rows) {
  const half = 1 << (PRECISION_BITS - 1);
  const hc = pilCoeffs(cur.width, outW);
  const out = makeRgb(outW, rows);
  const s = cur.data;
  const d = out.data;
  const { ksize, kk, bounds } = hc;
  for (let yy = 0; yy < rows; yy++) {
    const row = (yy + yFirst) * cur.width * 3;
    for (let xx = 0; xx < outW; xx++) {
      const xmin = bounds[xx * 2];
      const xmax = bounds[xx * 2 + 1];
      const kb = xx * ksize;
      let s0 = half;
      let s1 = half;
      let s2 = half;
      for (let x = 0; x < xmax; x++) {
        const k = kk[kb + x];
        const p = row + (x + xmin) * 3;
        s0 += s[p] * k;
        s1 += s[p + 1] * k;
        s2 += s[p + 2] * k;
      }
      const o = (yy * outW + xx) * 3;
      d[o] = clip8(s0);
      d[o + 1] = clip8(s1);
      d[o + 2] = clip8(s2);
    }
  }
  return out;
}

// ── OpenCV INTER_LINEAR (8비트) ───────────────────────────────────

const COEF_BITS = 11; // OpenCV INTER_RESIZE_COEF_BITS
const COEF_SCALE = 1 << COEF_BITS;

/** C의 lrint(기본 반올림 = 짝수 쪽)와 같은 반올림. OpenCV saturate_cast<short>가 이것을 쓴다. */
function roundHalfEven(v) {
  const f = Math.floor(v);
  const diff = v - f;
  if (diff > 0.5) return f + 1;
  if (diff < 0.5) return f;
  return f % 2 === 0 ? f : f + 1;
}

/**
 * 한 축의 원본 자리와 두 무게(정수, 합 2048)를 센다.
 * OpenCV는 이 셈을 float(32비트)로 한다 — Math.fround로 같은 자리에서 끊는다.
 */
function cvLinearTable(inSize, outSize, clampEdges = true) {
  // OpenCV: inv_scale = (double)dsize/ssize, scale = 1./inv_scale — inSize/outSize와 끝자리가 다를 수 있어
  // fx가 경계에서 갈린다(2026-11-29: 692→704에서 929값이 1씩 달랐다). 원본 셈 순서를 그대로 따른다.
  const scale = 1 / (outSize / inSize);
  const ofs = new Int32Array(outSize);
  const a0 = new Int32Array(outSize);
  const a1 = new Int32Array(outSize);
  for (let dx = 0; dx < outSize; dx++) {
    let fx = Math.fround((dx + 0.5) * scale - 0.5);
    let sx = Math.floor(fx);
    fx = Math.fround(fx - sx);
    // 가로(x)만 가장자리에서 자리를 붙잡고 무게를 (1, 0)으로 둔다. 세로(y)는 OpenCV가 붙잡지 않는다 —
    // sy = -1, 무게 (1−fy, fy)를 그대로 두고 행을 읽을 때만 0으로 자른다. 같은 행 둘을 두 무게로 섞으면
    // 벡터 반올림이 (2048, 0)과 달라진다(2026-11-29: 692→704 확대에서 첫 행들 929값이 1씩 달랐다).
    if (clampEdges && sx < 0) {
      fx = 0;
      sx = 0;
    }
    if (clampEdges && sx + 1 >= inSize) {
      if (sx >= inSize - 1) {
        fx = 0;
        sx = inSize - 1;
      }
    }
    ofs[dx] = sx;
    const c0 = Math.fround(1 - fx);
    const c1 = fx;
    a0[dx] = roundHalfEven(Math.fround(c0 * COEF_SCALE));
    a1[dx] = roundHalfEven(Math.fround(c1 * COEF_SCALE));
  }
  return { ofs, a0, a1 };
}

/** 16비트 부호 있는 값으로 포화(OpenCV v_pack). */
function sat16(v) {
  return v < -32768 ? -32768 : v > 32767 ? 32767 : v;
}

/** (a*b) >> 16, 16비트 곱의 윗자리(OpenCV v_mul_hi). */
function mulHi16(a, b) {
  return (a * b) >> 16;
}

/**
 * cv2.resize(img, (outW, outH), interpolation=cv2.INTER_LINEAR) — 3채널 uint8.
 *
 * OpenCV는 가로 무게로 정수 합(×2048)을 만든 뒤 세로를 섞는다. 세로 단계는 벡터 명령으로 돌아
 * 교과서식 반올림((S0·b0 + S1·b1 + 2^21) >> 22)과 다르다:
 *   ((S0>>4)·b0 >>16) + ((S1>>4)·b1 >>16) 를 16비트로 포화 → (+2)>>2
 * 정확히 절반 축소(가로·세로 모두 2배)는 OpenCV가 면적 평균으로 바꿔 계산한다 — 그것도 따른다.
 */
export function resizeCvLinear(img, outW, outH) {
  const inW = img.width;
  const inH = img.height;
  if (outW === inW && outH === inH) {
    return { width: outW, height: outH, data: img.data.slice() };
  }
  if (inW === outW * 2 && inH === outH * 2) {
    return resizeCvArea2x(img, outW, outH);
  }
  const xt = cvLinearTable(inW, outW);
  const yt = cvLinearTable(inH, outH, false);
  const cn = 3;
  const rowLen = outW * cn;
  // 가로 단계: 원본 행마다 정수 합(×2048) 한 줄. 같은 원본 행을 여러 번 쓰므로 캐시한다.
  const hcache = new Map();
  const hrow = (sy) => {
    let r = hcache.get(sy);
    if (r) return r;
    r = new Int32Array(rowLen);
    const base = sy * inW * cn;
    const s = img.data;
    for (let dx = 0; dx < outW; dx++) {
      const sx = xt.ofs[dx];
      const k0 = xt.a0[dx];
      const k1 = xt.a1[dx];
      const p = base + sx * cn;
      if (sx + 1 < inW) {
        for (let c = 0; c < cn; c++) r[dx * cn + c] = s[p + c] * k0 + s[p + cn + c] * k1;
      } else {
        for (let c = 0; c < cn; c++) r[dx * cn + c] = s[p + c] * COEF_SCALE;
      }
    }
    hcache.set(sy, r);
    return r;
  };
  const out = makeRgb(outW, outH);
  const d = out.data;
  // 실측(opencv-python 4.10): 행 끝의 꼬리까지 모두 벡터 셈과 같은 값이 나온다 —
  // 스칼라 셈으로 꼬리를 돌리면 작은 출력(18×12 등)에서 몇 화소가 1씩 달랐다.
  for (let dy = 0; dy < outH; dy++) {
    const clampY = (v) => (v < 0 ? 0 : v > inH - 1 ? inH - 1 : v);
    const sy = clampY(yt.ofs[dy]);
    const sy1 = clampY(yt.ofs[dy] + 1);
    const b0 = yt.a0[dy];
    const b1 = yt.a1[dy];
    const S0 = hrow(sy);
    const S1 = hrow(sy1);
    const o = dy * rowLen;
    for (let x = 0; x < rowLen; x++) {
      d[o + x] = vecPixel(S0[x], S1[x], b0, b1);
    }
  }
  return out;
}

function vecPixel(s0, s1, b0, b1) {
  const v = sat16(mulHi16(sat16(s0 >> 4), b0) + mulHi16(sat16(s1 >> 4), b1));
  const r = (v + 2) >> 2;
  return r < 0 ? 0 : r > 255 ? 255 : r;
}

/** OpenCV의 정확한 2배 축소(면적 평균): (네 화소 합 + 2) >> 2. */
function resizeCvArea2x(img, outW, outH) {
  const out = makeRgb(outW, outH);
  const s = img.data;
  const d = out.data;
  const inW = img.width;
  for (let y = 0; y < outH; y++) {
    for (let x = 0; x < outW; x++) {
      const p0 = ((2 * y) * inW + 2 * x) * 3;
      const p1 = ((2 * y + 1) * inW + 2 * x) * 3;
      for (let c = 0; c < 3; c++) {
        d[(y * outW + x) * 3 + c] = (s[p0 + c] + s[p0 + 3 + c] + s[p1 + c] + s[p1 + 3 + c] + 2) >> 2;
      }
    }
  }
  return out;
}

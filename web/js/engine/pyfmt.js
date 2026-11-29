/**
 * 파이썬과 같은 수 다루기 — 읽기 순서 코드가 기대는 작은 도우미.
 *
 * 왜 따로 두는가: 원본(NDL) 코드는 탐지 결과를 **문자열 XML**로 적었다가 다시 읽는다.
 * 그 사이에 신뢰도가 `f"{conf:0.3f}"`로 소수 셋째 자리에서 반올림되고, 중복 행을 고를 때
 * 그 반올림된 값을 비교한다. 자바스크립트 toFixed는 정확히 가운데(…5)일 때 파이썬과 반대로
 * 올림하므로, 같은 값을 얻으려면 파이썬 규칙(가운데면 짝수 쪽)을 따로 적어야 한다.
 */

/**
 * 파이썬 `f"{x:0.{d}f}"`와 같은 문자열.
 * 입력: x(수), d(소수 자릿수). 출력: 문자열.
 * 규칙: 이진 부동소수의 정확한 값을 기준으로 반올림하고, 정확히 가운데면 짝수 쪽으로 간다.
 */
export function pyFixed(x, d) {
  if (!Number.isFinite(x)) return String(x);
  // toFixed(d+30)은 정확한 십진 전개를 그 자리까지 보여 준다(이진 소수는 유한 전개다).
  const long = Math.abs(x).toFixed(Math.min(100, d + 30));
  const dot = long.indexOf(".");
  const keep = long.slice(0, dot + 1 + d);
  const rest = long.slice(dot + 1 + d);
  const tie = rest[0] === "5" && /^50*$/.test(rest);
  if (!tie) return x.toFixed(d);
  // 가운데: 남길 마지막 자리가 짝수면 버리고, 홀수면 올린다.
  // (가운데에서 ¼칸 비켜 놓고 toFixed에 맡기면 더는 가운데가 아니라 원하는 쪽으로 간다.)
  const digits = keep.replace(".", "");
  const last = Number(digits[digits.length - 1]);
  const quarter = 0.25 * 10 ** -d;
  const result =
    last % 2 === 0 ? (Math.abs(x) - quarter).toFixed(d) : (Math.abs(x) + quarter).toFixed(d);
  const neg = x < 0 || Object.is(x, -0);
  return (neg ? "-" : "") + result;
}

/**
 * 파이썬 float의 `a // b`(내림 나눗셈). Math.floor(a/b)와 드물게 다르다(나눗셈이 반올림돼 정수로
 * 올라붙을 때). CPython `float_floor_div`와 같은 셈.
 */
export function pyFloorDiv(a, b) {
  let mod = a % b;
  let div = (a - mod) / b;
  if (mod) {
    if (b < 0 !== mod < 0) {
      mod += b;
      div -= 1.0;
    }
  }
  let fd;
  if (div) {
    fd = Math.floor(div);
    if (div - fd > 0.5) fd += 1.0;
  } else {
    fd = 0 * Math.sign(a / b);
  }
  return fd;
}

/** numpy.median — 짝수 개면 가운데 둘의 평균. */
export function npMedian(values) {
  const s = Float64Array.from(values).sort();
  const n = s.length;
  if (n === 0) return NaN;
  const m = n >> 1;
  return n % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/** 파이썬 float("...") — 빈 값이면 기본값. */
export function pyFloat(v, dflt = NaN) {
  if (v === undefined || v === null) return dflt;
  return Number(v);
}

/** 파이썬 int("...") — 정수 문자열만 받는다. */
export function pyInt(v) {
  return parseInt(v, 10);
}

/**
 * CPython `sorted(..., key=cmp_to_key(cmp))`와 같은 순서를 내는 정렬.
 *
 * 왜 직접 짜는가: 원본의 행 정렬 비교 함수는 《여백 안이면 위아래로, 밖이면 좌우로》를 보는
 * 일관되지 않은(추이성이 없는) 비교라, 정렬 알고리즘이 다르면 결과 순서도 달라진다. 브라우저마다
 * Array.prototype.sort의 알고리즘이 다르다(Chrome은 CPython과 같은 TimSort 계열, Firefox는 병합 정렬).
 * 한 블록의 행은 대개 64개 미만이고, 그 크기에서 CPython은 《앞쪽 연속 구간 찾기 + 이진 삽입 정렬》만
 * 한다 — 그것을 그대로 옮겼다. 64개 이상이면 내장 정렬로 넘긴다(일관된 비교에서는 같은 결과다).
 */
export function pySortCmp(arr, cmp) {
  const a = arr.slice();
  const n = a.length;
  if (n < 2) return a;
  if (n >= 64) return a.sort(cmp);
  const lt = (x, y) => cmp(x, y) < 0;
  // count_run: 첫 연속 구간(엄격 감소면 뒤집는다)
  let run = 2;
  if (lt(a[1], a[0])) {
    while (run < n && lt(a[run], a[run - 1])) run++;
    a.splice(0, run, ...a.slice(0, run).reverse());
  } else {
    while (run < n && !lt(a[run], a[run - 1])) run++;
  }
  // binarysort(lo, hi=n, start=run)
  for (let start = run; start < n; start++) {
    const pivot = a[start];
    let l = 0;
    let r = start;
    while (l < r) {
      const p = l + ((r - l) >> 1);
      if (lt(pivot, a[p])) r = p;
      else l = p + 1;
    }
    for (let p = start; p > l; p--) a[p] = a[p - 1];
    a[l] = pivot;
  }
  return a;
}

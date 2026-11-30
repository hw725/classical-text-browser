/**
 * 읽기 순서 — XY-Cut으로 행 순위를 매기고, 블록 안팎을 정렬한 뒤 매끄럽게 고친다.
 *
 * 정본: 원본 NDLOCR-Lite 2.0.0 `reading_order/`
 *   xy_cut/eval.py(eval_xml) · xy_cut/block_xy_cut.py(solve) ·
 *   order/reorder.py(sort_lines) · order/warichu_block.py(割注 묶기) · order/smooth_order.py
 *
 * 원본에 있는 것을 고치지 않고 옮긴다. 결과에 영향을 주는 버릇들:
 *   - sort_nodes가 `node.is_vertical`을 **괄호 없이** 써서 늘 참이다 → 칸 안의 행은 언제나
 *     《오른쪽에서 왼쪽, 위에서 아래》로 정렬된다(원본 2.0.0 그대로. 상류 PR #65가 고쳤지만 태그에 없다).
 *   - 매끄럽게 고치기(smooth_order)는 블록의 시작 위치를 첫 행이 아니라 마지막 행에서 잡는다.
 *   - 행이 하나도 없는 TEXTBLOCK은 매끄럽게 고치는 단계에서 쪽에서 빠진다.
 */

import { findAll, el } from "./ndl-layout.js";
import { npMedian, pyFloat, pyFloorDiv, pySortCmp } from "./pyfmt.js";

// ── XY-Cut (block_xy_cut.py) ─────────────────────────────────────

class BlockNode {
  constructor(x0, y0, x1, y1, parent) {
    this.x0 = Math.trunc(x0);
    this.y0 = Math.trunc(y0);
    this.x1 = Math.trunc(x1);
    this.y1 = Math.trunc(y1);
    this.parent = parent;
    this.children = [];
    this.lineIdx = [];
    this.numLines = 0;
    this.numVertical = 0;
  }
  isXSplit() {
    for (const c of this.children) {
      if (c.y0 !== this.y0 || c.y1 !== this.y1) return false;
    }
    return true;
  }
  isVertical() {
    return this.numLines < this.numVertical * 2;
  }
}

/** 히스토그램에서 최솟값이 가장 길게 이어진 구간. 값이 하나뿐이면 그 값 자체를 점수로 돌려준다(원본 그대로). */
function calcMinSpan(hist) {
  if (hist.length === 1) return [0, 1, hist[0]];
  let minVal = Infinity;
  let maxVal = -Infinity;
  for (const v of hist) {
    if (v < minVal) minVal = v;
    if (v > maxVal) maxVal = v;
  }
  let bestS = 0;
  let bestE = 0;
  let bestLen = -1;
  let i = 0;
  while (i < hist.length) {
    if (hist[i] === minVal) {
      let j = i;
      while (j < hist.length && hist[j] === minVal) j++;
      if (j - i > bestLen) {
        bestLen = j - i;
        bestS = i;
        bestE = j;
      }
      i = j;
    } else i++;
  }
  return [bestS, bestE, maxVal > 0 ? -minVal / maxVal : 0];
}

/**
 * 칸 안의 가로·세로 히스토그램(원본 calc_hist). 원본은 numpy 합이라 빠르지만, 여기서 매번 칸을
 * 다 더하면 행이 많은 쪽에서 수억 번 셈이 된다 → 열·행 누적합 표로 같은 값을 바로 꺼낸다.
 */
function calcHist(T, x0, y0, x1, y1) {
  const { W, colCum, rowCum } = T;
  const xh = new Array(x1 - x0);
  const yh = new Array(y1 - y0);
  for (let x = x0; x < x1; x++) xh[x - x0] = colCum[y1 * W + x] - colCum[y0 * W + x];
  for (let y = y0; y < y1; y++) yh[y - y0] = rowCum[y * (W + 1) + x1] - rowCum[y * (W + 1) + x0];
  return [xh, yh];
}

function blockXyCut(table, W, node) {
  const { x0, y0, x1, y1 } = node;
  const [xh, yh] = calcHist(table, x0, y0, x1, y1);
  let [xb, xe, xv] = calcMinSpan(xh);
  let [yb, ye, yv] = calcMinSpan(yh);
  xb += x0;
  xe += x0;
  yb += y0;
  ye += y0;
  if (x0 === xb && x1 === xe && y0 === yb && y1 === ye) return;
  if (yv < xv) splitX(node, table, W, xb, xe);
  else if (xv < yv) splitY(node, table, W, yb, ye);
  else if (xe - xb < ye - yb) splitY(node, table, W, yb, ye);
  else splitX(node, table, W, xb, xe);
}

function split(parent, table, W, x0, y0, x1, y1) {
  x0 = x0 ?? parent.x0;
  y0 = y0 ?? parent.y0;
  x1 = x1 ?? parent.x1;
  y1 = y1 ?? parent.y1;
  if (!(x0 < x1 && y0 < y1)) return;
  if (x0 === parent.x0 && y0 === parent.y0 && x1 === parent.x1 && y1 === parent.y1) return;
  const child = new BlockNode(x0, y0, x1, y1, parent);
  parent.children.push(child);
  blockXyCut(table, W, child);
}

function splitX(p, t, W, a, b) {
  split(p, t, W, undefined, undefined, a, undefined);
  split(p, t, W, a, undefined, b, undefined);
  split(p, t, W, b, undefined, undefined, undefined);
}

function splitY(p, t, W, a, b) {
  split(p, t, W, undefined, undefined, undefined, a);
  split(p, t, W, undefined, a, undefined, b);
  split(p, t, W, undefined, b, undefined, undefined);
}

function normalizeBboxes(boxes, grid) {
  const b = boxes.map((r) => r.slice());
  for (const r of b) {
    r[2] = r[0] < r[2] ? r[2] : r[0];
    r[3] = r[1] < r[3] ? r[3] : r[1];
  }
  // scale = 1.0(원본 기본값)이라 늘이기·줄이기 단계는 없다.
  const xMin = Math.min(...b.map((r) => r[0]));
  const yMin = Math.min(...b.map((r) => r[1]));
  const wPage = Math.max(...b.map((r) => r[2])) - xMin;
  const hPage = Math.max(...b.map((r) => r[3])) - yMin;
  const xGrid = wPage < hPage ? grid : grid * (wPage / hPage);
  const yGrid = hPage < wPage ? grid : grid * (hPage / wPage);
  for (const r of b) {
    // numpy: (정수 배열 - x_min) * 실수 // 정수 → 실수 내림 나눗셈 → 정수 배열에 넣으며 버림
    r[0] = Math.trunc(pyFloorDiv((r[0] - xMin) * xGrid, wPage));
    r[1] = Math.trunc(pyFloorDiv((r[1] - yMin) * yGrid, hPage));
    r[2] = Math.trunc(pyFloorDiv((r[2] - xMin) * xGrid, wPage));
    r[3] = Math.trunc(pyFloorDiv((r[3] - yMin) * yGrid, hPage));
    for (let k = 0; k < 4; k++) if (r[k] < 0) r[k] = 0;
  }
  return b;
}

function calcIou(box, boxes) {
  return boxes.map((o) => {
    const x0 = Math.max(box[0], o[0]);
    const y0 = Math.max(box[1], o[1]);
    const x1 = Math.min(box[2], o[2]);
    const y1 = Math.min(box[3], o[3]);
    const inter = Math.max(0, x1 - x0 + 1) * Math.max(0, y1 - y0 + 1);
    // 원본의 면적 식(상자 둘을 엇갈려 곱한다)을 그대로 쓴다.
    const boxArea = (box[2] - o[0] + 1) * (box[3] - o[1] + 1);
    const boxesArea = (o[2] - box[0] + 1) * (o[3] - box[1] + 1);
    return inter / (boxArea + boxesArea - inter);
  });
}

function leaves(root) {
  const out = [];
  const walk = (n) => {
    if (n.children.length === 0) out.push(n);
    for (const c of n.children) walk(c);
  };
  walk(root);
  return out;
}

/** numpy nanargmax — NaN은 건너뛰고 가장 큰 값의 첫 자리. */
function nanArgmax(arr) {
  let best = -1;
  let bv = -Infinity;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (Number.isNaN(v)) continue;
    if (best < 0 || v > bv) {
      best = i;
      bv = v;
    }
  }
  return best < 0 ? 0 : best;
}

function sortNodes(node, b) {
  if (node.lineIdx.length > 0) {
    node.numLines = node.lineIdx.length;
    node.numVertical = node.lineIdx.filter((i) => b[i][2] - b[i][0] < b[i][3] - b[i][1]).length;
    if (node.numLines > 1) {
      // np.lexsort((y0, -x0)): 첫째 키 -x0(오른쪽부터), 둘째 키 y0, 안정 정렬
      node.lineIdx = node.lineIdx
        .map((i, k) => [i, k])
        .sort((p, q) => -b[p[0]][0] - -b[q[0]][0] || b[p[0]][1] - b[q[0]][1] || p[1] - q[1])
        .map((p) => p[0]);
    }
  } else {
    for (const c of node.children) {
      const [n, v] = sortNodes(c, b);
      node.numLines += n;
      node.numVertical += v;
    }
    if (node.isXSplit() && node.isVertical()) node.children.reverse();
  }
  return [node.numLines, node.numVertical];
}

function getRanking(node, ranks, rank = 0) {
  for (const i of node.lineIdx) ranks[i] = rank++;
  for (const c of node.children) rank = getRanking(c, ranks, rank);
  return rank;
}

/** solve(bboxes) — 행 상자 목록 → 읽기 순위 목록. */
export function solveXyCut(boxes) {
  if (boxes.length === 0) return [];
  const grid = 100 * Math.sqrt(boxes.length);
  const b = normalizeBboxes(boxes, grid);
  const W = Math.max(...b.map((r) => r[2])) + 1;
  const H = Math.max(...b.map((r) => r[3])) + 1;
  const table = new Uint8Array(W * H);
  for (const [x0, y0, x1, y1] of b) {
    for (let y = y0; y < y1; y++) table.fill(1, y * W + x0, y * W + x1);
  }
  // 누적합: colCum[y*W+x] = 0..y-1행의 x열 합, rowCum[y*(W+1)+x] = y행의 0..x-1열 합
  const colCum = new Int32Array((H + 1) * W);
  const rowCum = new Int32Array(H * (W + 1));
  for (let y = 0; y < H; y++) {
    let run = 0;
    for (let x = 0; x < W; x++) {
      const v = table[y * W + x];
      colCum[(y + 1) * W + x] = colCum[y * W + x] + v;
      run += v;
      rowCum[y * (W + 1) + x + 1] = run;
    }
  }
  const T = { W, colCum, rowCum };
  const root = new BlockNode(0, 0, W, H, null);
  blockXyCut(T, W, root);
  const lv = leaves(root);
  const lvBoxes = lv.map((n) => [n.x0, n.y0, n.x1, n.y1]);
  b.forEach((box, i) => {
    lv[nanArgmax(calcIou(box, lvBoxes))].lineIdx.push(i);
  });
  sortNodes(root, b);
  const ranks = new Array(b.length).fill(-1);
  getRanking(root, ranks);
  return ranks;
}

// ── 정렬 (reorder.py) ────────────────────────────────────────────

const LINEISH = (t) => t === "LINE" || t === "WARICHUBLOCK";

function checkIou(a, b) {
  const aArea = (a[2] - a[0]) * (a[3] - a[1]);
  const bArea = (b[2] - b[0]) * (b[3] - b[1]);
  const iw = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]));
  const ih = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
  const inter = iw * ih;
  const minArea = Math.min(aArea, bArea);
  return minArea > 0 && inter / minArea > 0.8;
}

/** 이웃한 두 행이 80% 넘게 겹치면 신뢰도가 낮은 쪽을 버린다(원본 remove_dup). */
function removeDup(children) {
  const lines = [];
  const comp = [];
  for (const e of children) {
    if (LINEISH(e.tag)) {
      const w = pyFloat(e.attrs.WIDTH, -1);
      const h = pyFloat(e.attrs.HEIGHT, -1);
      const conf = pyFloat(e.attrs.CONF, -1);
      const x = pyFloat(e.attrs.X, -1);
      const y = pyFloat(e.attrs.Y, -1);
      const cur = [x, y, x + w, y + h, conf];
      let v = 0;
      if (lines.length && LINEISH(lines[lines.length - 1].tag)) {
        const prev = comp[comp.length - 1];
        if (checkIou(prev, cur)) v = prev[4] >= cur[4] ? 1 : 2;
      }
      if (v === 0) {
        lines.push(e);
        comp.push(cur);
      } else if (v === 2) {
        lines.pop();
        comp.pop();
        lines.push(e);
        comp.push(cur);
      }
    } else {
      lines.push(e);
    }
  }
  return lines;
}

/** sort_lines_local — 한 마디 바로 아래의 행을 좌표로 정렬한다. 돌려주는 값: 순위의 가운데값. */
function sortLinesLocal(root) {
  let numV = 0;
  let num = 0;
  const lines = [];
  const notLines = [];
  const widths = [];
  const heights = [];
  for (const e of root.children) {
    if (LINEISH(e.tag)) {
      const w = pyFloat(e.attrs.WIDTH, -1);
      const h = pyFloat(e.attrs.HEIGHT, -1);
      numV += w < h ? 1 : 0;
      num += 1;
      widths.push(w);
      heights.push(h);
      const x = pyFloat(e.attrs.X, -1);
      const y = pyFloat(e.attrs.Y, -1);
      lines.push([x + w / 2, y + h / 2, pyFloat(e.attrs.ORDER), e]);
    } else notLines.push(e);
  }
  if (!widths.length) return -1;
  const vertical = num < numV * 2;
  const margin = (vertical ? npMedian(widths) : npMedian(heights)) * 0.3;
  const cmpV = (a, b) => {
    if (margin < b[0] - a[0]) return 1;
    if (margin < a[0] - b[0]) return -1;
    return a[1] - b[1];
  };
  const cmpH = (a, b) => {
    if (margin < a[1] - b[1]) return 1;
    if (margin < b[1] - a[1]) return -1;
    return a[0] - b[0];
  };
  const sorted = pySortCmp(lines, vertical ? cmpV : cmpH);
  let sortedEls = sorted.map((t) => t[3]);
  if (sortedEls.length) sortedEls = removeDup(sortedEls);
  const valid = sorted.map((t) => t[2]).filter((o) => !Number.isNaN(o));
  const median = valid.length ? Float64Array.from(valid).sort()[valid.length >> 1] : NaN;
  root.children = sortedEls.concat(notLines);
  return median;
}

const numCmp = (a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0);

function traverseSort(node) {
  const tobe = [];
  const unsorted = [];
  for (const e of node.children) {
    if (e.tag === "TEXTBLOCK") {
      for (const w of e.children.filter((c) => c.tag === "WARICHUBLOCK")) sortLinesLocal(w);
      tobe.push([sortLinesLocal(e), e]);
    } else if (e.tag === "LINE") {
      tobe.push([pyFloat(e.attrs.ORDER), e]);
    } else if (e.tag === "WARICHUBLOCK") {
      tobe.push([sortLinesLocal(e), e]);
    } else if (e.tag === "BLOCK" || e.tag === "PAGE") {
      traverseSort(e);
      unsorted.push(e);
    } else unsorted.push(e);
  }
  let sorted = pySortCmp(tobe, numCmp).map((t) => t[1]);
  if (sorted.length) sorted = removeDup(sorted);
  node.children = sorted.concat(unsorted);
}

// ── 割注 묶기 (warichu_block.py) ─────────────────────────────────

function parentMap(root) {
  const m = new Map();
  const walk = (n) => {
    for (const c of n.children) {
      m.set(c, n);
      walk(c);
    }
  };
  walk(root);
  return m;
}

function intersect1d(a, b) {
  const [x0, x1] = a;
  const [y0, y1] = b;
  if (y1 < x0) return 0;
  if (y0 < x0) return y1 - x0;
  if (y1 < x1) return y1 - y0;
  if (y0 < x1) return x1 - y0;
  return 0;
}

function groupWarichu(page) {
  const parents = parentMap(page);
  const list = findAll(page, "LINE")
    .filter((l) => l.attrs.TYPE === "割注")
    .map((l) => {
      const x = parseInt(l.attrs.X, 10);
      const y = parseInt(l.attrs.Y, 10);
      const w = parseInt(l.attrs.WIDTH, 10);
      const h = parseInt(l.attrs.HEIGHT, 10);
      const orig = [x, y, x + w, y + h];
      let bbox;
      if (w < h) {
        const step = w * 0.1;
        bbox = [x - step / 2, y, x + w + step / 2, y + h];
      } else {
        const step = h * 0.1;
        bbox = [x, y - step / 2, x + w, y + h + step / 2];
      }
      return { bbox, orig, obj: l, order: parseFloat(l.attrs.ORDER), parent: parents.get(l) };
    });
  const grouped = new Set();
  const groups = [];
  for (const w0 of list) {
    if (grouped.has(w0)) continue;
    const g = [w0];
    groups.push(g);
    grouped.add(w0);
    for (const w1 of list) {
      if (grouped.has(w1)) continue;
      const a = w0.bbox;
      const b = w1.bbox;
      if (0 < intersect1d([a[0], a[2]], [b[0], b[2]]) * intersect1d([a[1], a[3]], [b[1], b[3]])) {
        g.push(w1);
        grouped.add(w1);
      }
    }
  }
  for (const g of groups) {
    const x0 = Math.min(...g.map((w) => w.orig[0]));
    const y0 = Math.min(...g.map((w) => w.orig[1]));
    const x1 = Math.max(...g.map((w) => w.orig[2]));
    const y1 = Math.max(...g.map((w) => w.orig[3]));
    const block = el(
      "WARICHUBLOCK",
      {
        X: String(x0),
        Y: String(y0),
        WIDTH: String(x1 - x0),
        HEIGHT: String(y1 - y0),
        ORDER: String(npMedian(g.map((w) => w.order))),
      },
      g.map((w) => w.obj),
    );
    // detect_parent: TEXTBLOCK 안에 있는 첫 割注의 자리, 없으면 첫 割注의 자리
    let anchor = g.find((w) => w.parent.tag === "TEXTBLOCK") || g[0];
    const at = anchor.parent.children.indexOf(anchor.obj);
    anchor.parent.children.splice(at, 0, block);
    for (const w of g) {
      const k = w.parent.children.indexOf(w.obj);
      if (k >= 0) w.parent.children.splice(k, 1);
    }
  }
}

function ungroupWarichu(node) {
  const out = [];
  for (const c of node.children) {
    ungroupWarichu(c);
    if (c.tag === "WARICHUBLOCK") out.push(...c.children);
    else out.push(c);
  }
  node.children = out;
}

// ── 매끄럽게 고치기 (smooth_order.py) ────────────────────────────

function minHamiltonianPath(num, weight, maxStep) {
  // networkx DiGraph의 이웃 순서: i-1, i+1, i-2, i+2 (간선을 넣은 순서)
  const succ = [];
  for (let i = 0; i < num; i++) {
    const s = [];
    for (let step = 1; step < maxStep; step++) {
      if (i - step >= 0) s.push(i - step);
      if (i + step < num) s.push(i + step);
    }
    // 넣은 순서는 step별로 [i-step, i+step]이다 → 위 반복이 그 순서를 만든다.
    succ.push(s);
  }
  let minW = 99999;
  let minPath = null;
  const target = num - 1;
  const path = [0];
  const onPath = new Uint8Array(num);
  onPath[0] = 1;
  if (num === 1) return [0];
  const dfs = (node) => {
    for (const nb of succ[node]) {
      if (onPath[nb]) continue;
      if (nb === target) {
        if (path.length + 1 === num) {
          let w = 0;
          const full = path.concat([nb]);
          for (let k = 0; k < full.length - 1; k++) w += weight(full[k], full[k + 1]);
          if (w < minW) {
            minW = w;
            minPath = full;
          }
        }
        continue; // 원본(networkx)도 목표에 닿은 뒤에는 더 내려가지 않는다
      }
      if (path.length < num - 1) {
        path.push(nb);
        onPath[nb] = 1;
        dfs(nb);
        onPath[nb] = 0;
        path.pop();
      }
    }
  };
  dfs(0);
  return minPath;
}

function smoothTraverse(node, diam) {
  const tobe = [];
  const unsorted = [];
  for (const e of node.children) {
    if (e.tag === "TEXTBLOCK") {
      const orders = [];
      let beg = [NaN, NaN];
      let end = [NaN, NaN];
      for (const l of e.children.filter((c) => c.tag === "LINE")) {
        orders.push(pyFloat(l.attrs.ORDER));
        const x = pyFloat(l.attrs.X);
        const y = pyFloat(l.attrs.Y);
        const w = pyFloat(l.attrs.WIDTH);
        const h = pyFloat(l.attrs.HEIGHT);
        beg = [x + w / 2, y]; // 원본은 is_first를 끄지 않아 마지막 행이 시작점이 된다
        end = [x + w / 2, y + h];
      }
      if (!orders.length) continue;
      tobe.push([orders[orders.length >> 1], beg, end, e]);
    } else if (e.tag === "LINE") {
      const x = pyFloat(e.attrs.X);
      const y = pyFloat(e.attrs.Y);
      const w = pyFloat(e.attrs.WIDTH);
      const h = pyFloat(e.attrs.HEIGHT);
      tobe.push([pyFloat(e.attrs.ORDER), [x + w / 2, y], [x + w / 2, y + h], e]);
    } else if (e.tag === "BLOCK") {
      smoothTraverse(e, diam);
      unsorted.push(e);
    } else unsorted.push(e);
  }
  const num = tobe.length;
  if (num === 0) return;
  const orders = tobe.map((t) => t[0]);
  const range = Math.max(...orders) - Math.min(...orders);
  const weight = (i, j) => {
    const od = Math.abs(tobe[i][0] - tobe[j][0]) / range;
    const [x0, y0] = tobe[i][2];
    const [x1, y1] = tobe[j][1];
    return Math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2) / diam + od;
  };
  const maxStep = num < 20 ? 3 : 2;
  const path = minHamiltonianPath(num, weight, maxStep);
  if (path) node.children = path.map((i) => tobe[i][3]).concat(unsorted);
}

/**
 * eval_xml(root) — 쪽의 모든 LINE에 ORDER를 매기고 마디 순서를 읽는 차례로 바꾼다.
 * 입력: convertToTree()가 만든 OCRDATASET 마디(그 자리에서 바뀐다).
 */
export function evalXml(root) {
  for (const page of findAll(root, "PAGE")) {
    const lines = findAll(page, "LINE");
    const boxes = lines.map((l) => {
      const x = parseInt(l.attrs.X, 10);
      const y = parseInt(l.attrs.Y, 10);
      return [x, y, x + parseInt(l.attrs.WIDTH, 10), y + parseInt(l.attrs.HEIGHT, 10)];
    });
    const ranks = solveXyCut(boxes);
    lines.forEach((l, i) => {
      l.attrs.ORDER = String(ranks[i]);
    });
    // sort_lines(page, smoothing=True)
    groupWarichu(page);
    traverseSort(page);
    ungroupWarichu(page);
    const w = pyFloat(page.attrs.WIDTH);
    const h = pyFloat(page.attrs.HEIGHT);
    smoothTraverse(page, Math.sqrt(w * w + h * h));
  }
  return root;
}

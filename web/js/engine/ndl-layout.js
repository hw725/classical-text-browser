/**
 * 탐지 결과 → 쪽 구조(PAGE/TEXTBLOCK/BLOCK/LINE 나무).
 *
 * 정본: 원본 NDLOCR-Lite 2.0.0 `ndl_parser.py`의 `convert_to_xml_string3()`
 *       (이 저장소 `src/ocr/ndlocr/ndl_parser.py`에 그대로 벤더링돼 있다).
 *
 * 원본은 XML 문자열을 만들어 ElementTree로 다시 읽는다. Web Worker에는 DOMParser가 없어서
 * 문자열 대신 같은 모양의 나무를 바로 만든다. 다만 **속성값은 원본처럼 문자열로** 둔다 —
 * 신뢰도가 `"0.873"`처럼 소수 셋째 자리로 반올림된 채 뒤 단계(중복 행 고르기)에서 비교되기 때문이다.
 *
 * 원본의 버릇도 그대로 옮긴다(결과에 영향을 준다):
 *   - 아주 작은 text_block을 건너뛰면 다각형 번호와 신뢰도 번호가 한 칸씩 어긋난다.
 *   - 광고(block_ad) 블록은 내용을 담은 BLOCK과 빈 BLOCK으로 두 번 나온다.
 */

import { pyFixed } from "./pyfmt.js";

/** 원본 categories 표의 name → org_name(일본어 이름). XML의 TYPE 값이 된다. */
const ORG_NAME = {
  text_block: "本文ブロック",
  line_main: "本文",
  line_caption: "キャプション",
  line_ad: "広告文字",
  line_note: "割注",
  line_note_tochu: "頭注",
  block_fig: "図版",
  block_ad: "広告",
  block_pillar: "柱",
  block_folio: "ノンブル",
  block_rubi: "ルビ",
  block_chart: "組織図",
  block_eqn: "数式",
  block_cfm: "化学式",
  block_eng: "欧文",
  block_table: "表組",
  line_title: "タイトル本文",
};

/** 나무의 마디 하나. attrs는 문자열만 담는다(원본 XML 속성과 같게). */
export function el(tag, attrs = {}, children = []) {
  return { tag, attrs, children };
}

/** `elem.findall(".//TAG")` — 자손을 문서 순서(깊이 우선)로. */
export function findAll(root, tag) {
  const out = [];
  const walk = (node) => {
    for (const c of node.children) {
      if (c.tag === tag) out.push(c);
      walk(c);
    }
  };
  walk(root);
  return out;
}

/** 원본 point_in_polygon — 다각형 안이면 1, 밖이면 -1, 경계면 0(measureDist면 부호 있는 거리). */
export function pointInPolygon(point, polygon, measureDist = false) {
  const [x, y] = point;
  const n = polygon.length;
  let inside = false;
  let minDist = Infinity;
  let [px, py] = polygon[0];
  let xinters; // 원본처럼 반복 밖에 둔다(이전 값이 남는 버릇까지 같게)
  const segDist = (qx, qy, x1, y1, x2, y2) => {
    const len2 = (x2 - x1) ** 2 + (y2 - y1) ** 2;
    if (len2 === 0) return Math.hypot(qx - x1, qy - y1);
    let t = ((qx - x1) * (x2 - x1) + (qy - y1) * (y2 - y1)) / len2;
    t = Math.max(0, Math.min(1, t));
    return Math.hypot(qx - (x1 + t * (x2 - x1)), qy - (y1 + t * (y2 - y1)));
  };
  for (let i = 1; i <= n; i++) {
    const [sx, sy] = polygon[i % n];
    if (Math.min(py, sy) < y && y <= Math.max(py, sy) && x <= Math.max(px, sx)) {
      if (py !== sy) xinters = ((y - py) * (sx - px)) / (sy - py) + px;
      if (px === sx || x <= xinters) inside = !inside;
    }
    if (measureDist) {
      const d = segDist(x, y, px, py, sx, sy);
      if (d < minDist) minDist = d;
    }
    px = sx;
    py = sy;
  }
  for (let i = 0; i < n; i++) {
    const [sx, sy] = polygon[i];
    const [ex, ey] = polygon[(i + 1) % n];
    if (
      (sy === ey && sy === y && Math.min(sx, ex) <= x && x <= Math.max(sx, ex)) ||
      (sx === ex && sx === x && Math.min(sy, ey) <= y && y <= Math.max(sy, ey))
    ) {
      return 0;
    }
  }
  if (measureDist) return inside ? minDist : -minDist;
  return inside ? 1 : -1;
}

/** 파이썬 정수 `//` (내림) */
const idiv = (a, b) => Math.floor(a / b);

function textblockToRect(textboxes, minBboxSize) {
  const polys = [];
  for (const [xmin, ymin, xmax, ymax] of textboxes) {
    if (xmax - xmin < minBboxSize && ymax - ymin < minBboxSize) continue;
    polys.push([
      [xmin, ymin],
      [xmin, ymax],
      [xmax, ymax],
      [xmax, ymin],
    ]);
  }
  return polys;
}

function makeBboxFromPoly(poly) {
  let [x1, y1] = poly[0];
  let [x2, y2] = poly[0];
  for (const [px, py] of poly.slice(1)) {
    x1 = Math.min(x1, px);
    y1 = Math.min(y1, py);
    x2 = Math.max(x2, px);
    y2 = Math.max(y2, py);
  }
  return [x1, y1, x2 - x1, y2 - y1];
}

function isInBlockAd(block, line) {
  const [x1, y1, x2, y2] = [Math.trunc(line[0]), Math.trunc(line[1]), Math.trunc(line[2]), Math.trunc(line[3])];
  const cx = idiv(x1 + x2, 2);
  const cy = idiv(y1 + y2, 2);
  return block[0] <= cx && cx <= block[2] && block[1] <= cy && cy <= block[3];
}

function getRelationshipRect(resBbox, tbPolygons, classes, scoreThr) {
  const baCls = classes.indexOf("block_ad");
  const tableCls = classes.indexOf("block_table");
  const tbInfo = tbPolygons.map(() => []);
  const independ = [];
  const tableInfo = resBbox[tableCls].map(() => []);
  const adInfo = resBbox[baCls].map(() => []);
  for (let c = 0; c < classes.length; c++) {
    if (!classes[c].startsWith("line_")) continue;
    resBbox[c].forEach((line, j) => {
      if (line[4] < scoreThr) return;
      let inAny = false;
      for (let i = 0; i < tbPolygons.length; i++) {
        if (tbPolygons[i] === null) {
          tbInfo[i] = null;
          continue;
        }
        const cx = idiv(line[0] + line[2], 2);
        const cy = idiv(line[1] + line[3], 2);
        if (pointInPolygon([cx, cy], tbPolygons[i], false) >= 0) {
          tbInfo[i].push([c, j]);
          inAny = true;
          break;
        }
      }
      if (!inAny) {
        for (let i = 0; i < resBbox[baCls].length; i++) {
          if (isInBlockAd(resBbox[baCls][i], line)) {
            adInfo[i].push([c, j]);
            inAny = true;
            break;
          }
        }
      }
      if (!inAny) {
        for (let i = 0; i < resBbox[tableCls].length; i++) {
          if (isInBlockAd(resBbox[tableCls][i], line)) {
            tableInfo[i].push([c, j]);
            inAny = true;
            break;
          }
        }
      }
      if (!inAny) independ.push([c, j]);
    });
  }
  return { tbInfo, adInfo, tableInfo, independ };
}

function refineTbRelationship(tbPolygons, tbInfo, classes, margin = 50) {
  const tbCls = classes.indexOf("text_block");
  for (let ci = 0; ci < tbPolygons.length; ci++) {
    const child = tbPolygons[ci];
    if (child === null || tbInfo[ci] === null) continue;
    for (let pi = 0; pi < tbPolygons.length; pi++) {
      if (ci === pi) continue;
      const parent = tbPolygons[pi];
      if (parent === null || tbInfo[pi] === null) continue;
      let allIn = true;
      for (const [x, y] of child) {
        if (pointInPolygon([x, y], parent, true) < -margin) allIn = false;
      }
      if (allIn) {
        if (tbInfo[ci].length === 0) {
          tbInfo[pi].push([tbCls, ci]);
        } else {
          for (const e of tbInfo[ci]) tbInfo[pi].push(e);
        }
        tbInfo[ci] = null;
        break;
      }
    }
  }
  for (let i = 0; i < tbInfo.length; i++) {
    if (tbInfo[i] === null) continue;
    let onlyTb = true;
    for (const [cid] of tbInfo[i]) {
      if (cid !== tbCls) {
        onlyTb = false;
        break;
      }
    }
    if (onlyTb) tbInfo[i] = [];
  }
  return tbInfo;
}

/** LINE 마디 하나(속성은 원본 XML과 같은 문자열). */
function lineEl(type, x, y, w, h, extra) {
  const attrs = { TYPE: type, X: String(x), Y: String(y), WIDTH: String(w), HEIGHT: String(h) };
  if (extra) Object.assign(attrs, extra);
  return el("LINE", attrs);
}

function confAttrs(line) {
  const conf = line[4];
  const pc = line.length >= 6 ? Number(line[5]) : 0;
  const pm = line.length >= 7 ? Number(line[6]) : 0;
  return { CONF: pyFixed(conf, 3), PRED_CHAR_CNT: pyFixed(pc, 0), PRED_MARKDOWN: pyFixed(pm, 0) };
}

function lineFromDetection(classes, c, line) {
  const x = Math.trunc(line[0]);
  const y = Math.trunc(line[1]);
  const w = Math.trunc(line[2] - line[0]);
  const h = Math.trunc(line[3] - line[1]);
  return lineEl(ORG_NAME[classes[c]], x, y, w, h, confAttrs(line));
}

function textblockEl(poly, conf) {
  const pts = poly.map(([x, y]) => `${x},${y}`).join(",");
  return el("TEXTBLOCK", { CONF: pyFixed(conf, 3) }, [
    el("SHAPE", {}, [el("POLYGON", { POINTS: pts })]),
  ]);
}

/**
 * convert_to_xml_string3의 나무판.
 * 입력:
 *   imgW, imgH: 쪽 이미지 크기
 *   classes: 클래스 이름 목록(ndl.yaml의 names 순서)
 *   result: [textboxes, resBbox] — textboxes: [[x1,y1,x2,y2]...](text_block),
 *           resBbox: 클래스 번호 → [[x1,y1,x2,y2,conf,(예측 글자 수),(마크다운)]...]
 *   opts: { scoreThr=0.1, minBboxSize=5, useBlockAd=true }
 * 출력: OCRDATASET 마디(그 아래 PAGE 하나).
 */
export function convertToTree(imgW, imgH, classes, result, opts = {}) {
  const scoreThr = opts.scoreThr ?? 0.1;
  const minBboxSize = opts.minBboxSize ?? 5;
  const useBlockAd = opts.useBlockAd ?? true;
  const page = el("PAGE", { IMAGENAME: "page.jpg", WIDTH: String(imgW), HEIGHT: String(imgH) });
  const [textboxes, resBbox] = result;
  const tbPolygons = textblockToRect(textboxes, minBboxSize);
  const rel = getRelationshipRect(resBbox, tbPolygons, classes, scoreThr);
  const tbInfo = refineTbRelationship(tbPolygons, rel.tbInfo, classes, 50);
  const tbCls = classes.indexOf("text_block");
  const tableCls = classes.indexOf("block_table");
  const P = page.children;

  // 表組(표) 블록과 그 안의 행
  resBbox[tableCls].forEach((blk, i) => {
    const b = el("BLOCK", {
      TYPE: "表組",
      X: String(Math.trunc(blk[0])),
      Y: String(Math.trunc(blk[1])),
      WIDTH: String(Math.trunc(blk[2] - blk[0])),
      HEIGHT: String(Math.trunc(blk[3] - blk[1])),
      CONF: pyFixed(blk[4], 3),
    });
    for (const [c, j] of rel.tableInfo[i]) {
      const line = resBbox[c][j];
      if (line[4] < scoreThr) continue;
      b.children.push(lineFromDetection(classes, c, line));
    }
    P.push(b);
  });

  // 광고 블록과 그 안의 행
  if (useBlockAd) {
    const baCls = classes.indexOf("block_ad");
    resBbox[baCls].forEach((blk, i) => {
      const b = el("BLOCK", {
        TYPE: "広告",
        X: String(Math.trunc(blk[0])),
        Y: String(Math.trunc(blk[1])),
        WIDTH: String(Math.trunc(blk[2] - blk[0])),
        HEIGHT: String(Math.trunc(blk[3] - blk[1])),
        CONF: pyFixed(blk[4], 3),
      });
      for (const [c, j] of rel.adInfo[i]) {
        // 원본에는 text_block을 광고 안에 넣는 갈래가 있지만, 광고 목록에는 행만 들어온다.
        const line = resBbox[c][j];
        if (line[4] < scoreThr) continue;
        b.children.push(lineFromDetection(classes, c, line));
      }
      P.push(b);
    });
  }

  // 본문 블록(TEXTBLOCK)과 그 안의 행
  for (let j = 0; j < tbInfo.length; j++) {
    if (tbInfo[j] === null || tbPolygons[j] === null) continue;
    const tb = textblockEl(tbPolygons[j], resBbox[tbCls][j][4]);
    if (tbInfo[j].length === 0) {
      const [x, y, w, h] = makeBboxFromPoly(tbPolygons[j]);
      if (w >= minBboxSize && h >= minBboxSize) {
        tb.children.push(lineEl(ORG_NAME[classes[1]], x, y, w, h));
      }
    } else {
      for (const [cid, i] of tbInfo[j]) {
        const line = resBbox[cid][i];
        if (line[4] < scoreThr) continue;
        if (cid === tbCls) {
          const [x, y, w, h] = makeBboxFromPoly(tbPolygons[i]);
          if (w >= minBboxSize && h >= minBboxSize) {
            tb.children.push(lineEl(ORG_NAME[classes[1]], x, y, w, h, confAttrs(line)));
          }
        } else {
          tb.children.push(lineFromDetection(classes, cid, line));
        }
      }
    }
    P.push(tb);
  }

  // 어느 블록에도 들지 않은 행
  for (const [c, j] of rel.independ) {
    const line = resBbox[c][j];
    if (line[4] < scoreThr) continue;
    P.push(lineFromDetection(classes, c, line));
  }

  // 그 밖의 블록(표 제외 — 광고는 여기서 빈 BLOCK으로 한 번 더 나온다)
  for (let c = 0; c < classes.length; c++) {
    const cls = classes[c];
    if (!cls.startsWith("block_") || cls === "block_table") continue;
    for (const blk of resBbox[c]) {
      if (blk[4] < scoreThr) continue;
      P.push(
        el("BLOCK", {
          TYPE: ORG_NAME[cls],
          X: String(Math.trunc(blk[0])),
          Y: String(Math.trunc(blk[1])),
          WIDTH: String(Math.trunc(blk[2] - blk[0])),
          HEIGHT: String(Math.trunc(blk[3] - blk[1])),
          CONF: pyFixed(blk[4], 3),
        }),
      );
    }
  }
  return el("OCRDATASET", {}, [page]);
}

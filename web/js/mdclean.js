// 깔끔한 마크다운 — 읽은 쪽들을 문단·제목이 있는 마크다운 한 편으로 만든다. AI를 쓰지 않는다.
//
// 판정 근거는 줄 상자(좌표·높이)뿐이다. 화면(DOM)을 건드리지 않는 순수 함수라 node로 시험한다.
//   1. 레이아웃 줄바꿈 지우기: 줄이 본문 단 오른쪽 끝까지 찼으면 다음 줄과 잇는다. 다음 줄이 들여 쓰였거나,
//      줄 간격이 벌어졌거나, 앞 줄이 짧게 끝났으면 새 문단. 이을 때 한자·가나가 맞닿으면 붙이고 그 밖은 공백.
//      (한글 조판은 낱말 가운데서도 줄을 바꾸므로 공백이 틀린 자리가 생긴다 — 글자는 그대로이고 「AI로 다듬기」가 고칠 수 있다)
//   2. 머리말·꼬리말: 쪽 맨 위·맨 아래 줄을 숫자를 지운 꼴로 견주어 여러 쪽에 되풀이되면 지운다.
//   3. 쪽 번호: 맨 위·아래 줄이 숫자(로마 숫자·「- 12 -」 꼴 포함)뿐이면 쪽 번호 — 지우기·[p.N] 표지·그대로.
//   4. 제목: 짧고 단 가운데 놓인 줄, 또는 본문 줄보다 뚜렷이 큰 짧은 줄. 수준은 번호 꼴(Ⅰ. / 1. / 가. …)이
//      처음 나온 차례로 정한다.
//   5. 각주는 본문으로 둔다(쪽 아래쪽에서 「3)」으로 시작하는 줄은 문단만 나눈다).
//   6. 판정할 수 없는 쪽(세로쓰기·줄 상자 없음·교정으로 줄 수가 바뀜)은 잇지 않고 줄바꿈을 그대로 두고 알린다.
// 글자는 한 자도 바꾸지 않는다 — plainOf()로 견주면 지운 머리말·쪽 번호만 빠진다(시험이 본다).

const ROMAN = /^(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVXLC]+|[ivxlc]+)$/;
const CJK = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u;

/** 값 목록의 분위수(작은 목록에서도 끝 값을 고르게: 아래쪽은 내림, 위쪽은 올림) */
function quantile(vals, q) {
  const s = [...vals].sort((a, b) => a - b);
  if (!s.length) return 0;
  const k = (s.length - 1) * q;
  return s[q < 0.5 ? Math.floor(k) : Math.ceil(k)];
}
const median = (vals) => quantile(vals, 0.5);

/** 쪽 번호 줄이면 그 번호(글자 그대로), 아니면 null. 「- 9 3 -」「— 103 —」「(12)」「iv」 */
export function pageNumberOf(text) {
  const t = String(text || "").replace(/[\s\-–—―‐~·・.]/g, "").replace(/^[([〔]|[)\]〕]$/g, "");
  if (/^\d{1,4}$/.test(t)) return t;
  if (ROMAN.test(t) && t.length <= 6) return t;
  return null;
}

/** 머리말을 견줄 열쇠 — 공백을 빼고 숫자 묶음을 #로(권·호가 쪽마다 같아도, 달라도 같은 줄로 본다) */
const headKey = (text) => String(text || "").replace(/\s+/g, "").replace(/\d+/g, "#");

/** 두 줄을 잇는다. 맞닿는 글자가 한자·가나면 붙이고, 그 밖은 공백 하나. */
export function joinText(a, b) {
  const x = String(a || "").replace(/\s+$/, "");
  const y = String(b || "").replace(/^\s+/, "");
  if (!x) return y;
  if (!y) return x;
  const last = Array.from(x).pop();
  const first = Array.from(y)[0];
  return CJK.test(last) || CJK.test(first) ? x + y : `${x} ${y}`;
}

// 제목 번호 꼴 — 처음 나온 차례가 곧 수준이다(Ⅰ.이 먼저 나오면 #, 그 안의 1.은 ##)
const NUMBERING = [
  ["chapter", /^제\s*[\d一二三四五六七八九十]+\s*[장편부]/],
  ["section", /^제\s*[\d一二三四五六七八九十]+\s*절/],
  ["roman", /^(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVX]+)\s*[.．]/],
  ["arabic", /^\d{1,2}\s*[.．](?!\d)/],
  ["hangul", /^[가나다라마바사아자차카타파하]\s*[.．]/],
  ["paren", /^\(?\d{1,2}\)/],
  ["kanji", /^[一二三四五六七八九十]+\s*[、.．]/],
];
const numberingOf = (text) => (NUMBERING.find(([, re]) => re.test(text.trim())) || ["none"])[0];

const FOOTNOTE = /^\(?\d{1,3}\)/;

/** 마크다운 기호로 읽힐 문단 머리를 막는다(글자는 그대로, 앞에 \ 하나). plainOf()가 되돌린다. */
function escapeStart(text) {
  const m = text.match(/^(\d{1,9})([.)])(\s|$)/);
  if (m) return `${m[1]}\\${m[2]}${text.slice(m[1].length + 1)}`;
  if (/^(#{1,6}(\s|$)|>|[-+*](\s|$)|={3,}|-{3,}|`{3}|~{3})/.test(text)) return `\\${text}`;
  return text;
}

/**
 * 마크다운에서 글자만 남긴다 — 공백, 제목 표지(#), [p.N] 표지, escapeStart가 붙인 \ 를 뺀다.
 * 규칙 결과·AI 결과·원래 글을 견줄 때 쓴다.
 */
export function plainOf(md) {
  return String(md || "")
    .replace(/\[p\.[^\]\s]{1,12}\]/g, "")
    .replace(/^#{1,6}[ \t]+/gm, "")
    .replace(/^(\d{1,9})\\([.)])/gm, "$1$2")
    .replace(/^\\([#>+*\-=`~])/gm, "$1")
    .replace(/\s+/gu, "");
}

/**
 * 쪽 하나를 판정한다. 입력: { pageNo, imgW, imgH, lines: [{text, bbox}], text: 고친 글 | null }
 * 출력: { mode: "flow" | "keep", reason, rows: [{text, x0,y0,x1,y1,h}] }
 * 고친 글이 있으면 그 글을 쓴다 — 줄 수가 같을 때만 줄 상자와 짝지을 수 있다.
 */
function classifyPage(page) {
  const lines = page.lines || [];
  const texts = page.text != null ? String(page.text).split("\n") : lines.map((l) => l.text || "");
  if (page.text != null && texts.length !== lines.length) {
    return { mode: "keep", reason: "교정으로 줄 수가 바뀌어 줄 상자와 짝지을 수 없음", texts };
  }
  if (!lines.length || !lines.every((l) => Array.isArray(l.bbox) && l.bbox.length === 4)) {
    return { mode: "keep", reason: "줄 상자 없음(LLM 판독)", texts };
  }
  const rows = lines.map((l, i) => {
    const [x0, y0, x1, y1] = l.bbox;
    return { text: texts[i], x0, y0, x1, y1, h: y1 - y0, w: x1 - x0, idx: i };
  });
  if (median(rows.map((r) => r.h)) > median(rows.map((r) => r.w)) * 1.5) {
    return { mode: "keep", reason: "세로쓰기 — 열을 잇는 규칙은 아직 없음", texts };
  }
  return { mode: "flow", rows, texts };
}

/**
 * 읽은 쪽들 → 마크다운.
 * 입력: pages [{ pageNo(파일 쪽 번호), imgW, imgH, lines, text }], opts { pageNumbers: "remove"(기본) | "mark" | "keep" }
 * 출력: { markdown, report: { headers:[{page,text}], pageNumbers:[{page,text,value}], headings:[{level,text,page}],
 *         paragraphs, keptBreaks:[{page,reason}] } }
 */
export function buildCleanMarkdown(pages, opts = {}) {
  const mode = opts.pageNumbers || "remove";
  const report = { headers: [], pageNumbers: [], headings: [], paragraphs: 0, keptBreaks: [] };
  const info = pages.map((p) => ({ page: p, ...classifyPage(p) }));
  const flow = info.filter((x) => x.mode === "flow");

  // ── 띠(맨 위·맨 아래 줄): 쪽 번호부터 가리고, 남은 것은 되풀이되면 머리말·꼬리말 ──
  for (const x of flow) {
    const H = x.page.imgH || Math.max(...x.rows.map((r) => r.y1));
    const top = x.rows.reduce((a, r) => (r.y0 < a.y0 ? r : a));
    const bot = x.rows.reduce((a, r) => (r.y1 > a.y1 ? r : a));
    x.top = top.y1 < H * 0.22 ? top : null;
    x.bot = bot !== top && bot.y0 > H * 0.8 ? bot : null;
    x.drop = new Set();
    x.pnum = null;
    for (const r of [x.bot, x.top]) {
      if (!r || x.pnum) continue;
      const v = pageNumberOf(r.text);
      if (v) {
        x.pnum = { row: r, value: v };
        if (r === x.top) x.top = null;
        else x.bot = null;
      }
    }
  }
  const need = (n) => n >= 3 || (n >= 2 && n >= flow.length / 2);
  for (const side of ["top", "bot"]) {
    const count = new Map();
    for (const x of flow) if (x[side]) count.set(headKey(x[side].text), (count.get(headKey(x[side].text)) || 0) + 1);
    for (const x of flow) {
      const r = x[side];
      if (r && need(count.get(headKey(r.text)))) {
        x.drop.add(r);
        if (r.text.trim()) report.headers.push({ page: x.page.pageNo, text: r.text });
        else report.headers.push({ page: x.page.pageNo, text: "" });
      }
    }
  }
  for (const x of flow) {
    if (!x.pnum) continue;
    report.pageNumbers.push({ page: x.page.pageNo, text: x.pnum.row.text, value: x.pnum.value });
    if (mode !== "keep") x.drop.add(x.pnum.row);
  }

  // ── 본문 단의 폭: 줄이 넉넉한 쪽들에서 잰다(줄이 몇 개뿐인 쪽은 단 오른쪽 끝을 알 수 없다) ──
  const widths = [];
  // 「그대로」면 쪽 번호 줄도 본문에 남는다(제목으로 잡히지 않게 아래에서 따로 다룬다)
  const bodyOf = (x) => x.rows.filter((r) => !x.drop.has(r) && r.text.trim());
  for (const x of flow) {
    x.body = bodyOf(x);
    if (x.body.length >= 5) widths.push(quantile(x.body.map((r) => r.x1), 0.9) - quantile(x.body.map((r) => r.x0), 0.1));
  }
  const docW = widths.length ? median(widths) : null;
  const allH = flow.flatMap((x) => x.body.map((r) => r.h));
  const hMed = median(allH) || 20;

  // ── 쪽마다 줄 판정: 꽉 참·가운데·큼·들여쓰기 ──
  const contGaps = [];
  for (const x of flow) {
    const b = x.body;
    if (!b.length) continue;
    const L = quantile(b.map((r) => r.x0), 0.1);
    const R = docW ? L + docW : quantile(b.map((r) => r.x1), 0.9);
    const W = Math.max(1, R - L);
    const H = x.page.imgH || Math.max(...x.rows.map((r) => r.y1));
    Object.assign(x, { L, R, W });
    for (const r of b) {
      r.full = r.x1 >= R - Math.max(1.5 * hMed, 0.03 * W);
      r.centered = r.w < 0.6 * W && Math.abs((r.x0 + r.x1) / 2 - (L + R) / 2) < 0.08 * W && r.x0 > L + 2 * hMed;
      r.big = r.h >= 1.3 * hMed && r.w < 0.8 * W;
      const n = Array.from(r.text.replace(/\s/g, "")).length;
      // 글자(한글·한자·가나·로마자)가 둘 이상 — 「21)」 같은 각주 번호만 있는 줄은 제목이 아니다
      const letters = (r.text.match(/[\p{L}]/gu) || []).length;
      r.foot = FOOTNOTE.test(r.text.trim()) && r.y0 > H * 0.5;
      r.cand = n >= 2 && n <= 40 && letters >= 2 && !r.foot && (r.centered || r.big);
    }
    for (let i = 1; i < b.length; i++) if (b[i - 1].full && !b[i - 1].cand) contGaps.push(b[i].y0 - b[i - 1].y1);
  }
  const gMed = contGaps.length ? median(contGaps) : hMed * 0.5;
  const gapBreak = Math.max(1.7 * gMed, gMed + 0.4 * hMed);
  // 제목은 홀로 선 줄이다 — 위아래가 벌어져 있고(쪽 첫·끝 줄은 그쪽이 열린 것으로 본다), 가운데 놓인 줄이 잇달아
  // 있으면(옮긴 시구·인용 시) 제목이 아니다
  for (const x of flow) {
    const b = x.body;
    b.forEach((r, i) => {
      const up = b[i - 1];
      const dn = b[i + 1];
      const openUp = !up || r.y0 - up.y1 > gapBreak;
      const openDn = !dn || dn.y0 - r.y1 > gapBreak;
      const run = (up && up.cand && !openUp) || (dn && dn.cand && !openDn);
      r.heading = r.cand && openUp && openDn && !run;
    });
  }

  // ── 문단 만들기(쪽을 넘어 잇는다) ──
  const blocks = []; // { kind: "p" | "h" | "keep" | "mark", text, ... }
  let cur = null; // 이어 붙는 중인 문단
  let prev = null; // 그 문단의 마지막 줄
  const close = () => {
    if (cur) blocks.push(cur);
    cur = null;
    prev = null;
  };
  const markOf = (x) => (x.pnum ? x.pnum.value : String(x.page.pageNo));
  for (const x of info) {
    const marker = mode === "mark" ? `[p.${markOf(x)}]` : null;
    if (x.mode === "keep") {
      close();
      report.keptBreaks.push({ page: x.page.pageNo, reason: x.reason });
      if (marker) blocks.push({ kind: "mark", text: marker });
      const rows = x.texts.map((t) => t.replace(/\s+$/, ""));
      let chunk = [];
      const flush = () => {
        if (chunk.length) blocks.push({ kind: "keep", text: chunk.map(escapeStart).join("  \n") });
        chunk = [];
      };
      for (const t of rows) (t.trim() ? chunk.push(t) : flush());
      flush();
      continue;
    }
    const b = x.body;
    let markPending = marker;
    for (let i = 0; i < b.length; i++) {
      const r = b[i];
      const isPnumKept = mode === "keep" && x.pnum && r === x.pnum.row;
      let cont = false;
      if (cur && prev && !r.heading && !prev.heading && !isPnumKept && cur.kind === "p") {
        if (i === 0) {
          // 쪽이 바뀐 자리: 앞 쪽 끝줄이 찼고 이 쪽 첫 줄이 들여 쓰이지 않았으면 잇는다
          cont = prev.full && !(r.x0 > x.L + 0.6 * hMed) && !r.foot;
        } else {
          const sameRow = Math.abs(r.y0 - prev.y0) < 0.5 * hMed;
          const indent = r.x0 > x.L + 0.6 * hMed && r.x0 > prev.x0 + 0.6 * hMed;
          cont = sameRow || (prev.full && !indent && r.y0 - prev.y1 <= gapBreak && !r.foot);
        }
      }
      if (cont) {
        // [p.N] 표지는 쪽이 바뀐 자리에, 이어지는 문단 글 사이에 넣는다
        cur.text = joinText(markPending ? joinText(cur.text, markPending) : cur.text, r.text);
        markPending = null;
        prev = r;
        continue;
      }
      close();
      if (markPending) {
        blocks.push({ kind: "mark", text: markPending });
        markPending = null;
      }
      if (r.heading && !isPnumKept) {
        blocks.push({ kind: "h", text: r.text.trim(), cls: numberingOf(r.text), big: r.big, page: x.page.pageNo });
        continue;
      }
      cur = { kind: "p", text: r.text.trim() };
      prev = r;
    }
    if (markPending) {
      close();
      blocks.push({ kind: "mark", text: markPending });
    }
  }
  close();

  // ── 제목 수준: 번호 꼴이 처음 나온 차례(최대 ###). 번호 없는 제목(「목차」·「맺음말」 따위)은 # ──
  const order = [];
  for (const bl of blocks) if (bl.kind === "h" && bl.cls !== "none" && !order.includes(bl.cls)) order.push(bl.cls);
  const out = [];
  for (const bl of blocks) {
    if (bl.kind === "h") {
      const level = bl.cls === "none" ? 1 : Math.min(3, order.indexOf(bl.cls) + 1);
      report.headings.push({ level, text: bl.text, page: bl.page });
      out.push(`${"#".repeat(level)} ${bl.text}`);
    } else if (bl.kind === "p") {
      report.paragraphs++;
      out.push(escapeStart(bl.text));
    } else out.push(bl.text);
  }
  return { markdown: `${out.join("\n\n")}\n`, report };
}

// ── 「AI로 다듬기」에 쓰는 순수 도우미 ──

/** 마크다운을 문단 경계에서 maxChars 안쪽 조각들로 나눈다(한 문단이 더 길면 그 문단만 한 조각). */
export function splitForPolish(md, maxChars = 4000) {
  const paras = String(md || "").replace(/\n+$/, "").split("\n\n");
  const chunks = [];
  let cur = "";
  for (const p of paras) {
    const next = cur ? `${cur}\n\n${p}` : p;
    if (cur && Array.from(next).length > maxChars) {
      chunks.push(cur);
      cur = p;
    } else cur = next;
  }
  if (cur) chunks.push(cur);
  return chunks;
}

/**
 * 두 글자열이 몇 자 다른가(넣기·빼기 수, Myers 차분). cap을 넘으면 cap을 돌려준다(긴 글에서 멈추지 않게).
 * 글자는 코드포인트로 센다.
 */
export function charDiffCount(a, b, cap = 5000) {
  const A = Array.from(a);
  const B = Array.from(b);
  let s = 0;
  while (s < A.length && s < B.length && A[s] === B[s]) s++;
  let ea = A.length;
  let eb = B.length;
  while (ea > s && eb > s && A[ea - 1] === B[eb - 1]) {
    ea--;
    eb--;
  }
  const x = A.slice(s, ea);
  const y = B.slice(s, eb);
  const n = x.length;
  const m = y.length;
  if (!n || !m) return Math.min(cap, n + m);
  const max = Math.min(cap, n + m);
  const off = max + 1;
  const v = new Int32Array(2 * max + 3);
  for (let d = 0; d <= max; d++) {
    for (let k = -d; k <= d; k += 2) {
      let i = k === -d || (k !== d && v[off + k - 1] < v[off + k + 1]) ? v[off + k + 1] : v[off + k - 1] + 1;
      let j = i - k;
      while (i < n && j < m && x[i] === y[j]) {
        i++;
        j++;
      }
      v[off + k] = i;
      if (i >= n && j >= m) return d;
    }
  }
  return cap;
}

/** 규칙 결과와 AI 결과를 글자열(plainOf)로 견준다. 출력: { same, diff(다른 글자 수) } */
export function compareMarkdown(ruleMd, aiMd) {
  const a = plainOf(ruleMd);
  const b = plainOf(aiMd);
  if (a === b) return { same: true, diff: 0 };
  return { same: false, diff: charDiffCount(a, b) };
}

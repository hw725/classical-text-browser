/**
 * 줄별 교정의 순수 셈 — 줄 나누기, 고친 줄, 확신 낮은 글자, 키, 다음 교정할 쪽, 이미지 조각 크기.
 * DOM을 모른다 — node 시험에서 그대로 돈다. 화면은 app.js가 그린다.
 *
 * 쪽 기록의 두 글:
 *   it.lines[i].text — 인식기가 읽은 그대로(고치지 않는다). 「원래대로」가 돌아가는 자리.
 *   it.text          — 사람이 고친 글(줄마다 \n). 내보내기·번역이 쓰는 것은 이쪽이다.
 * 「읽은 글」 칸과 「줄별 교정」 칸은 같은 it.text를 고친다 — 줄 i는 it.text의 i번째 줄이다.
 */

/** 이 확률보다 낮으면 「확신 낮은 글자」로 밑줄을 긋는다.
 * 왜 0.95인가(2026-11-29 실측, 합성 쪽 — 정답을 아는 이미지): 이 문턱에서 밑줄이 전체 글자의 1.0~2.9%에
 * 그었고, 틀린 글자 가운데 69~86%가 그 안에 들었다(PaddleOCR 한국어 6쪽 1,149자·오류 14,
 * NDLOCR 6쪽 699자·오류 4, 古典籍 6쪽 854자·오류 13). 틀린 글자의 평균 확률 0.67~0.86, 맞은 글자 0.994~0.999.
 * 신자체로 바꿔 읽는 것(說→説)처럼 인식기가 확신하는 다름은 잡지 못한다. */
export const LOW_CONF = 0.95;

/** 글 → 줄 목록 */
export function splitRows(text) {
  return String(text || "").split("\n");
}

/** 확신도 목록에서 문턱 아래인 글자 자리(코드포인트 번호). */
export function lowConfIndices(conf, thr = LOW_CONF) {
  const out = [];
  (conf || []).forEach((p, i) => {
    if (typeof p === "number" && p < thr) out.push(i);
  });
  return out;
}

/**
 * 교정 칸에 그릴 줄들. 입력: 쪽 기록 { text, lines }.
 * 출력: [{ i, text(지금 글), orig(인식기가 읽은 글|null), edited, bbox|null, low(확신 낮은 글자 자리) }]
 * 고친 줄에는 밑줄을 긋지 않는다 — 글자가 바뀌면 확신도 자리가 어긋난다.
 */
export function proofRows(it) {
  const lines = it.lines || [];
  return splitRows(it.text).map((text, i) => {
    const l = lines[i] || null;
    const orig = l ? l.text : null;
    const edited = orig !== null && text !== orig;
    const chars = Array.from(text);
    // 띄어쓰기 자리는 빼고 센다 — 빈칸의 확신도는 고칠 글자를 가리키지 않는다
    const low = !edited && l && Array.isArray(l.conf) ? lowConfIndices(l.conf).filter((k) => chars[k] && chars[k].trim()) : [];
    return { i, text, orig, edited, bbox: l && l.bbox ? l.bbox : null, low };
  });
}

/** 고친 줄 수 */
export function editedCount(it) {
  return proofRows(it).filter((r) => r.edited).length;
}

/** 줄 i의 글을 바꾼 전체 글. 줄 안의 줄바꿈은 지운다 — 줄 수가 바뀌면 줄 상자와 어긋난다. */
export function setRow(text, i, value) {
  const rows = splitRows(text);
  rows[i] = String(value).replace(/[\r\n]+/g, "");
  return rows.join("\n");
}

/** 세로쓰기 쪽인가 — 상자가 있는 줄 가운데 세로로 긴 것이 절반을 넘으면. 상자가 없으면(LLM 판독) 가로로 본다. */
export function isVerticalPage(lines) {
  const boxed = (lines || []).filter((l) => l && l.bbox);
  if (!boxed.length) return false;
  const tall = boxed.filter((l) => l.bbox[3] - l.bbox[1] > l.bbox[2] - l.bbox[0]).length;
  return tall * 2 > boxed.length;
}

/** 확신 낮은 글자를 표시하려고 글을 코드포인트 조각으로 나눈다. 출력: [{ t, low }] */
export function segments(text, low) {
  const set = new Set(low || []);
  return Array.from(String(text || "")).map((t, i) => ({ t, low: set.has(i) }));
}

/**
 * 교정 칸의 키 → 할 일. 입력: { key, shift, composing(한글 입력 조합 중), vertical, atStart, atEnd }.
 * 출력: "next" | "prev" | "revert" | null(그대로 둔다).
 *   Enter 다음 줄, Shift+Enter 앞 줄, Esc 원래대로. 조합 중인 Enter는 글자를 마치는 데 쓰므로 건드리지 않는다.
 *   가로쓰기: ↓ 다음 줄, ↑ 앞 줄.
 *   세로쓰기: ↑↓는 줄 안에서 글자를 옮기는 키다(세로 글의 위아래). 줄 끝에서 ↓·처음에서 ↑만 줄을 넘는다.
 *             줄은 오른쪽에서 왼쪽으로 놓이므로 ← 다음 줄, → 앞 줄.
 */
export function proofKey({ key, shift = false, composing = false, vertical = false, atStart = false, atEnd = false }) {
  if (composing) return null;
  if (key === "Escape") return "revert";
  if (key === "Enter") return shift ? "prev" : "next";
  if (!vertical) {
    if (key === "ArrowDown") return "next";
    if (key === "ArrowUp") return "prev";
    return null;
  }
  if (key === "ArrowLeft") return "next";
  if (key === "ArrowRight") return "prev";
  if (key === "ArrowDown" && atEnd) return "next";
  if (key === "ArrowUp" && atStart) return "prev";
  return null;
}

/** 다음에 교정할 쪽 — fromId 뒤에서(끝까지 가면 앞에서) 다 읽었고 교정 끝이 아닌 쪽. 없으면 null. */
export function nextToProof(queue, fromId) {
  const at = queue.findIndex((q) => q.id === fromId);
  for (let k = 1; k < queue.length; k++) {
    const q = queue[(at + k) % queue.length];
    if (q.id !== fromId && q.status === "done" && !q.proofed) return q.id;
  }
  return null;
}

/**
 * 줄 조각을 화면에 놓을 크기(CSS px). 세로쓰기 줄은 너비를 thick에, 가로쓰기 줄은 높이를 thick에 맞추고,
 * 긴 쪽이 maxLen을 넘으면 비율을 지켜 줄인다.
 */
export function cropSize(bbox, vertical, { thick = 36, maxLen = 600 } = {}) {
  const w = Math.max(1, bbox[2] - bbox[0]);
  const h = Math.max(1, bbox[3] - bbox[1]);
  let s = thick / (vertical ? w : h);
  const long = (vertical ? h : w) * s;
  if (long > maxLen) s = maxLen / (vertical ? h : w);
  return { cssW: Math.max(1, Math.round(w * s)), cssH: Math.max(1, Math.round(h * s)) };
}

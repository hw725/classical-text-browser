/**
 * 여러 쪽 처리의 순수 셈 — 파일 정렬, 쪽 범위, 이어 붙인 글, zip 만들기, 차례 실행.
 * DOM·IndexedDB를 모른다 — node 시험에서 그대로 돈다.
 */

// ── 정렬·범위 ────────────────────────────────────────────────────

const collator = new Intl.Collator("ko", { numeric: true, sensitivity: "base" });

/** 파일 이름 자연 정렬(1, 2, 10). 폴더 경로가 있으면 경로째 비교한다. */
export function naturalCompare(a, b) {
  return collator.compare(a, b) || (a < b ? -1 : a > b ? 1 : 0);
}

/**
 * 쪽 범위 글을 쪽 번호 목록으로. 비우면 전체.
 * 받는 꼴: "3-10", "1,3,5-7", "5-"(끝까지), "-3"(처음부터), 공백·전각 쉼표·물결(~) 허용.
 * 출력: 오름차순 쪽 번호(중복 없음). 틀리면 한국어 안내를 담은 Error.
 */
export function parseRange(text, max) {
  const s = String(text || "")
    .replace(/[，、]/g, ",")
    .replace(/[~〜～–—]/g, "-")
    .replace(/\s+/g, "");
  if (!s) return Array.from({ length: max }, (_, i) => i + 1);
  const set = new Set();
  for (const part of s.split(",")) {
    if (!part) continue;
    const m = part.match(/^(\d*)-(\d*)$/);
    let a;
    let b;
    if (m) {
      if (!m[1] && !m[2]) throw new Error(`쪽 범위 「${part}」를 읽지 못했습니다. 예: 3-10, 1,4,7-9`);
      a = m[1] ? Number(m[1]) : 1;
      b = m[2] ? Number(m[2]) : max;
    } else if (/^\d+$/.test(part)) {
      a = b = Number(part);
    } else {
      throw new Error(`쪽 범위 「${part}」를 읽지 못했습니다. 숫자와 -, 쉼표만 씁니다. 예: 3-10, 1,4,7-9`);
    }
    if (a < 1 || b < 1) throw new Error("쪽 번호는 1부터 셉니다.");
    if (a > max) throw new Error(`「${part}」: 이 PDF는 ${max}쪽까지 있습니다.`);
    if (a > b) throw new Error(`「${part}」: 앞 번호가 뒤 번호보다 큽니다.`);
    for (let i = a; i <= Math.min(b, max); i++) set.add(i);
  }
  if (!set.size) throw new Error("읽을 쪽이 없습니다.");
  return [...set].sort((x, y) => x - y);
}

// ── 이름·구분 줄 ─────────────────────────────────────────────────

/** 쪽 하나의 이름표. 입력: { name, page(PDF면 쪽 번호, 이미지면 null) } */
export function pageLabel(item) {
  return item.page ? `${item.name} p.${item.page}` : item.name;
}

/** 이어 붙인 글에서 쪽 앞에 넣는 구분 줄 */
export function pageHeader(item) {
  return `=== ${pageLabel(item)} ===`;
}

/** 번역을 원문과 가르는 줄(텍스트 하나·쪽마다 파일 모두 같다) */
export const TRANSLATION_SEP = "--- 번역 ---";

/**
 * 쪽 하나의 내보낼 글. 입력: 쪽, { translation: 번역을 넣는가 }.
 * 번역이 있으면 원문 뒤에 빈 줄·「--- 번역 ---」·번역문을 붙인다(번역이 없는 쪽은 원문만).
 */
export function pageBody(it, { translation = false } = {}) {
  const tr = translation && it.translation ? `\n\n${TRANSLATION_SEP}\n${it.translation}` : "";
  return `${it.text}${tr}`;
}

/** 쪽들을 글 하나로. 실패·대기 쪽은 구분 줄과 함께 사정을 적는다(빠진 쪽이 보이게). */
export function joinAll(items, opts = {}) {
  return items
    .map((it) => {
      const body =
        it.status === "done" ? pageBody(it, opts) : it.status === "failed" ? `[읽지 못함: ${it.error || "오류"}]` : "[아직 읽지 않음]";
      return `${pageHeader(it)}\n${body}`;
    })
    .join("\n\n");
}

function stem(name) {
  const base = String(name).split(/[\\/]/).pop();
  return base.replace(/\.[^.]+$/, "") || "page";
}

/** 쪽마다 .txt 이름. PDF는 `이름_p003.txt`(자리 수는 그 PDF의 가장 큰 쪽에 맞춤). 겹치면 `_2`를 붙인다. */
export function txtNames(items) {
  const maxPage = new Map();
  for (const it of items) if (it.page) maxPage.set(it.name, Math.max(maxPage.get(it.name) || 0, it.pageCount || it.page));
  const used = new Set();
  return items.map((it) => {
    let n = it.page ? `${stem(it.name)}_p${String(it.page).padStart(String(maxPage.get(it.name)).length, "0")}` : stem(it.name);
    let cand = `${n}.txt`;
    let k = 2;
    while (used.has(cand.toLowerCase())) cand = `${n}_${k++}.txt`;
    used.add(cand.toLowerCase());
    return cand;
  });
}

// ── zip(저장만, 압축 없음) ─────────────────────────────────────────
//
// 왜 직접 만드는가: 글 파일 몇백 개를 묶는 데는 압축 없는 zip이면 충분하고, 바깥 라이브러리를 들이면
// 라이선스·크기·공급망을 따로 관리해야 한다. 이름은 UTF-8 표지(일반 비트 11)를 켜 한글 이름이 깨지지 않게 한다.

let CRC_TABLE = null;
function crc32(bytes) {
  if (!CRC_TABLE) {
    CRC_TABLE = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      CRC_TABLE[n] = c >>> 0;
    }
  }
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** 입력: [{ name, text } | { name, bytes: Uint8Array }], 날짜(기본 지금). 출력: zip 파일 바이트(Uint8Array). 압축 없이 담는다 */
export function makeZip(entries, date = new Date()) {
  const enc = new TextEncoder();
  const dosTime = (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1);
  const dosDate = ((date.getFullYear() - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate();
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const e of entries) {
    const name = enc.encode(e.name);
    // 글(text)은 UTF-8로, 그림·PDF 같은 이진 항목은 bytes(Uint8Array) 그대로 담는다
    const data = e.bytes instanceof Uint8Array ? e.bytes : enc.encode(e.text ?? "");
    const crc = crc32(data);
    const lh = new DataView(new ArrayBuffer(30));
    lh.setUint32(0, 0x04034b50, true);
    lh.setUint16(4, 20, true); // 풀 때 필요한 판
    lh.setUint16(6, 0x0800, true); // UTF-8 이름
    lh.setUint16(8, 0, true); // 저장만
    lh.setUint16(10, dosTime, true);
    lh.setUint16(12, dosDate, true);
    lh.setUint32(14, crc, true);
    lh.setUint32(18, data.length, true);
    lh.setUint32(22, data.length, true);
    lh.setUint16(26, name.length, true);
    lh.setUint16(28, 0, true);
    locals.push(new Uint8Array(lh.buffer), name, data);
    const ch = new DataView(new ArrayBuffer(46));
    ch.setUint32(0, 0x02014b50, true);
    ch.setUint16(4, 20, true);
    ch.setUint16(6, 20, true);
    ch.setUint16(8, 0x0800, true);
    ch.setUint16(10, 0, true);
    ch.setUint16(12, dosTime, true);
    ch.setUint16(14, dosDate, true);
    ch.setUint32(16, crc, true);
    ch.setUint32(20, data.length, true);
    ch.setUint32(24, data.length, true);
    ch.setUint16(28, name.length, true);
    ch.setUint32(42, offset, true);
    centrals.push(new Uint8Array(ch.buffer), name);
    offset += 30 + name.length + data.length;
  }
  const cdSize = centrals.reduce((s, b) => s + b.length, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, entries.length, true);
  end.setUint16(10, entries.length, true);
  end.setUint32(12, cdSize, true);
  end.setUint32(16, offset, true);
  const parts = [...locals, ...centrals, new Uint8Array(end.buffer)];
  const out = new Uint8Array(parts.reduce((s, b) => s + b.length, 0));
  let p = 0;
  for (const b of parts) {
    out.set(b, p);
    p += b.length;
  }
  return out;
}

// ── 차례 실행 ────────────────────────────────────────────────────

/**
 * 쪽을 차례로 읽는다. 한 쪽이 실패해도 다음 쪽으로 간다. 멈추기(shouldStop)를 쪽 사이마다 본다.
 * 입력: items, readOne(item) → Promise<결과>,
 *       hooks { onStart(item), onDone(item, result, ms), onFail(item, error), shouldStop(),
 *               skip(item) — 건너뛸 쪽(없으면 status가 "done"인 쪽. 번역처럼 다 읽은 쪽을 도는 일은 바꿔 준다) }
 * 출력: { done, failed, stopped }
 */
export async function runQueue(items, readOne, hooks = {}) {
  let done = 0;
  let failed = 0;
  const skip = hooks.skip || ((it) => it.status === "done");
  for (const it of items) {
    if (skip(it)) continue;
    if (hooks.shouldStop && hooks.shouldStop()) return { done, failed, stopped: true };
    if (hooks.onStart) hooks.onStart(it);
    const t0 = Date.now();
    try {
      const r = await readOne(it);
      done++;
      if (hooks.onDone) hooks.onDone(it, r, Date.now() - t0);
    } catch (e) {
      failed++;
      if (hooks.onFail) hooks.onFail(it, e);
    }
  }
  return { done, failed, stopped: false };
}

// ── 이어 읽기·붙여넣기·대량 안내 ──────────────────────────────────

/**
 * 같은 파일을 다시 올렸는가 — 새로 고친 뒤(원본 파일이 없는) 지난 쪽 가운데 이름·크기·쪽 수가 같은 것.
 * 입력: queue(쪽 목록), f { name, size, pageCount }. 출력: 그 파일의 지난 쪽들(차례대로).
 * 왜 세 가지인가: 이름만 같으면 다른 판본일 수 있다. 크기·쪽 수까지 같으면 같은 파일로 본다(내용 해시는 큰 PDF에서 느리다).
 */
export function findPrior(queue, f) {
  return queue.filter(
    (q) => !q.file && q.name === f.name && (q.size || null) === (f.size || null) && (q.pageCount || 1) === (f.pageCount || 1),
  );
}

/** 지난 쪽 가운데 다 읽은 것의 요약. 출력: { done, upTo(다 읽은 가장 뒤 쪽 번호, 이미지면 1), failed } */
export function priorSummary(prior) {
  const done = prior.filter((q) => q.status === "done");
  return {
    done: done.length,
    upTo: done.reduce((m, q) => Math.max(m, q.page || 1), 0),
    failed: prior.filter((q) => q.status === "failed").length,
  };
}

/**
 * 이어 읽기 계획. 입력: 지난 쪽들, 이번에 고른 쪽 번호(이미지면 [null]).
 * 출력: { reuse: 그대로 쓸 지난 쪽, add: 새로 넣을 쪽 번호 } — 지난 쪽 가운데 이번 범위 밖의 것도 남긴다(지우지 않는다).
 */
export function resumePlan(prior, pages) {
  const have = new Set(prior.map((q) => q.page ?? null));
  return { reuse: prior, add: pages.filter((p) => !have.has(p ?? null)) };
}

const IMG_EXT = { "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif", "image/bmp": "bmp" };

/**
 * 붙여넣기에서 이미지만 꺼낸다. 입력: clipboardData.items 같은 목록({kind, type, getAsFile()}), 다음 번호.
 * 출력: { files: [{ file, name }], next } — 이름은 「붙여넣기-1.png」처럼 이어 붙인다.
 */
export function pastedImages(items, start = 1) {
  const files = [];
  let n = start;
  for (const it of items || []) {
    if (!it || it.kind !== "file" || !/^image\//.test(it.type || "")) continue;
    const f = it.getAsFile();
    if (!f) continue;
    files.push({ file: f, name: `붙여넣기-${n++}.${IMG_EXT[it.type] || "png"}` });
  }
  return { files, next: n };
}

/** 붙여넣기를 가로채지 말아야 할 자리인가 — 글 칸(입력·글 상자·편집 가능 영역)에 커서가 있을 때. */
export function isTextTarget(el) {
  if (!el) return false;
  if (el.isContentEditable) return true;
  const tag = String(el.tagName || "").toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT") return true;
  if (tag !== "INPUT") return false;
  const type = String(el.type || "text").toLowerCase();
  return !["checkbox", "radio", "button", "submit", "reset", "file", "range", "color", "image"].includes(type);
}

/** 대량(100쪽 넘게)일 때 시작 전 안내. 입력: 쪽 수, 이 PC에서 앞서 잰 쪽당 ms(없으면 0). 출력: 글(작으면 "") */
export function bulkNote(pages, msPerPage) {
  if (pages <= 100) return "";
  const eta = msPerPage > 0 ? `예상 약 ${etaText([msPerPage], pages).replace(/^약 /, "")}(이 PC에서 앞서 잰 속도 — 처음 3쪽을 읽으면 다시 잽니다). ` : "처음 3쪽을 읽으면 남은 시간을 알려 드립니다. ";
  return `${eta}100쪽이 넘는 대량 작업은 로컬 앱(GPU)이 빠릅니다.`;
}

/** 남은 시간 어림. 입력: 지금까지 쪽마다 걸린 ms, 남은 쪽 수. 출력: "약 3분" 같은 글(어림할 수 없으면 "") */
export function etaText(durations, remaining) {
  if (!durations.length || remaining <= 0) return "";
  const recent = durations.slice(-10);
  const avg = recent.reduce((s, x) => s + x, 0) / recent.length;
  const sec = Math.round((avg * remaining) / 1000);
  if (sec < 60) return `약 ${Math.max(1, sec)}초`;
  const min = Math.round(sec / 60);
  if (min < 60) return `약 ${min}분`;
  return `약 ${Math.floor(min / 60)}시간 ${min % 60}분`;
}

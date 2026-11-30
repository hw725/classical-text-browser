/**
 * 읽은 결과를 이 브라우저의 IndexedDB에 둔다 — 새로 고치거나 탭을 닫아도 남는다.
 * 이미지는 두지 않는다(용량). 쪽마다 글·줄 상자·상태만 둔다. 「다시 시작」이 통째로 비운다.
 */

const DB = "ctb-web-results";
const STORE = "pages";

function open() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE)) db.createObjectStore(STORE, { keyPath: "id" });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function tx(mode, fn) {
  const db = await open();
  try {
    return await new Promise((resolve, reject) => {
      const t = db.transaction(STORE, mode);
      const s = t.objectStore(STORE);
      let out;
      Promise.resolve(fn(s)).then((v) => (out = v));
      t.oncomplete = () => resolve(out);
      t.onerror = () => reject(t.error);
      t.onabort = () => reject(t.error);
    });
  } finally {
    db.close();
  }
}

/** 쪽 기록에서 저장할 것만 고른다(File·이미지·썸네일은 빼고). 줄(lines)에는 글자별 확신도(conf)도 들어 있다. */
export function persistable(it) {
  return {
    id: it.id,
    order: it.order,
    name: it.name,
    page: it.page,
    pageCount: it.pageCount || null,
    // 같은 파일을 다시 올렸는지 가리는 데 쓴다(이름·크기·쪽 수) — 「이어 읽기」
    size: it.size || null,
    status: it.status === "running" ? "pending" : it.status,
    // text는 사람이 고친 글(읽은 글·줄별 교정), lines[i].text는 인식기가 읽은 그대로 — 둘을 따로 둔다
    text: it.text || "",
    lines: it.lines || [],
    proofed: !!it.proofed, // 「이 쪽 교정 끝」
    source: it.source || "",
    // 어느 엔진·판으로 읽었는가, 줄 상자의 좌표계(그림 크기) — 로컬 앱으로 넘길 때 쓴다
    engine: it.engine || null,
    imgW: it.imgW || null,
    imgH: it.imgH || null,
    meta: it.meta || "",
    error: it.error || "",
    // 번역(LLM) — 원문을 다시 읽으면 낡을 수 있으므로 어느 원문을 옮긴 것인지(trSource)도 둔다
    translation: it.translation || "",
    trSource: it.trSource || "",
    trMeta: it.trMeta || "",
  };
}

export async function savePage(it) {
  await tx("readwrite", (s) => s.put(persistable(it)));
}

export async function saveAll(items) {
  await tx("readwrite", (s) => {
    s.clear();
    for (const it of items) s.put(persistable(it));
  });
}

export async function loadAll() {
  const rows = await tx("readonly", (s) => new Promise((res, rej) => {
    const r = s.getAll();
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  }));
  return (rows || []).sort((a, b) => a.order - b.order);
}

/** 쪽 몇 개만 지운다(「처음부터」로 지난 결과를 버릴 때). */
export async function removePages(ids) {
  await tx("readwrite", (s) => {
    for (const id of ids) s.delete(id);
  });
}

export async function clearAll() {
  await tx("readwrite", (s) => s.clear());
}

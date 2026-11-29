/**
 * 받은 모델 보관 — IndexedDB.
 *
 * 왜 IndexedDB인가: 모델은 한 엔진에 80~150MB라 localStorage(몇 MB)에는 들어가지 않는다.
 * 브라우저 캐시(HTTP)는 언제 지워질지 모르고 해시를 맞춰 볼 자리가 없다.
 *
 * 저장소 둘:
 *   meta  — 목록 화면용(이름·크기·해시·받은 때). 바이트가 없어 가볍다.
 *   bytes — 모델 바이트(ArrayBuffer). 엔진을 열 때만 읽는다.
 * 기록의 열쇠는 "엔진/파일명"이다. 해시가 모델 표와 다르면(판이 바뀜) 없는 것으로 보고 다시 받는다.
 *
 * 이 모듈은 화면(DOM)을 모른다 — 화면과 계산 Worker가 함께 쓴다.
 */

const DB_NAME = "ctb-web-models";
const DB_VERSION = 1;

function openDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta", { keyPath: "id" });
      if (!db.objectStoreNames.contains("bytes")) db.createObjectStore("bytes");
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

function tx(db, stores, mode, fn) {
  return new Promise((resolve, reject) => {
    const t = db.transaction(stores, mode);
    let result;
    t.oncomplete = () => resolve(result);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error || new Error("저장이 취소되었습니다"));
    result = fn(t);
  });
}

function reqP(r) {
  return new Promise((resolve, reject) => {
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}

const fileId = (engine, file) => `${engine.id}/${file.name}`;

/** 받아 둔 모델 목록(가벼운 meta만). */
export async function listStored() {
  const db = await openDb();
  try {
    const t = db.transaction("meta", "readonly");
    return await reqP(t.objectStore("meta").getAll());
  } finally {
    db.close();
  }
}

/** 이 엔진의 모델이 **표와 같은 해시로** 모두 있는가. 없는 파일 목록을 돌려준다. */
export async function missingFiles(engine) {
  const stored = await listStored();
  const byId = new Map(stored.map((m) => [m.id, m]));
  return engine.files.filter((f) => {
    const m = byId.get(fileId(engine, f));
    return !m || m.sha256 !== f.sha256 || m.size !== f.size;
  });
}

/** SHA-256(16진) — Web Crypto. */
export async function sha256Hex(buf) {
  const d = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(d), (b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * 파일 하나를 받아 해시를 맞춰 보고 저장한다.
 * 입력: url, engine, file, onBytes(받은 바이트 수)
 * 실패하면 한국어 오류를 던진다(원인·해결책).
 */
export async function downloadFile(url, engine, file, onBytes, signal) {
  let resp;
  try {
    resp = await fetch(url, { signal, cache: "no-store" });
  } catch (e) {
    if (e && e.name === "AbortError") throw e;
    throw new Error(`모델을 받지 못했습니다(${file.name}). 인터넷 연결을 확인하고 다시 시도하세요.`);
  }
  if (!resp.ok) {
    throw new Error(
      `모델 주소가 응답하지 않습니다(${file.name}, HTTP ${resp.status}). 잠시 뒤 「다시 받기」를 눌러 보세요. ` +
        "계속 같으면 원본 저장소에서 모델 위치가 바뀌었을 수 있습니다 — 이 사이트 관리자에게 알려 주세요.",
    );
  }
  const buf = new Uint8Array(file.size);
  let got = 0;
  const reader = resp.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (got + value.length > file.size) {
      throw new Error(`받은 파일이 예상보다 큽니다(${file.name}). 다른 판의 파일일 수 있어 저장하지 않았습니다.`);
    }
    buf.set(value, got);
    got += value.length;
    onBytes && onBytes(got);
  }
  if (got !== file.size) {
    throw new Error(`받다가 끊겼습니다(${file.name}: ${got}/${file.size}바이트). 다시 시도하세요.`);
  }
  const hex = await sha256Hex(buf);
  if (hex !== file.sha256) {
    throw new Error(
      `받은 파일의 지문(SHA-256)이 맞지 않습니다(${file.name}). 손상되었거나 다른 판이라 저장하지 않았습니다.`,
    );
  }
  const db = await openDb();
  try {
    await tx(db, ["meta", "bytes"], "readwrite", (t) => {
      t.objectStore("bytes").put(buf.buffer, fileId(engine, file));
      t.objectStore("meta").put({
        id: fileId(engine, file),
        engine: engine.id,
        engineName: engine.engineName,
        name: file.name,
        size: file.size,
        sha256: file.sha256,
        savedAt: new Date().toISOString(),
      });
    });
  } catch (e) {
    throw new Error(
      `모델을 브라우저에 저장하지 못했습니다(${file.name}). 저장 공간이 부족하거나 사생활 보호 모드일 수 있습니다.`,
    );
  } finally {
    db.close();
  }
}

/** 모델 바이트 읽기(Worker가 세션을 열 때). 없으면 null. */
export async function getBytes(engine, file) {
  const db = await openDb();
  try {
    const t = db.transaction("bytes", "readonly");
    return await reqP(t.objectStore("bytes").get(fileId(engine, file)));
  } finally {
    db.close();
  }
}

/** 한 엔진의 모델을 모두 지운다. */
export async function removeEngine(engineId) {
  const stored = await listStored();
  const db = await openDb();
  try {
    await tx(db, ["meta", "bytes"], "readwrite", (t) => {
      for (const m of stored) {
        if (m.engine !== engineId) continue;
        t.objectStore("meta").delete(m.id);
        t.objectStore("bytes").delete(m.id);
      }
    });
  } finally {
    db.close();
  }
}

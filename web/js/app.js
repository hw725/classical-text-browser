/**
 * 화면 — ①고르기 → ②모델 받기 → ③파일 올리기 → ④결과, 한 흐름.
 *
 * 지키는 것:
 *   - 화면에 넣는 글(파일 이름·인식 결과·오류문)은 모두 textContent로 넣는다. innerHTML을 쓰지 않는다.
 *   - 이미지·결과는 어디에도 보내지 않는다. 바깥으로 나가는 요청은 모델 받기(NDL 원본 GitHub) 하나다.
 *   - 계산은 Worker(ocr-worker.js)에서 한다 — 화면이 멈추지 않는다.
 */

import { ENGINES, formatSize, modelUrl, totalSize } from "./models.js";
import { downloadFile, listStored, missingFiles, removeEngine } from "./model-store.js";
import { openPdf, renderPage } from "./pdf-pages.js";

// ── 종류(첫 질문) ────────────────────────────────────────────────

const KINDS = [
  {
    id: "print",
    title: "한문·일본어 활자본",
    desc: "활자로 찍은 근현대 책·신문의 한문과 일본어",
    engine: "ndlocr",
  },
  {
    id: "koten",
    title: "고전적(목판·필사)",
    desc: "목판본·필사본·고활자본의 한문과 옛 일본어",
    engine: "koten",
  },
  {
    id: "hangul",
    title: "순한글 문헌",
    desc: "한글로 된 책·문서",
    badge: "준비 중(2단계)",
    info: [
      "순한글 문헌을 읽는 엔진은 2단계에서 붙입니다.",
      "지금 이 판의 두 엔진(NDL)은 글자표에 한글이 없어 한글을 읽지 못합니다.",
    ],
  },
  {
    id: "magazine",
    title: "국한문 잡지",
    desc: "한글과 한자를 섞어 쓴 근대 잡지",
    badge: "다른 사이트 안내",
    info: [
      "국한문 혼용 근대 잡지는 근대 잡지용 OCR인 KMMOCR에서 읽어 보세요.",
      "다른 사이트이므로 올린 이미지를 어떻게 다루는지는 그 사이트의 안내를 확인하세요.",
    ],
    link: { href: "https://modernmag.kr/ocr/", text: "KMMOCR 열기 (modernmag.kr)" },
  },
  {
    id: "mixed",
    title: "한자가 섞인 논문·그 밖에 문자가 섞인 글",
    desc: "한글·한자·가나·로마자가 섞인 현대 글",
    badge: "2단계",
    info: [
      "여러 문자가 섞인 글은 LLM 판독으로 읽습니다. 2단계에서 엽니다.",
      "그때는 사용자가 넣은 API 키로 이 브라우저에서 해당 회사에 바로 보냅니다(키는 이 브라우저에만 둡니다).",
    ],
  },
];

// ── 작은 도우미 ──────────────────────────────────────────────────

const $ = (id) => document.getElementById(id);

/** 요소 만들기. 글은 textContent로만 넣는다. */
function h(tag, props = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children) {
    if (c === null || c === undefined) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}

const params = new URLSearchParams(location.search);

const state = {
  kind: null,
  engineId: null,
  worker: null,
  ready: false,
  readyInfo: null,
  pdf: null,
  pdfName: "",
  fileBase: "page",
  pageImage: null, // { canvas(원본 크기), width, height }
  lines: [],
  hot: -1,
  runId: 0,
};

// ── ① 종류 ───────────────────────────────────────────────────────

function renderKinds() {
  const box = $("kinds");
  for (const k of KINDS) {
    const eng = k.engine ? ENGINES[k.engine] : null;
    const input = h("input", { type: "radio", name: "kind", value: k.id, onchange: () => selectKind(k) });
    box.append(
      h(
        "label",
        { class: "kind" },
        input,
        h("span", { class: "kind-title", text: k.title }),
        h("span", { class: "kind-desc", text: k.desc }),
        eng ? h("span", { class: "kind-sub", text: eng.engineName }) : null,
        k.badge ? h("span", { class: "kind-badge", text: k.badge }) : null,
      ),
    );
  }
}

function showSteps({ model, file, result }) {
  $("step-model").hidden = !model;
  $("step-file").hidden = !file;
  $("step-result").hidden = !result;
}

/**
 * 새로 열린 단계가 화면 아래에 숨어 있으면 그리로 옮겨 준다.
 * 휴대폰처럼 좁은 화면에서는 ①의 카드 다섯이 화면을 다 차지해, 고른 뒤 아래에 무엇이 생겼는지 보이지 않는다.
 */
function reveal(id) {
  const el = $(id);
  if (!el || el.hidden) return;
  const r = el.getBoundingClientRect();
  if (r.top >= 0 && r.top < window.innerHeight * 0.7) return;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  el.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
}

async function selectKind(k) {
  state.kind = k;
  const body = $("model-body");
  body.replaceChildren();
  if (!k.engine) {
    stopWorker();
    $("h-model-text").textContent = "안내";
    const card = h("div", { class: "info-card" }, ...k.info.map((t) => h("p", { text: t })));
    if (k.link) {
      card.append(h("p", {}, h("a", { href: k.link.href, target: "_blank", rel: "noopener noreferrer", text: k.link.text })));
    }
    body.append(card);
    showSteps({ model: true, file: false, result: false });
    reveal("step-model");
    return;
  }
  $("h-model-text").textContent = "모델 받기";
  if (state.engineId !== k.engine) {
    stopWorker();
    state.engineId = k.engine;
  }
  showSteps({ model: true, file: state.ready, result: state.ready && state.lines.length > 0 });
  reveal("step-model");
  await renderModelStep();
}

// ── ② 모델 ───────────────────────────────────────────────────────

async function renderModelStep() {
  const engine = ENGINES[state.engineId];
  const body = $("model-body");
  body.replaceChildren();
  let missing;
  try {
    missing = await missingFiles(engine);
  } catch (e) {
    body.append(
      h("p", {
        class: "error",
        text: "이 브라우저의 저장소(IndexedDB)를 열지 못했습니다. 사생활 보호 모드라면 일반 창에서 열어 주세요.",
      }),
    );
    return;
  }
  const status = h("p", { class: "status", role: "status", "aria-live": "polite" });
  if (missing.length === 0) {
    body.append(h("p", { class: "model-line", text: `${engine.engineName} 모델을 이 브라우저에 받아 두었습니다.` }), status);
    await startEngine(status);
    return;
  }
  const need = missing.reduce((s, f) => s + f.size, 0);
  const files = h(
    "ul",
    { class: "model-files" },
    ...engine.files.map((f) =>
      h(
        "li",
        { class: missing.includes(f) ? "" : "ok", "data-file": f.name },
        h("span", { text: f.name }),
        h("span", { text: missing.includes(f) ? formatSize(f.size) : "받음" }),
      ),
    ),
  );
  const bar = h("progress", { max: String(need), value: "0", hidden: true });
  const btn = h("button", { type: "button", class: "primary", text: "받기" });
  btn.addEventListener("click", () => downloadModels(engine, missing, need, { btn, bar, status, files }));
  body.append(
    h("p", {
      class: "model-line",
      text: `약 ${formatSize(need)}를 한 번 받습니다. 받은 모델은 이 브라우저에 저장되어 다음부터는 다시 받지 않습니다.`,
    }),
    files,
    btn,
    bar,
    status,
  );
}

async function downloadModels(engine, missing, need, ui) {
  ui.btn.disabled = true;
  ui.bar.hidden = false;
  ui.status.classList.remove("error");
  let doneBytes = 0;
  try {
    // 「다시 받기」일 때는 앞서 받아 둔 파일을 건너뛴다(저장된 것을 다시 센다).
    const todo = await missingFiles(engine);
    doneBytes = need - todo.reduce((s, f) => s + f.size, 0);
    for (const f of todo) {
      const li = ui.files.querySelector(`li[data-file="${CSS.escape(f.name)}"]`);
      ui.status.textContent = `받는 중: ${f.name}`;
      await downloadFile(modelUrl(engine, f), engine, f, (got) => {
        ui.bar.value = doneBytes + got;
        ui.status.textContent = `받는 중: ${f.name} — ${formatSize(doneBytes + got)} / ${formatSize(need)}`;
      });
      doneBytes += f.size;
      if (li) {
        li.className = "ok";
        li.lastChild.textContent = "받음 · 지문 확인";
      }
    }
    try {
      await navigator.storage?.persist?.();
    } catch {
      /* 영구 저장 요청이 거절돼도 쓰는 데는 문제없다 */
    }
    ui.bar.hidden = true;
    ui.btn.hidden = true;
    renderStored();
    await startEngine(ui.status);
  } catch (e) {
    ui.status.textContent = e && e.message ? e.message : String(e);
    ui.status.classList.add("error");
    ui.bar.hidden = true;
    ui.btn.disabled = false;
    ui.btn.textContent = "다시 받기";
  }
}

function stopWorker() {
  if (state.worker) state.worker.terminate();
  state.worker = null;
  state.ready = false;
  state.readyInfo = null;
}

function epLabel(info) {
  if (!info) return "";
  const cpu = info.threads > 1 ? `CPU ${info.threads}스레드` : "CPU 1스레드";
  if (info.ep === "webgpu+wasm") return `계산: 그래픽 카드(줄 찾기) + ${cpu}(글자 읽기)`;
  if (info.ep === "webgpu") return "계산: 그래픽 카드(WebGPU)";
  return `계산: ${cpu}`;
}

/** WebGPU를 못 써서 CPU로만 도는 때의 안내(오류가 아니다 — 느릴 뿐이다). */
function gpuNoteText(info) {
  if (!info || !info.gpuNote) return "";
  return ` ${info.gpuNote} — CPU로 계산합니다. 결과는 같고 시간이 조금 더 걸립니다. 최신 Chrome·Edge에서 열면 빨라질 수 있습니다.`;
}

// ── 올린 파일 점검 ──────────────────────────────────────────────

/** 한 번에 다룰 수 있는 이미지 크기(화소 수). 넘으면 브라우저 메모리가 모자라기 쉽다. */
const MAX_PIXELS = 60_000_000;

/**
 * 파일의 첫 바이트로 종류를 가린다(확장자·브라우저가 붙인 type은 틀릴 수 있다).
 * 출력: "jpeg" | "png" | "pdf" | null
 */
async function sniffKind(file) {
  const b = new Uint8Array(await file.slice(0, 8).arrayBuffer());
  if (b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "jpeg";
  if (b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47) return "png";
  if (b[0] === 0x25 && b[1] === 0x50 && b[2] === 0x44 && b[3] === 0x46) return "pdf"; // %PDF
  return null;
}

/**
 * 디코드하기 **전에** 이미지 가로·세로를 머리에서 읽는다 — 아주 큰 이미지를 풀다가 탭이 죽지 않게.
 * PNG는 IHDR, JPEG는 SOF 표지에서 읽는다. 못 읽으면 null(그때는 그냥 디코드해 본다).
 */
async function imageDims(file, kind) {
  const buf = new Uint8Array(await file.slice(0, Math.min(file.size, 1 << 20)).arrayBuffer());
  const dv = new DataView(buf.buffer);
  if (kind === "png" && buf.length >= 24) return { width: dv.getUint32(16), height: dv.getUint32(20) };
  if (kind === "jpeg") {
    let i = 2;
    while (i + 9 < buf.length) {
      if (buf[i] !== 0xff) {
        i++;
        continue;
      }
      const m = buf[i + 1];
      if (m === 0xd8 || m === 0x01 || (m >= 0xd0 && m <= 0xd7)) {
        i += 2;
        continue;
      }
      const len = dv.getUint16(i + 2);
      // SOF0~SOF15(DHT C4·JPG C8·DAC CC 제외)
      if (m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc) {
        return { height: dv.getUint16(i + 5), width: dv.getUint16(i + 7) };
      }
      i += 2 + len;
    }
  }
  return null;
}

function tooBigMessage(w, h) {
  const mp = ((w * h) / 1e6).toFixed(0);
  return (
    `이미지가 너무 큽니다(${w}×${h}, 약 ${mp}백만 화소). 브라우저 메모리가 모자라 읽지 못할 수 있습니다. ` +
    "긴 변이 4000~6000px쯤 되게 줄여서 다시 올려 주세요(사진 편집 프로그램의 「크기 조정」)."
  );
}

const MEMORY_MESSAGE =
  "메모리가 부족해 이미지를 다루지 못했습니다. 다른 탭·프로그램을 닫고 이 페이지를 새로 고친 뒤 다시 해 보세요. " +
  "그래도 안 되면 더 작은 이미지로 해 보세요.";

function startEngine(status) {
  stopWorker();
  status.classList.remove("error");
  status.textContent = "모델을 여는 중…";
  const worker = new Worker(new URL("./ocr-worker.js", import.meta.url), { type: "module" });
  state.worker = worker;
  return new Promise((resolve) => {
    const onMsg = (ev) => {
      const m = ev.data;
      if (m.type === "ready") {
        worker.removeEventListener("message", onMsg);
        state.ready = true;
        state.readyInfo = m;
        status.textContent =
          `준비됨 · ${epLabel(m)} · 모델 여는 데 ${(m.loadMs / 1000).toFixed(1)}초.` + gpuNoteText(m);
        showSteps({ model: true, file: true, result: state.lines.length > 0 });
        reveal("step-file");
        resolve(true);
      } else if (m.type === "error") {
        worker.removeEventListener("message", onMsg);
        status.textContent = `모델을 열지 못했습니다: ${m.message}`;
        status.classList.add("error");
        resolve(false);
      }
    };
    worker.addEventListener("message", onMsg);
    worker.addEventListener("error", () => {
      status.textContent = "계산 모듈을 시작하지 못했습니다. 최신 Chrome·Edge·Firefox·Safari에서 열어 주세요.";
      status.classList.add("error");
      resolve(false);
    });
    worker.postMessage({
      type: "init",
      engine: state.engineId,
      ep: params.get("ep") || "auto",
      threads: params.get("threads") ? Number(params.get("threads")) : undefined,
    });
  });
}

// ── ③ 파일 ───────────────────────────────────────────────────────

function setRunStatus(text, isError = false) {
  const s = $("run-status");
  s.textContent = text;
  s.classList.toggle("error", isError);
}

async function onFile(file) {
  if (!file) return;
  $("file-name").textContent = file.name;
  state.fileBase = file.name.replace(/\.[^.]+$/, "") || "page";
  let kind;
  try {
    kind = await sniffKind(file);
  } catch {
    kind = null;
  }
  if (!kind) {
    state.pdf = null;
    $("pdf-nav").hidden = true;
    setRunStatus(
      "이 파일은 읽을 수 없는 형식입니다. JPG·PNG 이미지나 PDF를 올려 주세요. " +
        "(TIFF·HEIC·HWP 등은 사진 프로그램에서 JPG나 PNG로 저장한 뒤 올리면 됩니다.)",
      true,
    );
    return;
  }
  try {
    if (kind === "pdf") {
      setRunStatus("PDF를 여는 중…");
      state.pdf = await openPdf(await file.arrayBuffer());
      $("pdf-count").textContent = String(state.pdf.numPages);
      $("pdf-page").max = String(state.pdf.numPages);
      $("pdf-page").value = "1";
      $("pdf-nav").hidden = false;
      setRunStatus(`${state.pdf.numPages}쪽짜리 PDF입니다. 읽을 쪽을 고르고 「이 쪽 읽기」를 누르세요.`);
      return;
    }
    state.pdf = null;
    $("pdf-nav").hidden = true;
    const dims = await imageDims(file, kind);
    if (dims && dims.width * dims.height > MAX_PIXELS) {
      setRunStatus(tooBigMessage(dims.width, dims.height), true);
      return;
    }
    setRunStatus("이미지를 여는 중…");
    let bmp;
    try {
      // 색 공간 변환을 끈다 — 파이썬 엔진(PIL)이 받는 화소값과 같게 하려는 것.
      bmp = await createImageBitmap(file, { colorSpaceConversion: "none" });
    } catch {
      setRunStatus(
        "이미지를 풀지 못했습니다. 파일이 손상되었거나 이 브라우저가 모르는 방식으로 저장된 것 같습니다. " +
          "사진 프로그램에서 JPG나 PNG로 다시 저장해 올려 주세요.",
        true,
      );
      return;
    }
    if (bmp.width * bmp.height > MAX_PIXELS) {
      setRunStatus(tooBigMessage(bmp.width, bmp.height), true);
      bmp.close();
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = bmp.width;
    canvas.height = bmp.height;
    canvas.getContext("2d", { willReadFrequently: true }).drawImage(bmp, 0, 0);
    bmp.close();
    await readCanvas(canvas, state.fileBase);
  } catch (e) {
    const msg = e && e.message ? e.message : String(e);
    if (/memory|allocation/i.test(msg)) setRunStatus(MEMORY_MESSAGE, true);
    else if (kind === "pdf")
      setRunStatus("PDF를 열지 못했습니다. 암호가 걸렸거나 손상된 파일일 수 있습니다. 다른 PDF로 해 보세요.", true);
    else setRunStatus(`파일을 열지 못했습니다(${msg}). JPG·PNG·PDF인지 확인해 주세요.`, true);
  }
}

async function readPdfPage() {
  if (!state.pdf) return;
  const n = Math.min(Math.max(1, Number($("pdf-page").value) || 1), state.pdf.numPages);
  $("pdf-page").value = String(n);
  setRunStatus(`${n}쪽을 그리는 중…`);
  try {
    const canvas = await renderPage(state.pdf, n);
    await readCanvas(canvas, `${state.fileBase}_p${n}`);
  } catch (e) {
    setRunStatus(`이 쪽을 그리지 못했습니다: ${e && e.message ? e.message : e}`, true);
  }
}

/** canvas(원본 크기)의 화소를 Worker에 보내 읽는다. */
function readCanvas(canvas, base) {
  if (!state.ready || !state.worker) {
    setRunStatus("엔진이 아직 준비되지 않았습니다. ② 단계를 먼저 마쳐 주세요.", true);
    return Promise.resolve();
  }
  const { width, height } = canvas;
  let rgba;
  let rgb;
  try {
    rgba = canvas.getContext("2d", { willReadFrequently: true }).getImageData(0, 0, width, height).data;
    rgb = new Uint8Array(width * height * 3);
  } catch {
    setRunStatus(MEMORY_MESSAGE, true);
    return Promise.resolve();
  }
  for (let i = 0, j = 0; i < rgba.length; i += 4, j += 3) {
    rgb[j] = rgba[i];
    rgb[j + 1] = rgba[i + 1];
    rgb[j + 2] = rgba[i + 2];
  }
  state.pageImage = { canvas, width, height };
  state.saveBase = base;
  const id = ++state.runId;
  const bar = $("run-progress");
  bar.hidden = false;
  bar.value = 0;
  setRunStatus("줄을 찾는 중…");
  $("pdf-read").disabled = true;
  return new Promise((resolve) => {
    const w = state.worker;
    const onMsg = (ev) => {
      const m = ev.data;
      if (m.id !== id) return;
      if (m.type === "progress") {
        if (m.stage === "detect") setRunStatus("줄을 찾는 중…");
        else {
          bar.max = Math.max(1, m.total);
          bar.value = m.done;
          setRunStatus(`글자를 읽는 중… ${m.done} / ${m.total}줄`);
        }
      } else if (m.type === "result") {
        w.removeEventListener("message", onMsg);
        bar.hidden = true;
        $("pdf-read").disabled = false;
        showResult(m.lines, m.timings);
        resolve();
      } else if (m.type === "error") {
        w.removeEventListener("message", onMsg);
        bar.hidden = true;
        $("pdf-read").disabled = false;
        setRunStatus(`읽지 못했습니다: ${m.message}`, true);
        resolve();
      }
    };
    w.addEventListener("message", onMsg);
    w.postMessage({ type: "run", id, image: { width, height, data: rgb.buffer } }, [rgb.buffer]);
  });
}

// ── ④ 결과 ───────────────────────────────────────────────────────

function showResult(lines, timings) {
  state.lines = lines;
  state.hot = -1;
  const engine = ENGINES[state.engineId];
  const sec = (timings.totalMs / 1000).toFixed(1);
  setRunStatus(lines.length ? `${lines.length}줄을 읽었습니다.` : "글자를 찾지 못했습니다. 다른 종류(①)를 골라 보세요.");
  $("result-meta").textContent = `${engine.engineName} · ${lines.length}줄 · ${sec}초 · ${epLabel(state.readyInfo)}`;
  $("result-text").value = lines.map((l) => l.text).join("\n");
  showSteps({ model: true, file: true, result: true });
  drawPage();
  reveal("step-result");
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function drawPage() {
  const img = state.pageImage;
  if (!img) return;
  const c = $("page-canvas");
  // 화면용은 긴 변 2400px까지만(원본이 아주 커도 화면 메모리를 아낀다)
  const s = Math.min(1, 2400 / Math.max(img.width, img.height));
  c.width = Math.round(img.width * s);
  c.height = Math.round(img.height * s);
  state.viewScale = s;
  const ctx = c.getContext("2d");
  ctx.drawImage(img.canvas, 0, 0, c.width, c.height);
  // 선 굵기는 《화면에 보이는 픽셀》로 맞춘다 — canvas는 CSS로 줄여 보이므로 그 비율로 나눈다.
  const k = c.clientWidth ? c.clientWidth / c.width : 1;
  const lw = 1.5 / k;
  ctx.strokeStyle = cssVar("--box");
  ctx.lineWidth = lw;
  state.lines.forEach((l, i) => {
    if (i === state.hot) return;
    const [x1, y1, x2, y2] = l.bbox.map((v) => v * s);
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  });
  // 고른 줄은 맨 나중에 그려 다른 상자에 가리지 않게 한다
  const hot = state.lines[state.hot];
  if (hot) {
    const [x1, y1, x2, y2] = hot.bbox.map((v) => v * s);
    ctx.fillStyle = cssVar("--box-hot") + "40";
    ctx.fillRect(x1, y1, x2 - x1, y2 - y1);
    ctx.strokeStyle = cssVar("--box-hot");
    ctx.lineWidth = 3 / k;
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  }
}

function highlight(i, scroll) {
  if (i === state.hot) return;
  state.hot = i;
  drawPage();
  if (scroll && i >= 0 && state.lines[i]) {
    const pane = document.querySelector(".image-pane");
    const c = $("page-canvas");
    const k = c.clientWidth / c.width;
    const [x1, y1] = state.lines[i].bbox.map((v) => v * state.viewScale * k);
    pane.scrollTo({ top: Math.max(0, y1 - 40), left: Math.max(0, x1 - 40), behavior: "smooth" });
  }
}

function caretLine() {
  const ta = $("result-text");
  return ta.value.slice(0, ta.selectionStart).split("\n").length - 1;
}

function onCanvasClick(ev) {
  const c = $("page-canvas");
  const r = c.getBoundingClientRect();
  const x = ((ev.clientX - r.left) / r.width) * c.width / state.viewScale;
  const y = ((ev.clientY - r.top) / r.height) * c.height / state.viewScale;
  let best = -1;
  let bestArea = Infinity;
  state.lines.forEach((l, i) => {
    const [x1, y1, x2, y2] = l.bbox;
    if (x >= x1 && x <= x2 && y >= y1 && y <= y2) {
      const a = (x2 - x1) * (y2 - y1);
      if (a < bestArea) {
        bestArea = a;
        best = i;
      }
    }
  });
  if (best < 0) return;
  const ta = $("result-text");
  const rows = ta.value.split("\n");
  if (best < rows.length) {
    let start = 0;
    for (let k = 0; k < best; k++) start += rows[k].length + 1;
    ta.focus();
    ta.setSelectionRange(start, start + rows[best].length);
  }
  highlight(best, false);
}

async function copyText() {
  const btn = $("btn-copy");
  try {
    await navigator.clipboard.writeText($("result-text").value);
    btn.textContent = "복사했습니다";
  } catch {
    $("result-text").select();
    btn.textContent = "Ctrl+C로 복사하세요";
  }
  setTimeout(() => (btn.textContent = "복사"), 1800);
}

function saveText() {
  const blob = new Blob([$("result-text").value], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = h("a", { href: url, download: `${state.saveBase || "page"}.txt` });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// ── 받은 모델 목록 ───────────────────────────────────────────────

async function renderStored() {
  const box = $("stored-list");
  box.replaceChildren();
  let stored;
  try {
    stored = await listStored();
  } catch {
    box.append(h("p", { text: "이 브라우저의 저장소를 읽지 못했습니다." }));
    return;
  }
  if (!stored.length) {
    box.append(h("p", { text: "받은 모델이 없습니다." }));
    return;
  }
  for (const engine of Object.values(ENGINES)) {
    const mine = stored.filter((m) => m.engine === engine.id);
    if (!mine.length) continue;
    const size = mine.reduce((s, m) => s + m.size, 0);
    const complete = mine.length === engine.files.length;
    const btn = h("button", { type: "button", text: "지우기" });
    btn.addEventListener("click", async () => {
      if (!window.confirm(`${engine.engineName} 모델(${formatSize(size)})을 지울까요? 다음에 쓸 때 다시 받아야 합니다.`)) return;
      await removeEngine(engine.id);
      if (state.engineId === engine.id) {
        stopWorker();
        if (state.kind && state.kind.engine === engine.id) await selectKind(state.kind);
      }
      renderStored();
    });
    box.append(
      h(
        "div",
        { class: "stored-row" },
        h("span", {
          class: "name",
          text: `${engine.engineName} — 파일 ${mine.length}/${engine.files.length}개 · ${formatSize(size)}${complete ? "" : " (덜 받음)"}`,
        }),
        h("span", { text: `받은 날 ${mine[0].savedAt.slice(0, 10)}` }),
        btn,
      ),
    );
  }
  box.append(h("p", { text: `모델 전체 크기: NDLOCR-Lite ${formatSize(totalSize(ENGINES.ndlocr))}, 古典籍OCR-Lite ${formatSize(totalSize(ENGINES.koten))}` }));
}

// ── 시작 ─────────────────────────────────────────────────────────

function wire() {
  renderKinds();
  renderStored();
  const input = $("file-input");
  input.addEventListener("change", () => onFile(input.files[0]));
  const drop = $("drop");
  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.classList.add("over");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    onFile(e.dataTransfer.files[0]);
  });
  $("pdf-read").addEventListener("click", readPdfPage);
  $("pdf-prev").addEventListener("click", () => {
    $("pdf-page").value = String(Math.max(1, Number($("pdf-page").value) - 1));
  });
  $("pdf-next").addEventListener("click", () => {
    const max = state.pdf ? state.pdf.numPages : 1;
    $("pdf-page").value = String(Math.min(max, Number($("pdf-page").value) + 1));
  });
  const ta = $("result-text");
  const follow = () => highlight(caretLine(), true);
  ta.addEventListener("click", follow);
  ta.addEventListener("keyup", follow);
  $("page-canvas").addEventListener("click", onCanvasClick);
  $("btn-copy").addEventListener("click", copyText);
  $("btn-save").addEventListener("click", saveText);
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawPage);
  // 상자 선 굵기는 화면 폭에 맞춰 정하므로 창 크기가 바뀌면 다시 그린다
  let resizeTimer = 0;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(drawPage, 150);
  });
}

wire();

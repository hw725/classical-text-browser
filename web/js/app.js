/**
 * 화면 — 두 상태.
 *   (가) 시작: 「무엇을 읽습니까」(고르면 모델을 저절로 받는다) → 「쪽을 넣으세요」(파일·폴더·끌어 놓기·붙여넣기).
 *   (나) 작업: 위 도구 띠(진행·멈추기·LLM으로 다시 읽기·내보내기 ▾) + 쪽 목록 / 이미지 / 글 세 칸.
 *   설정(LLM 연결·받은 모델)은 톱니 하나로, 흐름 밖에 둔다. 처음 LLM 단추를 누르면 그 자리에서 열린다.
 *
 * 지키는 것:
 *   - 화면에 넣는 글(파일 이름·인식 결과·오류문)은 모두 textContent로 넣는다. innerHTML을 쓰지 않는다.
 *   - 이미지·결과는 어디에도 보내지 않는다. 바깥으로 나가는 요청은 모델 받기(NDL 원본 GitHub)와,
 *     사용자가 LLM 판독을 고르고 키를 넣었을 때 그 회사 API로 가는 요청(llm.js) 둘뿐이다.
 *   - 키는 localStorage에만 두고, 화면에는 끝 4글자만 그린다.
 *   - 계산은 Worker(ocr-worker.js)에서 한다 — 화면이 멈추지 않는다.
 *   - 여러 쪽: 쪽마다 비트맵을 만들어 읽고 곧바로 버린다. 원본 파일(File)만 손에 쥐고, 고른 쪽을 볼 때 다시 그린다.
 *     결과(글·상자)는 IndexedDB(results-store.js)에 두어 새로 고쳐도 남는다. 이미지는 두지 않는다.
 */

import { ENGINES, formatSize, modelUrl, totalSize } from "./models.js";
import { downloadFile, listStored, missingFiles, removeEngine } from "./model-store.js";
import { openPdf, renderPage } from "./pdf-pages.js";
import {
  buildUserPrompt,
  clearKey,
  getKey,
  getModel,
  listModels,
  maskKey,
  polishMarkdown,
  readImage,
  setKey,
  setModel,
  translateText,
  webProviders,
} from "./llm.js";
import {
  bulkNote,
  etaText,
  findPrior,
  isTextTarget,
  joinAll,
  makeZip,
  naturalCompare,
  pageBody,
  pageLabel,
  parseRange,
  pastedImages,
  priorSummary,
  resumePlan,
  runQueue,
  txtNames,
} from "./batch.js";
import { clearAll, loadAll, removePages, saveAll, savePage } from "./results-store.js";
import { browserApplied, jpegOrientation, orientMatrix, orientedSize } from "./exif.js";
import { buildExport, withHashes } from "./local-export.js";
import { buildCleanMarkdown, compareMarkdown, splitForPolish, summarizeReport } from "./mdclean.js";
import { imagePageSize, jpegInfo, makeSearchablePdf, pageTextLines } from "./pdf-writer.js";
import { cropSize, editedCount, isVerticalPage, nextToProof, proofKey, proofRows, segments, setRow } from "./proof.js";

// ── 종류(첫 질문) — 자료별 안내는 한 줄씩만 ──────────────────────────

const KINDS = [
  { id: "print", title: "한문·일본어 활자본", note: "활자로 찍은 근현대 책·신문", engine: "ndlocr" },
  { id: "koten", title: "고전적(목판·필사)", note: "목판본·필사본·고활자본", engine: "koten" },
  // NDL 두 엔진은 글자표에 한글이 없어 한글을 읽지 못한다 — 한글은 이 엔진으로만
  {
    id: "hangul",
    title: "순한글 문헌",
    // 이 엔진(korean_PP-OCRv5_mobile_rec)의 글자표에 한자가 0자다 — 한자는 아무 표시 없이 빠지고 앞뒤 글이 붙는다(실측)
    note: "한글로 된 책·문서(가로쓰기). 한자는 읽지 못하고 빠집니다 — 한자가 섞이면 「한자가 섞인 논문·그 밖」",
    engine: "hangul",
  },
  {
    id: "magazine",
    title: "국한문 잡지",
    note: "근대 국한문 → KMMOCR(다른 사이트)가 더 맞습니다",
    info: "국한문 혼용 근대 잡지는 근대 잡지용 OCR인 KMMOCR에서 읽어 보세요. 올린 이미지를 어떻게 다루는지는 그 사이트의 안내를 확인하세요.",
    link: { href: "https://modernmag.kr/ocr/", text: "KMMOCR 열기 (modernmag.kr)" },
  },
  {
    id: "mixed",
    title: "한자가 섞인 논문·그 밖",
    note: "여러 문자가 섞인 글 → LLM 판독(내 API 키)",
    llm: { direction: "horizontal_ltr", language: "mixed" },
  },
];

/** 엔진 결과를 「LLM으로 다시 읽기」할 때 종류마다 처음 고를 서사 방향·언어. 설정에서 바꿀 수 있다. */
const LLM_DEFAULTS = {
  print: { direction: "vertical_rtl", language: "classical_chinese" },
  koten: { direction: "vertical_rtl", language: "classical_chinese" },
  hangul: { direction: "horizontal_ltr", language: "korean" },
};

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

function prefGet(k) {
  try {
    return localStorage.getItem(k) || "";
  } catch {
    return "";
  }
}

function prefSet(k, v) {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* 기억 못 해도 쓰는 데는 문제없다 */
  }
}

const params = new URLSearchParams(location.search);

const state = {
  kind: null,
  engineId: null,
  worker: null,
  ready: false,
  readyInfo: null,
  loading: null, // 모델 받기·열기 중인 Promise
  // 여러 쪽
  staged: [], // 올렸지만 아직 줄에 넣지 않은 파일: { file, kind, name, size, pageCount, key, range, prior, resume }
  queue: [], // 쪽: { id, order, file, fileKey, name, size, page, pageCount, status, text, lines, source, meta, error, thumb }
  pdfs: new Map(), // fileKey → 열린 PDF(파일을 들고 있는 동안만)
  running: false,
  stopReq: false,
  durations: [],
  autoRun: false, // 모델이 준비되면 곧바로 읽기 시작
  sel: null, // 보고 있는 쪽 id
  picked: new Set(), // 목록에서 고른(체크한) 쪽 id — 도구 띠의 단추가 걸리는 범위
  view: "start", // "start" | "work"
  // 보고 있는 쪽
  pageImage: null, // { canvas(원본 크기), width, height }
  lines: [],
  hot: -1,
  zoom: 1, // 맞춤 배율에 곱하는 값(1 = 맞춤)
  fit: true,
  runId: 0,
  pasteNo: 1,
  camNo: 1, // 사진 찍기 이름 번호(사진-1.jpg …)
  llm: { providers: null, prompt: null, trPrompt: null, providerId: "", direction: "horizontal_ltr", language: "mixed" },
  llmPending: null, // 설정을 마치면 할 일: { mode: "read" | "translate", items }
  textTab: "read", // 글 칸: "read"(읽은 글) | "proof"(줄별 교정) | "tr"(번역)
  pageImageId: null, // pageImage가 어느 쪽의 것인가(줄별 교정의 이미지 조각이 다른 쪽 그림을 자르지 않게)
  proofCur: -1, // 줄별 교정에서 지금 줄
  proofFor: null, // 줄별 교정을 그린 때의 { id, text, img } — 같으면 다시 그리지 않는다(쓰는 중에 칸이 바뀌지 않게)
};

let nextId = 1;
let nextFileKey = 1;

const KIND_PREF = "ctb-web.kind";
const PROVIDER_PREF = "ctb-web.llm-provider";
const SPEED_PREF = "ctb-web.ms-per-page.";

// ── 두 상태 ──────────────────────────────────────────────────────

function setView(v) {
  state.view = v;
  $("start").hidden = v !== "start";
  $("work").hidden = v !== "work";
  $("btn-to-work").hidden = !(v === "start" && state.queue.length);
  $("work-title").hidden = v !== "work";
  if (v === "work") {
    updateWorkTitle();
    requestAnimationFrame(drawPage);
  }
}

function updateWorkTitle() {
  const names = new Set(state.queue.map((q) => q.name));
  $("work-title").textContent = state.queue.length ? `${bundleTitle(names)} · ${state.queue.length}쪽` : "";
}

function bundleTitle(names) {
  const first = state.queue[0];
  if (!first) return "";
  const base = first.name.split(/[\\/]/).pop();
  return names.size > 1 ? `${base} 외 ${names.size - 1}` : base;
}

// ── (가) 무엇을 읽습니까 ──────────────────────────────────────────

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
        h("span", { class: "radio", "aria-hidden": "true" }),
        h("span", { class: "kind-title", text: k.title }),
        h("span", { class: "kind-note", text: eng ? `${k.note} · ${eng.engineName}` : k.note }),
      ),
    );
  }
}

/** 고른 종류 아래 한 줄(모델 받는 중·준비됨·안내·오류). */
function modelLine(parts, isError = false) {
  const el = $("model-line");
  el.replaceChildren(...parts.filter(Boolean).map((p) => (p instanceof Node ? p : document.createTextNode(p))));
  el.classList.toggle("error", isError);
  el.hidden = !parts.length;
}

async function selectKind(k) {
  state.kind = k;
  prefSet(KIND_PREF, k.id);
  const radio = document.querySelector(`input[name="kind"][value="${k.id}"]`);
  if (radio && !radio.checked) radio.checked = true;
  if (k.llm) {
    stopWorker();
    state.engineId = null;
    state.llm.direction = k.llm.direction;
    state.llm.language = k.llm.language;
    await loadLlmData().catch(() => null);
    renderLlmLine();
    updateStartLabel();
    return;
  }
  if (!k.engine) {
    stopWorker();
    state.engineId = null;
    modelLine([k.info, " ", k.link ? h("a", { href: k.link.href, target: "_blank", rel: "noopener noreferrer", text: k.link.text }) : null]);
    updateStartLabel();
    return;
  }
  if (state.engineId !== k.engine) {
    stopWorker();
    state.engineId = k.engine;
  }
  updateStartLabel();
  await ensureEngine();
}

/** LLM 판독을 고른 때의 한 줄: 지금 연결과 「연결 정하기」. */
function renderLlmLine() {
  const p = currentProvider();
  const key = p ? getKey(p.id) : "";
  const btn = h("button", { type: "button", class: "ghost small", text: key ? "연결 바꾸기" : "연결 정하기", onclick: () => openSettings() });
  modelLine([p && key ? `LLM 판독 · ${p.display_name} · 키 ${maskKey(key)} · 쪽마다 그 회사 요금이 듭니다 ` : "LLM 판독 — 회사와 내 API 키를 먼저 정하세요 ", btn]);
}

// ── 모델: 고르면 저절로 받고 연다 ────────────────────────────────

function ensureEngine() {
  if (state.ready && state.worker) return Promise.resolve(true);
  // 다른 종류의 모델을 받거나 여는 중이면 그것을 기다리지 않는다 — 그쪽은 engineId가 바뀐 것을 보고 스스로 그만둔다.
  // (전에는 이 자리에서 그 Promise를 돌려주어, 古典籍을 여는 중에 순한글로 바꾸면 순한글 모델이 영영 열리지 않았다)
  if (state.loading && state.loadingFor === state.engineId) return state.loading;
  const engineId = state.engineId;
  state.loadingFor = engineId;
  const job = (async () => {
    const engine = ENGINES[engineId];
    let missing;
    try {
      missing = await missingFiles(engine);
    } catch {
      modelLine(["이 브라우저의 저장소(IndexedDB)를 열지 못했습니다. 사생활 보호 모드라면 일반 창에서 열어 주세요."], true);
      return false;
    }
    if (missing.length) {
      const need = missing.reduce((s, f) => s + f.size, 0);
      const bar = h("progress", { max: String(need), value: "0" });
      const label = h("span", { text: `모델 받는 중 0 / ${formatSize(need)} (처음 한 번만)` });
      modelLine([label, bar]);
      let doneBytes = 0;
      try {
        for (const f of missing) {
          await downloadFile(modelUrl(engine, f), engine, f, (got) => {
            bar.value = doneBytes + got;
            label.textContent = `모델 받는 중 ${formatSize(doneBytes + got)} / ${formatSize(need)} (처음 한 번만)`;
          });
          doneBytes += f.size;
        }
        try {
          await navigator.storage?.persist?.();
        } catch {
          /* 영구 저장 요청이 거절돼도 쓰는 데는 문제없다 */
        }
        renderStored();
      } catch (e) {
        if (state.engineId !== engineId) return false;
        const retry = h("button", { type: "button", class: "small", text: "다시 받기", onclick: () => ensureEngine() });
        modelLine([`${e && e.message ? e.message : String(e)} `, retry], true);
        return false;
      }
    }
    if (state.engineId !== engineId) return false;
    return startEngine();
  })().finally(() => {
    if (state.loading === job) {
      state.loading = null;
      state.loadingFor = null;
    }
  });
  state.loading = job;
  return job;
}

function stopWorker() {
  if (state.worker) state.worker.terminate();
  state.worker = null;
  state.ready = false;
  state.readyInfo = null;
  // 여는 중이던 Worker를 끊었으면 그 기다림도 끝낸다 — 끊긴 Worker는 답하지 않으므로 그대로 두면 영영 기다린다
  if (state.startResolve) {
    const r = state.startResolve;
    state.startResolve = null;
    r(false);
  }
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

function startEngine() {
  stopWorker();
  modelLine(["모델을 여는 중…"]);
  const worker = new Worker(new URL("./ocr-worker.js", import.meta.url), { type: "module" });
  state.worker = worker;
  const engine = ENGINES[state.engineId];
  return new Promise((done) => {
    const resolve = (v) => {
      if (state.startResolve === resolve) state.startResolve = null;
      done(v);
    };
    state.startResolve = resolve;
    const onMsg = (ev) => {
      const m = ev.data;
      if (m.type === "ready") {
        worker.removeEventListener("message", onMsg);
        state.ready = true;
        state.readyInfo = m;
        modelLine([`준비됨 · ${engine.engineName} · ${epLabel(m)}.` + gpuNoteText(m)]);
        updateStartLabel();
        resolve(true);
        if (state.autoRun) {
          state.autoRun = false;
          runPending();
        }
      } else if (m.type === "error") {
        worker.removeEventListener("message", onMsg);
        modelLine([`모델을 열지 못했습니다: ${m.message}`], true);
        resolve(false);
      }
    };
    worker.addEventListener("message", onMsg);
    worker.addEventListener("error", () => {
      modelLine(["계산 모듈을 시작하지 못했습니다. 최신 Chrome·Edge·Firefox·Safari에서 열어 주세요."], true);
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

// ── 설정(톱니): LLM 연결 ─────────────────────────────────────────

async function loadLlmData() {
  if (state.llm.providers && state.llm.prompt && state.llm.trPrompt) return;
  const get = async (p) => {
    const r = await fetch(new URL(p, import.meta.url));
    if (!r.ok) throw new Error(`${p}: ${r.status}`);
    return r.json();
  };
  const [prov, prompt, trPrompt] = await Promise.all([
    get("../data/llm-providers.json"),
    get("../data/ocr-prompt.json"),
    get("../data/translation-prompt.json"),
  ]);
  state.llm.providers = webProviders(prov);
  state.llm.prompt = prompt;
  state.llm.trPrompt = trPrompt;
  const usable = state.llm.providers.filter((p) => p.access.status !== "blocked");
  const pref = prefGet(PROVIDER_PREF);
  if (!usable.some((p) => p.id === state.llm.providerId)) {
    state.llm.providerId = (usable.find((p) => p.id === pref) || usable.find((p) => getKey(p.id)) || usable[0] || {}).id || "";
  }
}

function currentProvider() {
  return (state.llm.providers || []).find((p) => p.id === state.llm.providerId) || null;
}

function llmReady() {
  const p = currentProvider();
  return !!(p && getKey(p.id) && llmModel(p));
}

function llmModel(p) {
  const el = $("llm-model");
  return ((el ? el.value : "") || getModel(p.id) || p.builtin_model || "").trim();
}

/** 사용자가 서사 방향·언어를 손대지 않았으면 고른 종류에 맞춰 둔다(고전적·활자본이면 세로쓰기·고전 한문). */
function applyKindDefaults() {
  if (state.llmTouched || !state.kind) return;
  const d = state.kind.llm || LLM_DEFAULTS[state.kind.id];
  if (!d) return;
  state.llm.direction = d.direction;
  state.llm.language = d.language;
}

async function openSettings(pending = null) {
  state.llmPending = pending;
  applyKindDefaults();
  const sheet = $("settings");
  sheet.hidden = false;
  $("btn-settings").setAttribute("aria-expanded", "true");
  try {
    await loadLlmData();
  } catch {
    $("llm-body").replaceChildren(h("p", { class: "error", text: "연결 목록을 읽지 못했습니다. 페이지를 새로 고쳐 주세요." }));
    return;
  }
  renderLlmStep();
  renderStored();
  syncSheetRun();
  const first = sheet.querySelector("#key-input, input[name=provider]:checked, button");
  if (first) first.focus();
}

function closeSettings() {
  $("settings").hidden = true;
  state.llmPending = null;
  $("btn-settings").setAttribute("aria-expanded", "false");
  if (state.kind && state.kind.llm) renderLlmLine();
}

/** 설정 판의 「고른 N쪽 읽기·번역하기」 — 키 없이 LLM·번역 단추를 눌러 판이 열렸을 때만. */
function syncSheetRun() {
  const box = $("sheet-acts");
  const p = state.llmPending;
  box.hidden = !(p && p.items.length);
  if (!p) return;
  const btn = $("sheet-run");
  const what = p.items.length === 1 ? "이 쪽을" : `고른 ${p.items.length}쪽을`;
  btn.textContent = p.mode === "translate" ? `${what} 한국어로 번역` : `${what} LLM으로 읽기`;
  btn.disabled = !llmReady() || state.running;
  btn.title = llmReady() ? "" : "위에서 키를 저장하면 누를 수 있습니다";
}

function renderLlmStep() {
  const body = $("llm-body");
  body.replaceChildren();
  const { providers, prompt } = state.llm;
  body.append(
    h("p", {
      class: "hint",
      text: "고른 회사의 API에 쪽 이미지를 이 브라우저에서 바로 보내 읽습니다. 요금은 그 회사가 내 키로 쪽마다 매깁니다.",
    }),
  );
  const list = h("div", { class: "providers", role: "radiogroup", "aria-label": "연결" });
  for (const p of providers) {
    const blocked = p.access.status === "blocked";
    const saved = getKey(p.id);
    const input = h("input", {
      type: "radio",
      name: "provider",
      value: p.id,
      checked: p.id === state.llm.providerId,
      disabled: blocked,
      onchange: () => {
        state.llm.providerId = p.id;
        prefSet(PROVIDER_PREF, p.id);
        renderLlmStep();
        syncSheetRun();
      },
    });
    list.append(
      h(
        "label",
        { class: `provider${blocked ? " blocked" : ""}`, title: p.access.note || null },
        input,
        h("span", { class: "provider-name", text: p.display_name }),
        saved ? h("span", { class: "provider-state", text: maskKey(saved) }) : null,
        blocked ? h("span", { class: "provider-state", text: "쓸 수 없음" }) : null,
      ),
    );
  }
  body.append(list);

  const p = currentProvider();
  if (!p) return;
  if (p.access.note) body.append(h("p", { class: "provider-note", text: p.access.note }));
  body.append(h("p", { class: "key-note", text: "키는 이 브라우저에만 저장됩니다." }));
  const saved = getKey(p.id);
  const keyRow = h("div", { class: "key-row" });
  const keyStatus = h("p", { class: "status", role: "status", "aria-live": "polite" });
  if (saved) {
    keyRow.append(
      h("span", { class: "key-saved", text: `저장된 ${p.display_name} 키 ${maskKey(saved)}` }),
      h("button", {
        type: "button",
        class: "small",
        id: "key-clear",
        text: "지우기",
        onclick: () => {
          clearKey(p.id);
          renderLlmStep();
          syncSheetRun();
          $("key-input")?.focus();
        },
      }),
    );
  } else {
    const keyInput = h("input", {
      type: "password",
      id: "key-input",
      autocomplete: "off",
      spellcheck: "false",
      placeholder: p.key_placeholder || "API 키",
      "aria-label": `${p.display_name} API 키`,
    });
    const save = () => {
      const v = keyInput.value.trim();
      keyInput.value = "";
      if (!v) {
        keyStatus.textContent = "키를 붙여 넣은 뒤 「저장」을 누르세요.";
        keyStatus.classList.add("error");
        return;
      }
      if (!setKey(p.id, v)) {
        keyStatus.textContent = "이 브라우저가 저장을 막았습니다(사생활 보호 모드 등). 일반 창에서 열어 주세요.";
        keyStatus.classList.add("error");
        return;
      }
      renderLlmStep();
      syncSheetRun();
    };
    keyInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") save();
    });
    keyRow.append(keyInput, h("button", { type: "button", class: "primary small", id: "key-save", text: "저장", onclick: save }));
    if (p.help_url) keyRow.append(h("a", { href: p.help_url, target: "_blank", rel: "noopener noreferrer", text: "키 발급" }));
  }
  body.append(keyRow, keyStatus);

  // 모델 — 목록 API가 되면 고르게 하고, 언제나 직접 적을 수도 있다
  const modelInput = h("input", {
    type: "text",
    id: "llm-model",
    list: "llm-model-list",
    spellcheck: "false",
    autocomplete: "off",
    value: getModel(p.id) || p.builtin_model || "",
    placeholder: p.builtin_model || "모델 이름(예: vendor/model)",
  });
  modelInput.addEventListener("change", () => {
    setModel(p.id, modelInput.value.trim());
    syncSheetRun();
  });
  const datalist = h("datalist", { id: "llm-model-list" });
  const modelStatus = h("span", { class: "hint", role: "status", "aria-live": "polite" });
  const modelRow = h("div", { class: "field-row" }, h("label", { for: "llm-model", text: "모델" }), modelInput, datalist);
  if (p.model_list && saved) {
    const btn = h("button", { type: "button", class: "small", id: "llm-models", text: "목록 불러오기" });
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      modelStatus.textContent = "불러오는 중…";
      const names = await listModels(p, getKey(p.id));
      btn.disabled = false;
      if (!names) {
        modelStatus.textContent = "목록을 받지 못했습니다. 모델 이름을 직접 적어 주세요.";
        return;
      }
      datalist.replaceChildren(...names.map((n) => h("option", { value: n })));
      modelStatus.textContent = `${names.length}개 — 칸을 누르면 고를 수 있습니다.`;
    });
    modelRow.append(btn);
  }
  modelRow.append(modelStatus);
  body.append(modelRow);

  const sel = (id, label, table, value, onChange) => {
    const s = h("select", { id }, ...Object.entries(table).map(([k, v]) => h("option", { value: k, selected: k === value, text: v })));
    s.addEventListener("change", () => onChange(s.value));
    return h("div", { class: "field-row" }, h("label", { for: id, text: label }), s);
  };
  body.append(
    sel("llm-direction", "서사 방향", prompt.directions, state.llm.direction, (v) => (state.llm.direction = v)),
    sel("llm-language", "언어", prompt.languages, state.llm.language, (v) => (state.llm.language = v)),
    h("p", {
      class: "hint",
      text: "공용 PC라면 다 쓴 뒤 「지우기」로 키를 지워 주세요. 판독·번역 지시문은 로컬 앱(고전서지 통합 브라우저)의 것과 같습니다. 번역도 이 연결·키·모델로 합니다(서사 방향·언어는 판독에만 씁니다).",
    }),
  );
}

/** canvas → JPEG base64. 긴 변 2400px까지 줄인다(보내는 양을 줄이고 회사별 이미지 한도 안에 둔다). */
async function canvasToJpeg(canvas) {
  const s = Math.min(1, 2400 / Math.max(canvas.width, canvas.height));
  let c = canvas;
  if (s < 1) {
    c = document.createElement("canvas");
    c.width = Math.round(canvas.width * s);
    c.height = Math.round(canvas.height * s);
    c.getContext("2d").drawImage(canvas, 0, 0, c.width, c.height);
  }
  const blob = await new Promise((res) => c.toBlob(res, "image/jpeg", 0.9));
  if (c !== canvas) releaseCanvas(c);
  if (!blob) throw new Error("이미지를 JPEG로 바꾸지 못했습니다.");
  const url = await new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(String(fr.result));
    fr.onerror = () => rej(fr.error);
    fr.readAsDataURL(blob);
  });
  return { mime: "image/jpeg", base64: url.slice(url.indexOf(",") + 1) };
}

/** LLM으로 쪽 하나. 출력: { lines, meta, source, note } */
async function llmRead(canvas) {
  await loadLlmData();
  const p = currentProvider();
  if (!p) throw new Error("설정(⚙)에서 연결을 먼저 골라 주세요.");
  const key = getKey(p.id);
  if (!key) throw new Error(`설정(⚙)에서 ${p.display_name} 키를 먼저 저장해 주세요.`);
  const model = llmModel(p);
  if (!model) throw new Error("설정(⚙)에서 모델 이름을 적어 주세요.");
  setModel(p.id, model);
  const image = await canvasToJpeg(canvas);
  const { prompt } = state.llm;
  const r = await readImage(p, {
    key,
    model,
    system: prompt.system,
    user: buildUserPrompt(prompt, state.llm.direction, state.llm.language),
    image,
  });
  const notes = [];
  if (r.truncated) notes.push("답이 길이 한도에서 잘렸습니다 — 끝 줄이 빠졌을 수 있습니다.");
  if (r.status === "recovered") notes.push("답이 중간에 끊겨 온전한 줄만 건졌습니다.");
  if (r.status === "plain") notes.push("모델이 약속한 형식(JSON)으로 답하지 않아 받은 글을 줄 단위로 그대로 옮겼습니다.");
  return {
    lines: r.lines.map((text) => ({ text, bbox: null })),
    source: "llm",
    engine: { id: "llm", provider: p.id, model },
    meta: `LLM 판독 · ${p.display_name} · ${model} · ${(r.ms / 1000).toFixed(1)}초`,
    note: notes.join(" "),
  };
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

function tooBigMessage(w, hgt) {
  const mp = ((w * hgt) / 1e6).toFixed(0);
  return (
    `이미지가 너무 큽니다(${w}×${hgt}, 약 ${mp}백만 화소). 브라우저 메모리가 모자라 읽지 못할 수 있습니다. ` +
    "긴 변이 4000~6000px쯤 되게 줄여서 다시 올려 주세요(사진 편집 프로그램의 「크기 조정」)."
  );
}

const MEMORY_MESSAGE =
  "메모리가 부족해 이미지를 다루지 못했습니다. 다른 탭·프로그램을 닫고 이 페이지를 새로 고친 뒤 다시 해 보세요. " +
  "그래도 안 되면 더 작은 이미지로 해 보세요.";

const UNSUPPORTED_MESSAGE =
  "읽을 수 없는 형식입니다. JPG·PNG 이미지나 PDF만 받습니다. " +
  "(TIFF·HEIC·HWP 등은 사진 프로그램에서 JPG나 PNG로 저장한 뒤 올리면 됩니다.)";

function releaseCanvas(c) {
  // 화소 메모리를 바로 돌려준다(가비지 수집을 기다리지 않는다)
  c.width = 0;
  c.height = 0;
}

// ── (가) 쪽을 넣으세요 ───────────────────────────────────────────

function setStartStatus(text, isError = false) {
  const s = $("start-status");
  s.textContent = text;
  s.classList.toggle("error", isError);
}

function setRunStatus(text, isError = false) {
  const s = $("run-status");
  s.textContent = text;
  s.title = text; // 넓은 화면에서는 두 줄까지만 보이므로 전체를 마우스로 볼 수 있게
  s.classList.toggle("error", isError);
}

/** 끌어 놓은 것(파일·폴더)을 파일 목록으로 푼다. 폴더는 안쪽까지 내려간다. */
async function filesFromDrop(dt) {
  const items = dt.items ? [...dt.items] : [];
  const entries = items.map((it) => (it.webkitGetAsEntry ? it.webkitGetAsEntry() : null)).filter(Boolean);
  if (!entries.length) return [...(dt.files || [])].map((f) => ({ file: f, path: f.name }));
  const out = [];
  const walk = async (entry, prefix) => {
    if (entry.isFile) {
      const f = await new Promise((res, rej) => entry.file(res, rej));
      out.push({ file: f, path: prefix + f.name });
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      for (;;) {
        const batch = await new Promise((res, rej) => reader.readEntries(res, rej));
        if (!batch.length) break;
        for (const e of batch) await walk(e, `${prefix}${entry.name}/`);
      }
    }
  };
  for (const e of entries) await walk(e, "");
  return out;
}

/** 고른 파일들을 점검해 《올린 파일》 목록에 더한다(아직 읽지 않는다). 출력: 더한 개수 */
async function addFiles(list, { sort = true } = {}) {
  const picked = list.filter((x) => x && x.file);
  if (!picked.length) return 0;
  if (sort) picked.sort((a, b) => naturalCompare(a.path, b.path));
  const skipped = [];
  let added = 0;
  setStartStatus("파일을 살펴보는 중…");
  for (const { file, path } of picked) {
    let kind = null;
    try {
      kind = await sniffKind(file);
    } catch {
      kind = null;
    }
    if (!kind) {
      skipped.push(path);
      continue;
    }
    const entry = {
      file,
      name: path,
      size: file.size,
      kind: kind === "pdf" ? "pdf" : "image",
      key: nextFileKey++,
      pageCount: 1,
      range: "",
    };
    if (kind === "pdf") {
      try {
        const pdf = await openPdf(await file.arrayBuffer());
        entry.pageCount = pdf.numPages;
        state.pdfs.set(entry.key, pdf);
      } catch {
        skipped.push(`${path}(PDF를 열지 못함 — 암호가 걸렸거나 손상된 파일)`);
        continue;
      }
    } else {
      const dims = await imageDims(file, kind).catch(() => null);
      if (dims && dims.width * dims.height > MAX_PIXELS) {
        skipped.push(`${path}(${tooBigMessage(dims.width, dims.height)})`);
        continue;
      }
      // 휴대폰 사진의 방향 표지(EXIF)와 돌리기 전 크기 — 그림을 풀 때 브라우저가 돌려 주었는지 가리는 데 쓴다
      if (kind === "jpeg") {
        try {
          entry.orient = jpegOrientation(new Uint8Array(await file.slice(0, 1 << 17).arrayBuffer()));
        } catch {
          entry.orient = 1;
        }
        if (dims) {
          entry.rawW = dims.width;
          entry.rawH = dims.height;
        }
      }
    }
    // 새로 고친 뒤 같은 파일을 다시 올렸으면 지난 결과에서 잇는다(기본) — 「처음부터」로 바꿀 수 있다
    const prior = findPrior(state.queue, { name: entry.name, size: entry.size, pageCount: entry.kind === "pdf" ? entry.pageCount : 1 });
    if (prior.length) {
      entry.prior = prior;
      entry.resume = true;
    }
    state.staged.push(entry);
    added++;
  }
  renderStaged();
  if (skipped.length) setStartStatus(`${UNSUPPORTED_MESSAGE} 건너뛴 파일: ${skipped.join(", ")}`, true);
  else setStartStatus("");
  return added;
}

/** 올린 파일 목록 — PDF는 쪽 범위 칸, 지난 결과가 있으면 「이어 읽기·처음부터」. */
function renderStaged() {
  const box = $("staged");
  box.replaceChildren();
  if (!state.staged.length) {
    box.hidden = true;
    $("cam-label").textContent = "사진 찍기";
    return;
  }
  box.hidden = false;
  const ul = h("ul", { class: "staged-list" });
  state.staged.forEach((s, i) => {
    const li = h("li", {}, h("span", { class: "staged-name", text: s.name }));
    if (s.kind === "pdf") {
      const id = `range-${s.key}`;
      const input = h("input", {
        type: "text",
        id,
        class: "range",
        inputmode: "numeric",
        placeholder: "전체",
        value: s.range,
        "aria-label": `${s.name} 쪽 범위`,
      });
      input.addEventListener("input", () => {
        s.range = input.value;
        updateStartLabel();
      });
      li.append(h("span", { class: "staged-kind", text: `PDF ${s.pageCount}쪽` }), h("label", { class: "staged-kind", for: id, text: "범위" }), input);
    } else {
      const how = s.name.startsWith("붙여넣기-") ? "붙여 넣음" : s.name.startsWith("사진-") ? "찍은 사진" : "이미지";
      li.append(h("span", { class: "staged-kind", text: s.orient > 1 ? `${how} · 방향 바로잡음` : how }));
    }
    li.append(
      h("button", {
        type: "button",
        class: "ghost small",
        text: "빼기",
        "aria-label": `${s.name} 빼기`,
        onclick: () => {
          state.staged.splice(i, 1);
          if (s.kind === "pdf" && !state.queue.some((q) => q.fileKey === s.key)) {
            state.pdfs.get(s.key)?.destroy?.();
            state.pdfs.delete(s.key);
          }
          renderStaged();
        },
      }),
    );
    ul.append(li);
    if (s.prior) {
      const sum = priorSummary(s.prior);
      const what = s.kind === "pdf" ? `지난번 ${sum.upTo}쪽까지 읽었습니다` : "지난번에 읽었습니다";
      const mk = (resume, text) =>
        h("button", {
          type: "button",
          class: resume === s.resume ? "small primary" : "ghost small",
          "aria-pressed": resume === s.resume ? "true" : "false",
          text,
          onclick: () => {
            s.resume = resume;
            renderStaged();
          },
        });
      ul.append(
        h(
          "li",
          { class: "resume" },
          h("span", { class: "staged-name", text: `${s.name} — ${what}(같은 이름·크기·쪽 수). 다 읽은 쪽 ${sum.done}개.` }),
          mk(true, "이어 읽기"),
          mk(false, "처음부터"),
        ),
      );
    }
  });
  const start = h("button", { type: "button", class: "primary", id: "btn-start", onclick: startStaged });
  box.append(ul, h("div", { class: "go" }, start, h("span", { class: "hint", id: "start-note" })));
  updateStartLabel();
}

/** 이 파일에서 이번에 읽을 쪽 번호들. 이어 읽기면 이미 있는 쪽은 빼고 센다. */
function stagedPagesOf(s) {
  const pages = s.kind === "pdf" ? parseRange(s.range, s.pageCount) : [null];
  if (s.prior && s.resume) {
    const plan = resumePlan(s.prior, pages);
    const redo = s.prior.filter((q) => q.status !== "done").length;
    return { pages, count: plan.add.length + redo };
  }
  return { pages, count: pages.length };
}

/** 쪽 범위를 풀어 읽을 쪽 수를 센다. 출력: { pages, error } */
function stagedPages() {
  let pages = 0;
  for (const s of state.staged) {
    try {
      pages += stagedPagesOf(s).count;
    } catch (e) {
      return { pages, error: `${s.name}: ${e.message}` };
    }
  }
  return { pages, error: "" };
}

function readerOk() {
  const k = state.kind;
  if (!k) return "먼저 「자료 종류」에서 하나를 고르세요.";
  if (!k.engine && !k.llm) return "이 자료는 여기서 읽지 않습니다 — 고른 칸 아래 안내를 보세요.";
  return "";
}

function updateStartLabel() {
  const btn = $("btn-start");
  if (!btn) return;
  const { pages, error } = stagedPages();
  const why = readerOk();
  btn.textContent = `읽기 시작 (${pages}쪽)`;
  btn.disabled = !!error || !!why || (pages === 0 && !state.staged.some((s) => s.prior && s.resume)) || state.running;
  const note = $("start-note");
  note.classList.toggle("error", !!error || !!why);
  if (error || why) {
    note.textContent = error || why;
    return;
  }
  const parts = [];
  if (state.kind.llm) parts.push(`${pages}쪽을 LLM 회사에 차례로 보냅니다 — 쪽마다 요금이 듭니다.`);
  else if (!state.ready) parts.push("모델을 다 받으면 바로 시작합니다.");
  parts.push("도중에 멈출 수 있습니다.");
  const bulk = state.kind.engine ? bulkNote(pages, Number(prefGet(SPEED_PREF + state.kind.engine)) || 0) : "";
  note.textContent = [parts.join(" "), bulk].filter(Boolean).join(" ");
}

function defaultReader() {
  return state.kind && state.kind.llm ? "llm" : "engine";
}

/** 올린 파일을 쪽으로 풀어 줄에 넣고 읽기 시작. */
async function startStaged() {
  const { error } = stagedPages();
  if (error || readerOk()) return;
  let order = state.queue.length ? Math.max(...state.queue.map((q) => q.order)) + 1 : 0;
  const drop = [];
  const mk = (s, page, ord) => ({
    id: `p${Date.now().toString(36)}-${nextId++}`,
    order: ord,
    file: s.file,
    fileKey: s.key,
    kind: s.kind,
    name: s.name,
    size: s.size,
    page,
    pageCount: s.kind === "pdf" ? s.pageCount : null,
    orient: s.orient || 1,
    rawW: s.rawW || null,
    rawH: s.rawH || null,
    status: "pending",
    text: "",
    lines: [],
    source: "",
    meta: "",
    error: "",
    thumb: "",
  });
  for (const s of state.staged) {
    const { pages } = stagedPagesOf(s);
    if (s.prior && s.resume) {
      // 지난 쪽에 원본 파일을 다시 쥐여 주고, 못 읽었던 쪽은 다시 읽는다. 없던 쪽은 지난 쪽들 사이 제자리에 넣는다.
      for (const q of s.prior) {
        q.file = s.file;
        q.fileKey = s.key;
        q.kind = s.kind;
        q.orient = s.orient || 1;
        q.rawW = s.rawW || null;
        q.rawH = s.rawH || null;
        if (q.status !== "done") {
          q.status = "pending";
          q.error = "";
        }
      }
      // 이 파일의 쪽은 모두 첫 쪽 자리(base)에서 쪽 번호 차례로 다시 매긴다 — 지난 쪽 사이에 빠졌던 쪽이 제자리에 들어간다.
      // 차례 값은 파일마다 1씩 떨어져 있으므로 base + 쪽/1e6은 다음 파일 앞에 머문다.
      const base = Math.min(...s.prior.map((q) => q.order));
      for (const q of s.prior) q.order = base + (q.page || 0) / 1e6;
      for (const p of resumePlan(s.prior, pages).add) state.queue.push(mk(s, p, base + (p || 0) / 1e6));
      continue;
    }
    if (s.prior) {
      drop.push(...s.prior.map((q) => q.id));
      state.queue = state.queue.filter((q) => !s.prior.includes(q));
    }
    for (const page of pages) state.queue.push(mk(s, page, order++));
  }
  state.queue.sort((a, b) => a.order - b.order);
  state.staged = [];
  renderStaged();
  if (drop.length) await removePages(drop).catch(() => null);
  await persistAll();
  if (!state.sel && state.queue.length) state.sel = state.queue[0].id;
  renderList();
  setView("work");
  selectItem(state.sel, false);
  await runPending();
}

async function persistAll() {
  try {
    await saveAll(state.queue);
  } catch {
    /* 저장이 막혀도(사생활 보호 모드) 이번 창에서는 그대로 쓴다 */
  }
}

async function persistOne(it) {
  try {
    await savePage(it);
  } catch {
    /* 위와 같다 */
  }
}

/** 쪽 하나를 원본 크기 canvas로 그린다. 다 쓰면 releaseCanvas로 돌려준다. */
async function pageCanvas(it) {
  if (!it.file) throw new Error("원본 파일이 이 창에 없습니다(새로 고친 뒤에는 같은 파일을 다시 올리면 이어서 읽습니다).");
  if (it.kind === "pdf") {
    let pdf = state.pdfs.get(it.fileKey);
    if (!pdf) {
      pdf = await openPdf(await it.file.arrayBuffer());
      state.pdfs.set(it.fileKey, pdf);
    }
    return renderPage(pdf, it.page);
  }
  let bmp;
  try {
    // 색 공간 변환을 끈다 — 파이썬 엔진(PIL)이 받는 화소값과 같게 하려는 것.
    // 방향은 EXIF 표지대로 돌린다(from-image, 휴대폰 사진) — 사진 앱에서 보이는 대로 읽게.
    bmp = await createImageBitmap(it.file, { colorSpaceConversion: "none", imageOrientation: "from-image" });
  } catch {
    throw new Error("이미지를 풀지 못했습니다. 파일이 손상되었거나 이 브라우저가 모르는 방식으로 저장된 것 같습니다.");
  }
  try {
    if (bmp.width * bmp.height > MAX_PIXELS) throw new Error(tooBigMessage(bmp.width, bmp.height));
    const o = it.orient || 1;
    // 브라우저가 표지를 무시하고 풀었으면(크기가 돌리기 전 그대로) 직접 돌린다. 3(180°)처럼 크기로 가릴 수 없는 것은 브라우저를 믿는다.
    const manual = o !== 1 && browserApplied(o, it.rawW, it.rawH, bmp.width, bmp.height) === false;
    const [w, hh] = manual ? orientedSize(o, bmp.width, bmp.height) : [bmp.width, bmp.height];
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = hh;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (manual) ctx.setTransform(...orientMatrix(o, bmp.width, bmp.height));
    ctx.drawImage(bmp, 0, 0);
    return canvas;
  } finally {
    bmp.close();
  }
}

/** 쪽 목록용 작은 그림(긴 변 160px). 이것만 메모리에 남긴다. */
function makeThumb(canvas) {
  const s = 160 / Math.max(canvas.width, canvas.height);
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(canvas.width * s));
  c.height = Math.max(1, Math.round(canvas.height * s));
  c.getContext("2d").drawImage(canvas, 0, 0, c.width, c.height);
  const url = c.toDataURL("image/jpeg", 0.7);
  releaseCanvas(c);
  return url;
}

/** 받아 둔 엔진으로 canvas 하나. 출력: { lines, meta, source } */
function engineRead(canvas, onProgress) {
  if (!state.ready || !state.worker) return Promise.reject(new Error("엔진이 준비되지 않았습니다. 모델을 받는 중이면 조금 기다려 주세요."));
  const { width, height } = canvas;
  let rgba;
  let rgb;
  try {
    rgba = canvas.getContext("2d", { willReadFrequently: true }).getImageData(0, 0, width, height).data;
    rgb = new Uint8Array(width * height * 3);
  } catch {
    return Promise.reject(new Error(MEMORY_MESSAGE));
  }
  for (let i = 0, j = 0; i < rgba.length; i += 4, j += 3) {
    rgb[j] = rgba[i];
    rgb[j + 1] = rgba[i + 1];
    rgb[j + 2] = rgba[i + 2];
  }
  rgba = null;
  const id = ++state.runId;
  const engine = ENGINES[state.engineId];
  return new Promise((resolve, reject) => {
    const w = state.worker;
    const onMsg = (ev) => {
      const m = ev.data;
      if (m.id !== id) return;
      if (m.type === "progress") {
        if (onProgress) onProgress(m);
      } else if (m.type === "result") {
        w.removeEventListener("message", onMsg);
        resolve({
          lines: m.lines,
          source: "engine",
          engine: { id: engine.id, name: engine.engineName, version: engine.version },
          meta: `${engine.engineName} · ${(m.timings.totalMs / 1000).toFixed(1)}초 · ${epLabel(state.readyInfo)}`,
          note: "",
        });
      } else if (m.type === "error") {
        w.removeEventListener("message", onMsg);
        const msg = String(m.message || "");
        reject(new Error(/memory|allocation/i.test(msg) ? MEMORY_MESSAGE : msg));
      }
    };
    w.addEventListener("message", onMsg);
    w.postMessage({ type: "run", id, image: { width, height, data: rgb.buffer } }, [rgb.buffer]);
  });
}

/** 쪽 하나 읽기(차례 실행이 부른다). 비트맵은 여기서 만들고 여기서 버린다. */
async function readItem(it, reader, onProgress) {
  const canvas = await pageCanvas(it);
  try {
    if (!it.thumb) it.thumb = makeThumb(canvas);
    const r = reader === "llm" ? await llmRead(canvas) : await engineRead(canvas, onProgress);
    // 줄 상자의 좌표계(읽을 때 그림 크기) — 로컬 앱으로 넘길 때 image_width·image_height가 된다
    return { ...r, imgW: canvas.width, imgH: canvas.height };
  } finally {
    releaseCanvas(canvas);
  }
}

function applyResult(it, r) {
  it.status = "done";
  // 글자별 확신도는 소수 셋째 자리까지만 둔다(IndexedDB에 쪽마다 수천 개가 쌓인다 — 밑줄 문턱 0.95를 가리는 데 충분하다)
  it.lines = r.lines.map((l) => (Array.isArray(l.conf) ? { ...l, conf: l.conf.map((p) => Math.round(p * 1000) / 1000) } : l));
  it.text = r.lines.map((l) => l.text).join("\n");
  it.source = r.source;
  it.engine = r.engine || null;
  it.imgW = r.imgW || null;
  it.imgH = r.imgH || null;
  it.meta =`${r.meta} · ${r.lines.length}줄${r.note ? ` · ${r.note}` : ""}`;
  it.error = "";
  it.proofed = false; // 새로 읽었으면 교정도 새로 한다
}

/**
 * 줄에 남은 쪽을 차례로 읽는다. only: 이 쪽들만(없으면 대기 쪽 전부). reader: "engine" | "llm"(없으면 고른 종류).
 */
async function runPending(only = null, reader = null) {
  if (state.running) return;
  reader = reader || defaultReader();
  const todo = (only || state.queue.filter((q) => q.status === "pending")).filter((q) => q.file);
  if (!todo.length) return;
  if (reader === "engine" && (!state.ready || !state.worker)) {
    // 모델을 받는 중이면 끝나는 대로 시작한다
    state.autoRun = true;
    setRunStatus("모델을 받는 중입니다 — 받는 대로 읽기 시작합니다.");
    renderList();
    if (state.engineId) ensureEngine();
    return;
  }
  state.running = true;
  state.stopReq = false;
  state.durations = [];
  const total = todo.length;
  let n = 0;
  let failedKeep = 0; // 다시 읽기에 실패해 앞 결과를 둔 쪽 수
  const bar = $("run-progress");
  bar.max = total;
  bar.value = 0;
  $("prog").hidden = false;
  $("btn-stop").disabled = false;
  updateStartLabel();
  syncToolbar();
  const progressText = (extra = "") => {
    // 남은 시간은 처음 3쪽을 잰 뒤부터 보인다(한 쪽만으로는 흔들림이 크다)
    const eta = state.durations.length >= 3 ? etaText(state.durations, total - n) : total - n > 3 ? "처음 3쪽을 재는 중" : "";
    return `${n} / ${total}쪽 읽음${eta ? ` · 남은 시간 ${eta}` : ""}${extra ? ` · ${extra}` : ""}`;
  };
  setRunStatus(progressText());
  const res = await runQueue(
    todo,
    (it) =>
      readItem(it, reader, (m) => {
        if (m.stage === "read") setRunStatus(progressText(`${pageLabel(it)} — 글자 ${m.done}/${m.total}줄`));
      }),
    {
      shouldStop: () => state.stopReq,
      onStart: (it) => {
        if (it.status === "failed") it.error = "";
        it.status = "running";
        renderList();
        setRunStatus(progressText(`${pageLabel(it)} 읽는 중`));
      },
      onDone: (it, r, ms) => {
        applyResult(it, r);
        it.prev = null;
        it.lastError = "";
        state.durations.push(ms);
        n++;
        bar.value = n;
        persistOne(it);
        renderList();
        if (!state.sel || state.sel === it.id) selectItem(it.id, false);
        setRunStatus(progressText());
      },
      onFail: (it, e) => {
        const msg = e && e.message ? e.message : String(e);
        if (it.prev) {
          // 다시 읽기 실패 — 앞 결과를 그대로 두고 사정만 적는다
          Object.assign(it, it.prev, { status: "done", error: "", lastError: msg });
          it.prev = null;
          failedKeep++;
        } else {
          it.status = "failed";
          it.error = msg;
        }
        n++;
        bar.value = n;
        persistOne(it);
        renderList();
        if (state.sel === it.id) selectItem(it.id, false);
      },
    },
  );
  state.running = false;
  $("prog").hidden = true;
  for (const q of state.queue) if (q.status === "running") q.status = "pending";
  // 이 PC의 쪽당 시간을 기억해 다음 대량 작업의 예상 시간에 쓴다(엔진만 — LLM은 회사마다 달라서 재지 않는다)
  if (reader === "engine" && state.durations.length >= 3) {
    const recent = state.durations.slice(-20);
    prefSet(SPEED_PREF + state.engineId, String(Math.round(recent.reduce((s, x) => s + x, 0) / recent.length)));
  }
  renderList();
  updateStartLabel();
  syncToolbar();
  const failed = state.queue.filter((q) => q.status === "failed").length;
  const left = state.queue.filter((q) => q.status === "pending").length;
  const parts = [];
  // 다시 읽기만 실패한 때 「0쪽을 읽었습니다」는 군말이다
  if (res.done || !failedKeep) parts.push(`${res.done}쪽을 읽었습니다.`);
  if (failed) parts.push(`읽지 못한 쪽 ${failed}개 — 목록에서 「다시」를 누르세요.`);
  if (failedKeep) {
    const why = todo.find((q) => q.lastError)?.lastError || "";
    parts.push(`${failedKeep}쪽은 다시 읽지 못해 앞 결과를 그대로 두었습니다. ${why}`);
  }
  if (res.stopped) parts.push(`멈췄습니다. 남은 ${left}쪽은 「이어 읽기」로 계속합니다.`);
  setRunStatus(parts.join(" "), (failed > 0 || failedKeep > 0) && res.done === 0);
}

// ── (나) 쪽 목록 ─────────────────────────────────────────────────

const STATUS_TEXT = { pending: "대기", running: "읽는 중", done: "완료", failed: "실패" };

function selectedItem() {
  return state.queue.find((q) => q.id === state.sel) || null;
}

// 쪽 목록 칸: id → { key, li }. 쪽마다 바뀐 칸만 새로 만든다.
// 왜: 쪽 하나 끝날 때마다 목록 전체(수백 개 + 작은 그림)를 다시 만들면 쪽이 늘수록 한 쪽에 드는 시간이 늘어난다.
const listEls = new Map();

function listItemKey(it) {
  return [it.status, it.id === state.sel, state.picked.has(it.id), !!it.thumb, state.running, !!it.file, !!it.proofed].join("|");
}

/** 쪽 목록의 상태 글: 다 읽고 「이 쪽 교정 끝」을 누른 쪽은 《교정 끝》. */
function statusOf(it) {
  if (it.status === "done" && it.proofed) return { text: "교정 끝", cls: "st-proofed" };
  return { text: STATUS_TEXT[it.status] || it.status, cls: `st-${it.status}` };
}

function buildListItem(it) {
  const label = pageLabel(it);
  const cb = h("input", {
    type: "checkbox",
    checked: state.picked.has(it.id),
    "aria-label": `${label} 고르기`,
    onchange: () => {
      if (cb.checked) state.picked.add(it.id);
      else state.picked.delete(it.id);
      $("pick-range").value = "";
      $("pick-note").textContent = "";
      renderList();
      syncToolbar();
    },
  });
  const pick = h(
    "button",
    {
      type: "button",
      class: "page-pick",
      "aria-current": it.id === state.sel ? "true" : null,
      onclick: () => {
        selectItem(it.id, true);
        if (isNarrow()) setPane("text");
      },
    },
    it.thumb ? h("img", { src: it.thumb, alt: "", class: "thumb" }) : h("span", { class: "thumb thumb-empty", "aria-hidden": "true" }),
    h("span", { class: "page-label", text: label, title: label }),
    h("span", { class: `page-status ${statusOf(it).cls}`, text: statusOf(it).text }),
  );
  const li = h("li", { class: `page-item${it.id === state.sel ? " sel" : ""}` }, cb, pick);
  if (it.status === "failed") {
    li.append(
      h("button", {
        type: "button",
        class: "ghost small retry",
        text: "다시",
        "aria-label": `${label} 다시 읽기`,
        disabled: state.running || !it.file,
        title: it.file ? null : "원본 파일을 다시 올려야 합니다",
        onclick: () => {
          it.status = "pending";
          it.error = "";
          runPending([it], it.source === "llm" ? "llm" : null);
        },
      }),
    );
  }
  return li;
}

function renderList() {
  const ol = $("page-list");
  const ids = new Set(state.queue.map((q) => q.id));
  for (const id of [...listEls.keys()]) if (!ids.has(id)) listEls.delete(id);
  for (const id of [...state.picked]) if (!ids.has(id)) state.picked.delete(id);
  const wanted = [];
  for (const it of state.queue) {
    const key = listItemKey(it);
    let rec = listEls.get(it.id);
    if (!rec || rec.key !== key) {
      const li = buildListItem(it);
      if (rec && rec.li.parentNode === ol) ol.replaceChild(li, rec.li);
      rec = { key, li };
      listEls.set(it.id, rec);
    }
    wanted.push(rec.li);
  }
  // 차례가 다르거나 빠진 칸이 있을 때만 통째로 다시 꽂는다
  const kids = ol.children;
  const same = kids.length === wanted.length && wanted.every((li, i) => kids[i] === li);
  if (!same) ol.replaceChildren(...wanted);

  const counts = { done: 0, failed: 0, pending: 0, running: 0 };
  for (const q of state.queue) counts[q.status] = (counts[q.status] || 0) + 1;
  const proofed = state.queue.filter((q) => q.status === "done" && q.proofed).length;
  $("list-summary").textContent =
    `${state.queue.length}쪽 · 완료 ${counts.done}` +
    (proofed ? `(교정 끝 ${proofed})` : "") +
    (counts.failed ? ` · 실패 ${counts.failed}` : "") +
    (counts.pending ? ` · 대기 ${counts.pending}` : "");
  const all = $("pick-all");
  all.checked = state.queue.length > 0 && state.picked.size === state.queue.length;
  all.indeterminate = state.picked.size > 0 && state.picked.size < state.queue.length;
  $("mtab-list").textContent = `쪽 ${state.queue.length}`;
  $("btn-resume").hidden = !(counts.pending && !state.running && state.queue.some((q) => q.status === "pending" && q.file));
  $("btn-reset").disabled = state.running;
  if (state.view === "work") updateWorkTitle();
  $("btn-to-work").hidden = !(state.view === "start" && state.queue.length);
  syncExportMenu();
}

/** 도구 띠의 단추가 걸리는 쪽: 고른(체크한) 쪽, 없으면 보고 있는 쪽. */
function scopeItems() {
  if (state.picked.size) return state.queue.filter((q) => state.picked.has(q.id));
  const it = selectedItem();
  return it ? [it] : [];
}

function syncToolbar() {
  const n = state.picked.size;
  $("scope-label").textContent = n ? `고른 ${n}쪽에:` : "이 쪽에:";
  const targets = scopeItems().filter((q) => q.file);
  $("btn-llm").disabled = state.running || !targets.length;
  $("btn-llm").title = targets.length ? "" : "원본 파일이 있는 쪽만 다시 읽을 수 있습니다(새로 고친 뒤에는 같은 파일을 다시 올리세요)";
  const trs = translatable(scopeItems());
  $("btn-translate").disabled = state.running || !trs.length;
  $("btn-translate").title = trs.length ? "한국어로 번역합니다(LLM 연결·내 키)" : "다 읽은 쪽만 번역할 수 있습니다";
  syncSheetRun();
}

function applyPickRange() {
  const input = $("pick-range");
  const note = $("pick-note");
  const v = input.value.trim();
  note.classList.remove("error");
  if (!v) {
    note.textContent = "";
    return;
  }
  try {
    const nums = parseRange(v, state.queue.length);
    state.picked = new Set(nums.map((i) => state.queue[i - 1].id));
    note.textContent = `${nums.length}쪽을 골랐습니다(목록의 차례 번호).`;
  } catch (e) {
    note.textContent = e.message.replace("이 PDF는", "목록은");
    note.classList.add("error");
  }
  renderList();
  syncToolbar();
}

// ── (나) 고른 쪽 보기 ────────────────────────────────────────────

/** 쪽 하나를 고른다 — 글과 줄 상자를 보이고, 원본 파일이 있으면 그 쪽 이미지를 다시 그린다. */
async function selectItem(id, scrollIntoView) {
  const it = state.queue.find((q) => q.id === id);
  if (!it) return;
  const changed = state.sel !== id;
  state.sel = id;
  state.lines = it.lines || [];
  state.hot = -1;
  if (changed) state.proofCur = -1;
  if (changed) {
    renderList();
    if (scrollIntoView) listEls.get(id)?.li.scrollIntoView({ block: "nearest" });
  }
  syncToolbar();
  $("result-meta").textContent = `${pageLabel(it)} · ${it.status === "done" ? it.meta : it.status === "failed" ? `읽지 못함: ${it.error}` : STATUS_TEXT[it.status]}`;
  $("result-meta").title = $("result-meta").textContent;
  const ta = $("result-text");
  if (document.activeElement !== ta || changed) ta.value = it.text || "";
  ta.disabled = it.status !== "done";
  showTranslation(it);
  syncTextHint(it);
  syncProofFoot(it);
  if (!changed && state.pageImage && state.pageImageId === id) {
    drawPage();
    if (state.textTab === "proof") renderProof();
    return;
  }
  // 앞 쪽의 큰 이미지는 버리고 이 쪽을 새로 그린다
  if (state.pageImage) releaseCanvas(state.pageImage.canvas);
  state.pageImage = null;
  state.pageImageId = null;
  if (state.textTab === "proof") renderProof(); // 이미지 없이 먼저 글을 보인다(조각은 이미지가 오면 채운다)
  const note = $("image-note");
  if (!it.file) {
    clearCanvas();
    note.hidden = false;
    note.textContent = "이미지는 저장하지 않습니다 — 새로 고친 뒤에는 글만 남습니다. 같은 파일을 다시 올리면 이미지와 함께 보고 이어 읽을 수 있습니다.";
    return;
  }
  note.hidden = true;
  const my = ++selectToken;
  try {
    const canvas = await pageCanvas(it);
    if (my !== selectToken) {
      releaseCanvas(canvas);
      return;
    }
    state.pageImage = { canvas, width: canvas.width, height: canvas.height };
    state.pageImageId = id;
    drawPage();
    if (state.textTab === "proof") renderProof();
  } catch (e) {
    clearCanvas();
    note.hidden = false;
    note.textContent = e && e.message ? e.message : String(e);
  }
}
let selectToken = 0;

/** 이미지가 없을 때 — canvas를 감춘다. */
function clearCanvas() {
  const c = $("page-canvas");
  c.width = 1;
  c.height = 1;
  c.hidden = true;
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/**
 * 이미지 칸에 맞춘 화면 크기(CSS px). 「맞춤」이면 칸의 너비·높이 안에 꼭 들어가는 가장 큰 크기 —
 * 가로로 긴 두루마리는 너비에, 세로로 긴 쪽은 높이에 닿는다. 확대·축소는 그 위에 곱한다.
 */
function displaySize(img) {
  const stage = $("stage");
  const cs = getComputedStyle(stage);
  const w = stage.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const hh = stage.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
  if (w <= 0 || hh <= 0) return null;
  const fit = Math.min(w / img.width, hh / img.height);
  const s = fit * (state.fit ? 1 : state.zoom);
  return { w: Math.max(1, Math.round(img.width * s)), h: Math.max(1, Math.round(img.height * s)) };
}

function drawPage() {
  const img = state.pageImage;
  if (!img || state.view !== "work") return;
  const size = displaySize(img);
  if (!size) return; // 칸이 보이지 않을 때(좁은 화면의 다른 탭) — 보일 때 다시 그린다
  const c = $("page-canvas");
  c.hidden = false;
  // 화소는 화면 크기 × 기기 배율만큼만(원본이 아주 커도 화면 메모리를 아낀다), 긴 변 4000px까지
  const dpr = window.devicePixelRatio || 1;
  const s = Math.min(1, (size.w * dpr) / img.width, 4000 / Math.max(img.width, img.height));
  c.width = Math.max(1, Math.round(img.width * s));
  c.height = Math.max(1, Math.round(img.height * s));
  c.style.width = `${size.w}px`;
  c.style.height = `${size.h}px`;
  state.viewScale = s;
  const ctx = c.getContext("2d");
  ctx.drawImage(img.canvas, 0, 0, c.width, c.height);
  // 선 굵기는 《화면에 보이는 픽셀》로 맞춘다
  const k = size.w / c.width;
  ctx.strokeStyle = cssVar("--box");
  ctx.lineWidth = 1.5 / k;
  state.lines.forEach((l, i) => {
    if (i === state.hot || !l.bbox) return;
    const [x1, y1, x2, y2] = l.bbox.map((v) => v * s);
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  });
  // 고른 줄은 맨 나중에 그려 다른 상자에 가리지 않게 한다
  const hot = state.lines[state.hot];
  if (hot && hot.bbox) {
    const [x1, y1, x2, y2] = hot.bbox.map((v) => v * s);
    ctx.fillStyle = cssVar("--box-hot") + "40";
    ctx.fillRect(x1, y1, x2 - x1, y2 - y1);
    ctx.strokeStyle = cssVar("--box-hot");
    ctx.lineWidth = 3 / k;
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  }
  $("zoom-fit").setAttribute("aria-pressed", state.fit ? "true" : "false");
}

function setZoom(mode) {
  if (mode === "fit") {
    state.fit = true;
    state.zoom = 1;
  } else {
    const cur = state.fit ? 1 : state.zoom;
    state.zoom = Math.min(8, Math.max(0.25, mode === "in" ? cur * 1.25 : cur / 1.25));
    state.fit = false;
  }
  drawPage();
}

function highlight(i, scroll) {
  if (i === state.hot) return;
  state.hot = i;
  drawPage();
  if (scroll && i >= 0 && state.lines[i] && state.lines[i].bbox && state.pageImage) {
    const stage = $("stage");
    const c = $("page-canvas");
    const k = c.clientWidth / c.width;
    const [x1, y1] = state.lines[i].bbox.map((v) => v * state.viewScale * k);
    stage.scrollTo({ top: Math.max(0, c.offsetTop + y1 - 40), left: Math.max(0, c.offsetLeft + x1 - 40), behavior: "smooth" });
  }
}

function caretLine() {
  const ta = $("result-text");
  return ta.value.slice(0, ta.selectionStart).split("\n").length - 1;
}

function onCanvasClick(ev) {
  if (!state.pageImage) return;
  const c = $("page-canvas");
  const r = c.getBoundingClientRect();
  const x = (((ev.clientX - r.left) / r.width) * c.width) / state.viewScale;
  const y = (((ev.clientY - r.top) / r.height) * c.height) / state.viewScale;
  let best = -1;
  let bestArea = Infinity;
  state.lines.forEach((l, i) => {
    if (!l.bbox) return;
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
  if (state.textTab === "proof") {
    focusProofRow(best);
    return;
  }
  const ta = $("result-text");
  const rows = ta.value.split("\n");
  if (best < rows.length) {
    let start = 0;
    for (let k = 0; k < best; k++) start += rows[k].length + 1;
    if (!isNarrow()) ta.focus();
    ta.setSelectionRange(start, start + rows[best].length);
  }
  highlight(best, false);
}

let editTimer = 0;
function onEdit() {
  const it = selectedItem();
  if (!it || it.status !== "done") return;
  it.text = $("result-text").value;
  syncProofCount(it);
  clearTimeout(editTimer);
  editTimer = setTimeout(() => persistOne(it), 400);
}

// ── 줄별 교정 ────────────────────────────────────────────────────
//
// 줄 i = it.text의 i번째 줄. 고친 글은 it.text에 바로 들어가 IndexedDB에 남고, 내보내기·번역이 그것을 쓴다.
// 인식기가 읽은 글(it.lines[i].text)은 고치지 않는다 — 「고친 줄」 표시와 「원래대로」(Esc)가 그것과 견준다.

/** 탭 이름 옆 《N줄 고침》 */
function syncProofCount(it) {
  const n = it && it.status === "done" ? editedCount(it) : 0;
  $("proof-count").textContent = n ? `${n}줄 고침` : "";
}

/** 글 칸 아래: 줄별 교정 탭에서만 「이 쪽 교정 끝」(누르면 풀기로 바뀐다), 다른 탭에서는 「복사」 */
function syncProofFoot(it) {
  const proof = state.textTab === "proof";
  const done = $("btn-proof-done");
  done.hidden = !proof;
  $("btn-copy").hidden = proof;
  done.disabled = !it || it.status !== "done";
  done.textContent = it && it.proofed ? "교정 끝 풀기" : "이 쪽 교정 끝 ✓";
  done.setAttribute("aria-pressed", it && it.proofed ? "true" : "false");
  syncProofCount(it);
}

/** 원본 이미지에서 줄 상자 하나를 잘라 화면 크기 canvas로. 이미지가 없으면 null. */
function cropCanvas(bbox, vertical, maxLen) {
  const img = state.pageImage;
  if (!img || !bbox) return null;
  const x1 = Math.max(0, Math.floor(bbox[0]));
  const y1 = Math.max(0, Math.floor(bbox[1]));
  const x2 = Math.min(img.width, Math.ceil(bbox[2]));
  const y2 = Math.min(img.height, Math.ceil(bbox[3]));
  if (x2 <= x1 || y2 <= y1) return null;
  const { cssW, cssH } = cropSize([x1, y1, x2, y2], vertical, { thick: 40, maxLen });
  const dpr = window.devicePixelRatio || 1;
  const c = h("canvas", { "aria-hidden": "true" });
  c.width = Math.max(1, Math.round(cssW * dpr));
  c.height = Math.max(1, Math.round(cssH * dpr));
  c.style.width = `${cssW}px`;
  c.style.height = `${cssH}px`;
  const ctx = c.getContext("2d");
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img.canvas, x1, y1, x2 - x1, y2 - y1, 0, 0, c.width, c.height);
  return c;
}

/** 거울(밑줄용)에 글을 그린다 — 확신 낮은 글자만 <span class="lo">. 글은 textContent로만 넣는다. */
function fillMirror(mirror, text, low) {
  mirror.replaceChildren();
  let run = "";
  for (const s of segments(text, low)) {
    if (!s.low) {
      run += s.t;
      continue;
    }
    if (run) mirror.append(document.createTextNode(run));
    run = "";
    mirror.append(h("span", { class: "lo", text: s.t }));
  }
  if (run) mirror.append(document.createTextNode(run));
}

/** 글자 칸 크기를 글에 맞춘다(가로쓰기는 높이, 세로쓰기는 너비). */
function fitField(ta, vertical) {
  if (vertical) {
    ta.style.width = "0px";
    ta.style.width = `${ta.scrollWidth}px`;
  } else {
    ta.style.height = "0px";
    ta.style.height = `${ta.scrollHeight}px`;
  }
}

/** 줄별 교정 칸을 그린다. 같은 쪽·같은 글·같은 이미지면 다시 그리지 않는다(쓰는 중에 칸이 바뀌지 않게). */
function renderProof(force = false) {
  const it = selectedItem();
  const box = $("proof");
  const note = $("proof-note");
  const key = it ? { id: it.id, text: it.text, img: state.pageImageId === it.id } : null;
  if (!force && key && state.proofFor && state.proofFor.id === key.id && state.proofFor.text === key.text && state.proofFor.img === key.img) return;
  state.proofFor = key;
  // 이미지가 늦게 와서 다시 그릴 때 쓰던 줄·커서 자리를 잃지 않게 기억해 둔다
  const act = document.activeElement;
  const keep = act && box.contains(act) && act.tagName === "TEXTAREA" ? { i: Number(act.closest(".pl").dataset.i), s: act.selectionStart, e: act.selectionEnd } : null;
  box.replaceChildren();
  syncProofFoot(it);
  if (!it || it.status !== "done") {
    box.classList.remove("vertical");
    note.hidden = false;
    note.textContent = it && it.status === "failed" ? "읽지 못한 쪽입니다 — 목록에서 「다시」를 누르세요." : "다 읽은 쪽만 교정할 수 있습니다.";
    return;
  }
  const rows = proofRows(it);
  const vertical = isVerticalPage(it.lines);
  box.classList.toggle("vertical", vertical);
  const hasImg = state.pageImageId === it.id && !!state.pageImage;
  const anyBox = (it.lines || []).some((l) => l && l.bbox);
  const notes = [];
  if (!anyBox) notes.push("LLM 판독은 줄 위치를 알려 주지 않아 이미지 조각이 없습니다. 「이미지」 칸의 쪽 그림과 견주어 고치세요.");
  else if (!it.file) notes.push("이미지는 저장하지 않아 조각을 보일 수 없습니다 — 같은 파일을 다시 올리면(+ 쪽 더하기) 보입니다.");
  else if (!hasImg) notes.push("쪽 이미지를 불러오는 중…");
  if (it.lines && it.lines.length && rows.length !== it.lines.length) {
    notes.push(`「읽은 글」에서 줄 수가 바뀌었습니다(인식 ${it.lines.length}줄 → 지금 ${rows.length}줄). 바뀐 자리 뒤의 줄은 이미지 조각과 어긋날 수 있습니다.`);
  }
  note.hidden = !notes.length;
  note.textContent = notes.join(" ");
  $("legend-low").hidden = !(it.lines || []).some((l) => Array.isArray(l.conf));
  const paneW = box.clientWidth || 320;
  const maxLen = vertical ? 640 : Math.max(120, paneW - 34);
  const fields = [];
  rows.forEach((r) => {
    const crop = hasImg ? cropCanvas(r.bbox, vertical, maxLen) : null;
    const mirror = h("div", { class: "pm", "aria-hidden": "true" });
    fillMirror(mirror, r.text, r.low);
    const ta = h("textarea", {
      class: "pt",
      rows: "1",
      spellcheck: "false",
      autocomplete: "off",
      "aria-label": `${r.i + 1}째 줄${r.edited ? "(고침)" : ""}${r.low.length ? ` — 확신 낮은 글자 ${r.low.length}개` : ""}`,
    });
    ta.value = r.text;
    const field = h("div", { class: "pf" }, mirror, ta);
    if (vertical) field.style.height = `${Math.max(crop ? parseFloat(crop.style.height) : 0, 160)}px`;
    const row = h("div", { class: `pl${r.edited ? " edited" : ""}${r.i === state.proofCur ? " cur" : ""}`, role: "listitem", "data-i": String(r.i) });
    if (crop) row.append(crop);
    row.append(field, h("span", { class: "no", text: String(r.i + 1) }));
    ta.addEventListener("focus", () => {
      ta.dataset.entry = ta.value; // Esc 첫 번째는 이 줄에 들어올 때의 글로 돌아간다
      markProofRow(r.i);
    });
    ta.addEventListener("keydown", (e) => onProofKey(e, ta, r.i, vertical));
    ta.addEventListener("input", () => onProofInput(ta, mirror, row, r.i, vertical));
    box.append(row);
    fields.push([ta, vertical]);
  });
  // 칸 크기는 문서에 붙은 뒤에야 잴 수 있다
  for (const [ta, v] of fields) fitField(ta, v);
  if (keep) {
    const ta = box.querySelector(`.pl[data-i="${keep.i}"] textarea`);
    if (ta) {
      ta.focus({ preventScroll: true });
      ta.setSelectionRange(keep.s, keep.e);
    }
  }
}

/** 지금 줄 표시를 옮기고 이미지 칸의 그 줄 상자를 밝힌다. */
function markProofRow(i) {
  state.proofCur = i;
  for (const el of $("proof").children) el.classList.toggle("cur", el.dataset.i === String(i));
  highlight(i, true);
}

/** 줄 i의 글자 칸으로 간다. caret: "start" | "end" */
function focusProofRow(i, caret = "end") {
  const row = $("proof").querySelector(`.pl[data-i="${i}"]`);
  if (!row) return false;
  const ta = row.querySelector("textarea");
  ta.focus({ preventScroll: true });
  const p = caret === "start" ? 0 : ta.value.length;
  ta.setSelectionRange(p, p);
  row.scrollIntoView({ block: "nearest", inline: "nearest" });
  markProofRow(i);
  return true;
}

function onProofKey(e, ta, i, vertical) {
  const act = proofKey({
    key: e.key,
    shift: e.shiftKey,
    composing: e.isComposing || e.keyCode === 229,
    vertical,
    atStart: ta.selectionStart === 0 && ta.selectionEnd === 0,
    atEnd: ta.selectionStart === ta.value.length,
  });
  if (e.key === "Enter" && !e.isComposing) e.preventDefault(); // 줄 안에 줄바꿈을 넣지 않는다
  if (!act) return;
  e.preventDefault();
  if (act === "revert") {
    const it = selectedItem();
    const orig = it && it.lines && it.lines[i] ? it.lines[i].text : null;
    // 첫 Esc: 이 줄에 들어올 때의 글로. 이미 그 글이면 인식기가 읽은 글로.
    const back = ta.value !== ta.dataset.entry ? ta.dataset.entry : orig;
    if (back === null || back === undefined || back === ta.value) return;
    ta.value = back;
    ta.dispatchEvent(new Event("input"));
    return;
  }
  const n = $("proof").children.length;
  const j = act === "next" ? i + 1 : i - 1;
  if (j < 0 || j >= n) return;
  focusProofRow(j, act === "next" ? "start" : "end");
}

let proofTimer = 0;
function onProofInput(ta, mirror, row, i, vertical) {
  const it = selectedItem();
  if (!it || it.status !== "done") return;
  if (/[\r\n]/.test(ta.value)) ta.value = ta.value.replace(/[\r\n]+/g, ""); // 붙여 넣은 줄바꿈
  it.text = setRow(it.text, i, ta.value);
  state.proofFor = { ...state.proofFor, text: it.text };
  const r = proofRows(it)[i];
  fillMirror(mirror, r.text, r.low);
  row.classList.toggle("edited", r.edited);
  fitField(ta, vertical);
  syncProofCount(it);
  const rt = $("result-text");
  if (document.activeElement !== rt) rt.value = it.text;
  clearTimeout(proofTimer);
  proofTimer = setTimeout(() => persistOne(it), 400);
}

/** 「이 쪽 교정 끝」 — 쪽 목록에 《교정 끝》을 달고, 교정할 다음 쪽으로 간다. 다시 누르면 풀린다. */
function proofDoneButton() {
  const it = selectedItem();
  if (!it || it.status !== "done") return;
  it.proofed = !it.proofed;
  persistOne(it);
  renderList();
  syncProofFoot(it);
  if (!it.proofed) {
    setRunStatus(`${pageLabel(it)} — 교정 끝을 풀었습니다.`);
    return;
  }
  const done = state.queue.filter((q) => q.status === "done");
  const left = done.filter((q) => !q.proofed).length;
  const nxt = nextToProof(state.queue, it.id);
  if (!nxt) {
    setRunStatus(`${pageLabel(it)} 교정 끝. 다 읽은 ${done.length}쪽을 모두 교정했습니다 — 「내보내기 ▾」로 저장하세요.`);
    return;
  }
  setRunStatus(`${pageLabel(it)} 교정 끝. 남은 ${left}쪽 — 다음 쪽으로 넘어왔습니다.`);
  state.proofCur = 0;
  selectItem(nxt, true).then(() => {
    if (!isNarrow()) focusProofRow(0, "start");
  });
}

// ── 좁은 화면: 쪽 / 이미지 / 글 탭 ───────────────────────────────

function isNarrow() {
  return window.matchMedia("(max-width: 760px)").matches;
}

function setPane(p) {
  $("work-grid").dataset.pane = p;
  for (const b of document.querySelectorAll(".mtab")) {
    const on = b.dataset.pane === p;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  }
  if (p === "view") requestAnimationFrame(drawPage);
}

// ── 내보내기 ▾ (저장 자리는 여기 하나) ───────────────────────────

let exportScope = "all";

function exportItems() {
  return exportScope === "picked" && state.picked.size ? state.queue.filter((q) => state.picked.has(q.id)) : state.queue;
}

function exportOpts() {
  return { translation: !$("ex-tr-row").hidden && $("ex-tr").checked };
}

function syncExportMenu() {
  const done = state.queue.some((q) => q.status === "done");
  $("btn-export").disabled = !done;
  // 번역이 하나라도 있으면 「번역도 넣기」를 보인다(처음 보일 때는 켜 둔다 — 번역했으면 넣고 싶은 쪽이 흔하다)
  const anyTr = state.queue.some((q) => q.translation);
  const row = $("ex-tr-row");
  if (anyTr && row.hidden && !row.dataset.seen) {
    $("ex-tr").checked = true;
    row.dataset.seen = "1";
  }
  row.hidden = !anyTr;
  const box = $("ex-scope");
  box.replaceChildren();
  if (!state.picked.size) {
    exportScope = "all";
    box.append(document.createTextNode(`범위: 전체 ${state.queue.length}쪽 (목록에서 골라 좁힐 수 있습니다)`));
    return;
  }
  const radio = (v, text) => {
    const r = h("input", { type: "radio", name: "ex-scope", value: v, checked: exportScope === v, onchange: () => (exportScope = v) });
    return h("label", { class: "ex-opt" }, r, ` ${text} `);
  };
  box.append(document.createTextNode("범위: "), radio("picked", `고른 ${state.picked.size}쪽`), radio("all", `전체 ${state.queue.length}쪽`));
}

function toggleMenu(open) {
  const menu = $("export-menu");
  const btn = $("btn-export");
  const want = open ?? menu.hidden;
  menu.hidden = !want;
  btn.setAttribute("aria-expanded", want ? "true" : "false");
  if (want) {
    if (state.picked.size && exportScope === "all" && !menu.dataset.touched) exportScope = "picked";
    syncExportMenu();
    menu.querySelector(".mi")?.focus();
  }
}

async function copyToClipboard(text, btn, label) {
  try {
    await navigator.clipboard.writeText(text);
    btn.textContent = "복사했습니다";
  } catch {
    btn.textContent = "복사하지 못했습니다";
  }
  setTimeout(() => (btn.textContent = label), 1800);
}

function download(name, blob) {
  const url = URL.createObjectURL(blob);
  const a = h("a", { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function bundleBase(items) {
  // 이름은 다 읽은 첫 쪽의 파일에서 딴다(실패한 파일 이름이 묶음 이름이 되지 않게)
  const first = items.find((q) => q.status === "done") || items[0];
  if (!first) return "result";
  const names = new Set(items.map((q) => q.name));
  const stem = first.name.split(/[\\/]/).pop().replace(/\.[^.]+$/, "") || "result";
  return names.size === 1 ? stem : `${stem}_외${names.size - 1}`;
}

function saveAllText() {
  const items = exportItems();
  download(`${bundleBase(items)}.txt`, new Blob([joinAll(items, exportOpts())], { type: "text/plain;charset=utf-8" }));
}

function saveZip() {
  const items = exportItems();
  const done = items.filter((q) => q.status === "done");
  const names = txtNames(done);
  const opts = exportOpts();
  const zip = makeZip(done.map((q, i) => ({ name: names[i], text: pageBody(q, opts) })));
  download(`${bundleBase(items)}.zip`, new Blob([zip], { type: "application/zip" }));
}

/**
 * 쪽 하나를 PDF에 넣을 원본으로. 출력: { source, pxWidth, pxHeight } — pdf-writer.js makeSearchablePdf의 쪽 입력.
 * 화질을 잃지 않는다(2026-12-01 — 처음 판은 PNG·PDF 쪽을 JPEG 0.95로 다시 담았다):
 * - JPEG: 원본 바이트 그대로(EXIF로 돌린 사진은 PDF 행렬로 세운다). PNG: 원본을 무손실로.
 * - PDF 쪽: 원본 PDF의 그 쪽을 그대로 옮긴다. 줄 상자는 PDF.js가 그린 그림(canvas) 좌표라, 그 크기와 뷰포트 행렬을 같이 넘긴다.
 *   원본 PDF를 못 여는 때(암호 등)를 위해 그린 그림을 PNG(무손실)로 함께 둔다.
 */
async function pdfPageSource(it) {
  const bytes = new Uint8Array(await it.file.arrayBuffer());
  const kind = await sniffKind(it.file);
  if (it.kind === "image" && kind === "jpeg") {
    const info = jpegInfo(bytes);
    if (info && [1, 3, 4].includes(info.components)) {
      const orient = it.orient || 1;
      const swap = orient >= 5;
      return {
        source: { kind: "jpeg", bytes, ...info, orient },
        pxWidth: swap ? info.height : info.width,
        pxHeight: swap ? info.width : info.height,
      };
    }
  }
  if (it.kind === "image" && kind === "png" && bytes.length > 24) {
    // PNG 머리(IHDR)의 크기. 읽은 그림과 크기가 같을 때만 원본을 그대로 쓴다(방향 표지로 돌아간 PNG는 아래 무손실 그림으로)
    const dv = new DataView(bytes.buffer, bytes.byteOffset);
    const pw = dv.getUint32(16);
    const ph = dv.getUint32(20);
    if ((it.orient || 1) === 1 && (!it.rawW || (it.rawW === pw && it.rawH === ph))) {
      return { source: { kind: "png", bytes }, pxWidth: pw, pxHeight: ph };
    }
  }
  const canvas = await pageCanvas(it);
  try {
    const blob = await new Promise((res) => canvas.toBlob(res, "image/png"));
    if (!blob) throw new Error("쪽 그림을 PNG로 바꾸지 못했습니다.");
    const png = new Uint8Array(await blob.arrayBuffer());
    let [ptW, ptH] = imagePageSize(canvas.width, canvas.height);
    if (it.kind === "pdf") {
      const vp = (await state.pdfs.get(it.fileKey).getPage(it.page)).getViewport({ scale: 1 });
      ptW = Math.round(vp.width * 100) / 100;
      ptH = Math.round(vp.height * 100) / 100;
      return {
        source: {
          kind: "pdf", key: it.fileKey, bytes, pageIndex: it.page - 1,
          transform: Array.from(vp.transform), vpWidth: vp.width, vpHeight: vp.height,
          raster: { png, ptWidth: ptW, ptHeight: ptH },
        },
        pxWidth: canvas.width,
        pxHeight: canvas.height,
      };
    }
    return { source: { kind: "raster", png, ptWidth: ptW, ptHeight: ptH }, pxWidth: canvas.width, pxHeight: canvas.height };
  } finally {
    releaseCanvas(canvas);
  }
}

let pdfBusy = false;

/** 내보내기 ▸ 검색되는 PDF. 원본 파일이 이 창에 없는 쪽(새로 고친 뒤)은 그림을 만들 수 없어 빼고 알린다. */
async function savePdf() {
  if (pdfBusy) return;
  const items = exportItems().filter((q) => q.status === "done");
  const noFile = items.filter((q) => !q.file);
  const use = items.filter((q) => q.file);
  if (!use.length) {
    setRunStatus("PDF로 만들 쪽 그림이 이 창에 없습니다. 같은 파일을 다시 올린 뒤 내보내세요.", true);
    return;
  }
  pdfBusy = true;
  const pages = [];
  let unplaced = 0;
  try {
    for (let i = 0; i < use.length; i++) {
      const it = use[i];
      setRunStatus(`PDF 만드는 중 — ${i + 1}/${use.length}쪽`);
      const img = await pdfPageSource(it);
      const { lines, placed } = pageTextLines(it.text, it.lines);
      if (!placed || lines.some((l) => !l.bbox)) unplaced += 1;
      pages.push({ ...img, vertical: isVerticalPage(it.lines), lines });
    }
    setRunStatus("PDF로 묶는 중…");
    const PDFLib = await import("../vendor/pdf-lib/1.17.1/pdf-lib.esm.min.js");
    const { bytes, fallback } = await makeSearchablePdf(pages, { title: bundleBase(use) }, PDFLib);
    download(`${bundleBase(use)}.pdf`, new Blob([bytes], { type: "application/pdf" }));
    const notes = [`검색되는 PDF ${pages.length}쪽(${(bytes.length / 1048576).toFixed(1)}MB)을 저장했습니다 — 쪽 그림은 원본 그대로입니다.`];
    if (fallback.length) {
      notes.push(`${fallback.length}쪽은 원본 PDF를 열 수 없어(암호 등) 읽은 그림을 무손실(PNG)로 담았습니다.`);
    }
    if (noFile.length) notes.push(`원본 파일이 없는 ${noFile.length}쪽은 뺐습니다(같은 파일을 다시 올리면 넣을 수 있습니다).`);
    if (unplaced) notes.push(`${unplaced}쪽은 줄 자리를 몰라(줄 수를 바꿨거나 LLM 판독) 글자를 쪽 위에 고르게 놓았습니다 — 찾기·복사는 됩니다.`);
    setRunStatus(notes.join(" "));
  } catch (e) {
    setRunStatus(`PDF를 만들지 못했습니다: ${e.message}`, true);
  } finally {
    pdfBusy = false;
  }
}

/**
 * 내보내기 ▸ 로컬 앱으로 이어 작업(zip). 차림표는 local-export.js가 짜고, 그림·PDF 바이트만 여기서 채운다.
 * - PDF는 원본 파일 그대로(권마다 한 번). 바로 선 이미지는 원본 바이트 그대로.
 * - 돌린 사진(EXIF 방향 ≠ 1)은 읽을 때와 같이 바로 세운 JPEG로 — 줄 상자가 그 좌표계에 있다.
 */
// ── 깔끔한 마크다운 ─────────────────────────────────────────────
//
// 규칙(mdclean.js — 줄 상자만 보고 판정)으로 만든다. 「AI로 다듬기」를 켜면 그 결과를 내 키 연결로 보내 문단·제목만
// 고치게 하고, 돌아온 글자열이 규칙 결과와 다르면 몇 자 다른지 알리고 사람이 고르게 한다(무료 중계는 하지 않는다).

/** 내보낼 쪽들 → mdclean 입력. 파일 쪽 번호는 PDF면 원래 쪽, 이미지면 넣은 차례. */
function mdPages(items) {
  return items
    .filter((q) => q.status === "done")
    .map((q, i) => ({
      pageNo: q.kind === "pdf" ? q.page : i + 1,
      imgW: q.imgW || null,
      imgH: q.imgH || null,
      lines: q.lines || [],
      text: q.text ?? null,
    }));
}


/** AI 결과가 글자를 바꿨을 때 어느 쪽을 저장할지 묻는다. 출력: "rule" | "ai" */
function chooseMdVersion(diff) {
  return new Promise((resolve) => {
    let picked = "rule";
    const many = diff >= 5000 ? "5,000자 넘게" : `${diff}자`;
    const pick = (v) => () => {
      picked = v;
      dlg.close();
    };
    const dlg = h(
      "dialog",
      { class: "md-choice", "aria-labelledby": "md-choice-t" },
      h("h2", { id: "md-choice-t" }, "AI가 글자를 바꿨습니다"),
      h(
        "p",
        {},
        `AI로 다듬은 결과가 규칙 결과와 글자 ${many} 다릅니다(공백·제목 표지·[p.N] 표지는 세지 않음). ` +
          "글자를 바꾸지 말라고 지시했지만 모델이 지키지 않았습니다. 어느 쪽을 저장할까요?",
      ),
      h(
        "div",
        { class: "md-choice-row" },
        h("button", { type: "button", class: "primary", onclick: pick("rule") }, "규칙 결과(글자 그대로)"),
        h("button", { type: "button", onclick: pick("ai") }, "AI 결과"),
      ),
    );
    dlg.addEventListener("close", () => {
      dlg.remove();
      resolve(picked);
    });
    document.body.append(dlg);
    dlg.showModal();
  });
}

async function saveCleanMd() {
  const items = exportItems();
  const pages = mdPages(items);
  if (!pages.length) return;
  const mode = document.querySelector('input[name="ex-pn"]:checked')?.value || "remove";
  const { markdown, report } = buildCleanMarkdown(pages, { pageNumbers: mode });
  const name = `${bundleBase(items)}.md`;
  const save = (md) => download(name, new Blob([md], { type: "text/markdown;charset=utf-8" }));
  // 잇지 못한 쪽·글 길이로 판정한 쪽 알림은 문장 맨 앞에 둔다 — 알림 칸은 두 줄까지만 보여 끝에 붙이면 잘린다
  const sum = summarizeReport(report, mode);
  const say = (lead, isError = false) =>
    setRunStatus(`${sum.head ? `${sum.head} ` : ""}${lead} ${sum.body}`, isError || sum.warn);
  if (!$("ex-md-ai").checked) {
    save(markdown);
    say("정리본(.md)을 저장했습니다.");
    return;
  }
  try {
    await loadLlmData();
  } catch {
    setRunStatus("연결 목록을 읽지 못했습니다. 페이지를 새로 고쳐 주세요.", true);
    return;
  }
  if (!llmReady()) {
    save(markdown);
    say("AI로 다듬으려면 ⚙ 설정에서 내 키 연결을 먼저 해 주세요. 규칙 결과만 저장했습니다.", true);
    return;
  }
  const p = currentProvider();
  const model = llmModel(p);
  const chunks = splitForPolish(markdown);
  const ask =
    `규칙으로 만든 정리본을 ${p.display_name}(${model})로 ${chunks.length}번 나눠 보내 문단·제목만 다듬습니다. ` +
    "그 회사 요금이 듭니다. 글자가 바뀌면 알려 드리고 고르게 합니다.";
  if (!window.confirm(ask)) return;
  const out = [];
  try {
    for (let i = 0; i < chunks.length; i++) {
      setRunStatus(`정리본 다듬는 중 ${i + 1} / ${chunks.length}`);
      const r = await polishMarkdown(p, { key: getKey(p.id), model, markdown: chunks[i] });
      if (r.truncated || r.status !== "ok") throw new Error("답이 잘렸거나 약속한 형식(JSON)이 아닙니다");
      out.push(r.markdown.replace(/\s+$/, ""));
    }
  } catch (e) {
    save(markdown);
    say(`AI로 다듬지 못해 규칙 결과를 저장했습니다(${e && e.message ? e.message : e}).`, true);
    return;
  }
  const ai = `${out.join("\n\n")}\n`;
  const cmp = compareMarkdown(markdown, ai);
  if (cmp.same) {
    save(ai);
    say("AI로 다듬은 정리본을 저장했습니다 — 글자는 규칙 결과와 같습니다.");
    return;
  }
  const which = await chooseMdVersion(cmp.diff);
  save(which === "ai" ? ai : markdown);
  say(`${which === "ai" ? "AI 결과" : "규칙 결과"}를 저장했습니다(AI 결과는 글자가 ${cmp.diff}자 달랐습니다).`);
}

/** 바이트의 sha256(16진 소문자) */
async function sha256Hex(bytes) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(d, (b) => b.toString(16).padStart(2, "0")).join("");
}

async function saveLocalZip() {
  if (pdfBusy) return;
  const items = exportItems()
    .filter((q) => q.status === "done")
    .map((q) => ({ ...q, ext: q.file && /png/i.test(q.file.type || q.name) ? "png" : "jpg" }));
  if (!items.length) return;
  pdfBusy = true;
  try {
    const { files, manifest } = buildExport(items);
    const entries = [];
    const hashes = {};
    let k = 0;
    const needs = files.filter((f) => f.need).length;
    for (const f of files) {
      if (!f.need) {
        entries.push({ name: f.name, text: f.text });
        continue;
      }
      k += 1;
      setRunStatus(`zip 만드는 중 — 그림 ${k}/${needs}`);
      const it = f.need.item;
      let bytes;
      if (f.need.kind === "pdf" || f.need.kind === "image_orig" || (it.orient || 1) === 1) {
        bytes = new Uint8Array(await it.file.arrayBuffer());
      } else {
        // 돌린 사진을 바로 세워 다시 담는다 — 품질 0.95(원본은 images/orig/에 따로 들어간다)
        const canvas = await pageCanvas(it);
        try {
          const blob = await new Promise((res) => canvas.toBlob(res, "image/jpeg", 0.95));
          if (!blob) throw new Error("사진을 JPEG로 바꾸지 못했습니다.");
          bytes = new Uint8Array(await blob.arrayBuffer());
        } finally {
          releaseCanvas(canvas);
        }
      }
      hashes[f.name] = await sha256Hex(bytes);
      entries.push({ name: f.name, bytes });
    }
    entries.unshift({ name: "manifest.json", text: JSON.stringify(withHashes(manifest, hashes), null, 2) });
    const zip = makeZip(entries);
    download(`${bundleBase(items)}_로컬앱.zip`, new Blob([zip], { type: "application/zip" }));
    const missing = manifest.pages.filter((p) => p.missing_image).length;
    setRunStatus(
      `로컬 앱용 zip(${manifest.pages.length}쪽, ${(zip.length / 1048576).toFixed(1)}MB)을 저장했습니다.` +
        (missing ? ` 원본 파일이 이 창에 없는 ${missing}쪽은 그림 없이 글·줄 상자만 넣었습니다.` : ""),
    );
  } catch (e) {
    setRunStatus(`zip을 만들지 못했습니다: ${e.message}`, true);
  } finally {
    pdfBusy = false;
  }
}

async function resetAll() {
  if (state.running) return;
  if (!window.confirm(`읽은 ${state.queue.length}쪽의 결과를 모두 지울까요? 내보내지 않은 결과는 되살릴 수 없습니다.`)) return;
  state.queue = [];
  state.sel = null;
  state.picked.clear();
  state.lines = [];
  if (state.pageImage) releaseCanvas(state.pageImage.canvas);
  state.pageImage = null;
  for (const pdf of state.pdfs.values()) pdf.destroy?.();
  state.pdfs.clear();
  state.staged = [];
  renderStaged();
  try {
    await clearAll();
  } catch {
    /* 저장소가 막혀 있으면 지울 것도 없다 */
  }
  renderList();
  setRunStatus("");
  setView("start");
}

/** 새로 고친 뒤: 저장해 둔 결과를 목록으로 되살린다(이미지·원본 파일은 없다). */
async function restore() {
  let rows = [];
  try {
    rows = await loadAll();
  } catch {
    return;
  }
  if (!rows.length) return;
  state.queue = rows.map((r) => ({ ...r, file: null, fileKey: null, kind: r.page ? "pdf" : "image", thumb: "" }));
  renderList();
  setView("work");
  selectItem(state.queue[0].id, false);
  setRunStatus(`앞서 읽은 ${rows.length}쪽을 불러왔습니다. 같은 파일을 다시 올리면(+ 쪽 더하기) 이미지와 함께 이어 읽습니다.`);
}

// ── LLM으로 다시 읽기 ────────────────────────────────────────────

async function llmButton() {
  const targets = scopeItems().filter((q) => q.file);
  if (!targets.length || state.running) return;
  try {
    await loadLlmData();
  } catch {
    setRunStatus("연결 목록을 읽지 못했습니다. 페이지를 새로 고쳐 주세요.", true);
    return;
  }
  applyKindDefaults();
  if (!llmReady()) {
    // 처음에는 그 자리에서 설정을 연다 — 키를 넣고 「고른 N쪽 읽기」
    openSettings({ mode: "read", items: targets });
    return;
  }
  const p = currentProvider();
  const what = targets.length === 1 ? "이 쪽을" : `고른 ${targets.length}쪽을`;
  if (!window.confirm(`${what} ${p.display_name}(${llmModel(p)})로 다시 읽습니다. 쪽마다 그 회사 요금이 듭니다. 지금 글은 새 결과로 바뀝니다.`)) return;
  runLlm(targets);
}

function runLlm(targets) {
  for (const q of targets) {
    // 다시 읽기가 실패해도(키·한도·CORS) 앞서 읽은 결과를 잃지 않게 쥐고 있는다 — 실패하면 되돌린다
    q.prev =
      q.status === "done"
        ? { text: q.text, lines: q.lines, source: q.source, meta: q.meta, engine: q.engine, imgW: q.imgW, imgH: q.imgH, proofed: q.proofed }
        : null;
    q.lastError = "";
    q.status = "pending";
    q.error = "";
  }
  renderList();
  runPending(targets, "llm");
}

// ── 번역(LLM, 같은 연결·같은 키) ─────────────────────────────────

/** 번역할 수 있는 쪽 — 다 읽었고 글이 있는 쪽. 원본 이미지는 필요 없다(글만 보낸다). */
function translatable(items) {
  return items.filter((q) => q.status === "done" && q.text.trim());
}

async function translateButton() {
  const targets = translatable(scopeItems());
  if (!targets.length || state.running) return;
  try {
    await loadLlmData();
  } catch {
    setRunStatus("연결 목록을 읽지 못했습니다. 페이지를 새로 고쳐 주세요.", true);
    return;
  }
  if (!llmReady()) {
    openSettings({ mode: "translate", items: targets });
    return;
  }
  const p = currentProvider();
  const what = targets.length === 1 ? "이 쪽을" : `고른 ${targets.length}쪽을`;
  const had = targets.filter((q) => q.translation).length;
  const over = had ? ` 이미 번역한 ${had}쪽은 새 번역으로 바뀝니다.` : "";
  if (!window.confirm(`${what} ${p.display_name}(${llmModel(p)})로 한국어로 번역합니다. 쪽마다 그 회사 요금이 듭니다.${over}`)) return;
  runTranslate(targets);
}

/** 고른 쪽을 차례로 번역한다. 읽기와 같은 진행 띠·멈추기를 쓴다. 실패한 쪽은 그 쪽에 사정을 적고 다음으로 간다. */
async function runTranslate(targets) {
  if (state.running) return;
  const p = currentProvider();
  const model = llmModel(p);
  setModel(p.id, model);
  const todo = targets.map((q) => ({ q, done: false }));
  state.running = true;
  state.stopReq = false;
  const bar = $("run-progress");
  bar.max = todo.length;
  bar.value = 0;
  $("prog").hidden = false;
  $("btn-stop").disabled = false;
  syncToolbar();
  renderList();
  let n = 0;
  let fails = 0;
  const say = (extra = "") => setRunStatus(`번역 ${n} / ${todo.length}쪽${extra ? ` · ${extra}` : ""}`);
  say();
  const res = await runQueue(
    todo,
    (t) =>
      translateText(p, { key: getKey(p.id), model, prompt: state.llm.trPrompt, text: t.q.text }),
    {
      skip: (t) => t.done,
      shouldStop: () => state.stopReq,
      onStart: (t) => say(`${pageLabel(t.q)} 번역 중`),
      onDone: (t, r) => {
        t.done = true;
        const it = t.q;
        it.translation = r.translation;
        it.trSource = it.text;
        const notes = [];
        if (r.truncated || r.status === "recovered") notes.push("답이 길이 한도에서 잘렸습니다 — 끝부분이 빠졌을 수 있습니다");
        if (r.status === "plain") notes.push("모델이 약속한 형식(JSON)으로 답하지 않아 받은 글을 그대로 옮겼습니다");
        if (r.status === "empty") notes.push("모델이 빈 번역을 돌려주었습니다");
        if (r.notes) notes.push(`모델 메모: ${r.notes}`);
        it.trMeta = `${p.display_name} · ${model} · ${(r.ms / 1000).toFixed(1)}초${notes.length ? ` · ${notes.join(" · ")}` : ""}`;
        n++;
        bar.value = n;
        persistOne(it);
        if (state.sel === it.id) showTranslation(it);
        say();
      },
      onFail: (t, e) => {
        t.done = true;
        fails++;
        n++;
        bar.value = n;
        t.q.trMeta = `번역하지 못함: ${e && e.message ? e.message : String(e)}`;
        if (state.sel === t.q.id) showTranslation(t.q);
      },
    },
  );
  state.running = false;
  $("prog").hidden = true;
  renderList();
  syncToolbar();
  const parts = [`${res.done}쪽을 번역했습니다.`];
  if (fails) parts.push(`번역하지 못한 쪽 ${fails}개 — 그 쪽의 「번역」 칸에 사정을 적었습니다.`);
  if (res.stopped) parts.push("멈췄습니다.");
  setRunStatus(parts.join(" "), fails > 0 && res.done === 0);
  if (state.sel && targets.some((q) => q.id === state.sel)) setTextTab("tr");
}

/** 번역 칸을 채운다. 원문이 번역한 뒤 바뀌었으면 알린다(낡은 번역). */
function showTranslation(it) {
  $("tr-source").value = it.text || "";
  const tr = $("tr-text");
  if (document.activeElement !== tr) tr.value = it.translation || "";
  tr.disabled = it.status !== "done";
  tr.placeholder = it.status === "done" ? "아직 번역하지 않았습니다 — 위 「번역」 단추를 누르세요." : "";
  if (state.textTab === "tr") syncTextHint(it);
}

/** 글 칸 아래 안내 한 줄 — 보고 있는 탭에 맞춘다. */
function syncTextHint(it) {
  const hint = $("result-hint");
  hint.title = "";
  if (state.textTab === "tr") {
    const stale = it.translation && it.trSource && it.trSource !== it.text;
    hint.textContent = stale
      ? "번역한 뒤 원문이 바뀌었습니다 — 번역이 지금 원문과 맞지 않을 수 있습니다. 다시 번역하려면 「번역」을 누르세요."
      : it.trMeta || "같은 LLM 연결로 한국어로 옮깁니다. 지시문은 로컬 앱의 번역 지시문과 같습니다. 고친 번역이 내보내기에 들어갑니다.";
    hint.classList.toggle("error", !!stale || /^번역하지 못함/.test(it.trMeta || ""));
    return;
  }
  if (state.textTab === "proof") {
    hint.classList.remove("error");
    const vertical = isVerticalPage(it.lines);
    hint.textContent = vertical ? "Enter·← 다음 줄 · →·Shift+Enter 앞 줄 · Esc 원래대로" : "Enter·↓ 다음 줄 · ↑·Shift+Enter 앞 줄 · Esc 원래대로";
    hint.title = vertical ? "세로쓰기 줄에서 ↑↓는 줄 안에서 글자를 옮깁니다. 줄 끝에서 ↓, 처음에서 ↑를 누르면 다음·앞 줄로 갑니다." : "";
    return;
  }
  // 읽지 못했거나, LLM으로 다시 읽지 못해 앞 결과를 둔 쪽은 그 사정을 먼저 보인다(한 줄 meta는 잘리므로)
  const err = it.status === "failed" ? `읽지 못함: ${it.error}` : it.lastError ? `LLM으로 다시 읽지 못해 앞 결과를 그대로 둡니다: ${it.lastError}` : "";
  hint.classList.toggle("error", !!err);
  if (err) {
    hint.textContent = err;
    return;
  }
  hint.textContent =
    it.source === "llm"
      ? "LLM 판독은 줄 위치를 알려 주지 않아 상자가 없습니다. [?]는 모델이 확신하지 못한 글자, □는 읽지 못한 자리입니다."
      : it.file
        ? "줄을 누르면 가운데 그 줄의 상자가 보입니다. 고친 글이 내보내기에 들어갑니다."
        : "고친 글이 내보내기에 들어갑니다.";
}

function setTextTab(tab) {
  state.textTab = tab;
  for (const [id, pane, on] of [
    ["tab-read", "pane-read", tab === "read"],
    ["tab-proof", "pane-proof", tab === "proof"],
    ["tab-tr", "pane-tr", tab === "tr"],
  ]) {
    $(id).classList.toggle("on", on);
    $(id).setAttribute("aria-selected", on ? "true" : "false");
    $(pane).hidden = !on;
  }
  $("btn-copy").textContent = tab === "tr" ? "번역 복사" : "이 쪽 복사";
  const it = selectedItem();
  syncProofFoot(it);
  if (tab === "read" && it) $("result-text").value = it.text || ""; // 줄별 교정에서 고친 글을 이어 보인다
  if (tab === "proof") renderProof(true);
  if (it) {
    if (tab === "tr") showTranslation(it);
    syncTextHint(it);
  }
}

let trTimer = 0;
function onTrEdit() {
  const it = selectedItem();
  if (!it || it.status !== "done") return;
  it.translation = $("tr-text").value;
  if (!it.trSource) it.trSource = it.text; // 손으로 처음 적은 번역도 지금 원문을 옮긴 것으로 본다
  clearTimeout(trTimer);
  trTimer = setTimeout(() => {
    persistOne(it);
    syncExportMenu();
  }, 400);
}

// ── 붙여넣기 ─────────────────────────────────────────────────────

async function onPaste(e) {
  if (isTextTarget(e.target) || isTextTarget(document.activeElement)) return; // 글 칸에서는 글 붙여넣기를 그대로 둔다
  const { files, next } = pastedImages(e.clipboardData ? [...e.clipboardData.items] : []);
  if (!files.length) return;
  e.preventDefault();
  // 이름 번호는 이 창에서 이어 붙인다
  const renamed = files.map((f, i) => ({ file: new File([f.file], f.name.replace(/-\d+\./, `-${state.pasteNo + i}.`), { type: f.file.type }), path: "" }));
  for (const r of renamed) r.path = r.file.name;
  state.pasteNo += next - 1;
  const n = await addFiles(renamed, { sort: false });
  if (!n) return;
  if (state.view === "work" && !readerOk()) {
    // 작업 화면에서는 붙여 넣은 쪽을 곧바로 줄에 넣어 읽는다
    await startStaged();
  } else {
    setStartStatus(`붙여 넣은 이미지 ${n}장을 더했습니다.`);
  }
}

// ── 받은 모델 목록(설정 안) ──────────────────────────────────────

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
    const btn = h("button", { type: "button", class: "small", text: "지우기" });
    btn.addEventListener("click", async () => {
      if (!window.confirm(`${engine.engineName} 모델(${formatSize(size)})을 지울까요? 다음에 쓸 때 다시 받아야 합니다.`)) return;
      await removeEngine(engine.id);
      if (state.engineId === engine.id) stopWorker();
      renderStored();
    });
    box.append(
      h(
        "div",
        { class: "stored-row" },
        h("span", { class: "name", text: `${engine.engineName} — 파일 ${mine.length}/${engine.files.length}개 · ${formatSize(size)}${complete ? "" : " (덜 받음)"}` }),
        h("span", { text: `받은 날 ${mine[0].savedAt.slice(0, 10)}` }),
        btn,
      ),
    );
  }
  box.append(
    h("p", {
      text: `모델 전체 크기: NDLOCR-Lite ${formatSize(totalSize(ENGINES.ndlocr))}, 古典籍OCR-Lite ${formatSize(totalSize(ENGINES.koten))}, PaddleOCR 한국어 ${formatSize(totalSize(ENGINES.hangul))}`,
    }),
  );
}

// ── 시작 ─────────────────────────────────────────────────────────

async function restoreKind() {
  const id = prefGet(KIND_PREF);
  const k = KINDS.find((x) => x.id === id);
  if (!k) return;
  // 모델을 이미 받아 둔 종류(또는 LLM·안내)만 저절로 다시 고른다 — 고르지도 않았는데 큰 파일을 받지 않게
  if (k.engine) {
    try {
      if ((await missingFiles(ENGINES[k.engine])).length) return;
    } catch {
      return;
    }
  }
  selectKind(k);
}

// ── 작업 화면 칸 폭 조절 ──
// 쪽 목록 | 그림 | 글 세 칸 사이 구분선 둘을 끌어(또는 ←→ 키) 폭을 바꾼다. 끈 폭은 .work의 CSS 변수 --w-list·--w-text(px)로
// 넣고 이 브라우저에 기억한다. 두 번 누르면 기본값(CSS에 적힌 폭)으로 돌아간다. 그림은 끄는 동안 다시 그리지 않고 끝난 뒤
// 한 번 그린다 — 쪽 이미지를 매 움직임마다 다시 그리면 끌기가 끊긴다
const SPLIT_PREF = "ctb-web.split";
let splitDragging = false;

function initSplitters() {
  const grid = $("work-grid");
  // 칸마다 가장 좁은 폭(px) — 목록은 쪽 번호와 이름 앞머리, 그림은 쪽을 알아볼 만큼, 글은 단추 줄이 접히지 않을 만큼
  const MIN = { list: 160, view: 300, text: 280 };
  const STEP = 16; // ←→ 한 번에 움직이는 폭
  const widths = { list: 0, text: 0 }; // 0 = 기본값(CSS)
  try {
    const saved = JSON.parse(prefGet(SPLIT_PREF) || "{}");
    for (const k of ["list", "text"]) if (Number.isFinite(saved[k]) && saved[k] > 0) widths[k] = saved[k];
  } catch {
    /* 기억이 깨졌으면 기본값으로 */
  }
  const colW = (cls) => grid.querySelector(`.col.${cls}`).getBoundingClientRect().width;
  // 끌 수 있는 가장 넓은 폭: 전체에서 구분선 둘(12px)·그림 최소 폭·다른 칸 폭을 뺀 것
  const maxOf = (which) => {
    const other = which === "list" ? colW("text") : colW("list");
    return Math.max(MIN[which], grid.getBoundingClientRect().width - 12 - MIN.view - other);
  };
  const clamp = (which, px) => Math.round(Math.max(MIN[which], Math.min(maxOf(which), px)));
  const seps = { list: $("split-list"), text: $("split-text") };
  const showAria = () => {
    for (const k of ["list", "text"]) {
      seps[k].setAttribute("aria-valuenow", String(Math.round(colW(k))));
      seps[k].setAttribute("aria-valuemin", String(MIN[k]));
      seps[k].setAttribute("aria-valuemax", String(Math.round(maxOf(k))));
    }
  };
  const apply = () => {
    for (const k of ["list", "text"]) {
      if (widths[k]) grid.style.setProperty(`--w-${k}`, `${widths[k]}px`);
      else grid.style.removeProperty(`--w-${k}`);
    }
    showAria();
  };
  const save = () => prefSet(SPLIT_PREF, JSON.stringify(widths));
  for (const which of ["list", "text"]) {
    const sep = seps[which];
    // 목록은 구분선을 오른쪽으로 끌면 넓어지고, 글 칸은 왼쪽으로 끌면 넓어진다
    const sign = which === "list" ? 1 : -1;
    let startX = 0;
    let startW = 0;
    sep.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      sep.setPointerCapture(e.pointerId);
      startX = e.clientX;
      startW = colW(which);
      splitDragging = true;
      sep.classList.add("dragging");
      grid.classList.add("resizing");
    });
    sep.addEventListener("pointermove", (e) => {
      if (!splitDragging || !sep.hasPointerCapture(e.pointerId)) return;
      widths[which] = clamp(which, startW + sign * (e.clientX - startX));
      apply();
    });
    const end = (e) => {
      if (!sep.hasPointerCapture(e.pointerId)) return;
      sep.releasePointerCapture(e.pointerId);
      splitDragging = false;
      sep.classList.remove("dragging");
      grid.classList.remove("resizing");
      save();
      drawPage(); // 끌기가 끝난 뒤 그림을 새 폭에 맞춰 한 번 다시 그린다
    };
    sep.addEventListener("pointerup", end);
    sep.addEventListener("pointercancel", end);
    sep.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      const dir = e.key === "ArrowRight" ? 1 : -1;
      widths[which] = clamp(which, colW(which) + sign * dir * STEP);
      apply();
      save();
    });
    // 작업 화면이 처음 열릴 때는 칸 폭이 0이었다 — 구분선에 닿으면 읽어 주는 값을 지금 폭으로 고친다
    sep.addEventListener("focus", showAria);
    sep.addEventListener("pointerenter", showAria);
    // 두 번 눌러 기본값으로
    sep.addEventListener("dblclick", () => {
      widths[which] = 0;
      apply();
      save();
      drawPage();
    });
  }
  // 창이 좁아지면 기억한 폭이 그림 칸을 밀어내지 않게 다시 죈다(기억한 값은 그대로 — 창을 넓히면 돌아온다)
  window.addEventListener("resize", () => {
    if (getComputedStyle(grid).display !== "grid") return;
    for (const k of ["list", "text"]) {
      if (widths[k]) grid.style.setProperty(`--w-${k}`, `${Math.min(widths[k], Math.round(maxOf(k)))}px`);
    }
    showAria();
  });
  apply();
}

function wire() {
  renderKinds();
  const input = $("file-input");
  input.addEventListener("change", () => {
    addFiles([...input.files].map((f) => ({ file: f, path: f.name })));
    input.value = "";
  });
  const dirInput = $("dir-input");
  dirInput.addEventListener("change", () => {
    addFiles([...dirInput.files].map((f) => ({ file: f, path: f.webkitRelativePath || f.name })));
    dirInput.value = "";
  });
  $("btn-dir").addEventListener("click", () => dirInput.click());
  // 사진 찍기: 휴대폰 카메라는 대개 한 번에 한 장을 돌려준다 — 찍을 때마다 목록에 더하고 단추를 「한 장 더 찍기」로 바꾼다.
  // 카메라가 붙이는 이름(image.jpg 등)은 겹치기 쉬워 「사진-1.jpg」처럼 찍은 차례로 다시 붙인다.
  const cam = $("cam-input");
  cam.addEventListener("change", async () => {
    const files = [...cam.files];
    cam.value = "";
    if (!files.length) return;
    const renamed = files.map((f) => {
      const ext = /png/i.test(f.type) ? "png" : "jpg";
      const name = `사진-${state.camNo++}.${ext}`;
      return { file: new File([f], name, { type: f.type, lastModified: f.lastModified }), path: name };
    });
    const n = await addFiles(renamed, { sort: false });
    if (!n) return;
    const total = state.staged.filter((s) => s.name.startsWith("사진-")).length;
    $("cam-label").textContent = "한 장 더 찍기";
    setStartStatus(`사진 ${total}장 — 더 찍거나 「읽기 시작」을 누르세요.`);
  });
  const drop = $("drop");
  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.classList.add("over");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", async (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    addFiles(await filesFromDrop(e.dataTransfer));
  });
  document.addEventListener("paste", onPaste);

  $("btn-to-work").addEventListener("click", () => setView("work"));
  $("btn-add").addEventListener("click", () => setView("start"));
  $("btn-stop").addEventListener("click", () => {
    state.stopReq = true;
    $("btn-stop").disabled = true;
    setRunStatus("이 쪽까지 읽고 멈춥니다…");
  });
  $("btn-resume").addEventListener("click", () => runPending());
  $("btn-llm").addEventListener("click", llmButton);
  $("btn-reset").addEventListener("click", resetAll);

  $("pick-all").addEventListener("change", (e) => {
    state.picked = e.target.checked ? new Set(state.queue.map((q) => q.id)) : new Set();
    $("pick-range").value = "";
    $("pick-note").textContent = "";
    renderList();
    syncToolbar();
  });
  $("pick-range").addEventListener("change", applyPickRange);
  $("pick-range").addEventListener("keydown", (e) => {
    if (e.key === "Enter") applyPickRange();
  });

  $("btn-export").addEventListener("click", () => toggleMenu());
  $("ex-scope").addEventListener("change", () => ($("export-menu").dataset.touched = "1"));
  $("ex-text").addEventListener("click", () => {
    toggleMenu(false);
    saveAllText();
  });
  $("ex-zip").addEventListener("click", () => {
    toggleMenu(false);
    saveZip();
  });
  $("ex-pdf").addEventListener("click", () => {
    toggleMenu(false);
    savePdf();
  });
  $("ex-local").addEventListener("click", () => {
    toggleMenu(false);
    saveLocalZip();
  });
  $("ex-md").addEventListener("click", () => {
    toggleMenu(false);
    saveCleanMd();
  });
  $("ex-copy").addEventListener("click", () => copyToClipboard(joinAll(exportItems(), exportOpts()), $("ex-copy"), "전체 복사"));
  document.addEventListener("click", (e) => {
    if (!$("export-menu").hidden && !e.target.closest(".menu-wrap")) toggleMenu(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!$("export-menu").hidden) {
      toggleMenu(false);
      $("btn-export").focus();
    } else if (!$("settings").hidden) {
      closeSettings();
      $("btn-settings").focus();
    }
  });

  $("btn-settings").addEventListener("click", () => ($("settings").hidden ? openSettings() : closeSettings()));
  $("settings-close").addEventListener("click", closeSettings);
  $("sheet-run").addEventListener("click", () => {
    const p = state.llmPending;
    if (!p || !llmReady()) return;
    closeSettings();
    if (p.mode === "translate") runTranslate(p.items);
    else runLlm(p.items);
  });
  $("btn-translate").addEventListener("click", translateButton);
  $("tab-read").addEventListener("click", () => setTextTab("read"));
  $("tab-tr").addEventListener("click", () => setTextTab("tr"));
  $("tab-proof").addEventListener("click", () => setTextTab("proof"));
  $("btn-proof-done").addEventListener("click", proofDoneButton);
  $("tr-text").addEventListener("input", onTrEdit);
  $("llm-body").addEventListener("change", (e) => {
    if (e.target.id === "llm-direction" || e.target.id === "llm-language") state.llmTouched = true;
  });

  for (const b of document.querySelectorAll(".mtab")) b.addEventListener("click", () => setPane(b.dataset.pane));
  $("zoom-fit").addEventListener("click", () => setZoom("fit"));
  $("zoom-in").addEventListener("click", () => setZoom("in"));
  $("zoom-out").addEventListener("click", () => setZoom("out"));

  const ta = $("result-text");
  const follow = () => highlight(caretLine(), true);
  ta.addEventListener("click", follow);
  ta.addEventListener("keyup", follow);
  ta.addEventListener("input", onEdit);
  $("page-canvas").addEventListener("click", onCanvasClick);
  $("btn-copy").addEventListener("click", () => {
    const tr = state.textTab === "tr";
    copyToClipboard($(tr ? "tr-text" : "result-text").value, $("btn-copy"), tr ? "번역 복사" : "이 쪽 복사");
  });

  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawPage);
  // 이미지 칸 크기가 바뀌면(창 크기·탭 바꾸기) 맞춤 크기를 다시 셈한다
  let resizeTimer = 0;
  new ResizeObserver(() => {
    clearTimeout(resizeTimer);
    // 칸 구분선을 끄는 동안은 다시 그리지 않는다 — 끌기가 끝나면 initSplitters가 한 번 그린다
    if (splitDragging) return;
    resizeTimer = setTimeout(drawPage, 80);
  }).observe($("stage"));
  initSplitters();
  syncToolbar();
  restore();
  restoreKind();
}

wire();

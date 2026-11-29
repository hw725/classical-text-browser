/**
 * 화면 — ①고르기 → ②모델 받기(또는 LLM 연결) → ③파일 올리기(여러 개) → ④결과(쪽 목록), 한 흐름.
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
  readImage,
  setKey,
  setModel,
  webProviders,
} from "./llm.js";
import { etaText, joinAll, makeZip, naturalCompare, pageLabel, parseRange, runQueue, txtNames } from "./batch.js";
import { clearAll, loadAll, saveAll, savePage } from "./results-store.js";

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
    badge: "준비 중",
    info: [
      "순한글 문헌을 읽는 엔진(PaddleOCR 한국어)은 곧 붙입니다.",
      "지금 이 판의 두 엔진(NDL)은 글자표에 한글이 없어 한글을 읽지 못합니다. 그동안은 「한자가 섞인 논문·그 밖에 문자가 섞인 글」(LLM 판독)로 읽을 수 있습니다.",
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
    badge: "LLM 판독 · 내 API 키",
    llm: { direction: "horizontal_ltr", language: "mixed" },
  },
];

/** 엔진 결과에서 「LLM으로 다시 읽기」를 누를 때 종류마다 처음 고를 서사 방향·언어. 화면에서 바꿀 수 있다. */
const LLM_DEFAULTS = {
  print: { direction: "vertical_rtl", language: "classical_chinese" },
  koten: { direction: "vertical_rtl", language: "classical_chinese" },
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

const params = new URLSearchParams(location.search);

const state = {
  kind: null,
  engineId: null,
  worker: null,
  ready: false,
  readyInfo: null,
  // 여러 쪽
  staged: [], // 올렸지만 아직 줄에 넣지 않은 파일: { file, kind, name, pageCount, pdf }
  queue: [], // 쪽: { id, order, file, fileKey, name, page, pageCount, status, text, lines, source, meta, error, thumb }
  pdfs: new Map(), // fileKey → 열린 PDF(파일을 들고 있는 동안만)
  running: false,
  stopReq: false,
  durations: [],
  sel: null, // 고른 쪽 id
  // 고른 쪽 보기
  pageImage: null, // { canvas(원본 크기), width, height } — 고른 쪽 하나만
  lines: [],
  hot: -1,
  runId: 0,
  // "engine": 받아 둔 모델로 이 브라우저에서 읽는다. "llm": 사용자 키로 그 회사에 보내 읽는다.
  mode: "engine",
  llm: {
    providers: null,
    prompt: null,
    providerId: "",
    direction: "horizontal_ltr",
    language: "mixed",
  },
};

let nextId = 1;
let nextFileKey = 1;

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

function showSteps({ model, file }) {
  $("step-model").hidden = !model;
  $("step-file").hidden = !file;
  $("step-result").hidden = state.queue.length === 0;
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
  if (k.llm) {
    stopWorker();
    state.engineId = null;
    await enterLlm(k.llm);
    return;
  }
  state.mode = "engine";
  syncLlmRun();
  if (!k.engine) {
    stopWorker();
    $("h-model-text").textContent = "안내";
    const card = h("div", { class: "info-card" }, ...k.info.map((t) => h("p", { text: t })));
    if (k.link) {
      card.append(h("p", {}, h("a", { href: k.link.href, target: "_blank", rel: "noopener noreferrer", text: k.link.text })));
    }
    body.append(card);
    showSteps({ model: true, file: false });
    reveal("step-model");
    return;
  }
  $("h-model-text").textContent = "모델 받기";
  if (state.engineId !== k.engine) {
    stopWorker();
    state.engineId = k.engine;
  }
  showSteps({ model: true, file: state.ready });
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
        showSteps({ model: true, file: true });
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

// ── ② LLM 연결(사용자 키) ───────────────────────────────────────

const PROVIDER_PREF = "ctb-web.llm-provider";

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

async function loadLlmData() {
  if (state.llm.providers && state.llm.prompt) return;
  const get = async (p) => {
    const r = await fetch(new URL(p, import.meta.url));
    if (!r.ok) throw new Error(`${p}: ${r.status}`);
    return r.json();
  };
  const [prov, prompt] = await Promise.all([get("../data/llm-providers.json"), get("../data/ocr-prompt.json")]);
  state.llm.providers = webProviders(prov);
  state.llm.prompt = prompt;
}

function currentProvider() {
  return (state.llm.providers || []).find((p) => p.id === state.llm.providerId) || null;
}

/** LLM 판독으로 들어간다. defaults: 처음 고를 서사 방향·언어. 올린 파일·결과는 그대로 둔다. */
async function enterLlm(defaults) {
  state.mode = "llm";
  state.llm.direction = defaults.direction;
  state.llm.language = defaults.language;
  $("h-model-text").textContent = "LLM 연결";
  const body = $("model-body");
  body.replaceChildren();
  try {
    await loadLlmData();
  } catch {
    body.append(h("p", { class: "error", text: "연결 목록을 읽지 못했습니다. 페이지를 새로 고쳐 주세요." }));
    showSteps({ model: true, file: false });
    return;
  }
  const usable = state.llm.providers.filter((p) => p.access.status !== "blocked");
  const pref = prefGet(PROVIDER_PREF);
  if (!usable.some((p) => p.id === state.llm.providerId)) {
    state.llm.providerId = (usable.find((p) => p.id === pref) || usable.find((p) => getKey(p.id)) || usable[0] || {}).id || "";
  }
  renderLlmStep();
  syncLlmRun();
  renderStaged();
  showSteps({ model: true, file: true });
  reveal("step-model");
}

function renderLlmStep() {
  const body = $("model-body");
  body.replaceChildren();
  const { providers, prompt } = state.llm;
  body.append(
    h("p", {
      class: "model-line",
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
        syncLlmRun();
      },
    });
    list.append(
      h(
        "label",
        { class: `provider${blocked ? " blocked" : ""}` },
        input,
        h("span", { class: "provider-name", text: p.display_name }),
        h("span", { class: "provider-state", text: blocked ? "쓸 수 없음" : saved ? `키 저장됨 ${maskKey(saved)}` : "키 없음" }),
        h("span", { class: "provider-note", text: p.access.note }),
      ),
    );
  }
  body.append(list);

  const p = currentProvider();
  if (!p) return;
  const box = h("div", { class: "provider-detail" });
  box.append(h("p", { class: "key-note", text: "키는 이 브라우저에만 저장됩니다." }));
  const saved = getKey(p.id);
  const keyRow = h("div", { class: "key-row" });
  const keyStatus = h("p", { class: "status", role: "status", "aria-live": "polite" });
  if (saved) {
    keyRow.append(
      h("span", { class: "key-saved", text: `저장된 ${p.display_name} 키 ${maskKey(saved)}` }),
      h("button", {
        type: "button",
        id: "key-clear",
        text: "지우기",
        onclick: () => {
          clearKey(p.id);
          renderLlmStep();
          syncLlmRun();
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
      syncLlmRun();
    };
    keyInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") save();
    });
    keyRow.append(keyInput, h("button", { type: "button", class: "primary", id: "key-save", text: "저장", onclick: save }));
    if (p.help_url) {
      keyRow.append(h("a", { href: p.help_url, target: "_blank", rel: "noopener noreferrer", text: "키 발급" }));
    }
  }
  box.append(keyRow, keyStatus);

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
  modelInput.addEventListener("change", () => setModel(p.id, modelInput.value.trim()));
  const datalist = h("datalist", { id: "llm-model-list" });
  const modelStatus = h("span", { class: "hint", role: "status", "aria-live": "polite" });
  const modelRow = h("div", { class: "field-row" }, h("label", { for: "llm-model", text: "모델" }), modelInput, datalist);
  if (p.model_list && saved) {
    const btn = h("button", { type: "button", id: "llm-models", text: "목록 불러오기" });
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
  box.append(modelRow);

  const sel = (id, label, table, value, onChange) => {
    const s = h(
      "select",
      { id },
      ...Object.entries(table).map(([k, v]) => h("option", { value: k, selected: k === value, text: v })),
    );
    s.addEventListener("change", () => onChange(s.value));
    return h("div", { class: "field-row" }, h("label", { for: id, text: label }), s);
  };
  box.append(
    sel("llm-direction", "서사 방향", prompt.directions, state.llm.direction, (v) => (state.llm.direction = v)),
    sel("llm-language", "언어", prompt.languages, state.llm.language, (v) => (state.llm.language = v)),
  );
  box.append(
    h("p", {
      class: "hint",
      text: "공용 PC라면 다 쓴 뒤 「지우기」로 키를 지워 주세요. 판독 지시문은 로컬 앱(고전서지 통합 브라우저)의 이미지 판독 지시문과 같습니다.",
    }),
  );
  body.append(box);
}

/** 「고른 쪽을 LLM으로 다시 읽기」 — LLM 모드이고, 고른 쪽의 원본 파일이 손에 있을 때만. */
function syncLlmRun() {
  const it = selectedItem();
  const btn = $("llm-run");
  btn.hidden = !(state.mode === "llm" && it && it.file && !state.running);
  btn.disabled = false;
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
  const p = currentProvider();
  if (!p) throw new Error("② 단계에서 연결을 먼저 골라 주세요.");
  const key = getKey(p.id);
  if (!key) throw new Error(`② 단계에서 ${p.display_name} 키를 먼저 저장해 주세요.`);
  const modelEl = $("llm-model");
  const model = (modelEl ? modelEl.value : "").trim() || p.builtin_model || "";
  if (!model) throw new Error("② 단계에서 모델 이름을 적어 주세요.");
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

// ── ③ 파일 올리기(여러 개) ───────────────────────────────────────

function setRunStatus(text, isError = false) {
  const s = $("run-status");
  s.textContent = text;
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

/** 고른 파일들을 점검해 《올린 파일》 목록에 더한다(아직 읽지 않는다). */
async function addFiles(list) {
  const picked = list.filter((x) => x && x.file);
  if (!picked.length) return;
  picked.sort((a, b) => naturalCompare(a.path, b.path));
  const skipped = [];
  setRunStatus("파일을 살펴보는 중…");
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
    const entry = { file, name: path, kind: kind === "pdf" ? "pdf" : "image", key: nextFileKey++, pageCount: 1, range: "" };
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
    }
    state.staged.push(entry);
  }
  renderStaged();
  const n = state.staged.length;
  if (skipped.length) {
    setRunStatus(`${UNSUPPORTED_MESSAGE} 건너뛴 파일: ${skipped.join(", ")}`, true);
  } else {
    setRunStatus(n ? "쪽 범위를 확인하고 「읽기 시작」을 누르세요." : "");
  }
}

/** 올린 파일 목록 — PDF는 쪽 범위 칸을 둔다. */
function renderStaged() {
  const box = $("staged");
  box.replaceChildren();
  if (!state.staged.length) {
    box.hidden = true;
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
        placeholder: `전체 ${s.pageCount}쪽`,
        value: s.range,
        "aria-label": `${s.name} 쪽 범위`,
      });
      input.addEventListener("input", () => {
        s.range = input.value;
        updateStartLabel();
      });
      li.append(h("label", { class: "range-label", for: id, text: `PDF ${s.pageCount}쪽 · 쪽 범위` }), input);
    } else {
      li.append(h("span", { class: "hint", text: "이미지 1쪽" }));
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
  });
  const start = h("button", { type: "button", class: "primary", id: "btn-start", onclick: startStaged });
  box.append(ul, h("div", { class: "actions" }, start, h("span", { class: "hint", id: "start-note" })));
  updateStartLabel();
}

/** 쪽 범위를 풀어 읽을 쪽 수를 센다. 출력: { pages, error } */
function stagedPages() {
  let pages = 0;
  for (const s of state.staged) {
    if (s.kind !== "pdf") {
      pages += 1;
      continue;
    }
    try {
      pages += parseRange(s.range, s.pageCount).length;
    } catch (e) {
      return { pages, error: `${s.name}: ${e.message}` };
    }
  }
  return { pages, error: "" };
}

function updateStartLabel() {
  const btn = $("btn-start");
  if (!btn) return;
  const { pages, error } = stagedPages();
  btn.textContent = `읽기 시작 (${pages}쪽)`;
  btn.disabled = !!error || pages === 0 || state.running;
  const note = $("start-note");
  if (error) {
    note.textContent = error;
    note.classList.add("error");
  } else {
    note.classList.remove("error");
    note.textContent =
      state.mode === "llm" ? `${pages}쪽을 LLM 회사에 차례로 보냅니다 — 쪽마다 요금이 듭니다.` : "쪽마다 차례로 읽습니다. 도중에 멈출 수 있습니다.";
  }
}

/** 올린 파일을 쪽으로 풀어 줄에 넣고 읽기 시작. */
async function startStaged() {
  const { error } = stagedPages();
  if (error) return;
  if (state.mode === "engine" && (!state.ready || !state.worker)) {
    setRunStatus("엔진이 아직 준비되지 않았습니다. ② 단계를 먼저 마쳐 주세요.", true);
    return;
  }
  let order = state.queue.length ? Math.max(...state.queue.map((q) => q.order)) + 1 : 0;
  for (const s of state.staged) {
    const pages = s.kind === "pdf" ? parseRange(s.range, s.pageCount) : [null];
    for (const page of pages) {
      state.queue.push({
        id: `p${Date.now().toString(36)}-${nextId++}`,
        order: order++,
        file: s.file,
        fileKey: s.key,
        kind: s.kind,
        name: s.name,
        page,
        pageCount: s.kind === "pdf" ? s.pageCount : null,
        status: "pending",
        text: "",
        lines: [],
        source: "",
        meta: "",
        error: "",
        thumb: "",
      });
    }
  }
  state.staged = [];
  renderStaged();
  await persistAll();
  renderList();
  showSteps({ model: !$("step-model").hidden, file: true });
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
  if (!it.file) throw new Error("원본 파일이 이 창에 없습니다(새로 고친 뒤에는 파일을 다시 올려야 다시 읽을 수 있습니다).");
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
    bmp = await createImageBitmap(it.file, { colorSpaceConversion: "none" });
  } catch {
    throw new Error("이미지를 풀지 못했습니다. 파일이 손상되었거나 이 브라우저가 모르는 방식으로 저장된 것 같습니다.");
  }
  try {
    if (bmp.width * bmp.height > MAX_PIXELS) throw new Error(tooBigMessage(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = bmp.width;
    canvas.height = bmp.height;
    canvas.getContext("2d", { willReadFrequently: true }).drawImage(bmp, 0, 0);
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
  if (!state.ready || !state.worker) return Promise.reject(new Error("엔진이 준비되지 않았습니다. ② 단계를 먼저 마쳐 주세요."));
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
async function readItem(it, onProgress) {
  const canvas = await pageCanvas(it);
  try {
    if (!it.thumb) it.thumb = makeThumb(canvas);
    return state.mode === "llm" ? await llmRead(canvas) : await engineRead(canvas, onProgress);
  } finally {
    releaseCanvas(canvas);
  }
}

function applyResult(it, r) {
  it.status = "done";
  it.lines = r.lines;
  it.text = r.lines.map((l) => l.text).join("\n");
  it.source = r.source;
  it.meta = `${r.meta} · ${r.lines.length}줄${r.note ? ` · ${r.note}` : ""}`;
  it.error = "";
}

/** 줄에 남은 쪽(대기)을 차례로 읽는다. */
async function runPending(only = null) {
  if (state.running) return;
  const todo = only ? [only] : state.queue.filter((q) => q.status === "pending");
  if (!todo.length) return;
  state.running = true;
  state.stopReq = false;
  state.durations = [];
  const total = todo.length;
  let n = 0;
  const bar = $("run-progress");
  bar.hidden = false;
  bar.max = total;
  bar.value = 0;
  $("btn-stop").hidden = false;
  $("btn-stop").disabled = false;
  updateStartLabel();
  syncLlmRun();
  const progressText = (extra = "") => {
    const eta = etaText(state.durations, total - n);
    return `${n} / ${total}쪽 읽음${eta ? ` · 남은 시간 ${eta}` : ""}${extra ? ` · ${extra}` : ""}`;
  };
  setRunStatus(progressText());
  const res = await runQueue(todo, (it) => readItem(it, (m) => {
    if (m.stage === "read") setRunStatus(progressText(`${pageLabel(it)} — 글자 ${m.done}/${m.total}줄`));
  }), {
    shouldStop: () => state.stopReq,
    onStart: (it) => {
      if (it.status === "failed") it.error = "";
      it.status = "running";
      renderList();
      setRunStatus(progressText(`${pageLabel(it)} 읽는 중`));
    },
    onDone: (it, r, ms) => {
      applyResult(it, r);
      state.durations.push(ms);
      n++;
      bar.value = n;
      persistOne(it);
      renderList();
      if (!state.sel || state.sel === it.id) selectItem(it.id, false);
      setRunStatus(progressText());
    },
    onFail: (it, e) => {
      it.status = "failed";
      it.error = e && e.message ? e.message : String(e);
      n++;
      bar.value = n;
      persistOne(it);
      renderList();
      if (state.sel === it.id) selectItem(it.id, false);
    },
  });
  state.running = false;
  bar.hidden = true;
  $("btn-stop").hidden = true;
  for (const q of state.queue) if (q.status === "running") q.status = "pending";
  renderList();
  updateStartLabel();
  syncLlmRun();
  const failed = state.queue.filter((q) => q.status === "failed").length;
  const left = state.queue.filter((q) => q.status === "pending").length;
  const parts = [`${res.done}쪽을 읽었습니다.`];
  if (failed) parts.push(`읽지 못한 쪽 ${failed}개 — 목록에서 「다시」를 누르세요.`);
  if (res.stopped) parts.push(`멈췄습니다. 남은 ${left}쪽은 「이어 읽기」로 계속합니다.`);
  setRunStatus(parts.join(" "), failed > 0 && res.done === 0);
}

// ── ④ 결과(쪽 목록) ─────────────────────────────────────────────

const STATUS_TEXT = { pending: "대기", running: "읽는 중", done: "완료", failed: "실패" };

function selectedItem() {
  return state.queue.find((q) => q.id === state.sel) || null;
}

// 쪽 목록 칸: id → { key, li }. 쪽마다 바뀐 칸만 새로 만든다.
// 왜: 쪽 하나 끝날 때마다 목록 전체(수백 개 + 작은 그림)를 다시 만들면 쪽이 늘수록 한 쪽에 드는 시간이
// 늘어난다(200쪽 실측에서 쪽당 2.4초 → 7초대). 칸의 모양을 정하는 값(key)이 같으면 그대로 둔다.
const listEls = new Map();

function listItemKey(it) {
  return [it.status, it.id === state.sel, !!it.thumb, state.running, !!it.file].join("|");
}

function buildListItem(it) {
  const pick = h(
    "button",
    {
      type: "button",
      class: "page-pick",
      "aria-current": it.id === state.sel ? "true" : null,
      onclick: () => selectItem(it.id, true),
    },
    it.thumb ? h("img", { src: it.thumb, alt: "", class: "thumb" }) : h("span", { class: "thumb thumb-empty", "aria-hidden": "true" }),
    h("span", { class: "page-label", text: pageLabel(it) }),
    h("span", { class: `page-status st-${it.status}`, text: STATUS_TEXT[it.status] || it.status }),
  );
  const li = h("li", { class: `page-item${it.id === state.sel ? " sel" : ""}` }, pick);
  if (it.status === "failed") {
    li.append(
      h("button", {
        type: "button",
        class: "ghost small retry",
        text: "다시",
        "aria-label": `${pageLabel(it)} 다시 읽기`,
        disabled: state.running || !it.file,
        title: it.file ? null : "원본 파일을 다시 올려야 합니다",
        onclick: () => {
          it.status = "pending";
          it.error = "";
          runPending(it);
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
  $("list-summary").textContent =
    `${state.queue.length}쪽 · 완료 ${counts.done}` +
    (counts.failed ? ` · 실패 ${counts.failed}` : "") +
    (counts.pending ? ` · 대기 ${counts.pending}` : "");
  const resume = $("btn-resume");
  resume.hidden = !(counts.pending && !state.running && state.queue.some((q) => q.status === "pending" && q.file));
  const anyDone = counts.done > 0;
  for (const id of ["btn-copy-all", "btn-save-all", "btn-zip"]) $(id).disabled = !anyDone;
  $("btn-reset").disabled = state.running;
  $("step-result").hidden = state.queue.length === 0;
}

/** 쪽 하나를 고른다 — 글과 줄 상자를 보이고, 원본 파일이 있으면 그 쪽 이미지를 다시 그린다. */
async function selectItem(id, scrollIntoView) {
  const it = state.queue.find((q) => q.id === id);
  if (!it) return;
  const changed = state.sel !== id;
  state.sel = id;
  state.lines = it.lines || [];
  state.hot = -1;
  if (changed) renderList();
  $("result-meta").textContent = `${pageLabel(it)} · ${it.status === "done" ? it.meta : it.status === "failed" ? `읽지 못함: ${it.error}` : STATUS_TEXT[it.status]}`;
  const ta = $("result-text");
  if (document.activeElement !== ta || changed) ta.value = it.text || "";
  ta.disabled = it.status !== "done";
  $("result-hint").textContent =
    it.source === "llm"
      ? "LLM 판독은 줄 위치를 알려 주지 않아 상자가 없습니다. [?]는 모델이 확신하지 못한 글자, □는 읽지 못한 자리입니다."
      : it.file
        ? "줄을 누르면 왼쪽에 그 줄의 상자가 보입니다. 글은 고칠 수 있고, 고친 것이 저장에 들어갑니다."
        : "글은 고칠 수 있고, 고친 것이 저장에 들어갑니다.";
  $("btn-llm").hidden = !(it.status === "done" && it.source === "engine");
  syncLlmRun();
  if (!changed && state.pageImage) {
    drawPage();
    return;
  }
  // 앞 쪽의 큰 이미지는 버리고 이 쪽을 새로 그린다
  if (state.pageImage) releaseCanvas(state.pageImage.canvas);
  state.pageImage = null;
  const note = $("image-note");
  if (!it.file) {
    clearCanvas();
    note.hidden = false;
    note.textContent = "이미지는 저장하지 않습니다 — 새로 고친 뒤에는 글만 남습니다. 파일을 다시 올리면 이미지와 함께 볼 수 있습니다.";
  } else {
    note.hidden = true;
    const my = ++selectToken;
    try {
      const canvas = await pageCanvas(it);
      if (my !== selectToken) {
        releaseCanvas(canvas);
        return;
      }
      state.pageImage = { canvas, width: canvas.width, height: canvas.height };
      drawPage();
    } catch (e) {
      clearCanvas();
      note.hidden = false;
      note.textContent = e && e.message ? e.message : String(e);
    }
  }
  if (scrollIntoView) reveal("step-result");
}
let selectToken = 0;

/** 이미지가 없을 때 — canvas를 감춘다(1×1 canvas가 폭 100%로 늘어나 빈 정사각형이 되지 않게). */
function clearCanvas() {
  const c = $("page-canvas");
  c.width = 1;
  c.height = 1;
  c.hidden = true;
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function drawPage() {
  const img = state.pageImage;
  if (!img) return;
  const c = $("page-canvas");
  c.hidden = false;
  // 화면용은 긴 변 2400px까지만(원본이 아주 커도 화면 메모리를 아낀다)
  const s = Math.min(1, 2400 / Math.max(img.width, img.height));
  c.width = Math.round(img.width * s);
  c.height = Math.round(img.height * s);
  state.viewScale = s;
  const ctx = c.getContext("2d");
  ctx.drawImage(img.canvas, 0, 0, c.width, c.height);
  // 선 굵기는 《화면에 보이는 픽셀》로 맞춘다 — canvas는 CSS로 줄여 보이므로 그 비율로 나눈다.
  const k = c.clientWidth ? c.clientWidth / c.width : 1;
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
}

function highlight(i, scroll) {
  if (i === state.hot) return;
  state.hot = i;
  drawPage();
  if (scroll && i >= 0 && state.lines[i] && state.lines[i].bbox && state.pageImage) {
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

let editTimer = 0;
function onEdit() {
  const it = selectedItem();
  if (!it || it.status !== "done") return;
  it.text = $("result-text").value;
  clearTimeout(editTimer);
  editTimer = setTimeout(() => persistOne(it), 400);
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

function bundleBase() {
  // 이름은 다 읽은 첫 쪽의 파일에서 딴다(실패한 파일 이름이 묶음 이름이 되지 않게)
  const first = state.queue.find((q) => q.status === "done") || state.queue[0];
  if (!first) return "result";
  const names = new Set(state.queue.map((q) => q.name));
  const stem = first.name.split(/[\\/]/).pop().replace(/\.[^.]+$/, "") || "result";
  return names.size === 1 ? stem : `${stem}_외${names.size - 1}`;
}

function saveAllText() {
  download(`${bundleBase()}.txt`, new Blob([joinAll(state.queue)], { type: "text/plain;charset=utf-8" }));
}

function saveZip() {
  const done = state.queue.filter((q) => q.status === "done");
  const names = txtNames(done);
  const zip = makeZip(done.map((q, i) => ({ name: names[i], text: q.text })));
  download(`${bundleBase()}.zip`, new Blob([zip], { type: "application/zip" }));
}

function saveOne() {
  const it = selectedItem();
  if (!it) return;
  const [name] = txtNames([it]);
  download(name, new Blob([$("result-text").value], { type: "text/plain;charset=utf-8" }));
}

async function resetAll() {
  if (state.running) return;
  if (!window.confirm(`읽은 ${state.queue.length}쪽의 결과를 모두 지울까요? 저장하지 않은 결과는 되살릴 수 없습니다.`)) return;
  state.queue = [];
  state.sel = null;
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
  selectItem(state.queue[0].id, false);
  setRunStatus(`앞서 읽은 ${rows.length}쪽을 불러왔습니다. 새로 읽으려면 「다시 시작」을 누르세요.`);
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
  $("btn-stop").addEventListener("click", () => {
    state.stopReq = true;
    $("btn-stop").disabled = true;
    setRunStatus("이 쪽까지 읽고 멈춥니다…");
  });
  $("btn-resume").addEventListener("click", () => runPending());
  const ta = $("result-text");
  const follow = () => highlight(caretLine(), true);
  ta.addEventListener("click", follow);
  ta.addEventListener("keyup", follow);
  ta.addEventListener("input", onEdit);
  $("page-canvas").addEventListener("click", onCanvasClick);
  $("btn-copy").addEventListener("click", () => copyToClipboard($("result-text").value, $("btn-copy"), "이 쪽 복사"));
  $("btn-save").addEventListener("click", saveOne);
  $("btn-copy-all").addEventListener("click", () => copyToClipboard(joinAll(state.queue), $("btn-copy-all"), "전체 복사"));
  $("btn-save-all").addEventListener("click", saveAllText);
  $("btn-zip").addEventListener("click", saveZip);
  $("btn-reset").addEventListener("click", resetAll);
  $("btn-llm").addEventListener("click", async () => {
    const d = (state.kind && LLM_DEFAULTS[state.kind.id]) || { direction: "horizontal_ltr", language: "mixed" };
    await enterLlm(d);
    setRunStatus("② 단계에서 연결과 키를 정한 뒤 「고른 쪽을 LLM으로 다시 읽기」를 누르세요.");
  });
  $("llm-run").addEventListener("click", () => {
    const it = selectedItem();
    if (!it || !it.file) return;
    it.status = "pending";
    runPending(it);
  });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawPage);
  // 상자 선 굵기는 화면 폭에 맞춰 정하므로 창 크기가 바뀌면 다시 그린다
  let resizeTimer = 0;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(drawPage, 150);
  });
  restore();
}

wire();

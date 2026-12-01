/**
 * 계산 Worker — 모델을 열고 쪽을 읽는다. 화면 스레드가 멈추지 않도록 모든 계산을 여기서 한다.
 *
 * 주고받는 말(postMessage):
 *   → { type: "init", engine: "ndlocr"|"koten"|"hangul", ep: "auto"|"webgpu"|"wasm", threads?: 수 }
 *   ← { type: "ready", ep: "webgpu+wasm"|"webgpu"|"wasm", threads, gpuNote(WebGPU를 못 쓴 까닭|null), loadMs }
 *   → { type: "run", id, image: { width, height, data(RGB ArrayBuffer) } }
 *   ← { type: "progress", id, stage: "detect"|"read", done, total }
 *   ← { type: "result", id, lines: [{text, conf(글자별 확신도), bbox}], timings: { detectMs, readMs, totalMs } }
 *   ← { type: "error", id?, message }
 *
 * 실행기: onnxruntime-web(같은 사이트의 vendor/에서 읽는다 — CDN을 부르지 않는다).
 * WebGPU가 있으면 쓰고, 없거나 모델을 못 열면 wasm(가능하면 다중 스레드)로 내려간다.
 */

import * as ort from "../vendor/onnxruntime-web/1.31.1/ort.webgpu.min.mjs";
import { ENGINES } from "./models.js";
import { getBytes } from "./model-store.js";
import {
  decodeArgmaxConf,
  deimPostprocess,
  deimPreprocess,
  kotenPage,
  ndlocrPage,
  parseqKotenPreprocess,
  parseqNdlPreprocess,
  rtmdetPostprocess,
  rtmdetPreprocess,
} from "./engine/pipeline.js";
import { paddlePage } from "./engine/paddle.js";
import { addCharBoxes } from "./engine/charbox.js";

ort.env.wasm.wasmPaths = new URL("../vendor/onnxruntime-web/1.31.1/", import.meta.url).href;
ort.env.wasm.proxy = false; // 이미 Worker 안이다
// 《어떤 노드는 CPU에 배정했다》 같은 성능 안내가 콘솔 오류처럼 찍힌다 — 사용자에게 뜻이 없어 끈다.
ort.env.logLevel = "error";

let state = null; // { engine, sessions: {key: session}, inputs, charlist, eps: {key: "webgpu"|"wasm"} }

/** WebGPU를 쓸 수 있는가. 못 쓰면 그 까닭(화면에 보일 말)을 돌려준다. */
async function probeWebGpu() {
  try {
    if (!("gpu" in navigator)) return { ok: false, reason: "이 브라우저는 WebGPU를 지원하지 않습니다" };
    const adapter = await navigator.gpu.requestAdapter();
    if (!adapter) return { ok: false, reason: "그래픽 카드 가속(WebGPU)을 켤 수 없습니다" };
    return { ok: true };
  } catch {
    return { ok: false, reason: "그래픽 카드 가속(WebGPU)을 켤 수 없습니다" };
  }
}

let graphOptOverride = null; // 검증용(bench)만 쓴다 — 화면은 보내지 않는다

async function openSession(bytes, engine, ep) {
  return ort.InferenceSession.create(new Uint8Array(bytes), {
    executionProviders: ep === "webgpu" ? ["webgpu"] : ["wasm"],
    graphOptimizationLevel: graphOptOverride || engine.graphOptimization,
    logSeverityLevel: 3, // 오류만(노드 배정 안내 같은 경고는 콘솔 오류처럼 찍혀 혼란만 준다)
  });
}

/** 메모리가 모자라 난 오류인가(브라우저마다 문구가 다르다). */
function isMemoryError(e) {
  const s = String((e && e.message) || e);
  return /out of memory|allocation failed|Array buffer allocation|memory access out of bounds|Aborted\(\)|OOM|could not allocate/i.test(
    s,
  );
}

const MEMORY_MESSAGE =
  "메모리가 부족해 계산을 마치지 못했습니다. 다른 탭·프로그램을 닫고 이 페이지를 새로 고친 뒤 다시 해 보세요. " +
  "그래도 안 되면 더 작은 이미지(긴 변 4000px 안팎)로 해 보세요.";

/**
 * 모델을 연다.
 * 실행기 고르기(ep):
 *   auto   — WebGPU가 있으면 **탐지기만** WebGPU, 행 인식기는 wasm(CPU 다중 스레드).
 *            인식기는 행마다 작은 계산을 여러 번 하는데, WebGPU는 한 번 부를 때마다 드는 비용이 커서
 *            오히려 느렸다(이 PC 실측: 쪽당 인식 8~30초 vs wasm 4~16초). 탐지기는 큰 계산 한 번이라
 *            WebGPU가 2~4배 빨랐다. 그래서 나눠 쓴다.
 *   webgpu — 모두 WebGPU(검증용), wasm — 모두 CPU.
 * WebGPU로 열다 실패하면 그 모델은 wasm으로 연다(까닭을 화면에 알린다).
 */
async function init({ engine: engineId, ep = "auto", threads, graphOpt }) {
  graphOptOverride = graphOpt || null;
  const t0 = performance.now();
  const engine = ENGINES[engineId];
  if (!engine) throw new Error(`모르는 엔진입니다: ${engineId}`);
  // 스레드: 교차 출처 격리(COOP/COEP)가 있어야 여러 스레드를 쓴다. 없으면 1.
  const maxThreads = self.crossOriginIsolated ? navigator.hardwareConcurrency || 4 : 1;
  if (threads) ort.env.wasm.numThreads = Math.min(threads, maxThreads);
  else if (!self.crossOriginIsolated) ort.env.wasm.numThreads = 1;
  let gpuNote = null;
  let gpu = false;
  if (ep !== "wasm") {
    const probe = await probeWebGpu();
    gpu = probe.ok;
    if (!probe.ok) gpuNote = probe.reason;
  }
  const charsetResp = await fetch(new URL(`../${engine.charset}`, import.meta.url));
  if (!charsetResp.ok) throw new Error("글자표 파일을 읽지 못했습니다. 페이지를 새로 고쳐 보세요.");
  // NDL 둘은 문자열 하나(charset_train), PaddleOCR은 글자 목록(character_dict — 낱자가 아닌 항목이 있을 수 있다)
  const cs = await charsetResp.json();
  const charlist = cs.character_dict ? cs.character_dict.slice() : Array.from(cs.charset_train);
  const sessions = {};
  const inputs = {};
  const eps = {};
  for (const f of engine.files) {
    const bytes = await getBytes(engine, f);
    if (!bytes) throw new Error("받아 둔 모델이 없습니다. ② 모델 받기를 다시 해 주세요.");
    let want = "wasm";
    if (gpu && (ep === "webgpu" || f.key === "det")) want = "webgpu";
    try {
      sessions[f.key] = await openSession(bytes, engine, want);
      eps[f.key] = want;
    } catch (e) {
      if (isMemoryError(e)) throw new Error(MEMORY_MESSAGE);
      if (want !== "webgpu") throw e;
      gpuNote = "그래픽 카드에서 모델을 열지 못했습니다";
      sessions[f.key] = await openSession(bytes, engine, "wasm");
      eps[f.key] = "wasm";
    }
    inputs[f.key] = f.input;
  }
  state = { engine, sessions, inputs, charlist, eps };
  const kinds = new Set(Object.values(eps));
  return {
    ep: kinds.size === 2 ? "webgpu+wasm" : [...kinds][0],
    threads: kinds.has("wasm") ? ort.env.wasm.numThreads : null,
    gpuNote,
    isolated: self.crossOriginIsolated,
    loadMs: Math.round(performance.now() - t0),
  };
}

/** 세션 출력에서 이름 순서대로 평평한 배열을 꺼낸다(정수 출력은 BigInt → Number). */
function flat(t) {
  const d = t.data;
  if (d instanceof BigInt64Array || d instanceof BigUint64Array) return Array.from(d, Number);
  return d;
}

function runners(id) {
  const { engine, sessions, inputs, charlist } = state;
  if (engine.id === "hangul") {
    // PaddleOCR: 입력 크기가 쪽·줄마다 다르다(검출은 32의 배수, 인식은 높이 48·너비 가변)
    return {
      async detect({ data, width, height }) {
        const s = sessions.det;
        const out = await s.run({ [s.inputNames[0]]: new ort.Tensor("float32", data, [1, 3, height, width]) });
        const y = out[s.outputNames[0]]; // [1, 1, H, W] 확률 지도
        return { data: y.data, width: y.dims[3], height: y.dims[2] };
      },
      async read({ data, width, height, n = 1 }) {
        // 묶음 n줄을 한 번에(PaddleX와 같은 6줄 묶음 — engine/paddle.js paddleRecBatches)
        const s = sessions.rec;
        const out = await s.run({ [s.inputNames[0]]: new ort.Tensor("float32", data, [n, 3, height, width]) });
        const y = out[s.outputNames[0]]; // [n, T, C] — 모델이 softmax까지 한다
        return { data: y.data, T: y.dims[1], C: y.dims[2] };
      },
    };
  }
  if (engine.id === "ndlocr") {
    return {
      async detect(img) {
        const s = sessions.det;
        const size = inputs.det.width;
        const { tensor, maxWh } = deimPreprocess(img, size);
        const feeds = {
          [s.inputNames[0]]: new ort.Tensor("float32", tensor, [1, 3, size, size]),
          [s.inputNames[1]]: new ort.Tensor("int64", BigInt64Array.from([BigInt(size), BigInt(size)]), [1, 2]),
        };
        const out = await s.run(feeds);
        const o = s.outputNames.map((n) => out[n]);
        // 출력 순서: labels, boxes, scores, char_count (원본 deim.py postprocess의 len==4 갈래)
        return deimPostprocess(
          { labels: flat(o[0]), boxes: flat(o[1]), scores: flat(o[2]), charCounts: o[3] ? flat(o[3]) : null },
          maxWh,
          size,
          0.25,
        );
      },
      async read(key, crop) {
        const s = sessions[key];
        const { width, height } = inputs[key];
        const t = parseqNdlPreprocess(crop, width, height);
        const out = await s.run({ [s.inputNames[0]]: new ort.Tensor("float32", t, [1, 3, height, width]) });
        const y = out[s.outputNames[0]];
        return decodeArgmaxConf(y.data, y.dims[1], y.dims[2], charlist);
      },
    };
  }
  return {
    async detect(img) {
      const s = sessions.det;
      const size = inputs.det.width;
      const { tensor, maxWh } = rtmdetPreprocess(img, size);
      const out = await s.run({ [s.inputNames[0]]: new ort.Tensor("float32", tensor, [1, 3, size, size]) });
      const o = s.outputNames.map((n) => out[n]);
      return rtmdetPostprocess(flat(o[0]), flat(o[1]), maxWh, size, 0.3);
    },
    async read(crop) {
      const s = sessions.rec;
      const { width, height } = inputs.rec;
      const t = parseqKotenPreprocess(crop, width, height);
      const out = await s.run({ [s.inputNames[0]]: new ort.Tensor("float32", t, [1, 3, height, width]) });
      const y = out[s.outputNames[0]];
      return decodeArgmaxConf(y.data, y.dims[1], y.dims[2], charlist);
    },
  };
}

async function runPage({ id, image }) {
  if (!state) throw new Error("엔진이 아직 준비되지 않았습니다.");
  const img = { width: image.width, height: image.height, data: new Uint8Array(image.data) };
  const t0 = performance.now();
  const base = runners(id);
  let tDet = 0;
  const run = {
    ...base,
    async detect(im) {
      self.postMessage({ type: "progress", id, stage: "detect", done: 0, total: 1 });
      const a = performance.now();
      const r = await base.detect(im);
      tDet = performance.now() - a;
      return r;
    },
  };
  const onProgress = (done, total) => self.postMessage({ type: "progress", id, stage: "read", done, total });
  let lines;
  if (state.engine.id === "hangul") {
    const found = await paddlePage(
      img,
      run,
      state.charlist,
      (p) => p.stage === "read" && onProgress(p.done, p.total),
      { ...state.engine.det },
    );
    // 줄 상자(축에 나란한 bbox)·글·확신도. 네 꼭짓점(box)도 둔다 — 기울어진 줄을 내보낼 때 쓴다.
    lines = found.map((l) => ({ text: l.text, conf: l.conf, ctc: l.ctc, bbox: l.bbox, box: l.box, score: l.score }));
  } else if (state.engine.id === "ndlocr") lines = await ndlocrPage(img, run, onProgress);
  else lines = await kotenPage(img, run, onProgress);
  // 글자 상자(cb)와 그 방법(cbm): CTC 자리 > 먹 분포 > 균등 분할 — 그림이 여기 있을 때 한 번 정한다
  lines = addCharBoxes(lines, img);
  const total = performance.now() - t0;
  return {
    lines,
    timings: { detectMs: Math.round(tDet), readMs: Math.round(total - tDet), totalMs: Math.round(total) },
  };
}

self.onmessage = async (ev) => {
  const msg = ev.data;
  try {
    if (msg.type === "init") {
      const info = await init(msg);
      self.postMessage({ type: "ready", ...info });
    } else if (msg.type === "run") {
      const r = await runPage(msg);
      self.postMessage({ type: "result", id: msg.id, ...r });
    }
  } catch (e) {
    const message = isMemoryError(e) ? MEMORY_MESSAGE : e && e.message ? e.message : String(e);
    self.postMessage({ type: "error", id: msg.id, message });
  }
};

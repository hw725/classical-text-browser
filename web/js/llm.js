/**
 * LLM 판독 — 사용자가 넣은 API 키로, 이 브라우저에서 그 회사 API에 바로 보낸다.
 *
 * 왜 이렇게 하는가:
 *   - 웹 판에는 서버가 없다. 키와 이미지는 이 사이트를 거치지 않고 브라우저 → 그 회사로만 간다.
 *   - 연결 목록·키 칸·기본 모델은 공유 정의 `data/llm-providers.json`(D-157, 정본은 로컬 앱의
 *     src/llm/providers.json)에서 `web: true`인 것만 쓴다. 웹 판은 그 파일을 고치지 않는다.
 *   - 판독 지시문은 로컬 앱의 이미지 판독 프롬프트(src/ocr/ocr_prompt.py)를 옮긴
 *     `data/ocr-prompt.json`을 쓴다. 같은 모델이면 로컬 앱과 같은 지시를 받는다.
 *
 * 이 파일의 함수는 DOM을 만지지 않는다(키 저장의 localStorage만 예외) — node 시험에서 그대로 돈다.
 */

// ── 브라우저에서 바로 부를 수 있는가 ─────────────────────────────────
//
// "confirmed" = 브라우저 직접 호출이 통과함을 확인했다. "unverified" = 확인하지 않았다(고를 수는 있고,
// 막히면 CORS 안내가 뜬다). "blocked" = 막힌다(목록에 회색, 고를 수 없음).
//
// 2026-11-29 실측(키 없이 OPTIONS 사전 요청만, Origin https://example.netlify.app):
//   openai     POST /v1/chat/completions → 200, ACAO=요청 출처, 허용 머리 authorization·content-type
//              GET  /v1/models           → 200, ACAO=*
//   gemini     POST …:generateContent    → 200, ACAO=요청 출처, 허용 머리 content-type·x-goog-api-key
//   openrouter POST /chat/completions    → 204, ACAO=*
//   anthropic  POST /v1/messages         → 200, ACAO=*(허용 머리에 anthropic-dangerous-direct-browser-access 포함)
// 사전 요청 통과는 본 요청의 성공을 보장하지 않는다(키·한도·모델 이름·회사 쪽 정책) — 처음 부를 때의
// 오류 안내(describeError)는 그대로 둔다. Gemini 키는 주소 쿼리(?key=)가 아니라 x-goog-api-key 머리로
// 보낸다 — 키가 주소·방문 기록·서버 기록에 남지 않게.
const PREFLIGHT_SOURCE = "사전 요청(OPTIONS) 실측 2026-11-29";
export const BROWSER_ACCESS = {
  anthropic: {
    status: "confirmed",
    note: "브라우저에서 바로 부를 수 있습니다(요청 머리 anthropic-dangerous-direct-browser-access — 공식 문서에 있는 방법).",
    // 근거: platform.claude.com/docs/en/manage-claude/authentication + 위 실측
    source: `Anthropic 공식 문서 「Authentication」 · ${PREFLIGHT_SOURCE}`,
  },
  openai: {
    status: "confirmed",
    note: "브라우저에서 바로 부를 수 있습니다.",
    source: PREFLIGHT_SOURCE,
  },
  gemini: {
    status: "confirmed",
    note: "브라우저에서 바로 부를 수 있습니다. Google은 제한을 걸지 않은 키를 거부할 수 있습니다 — 키에 「API 제한」을 걸어 주세요.",
    source: PREFLIGHT_SOURCE,
  },
  openrouter: {
    status: "confirmed",
    note: "브라우저에서 바로 부를 수 있습니다. 모델은 vendor/model 꼴로 적습니다.",
    source: PREFLIGHT_SOURCE,
  },
};

/** 공유 정의에서 웹 판이 쓸 연결만 고른다. 입력: providers.json 내용. 출력: [{...정의, access}] */
export function webProviders(doc) {
  return (doc && Array.isArray(doc.providers) ? doc.providers : [])
    .filter((p) => p.web === true && p.api_base)
    .map((p) => ({
      ...p,
      access: BROWSER_ACCESS[p.id] || {
        status: "unverified",
        note: "브라우저에서 바로 부를 수 있는지 확인하지 않은 연결입니다.",
        source: null,
      },
    }));
}

// ── 판독 지시문 ──────────────────────────────────────────────────

/**
 * 사용자 프롬프트를 만든다 — 로컬 앱 build_user_prompt(방향, 언어)의 기본형(문헌·영역 조각 없음)과 같다.
 * 입력: prompt(ocr-prompt.json), direction(vertical_rtl 등), language(classical_chinese 등).
 */
export function buildUserPrompt(prompt, direction, language) {
  const dir = prompt.directions[direction] ?? direction;
  const lang = prompt.languages[language] ?? language;
  return [prompt.user_head, `서사 방향: ${dir}\n언어: ${lang}`, prompt.user_tail].join("\n\n");
}

// ── 요청 만들기 ──────────────────────────────────────────────────

const MAX_TOKENS = 8192;

// Anthropic API 판(anthropic-version 머리). 공식 SDK(2.14.0)가 보내는 판과 맞춘다(2026-11-30, D-161).
// 근거: platform.claude.com/docs/en/api/versioning — 2026-10-21에서 Messages가 바뀐 것은 셋뿐이다
// (assistant 메시지의 document 블록 400, user text의 citations 400, temperature·top_p·top_k 제거 400).
// 웹 판은 셋 다 보내지 않고 응답 모양은 그대로다. 사고 끄기 필드(thinking.between_tools·output_config.effort)는
// 문서가 현행 판 기준으로 적고 있어 옛 판(2023-06-01)에서 받아들여지는지 확인할 길이 없었다.
const ANTHROPIC_VERSION = "2026-10-21";

/**
 * Gemini 사고를 끄는 설정(REST generationConfig.thinkingConfig). 로컬 앱
 * `gemini_provider._build_thinking_config(think=False)`(D-159)와 같은 규칙 — 시험이 둘을 대조한다.
 * 웹 판은 판독·번역에 사고를 쓰지 않는다(D-074). 끄지 않으면 사고 토큰이 maxOutputTokens를 먹어 JSON 답이 잘린다.
 *   - 3 세대 이후: 단계(thinkingLevel)로 정한다. 끌 수 없는 모델이 있어 최저 단계 — minimal은 3.8 이전 Flash만,
 *     그 밖(4 세대·3.8·Pro)은 low
 *   - 2.5 이하: thinkingBudget 0. 단 Pro는 0을 거부해 아무것도 보내지 않는다(null)
 * 입력: 모델 이름(`models/` 앞머리 허용). 출력: { thinkingLevel } | { thinkingBudget } | null
 */
export function geminiThinkingConfig(model) {
  const name = String(model || "").toLowerCase().replace(/^models\//, "");
  const pro = name.includes("pro");
  const m = /^gemini-(\d+)(?:\.(\d+))?/.exec(name);
  const gen = m ? [Number(m[1]), Number(m[2] || 0)] : null;
  const atLeast = (a, b) => gen && (gen[0] > a || (gen[0] === a && gen[1] >= b));
  if (atLeast(3, 0)) return { thinkingLevel: !atLeast(3, 8) && !pro ? "minimal" : "low" };
  if (pro) return null;
  return { thinkingBudget: 0 };
}

/**
 * Anthropic 사고를 끄는 요청 필드. 현행 모델은 thinking 필드가 없으면 adaptive 사고가 켜지고(기본 effort high),
 * 사고 토큰이 max_tokens·요금에 들어가 판독 글이 잘릴 수 있다. 끄는 방법이 모델마다 다르다(공식 문서 thinking
 * 「Configuring thinking」 표, 2026-11-30 확인 — 실호출로 재지 않았다):
 *   - Sonnet 5.5: {type:"between_tools"} — disabled는 400
 *   - Haiku 5.5·Opus 5·Sonnet 5·Opus 4.8/4.7/4.6/4.5·Sonnet 4.6/4.5·Haiku 4.5: {type:"disabled"}
 *   - Opus 5.5·Fable·Mythos: 끌 수 없다(둘 다 400) → output_config.effort "low"로 줄인다
 *   - 모르는 이름: 아무것도 보내지 않는다(틀린 필드는 400이 된다)
 * 표의 정본은 로컬 앱의 `src/llm/anthropic_thinking_off.json`(D-160)이다. 웹 판은 정적 배포라 그 파일을
 * 읽지 못해 이름 목록을 여기 옮겨 두고, `tests/test_web_static.py::test_web_anthropic_thinking_off_matches_local_table`이
 * 표의 이름 전부로 두 쪽이 같은지 본다(D-161). 이름은 앞뒤 공백·대소문자·날짜 꼬리(-20251001)를 정리한 뒤
 * **정확히** 맞춘다 — 접두어나 세대 규칙으로 맞추면 claude-sonnet-5가 sonnet-5-5를 잡거나, 표에 없는
 * 새 판(fable-6 등)에 값을 보내 400이 난다.
 * 입력: 모델 이름(날짜 꼬리 허용). 출력: 요청 본문에 섞을 새 객체({} 가능)
 */
const ANTHROPIC_THINKING_OFF = {
  between_tools: ["claude-sonnet-5-5"],
  disabled: [
    "claude-haiku-5-5", "claude-opus-5", "claude-sonnet-5", "claude-opus-4-8", "claude-opus-4-7",
    "claude-opus-4-6", "claude-sonnet-4-6", "claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5",
  ],
  effort_low: [
    "claude-opus-5-6", "claude-sonnet-5-6",
    "claude-opus-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-fable-5",
    "claude-mythos-5-2", "claude-mythos-5-1", "claude-mythos-5", "claude-mythos-preview",
  ],
};
export function anthropicThinkingOff(model) {
  const name = String(model || "").trim().toLowerCase().replace(/-\d{8}$/, "");
  const has = (k) => ANTHROPIC_THINKING_OFF[k].includes(name);
  if (has("between_tools")) return { thinking: { type: "between_tools" } };
  if (has("disabled")) return { thinking: { type: "disabled" } };
  if (has("effort_low")) return { output_config: { effort: "low" } };
  return {};
}

/**
 * 회사마다 다른 요청 모양을 만든다. 네트워크는 건드리지 않는다.
 * 입력: provider(정의), { key, model, system, user, image: { mime, base64 } | 없음(글만 — 번역), maxTokens }
 * 출력: { url, init } — fetch(url, init)로 보낸다.
 */
export function buildRequest(provider, { key, model, system, user, image = null, maxTokens = MAX_TOKENS }) {
  const limit = maxTokens; // 아래 네 회사 모양이 같은 답 길이 상한을 쓴다
  const base = provider.api_base.replace(/\/+$/, "");
  const json = (headers, body) => ({
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body),
    // 쿠키·이 사이트 주소를 보내지 않는다
    credentials: "omit",
    referrerPolicy: "no-referrer",
  });
  switch (provider.id) {
    case "anthropic":
      return {
        url: `${base}/messages`,
        init: json(
          {
            "x-api-key": key,
            "anthropic-version": ANTHROPIC_VERSION,
            // 브라우저에서 바로 부를 때 필요하다(공식 문서). 없으면 CORS로 막힌다.
            "anthropic-dangerous-direct-browser-access": "true",
          },
          {
            model,
            max_tokens: limit,
            ...anthropicThinkingOff(model),
            system,
            messages: [
              {
                role: "user",
                content: [
                  ...(image ? [{ type: "image", source: { type: "base64", media_type: image.mime, data: image.base64 } }] : []),
                  { type: "text", text: user },
                ],
              },
            ],
          },
        ),
      };
    case "gemini":
      return {
        url: `${base}/models/${encodeURIComponent(model)}:generateContent`,
        init: json(
          { "x-goog-api-key": key },
          {
            systemInstruction: { parts: [{ text: system }] },
            contents: [
              {
                role: "user",
                parts: [...(image ? [{ inline_data: { mime_type: image.mime, data: image.base64 } }] : []), { text: user }],
              },
            ],
            generationConfig: {
              maxOutputTokens: limit,
              responseMimeType: "application/json",
              ...(geminiThinkingConfig(model) ? { thinkingConfig: geminiThinkingConfig(model) } : {}),
            },
          },
        ),
      };
    case "openai":
    case "openrouter": {
      const body = {
        model,
        messages: [
          { role: "system", content: system },
          {
            role: "user",
            // 글만 보낼 때(번역)는 여러 조각 대신 문자열 하나 — 이미지를 못 받는 모델도 받는 가장 흔한 모양
            content: image
              ? [
                  { type: "text", text: user },
                  { type: "image_url", image_url: { url: `data:${image.mime};base64,${image.base64}` } },
                ]
              : user,
          },
        ],
      };
      // OpenAI 최신 모델은 max_tokens 대신 max_completion_tokens를 받는다(로컬 앱 openai_provider와 같다).
      // OpenRouter는 여러 회사 모델을 중계하므로 공통인 max_tokens를 쓰고 JSON 모드는 켜지 않는다.
      if (provider.id === "openai") {
        body.max_completion_tokens = limit;
        body.response_format = { type: "json_object" };
      } else {
        body.max_tokens = limit;
      }
      return { url: `${base}/chat/completions`, init: json({ authorization: `Bearer ${key}` }, body) };
    }
    default:
      throw new Error(`웹 판이 모르는 연결입니다: ${provider.id}`);
  }
}

/** 모델 목록 요청. 출력: { url, init } */
export function buildModelsRequest(provider, key) {
  const base = provider.api_base.replace(/\/+$/, "");
  const init = { method: "GET", headers: {}, credentials: "omit", referrerPolicy: "no-referrer" };
  if (provider.id === "anthropic") {
    init.headers = { "x-api-key": key, "anthropic-version": ANTHROPIC_VERSION, "anthropic-dangerous-direct-browser-access": "true" };
    return { url: `${base}/models?limit=1000`, init };
  }
  if (provider.id === "gemini") {
    init.headers = { "x-goog-api-key": key };
    return { url: `${base}/models?pageSize=1000`, init };
  }
  init.headers = { authorization: `Bearer ${key}` };
  return { url: `${base}/models`, init };
}

/** 모델 목록 답에서 이름만 꺼낸다. 이미지를 못 받는다고 밝힌 모델은 뺀다. */
export function parseModels(providerId, json) {
  if (!json) return [];
  if (providerId === "gemini") {
    return (json.models || [])
      .filter((m) => !m.supportedGenerationMethods || m.supportedGenerationMethods.includes("generateContent"))
      .map((m) => String(m.name || "").replace(/^models\//, ""))
      .filter(Boolean)
      .sort();
  }
  return (json.data || [])
    .filter((m) => {
      const mods = m.architecture && m.architecture.input_modalities;
      return !Array.isArray(mods) || mods.includes("image");
    })
    .map((m) => String(m.id || ""))
    .filter(Boolean)
    .sort();
}

// ── 답 읽기 ──────────────────────────────────────────────────────

/** 회사마다 다른 답에서 글만 꺼낸다. 출력: { text, truncated } */
export function responseText(providerId, json) {
  if (providerId === "anthropic") {
    const text = (json.content || []).filter((c) => c.type === "text").map((c) => c.text).join("");
    return { text, truncated: json.stop_reason === "max_tokens" };
  }
  if (providerId === "gemini") {
    const c = (json.candidates || [])[0] || {};
    const text = ((c.content && c.content.parts) || []).map((p) => p.text || "").join("");
    return { text, truncated: c.finishReason === "MAX_TOKENS" };
  }
  const ch = (json.choices || [])[0] || {};
  const content = ch.message && ch.message.content;
  const text = Array.isArray(content) ? content.map((p) => p.text || "").join("") : String(content || "");
  return { text, truncated: ch.finish_reason === "length" };
}

/**
 * 모델이 돌려준 글에서 줄 목록을 꺼낸다.
 * 순서: ```json 울타리 걷기 → JSON {"lines":[{"text"}]} → (잘린 답) 완성된 "text" 항목만 → 그냥 줄 나누기.
 * 출력: { lines: [문자열], status: "ok" | "recovered" | "plain" }
 */
export function parseLines(raw) {
  let s = String(raw || "").trim();
  const fence = s.match(/```(?:json)?\s*([\s\S]*?)(?:```|$)/i);
  if (fence) s = fence[1].trim();
  const a = s.indexOf("{");
  const b = s.lastIndexOf("}");
  if (a >= 0 && b > a) {
    try {
      const obj = JSON.parse(s.slice(a, b + 1));
      const items = Array.isArray(obj) ? obj : obj.lines;
      if (Array.isArray(items)) {
        const lines = items
          .map((it) => (typeof it === "string" ? it : it && typeof it.text === "string" ? it.text : null))
          .filter((t) => t !== null);
        return { lines, status: "ok" };
      }
    } catch {
      /* 아래에서 잘린 답을 건진다 */
    }
  }
  if (/"lines"\s*:/.test(s)) {
    const lines = [];
    const re = /"text"\s*:\s*"((?:[^"\\]|\\.)*)"/g;
    let m;
    while ((m = re.exec(s))) {
      try {
        lines.push(JSON.parse(`"${m[1]}"`));
      } catch {
        /* 깨진 항목은 버린다 */
      }
    }
    return { lines, status: "recovered" };
  }
  return { lines: s ? s.split(/\r?\n/) : [], status: "plain" };
}

// ── 오류 안내 ────────────────────────────────────────────────────

/** 답 몸에서 회사가 적어 준 오류문을 꺼낸다(없으면 ""). */
export function apiErrorMessage(json) {
  if (!json) return "";
  const e = json.error;
  if (typeof e === "string") return e;
  if (e && typeof e.message === "string") return e.message;
  if (typeof json.message === "string") return json.message;
  return "";
}

/**
 * HTTP 상태에 맞는 한국어 안내.
 * 입력: status, provider(정의), detail(회사 오류문)
 */
export function httpErrorMessage(status, provider, detail = "") {
  const name = provider.display_name;
  const tail = detail ? ` (회사 답: ${String(detail).slice(0, 300)})` : "";
  if (status === 401 || status === 403) {
    return (
      `${name}이(가) 키를 받지 않았습니다(${status}). 키가 틀렸거나 만료되었거나 권한이 없습니다. ` +
      `키를 다시 발급해 붙여 넣어 주세요${provider.help_url ? ` — ${provider.help_url}` : ""}.${tail}`
    );
  }
  if (status === 429) {
    return (
      `${name}의 요청 한도를 넘었습니다(429). 잠시 기다렸다가 다시 하거나, ` +
      `그 회사 사이트에서 사용 한도와 결제 상태를 확인해 주세요.${tail}`
    );
  }
  if (status === 400 || status === 404 || status === 422) {
    return `${name}이(가) 요청을 받지 않았습니다(${status}). 모델 이름이 맞는지, 그 모델이 이미지를 받는지 확인해 주세요.${tail}`;
  }
  if (status === 413) return `이미지가 너무 커서 ${name}이(가) 받지 않았습니다(413). 더 작은 이미지로 해 보세요.${tail}`;
  if (status >= 500) return `${name} 서버에 문제가 있습니다(${status}). 잠시 뒤 다시 해 보세요.${tail}`;
  return `${name}이(가) 오류를 돌려주었습니다(${status}).${tail}`;
}

/**
 * fetch가 답을 받기도 전에 실패했을 때의 안내.
 * 브라우저는 《CORS로 막힘》과 《서버에 닿지 못함》을 같은 TypeError로만 알려 준다 — 둘을 가를 수 있는 것은
 * navigator.onLine(인터넷 연결 자체가 끊겼는가) 하나다.
 */
export function fetchErrorMessage(err, provider, online) {
  if (err && err.name === "AbortError") {
    return `${provider.display_name}의 답이 너무 오래 걸려 멈췄습니다. 다시 해 보거나 더 작은 이미지로 해 보세요.`;
  }
  if (online === false) {
    return "인터넷에 연결되어 있지 않습니다. 연결을 확인한 뒤 다시 해 보세요. (모델로 읽는 두 엔진은 받아 둔 뒤에는 인터넷 없이도 됩니다.)";
  }
  return (
    `${provider.display_name}에 요청을 보내지 못했습니다. 이 회사가 브라우저에서 바로 부르는 것을 막았을 수 있습니다(CORS). ` +
    "다른 연결을 골라 보세요. 광고·추적 차단 확장 프로그램이나 회사·학교 방화벽이 막는 경우도 있습니다."
  );
}

// ── 부르기 ───────────────────────────────────────────────────────

/**
 * 회사에 한 번 보내고 답의 글을 꺼낸다(판독·번역이 같이 쓴다).
 * 출력: { text, truncated, ms }. 실패하면 한국어 안내를 담은 Error를 던진다.
 */
async function callLlm(provider, opts, { fetchImpl = globalThis.fetch, online, timeoutMs = 180_000 } = {}) {
  const { url, init } = buildRequest(provider, opts);
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  const t0 = Date.now();
  let res;
  try {
    res = await fetchImpl(url, { ...init, signal: ctl.signal });
  } catch (e) {
    clearTimeout(timer);
    const isOnline = online !== undefined ? online : globalThis.navigator ? globalThis.navigator.onLine : true;
    throw new Error(fetchErrorMessage(e, provider, isOnline));
  }
  let json = null;
  try {
    json = await res.json();
  } catch {
    json = null;
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) throw new Error(httpErrorMessage(res.status, provider, apiErrorMessage(json)));
  if (!json) throw new Error(`${provider.display_name}의 답을 읽지 못했습니다(JSON이 아님). 다시 해 보세요.`);
  const { text, truncated } = responseText(provider.id, json);
  return { text, truncated, ms: Date.now() - t0 };
}

/** 판독 한 번. 출력: { lines, status, truncated, ms }. 실패하면 한국어 안내를 담은 Error를 던진다. */
export async function readImage(provider, opts, env = {}) {
  const { text, truncated, ms } = await callLlm(provider, opts, env);
  return { ...parseLines(text), truncated, ms };
}

// ── 번역 ─────────────────────────────────────────────────────────
//
// 지시문은 로컬 앱의 번역 프롬프트(src/app/_state.py _LLM_PROMPTS["translation"], D-131)를 옮긴
// `data/translation-prompt.json`이다(web-dev/export_prompts.py로 만든다 — 손으로 옮겨 적지 않는다).
// 답 길이 상한도 로컬 앱의 셈(1400 + 글자 수×0.8, 1400~4096)을 그대로 쓴다.

/** 번역 답 길이 상한. 글자 수는 코드포인트로 센다(확장 한자 한 글자 = 1). */
export function translateMaxTokens(prompt, text) {
  const m = prompt.max_tokens;
  const n = [...String(text || "")].length;
  return Math.max(m.min, Math.min(m.max, m.base + Math.floor(n * m.per_char)));
}

/**
 * 번역 답 읽기. 순서: ```json 울타리 걷기 → JSON {"translation","notes"} → (잘린 답) "translation" 값의 앞부분 →
 * 그냥 글(모델이 형식을 무시한 때).
 * 출력: { translation, notes, status: "ok" | "recovered" | "plain" | "empty" }
 */
export function parseTranslation(raw) {
  let s = String(raw || "").trim();
  const fence = s.match(/```(?:json)?\s*([\s\S]*?)(?:```|$)/i);
  if (fence) s = fence[1].trim();
  const a = s.indexOf("{");
  const b = s.lastIndexOf("}");
  if (a >= 0 && b > a) {
    try {
      const obj = JSON.parse(s.slice(a, b + 1));
      if (obj && typeof obj.translation === "string") {
        const translation = obj.translation.trim();
        const notes = typeof obj.notes === "string" ? obj.notes.trim() : "";
        return { translation, notes, status: translation ? "ok" : "empty" };
      }
    } catch {
      /* 아래에서 잘린 답을 건진다 */
    }
  }
  const cut = s.match(/"translation"\s*:\s*"((?:[^"\\]|\\.)*)/);
  if (cut) {
    // 끝 따옴표가 없는 잘린 값 — 마지막의 반쪽 이스케이프(\)를 떼고 JSON 문자열로 푼다
    let body = cut[1].replace(/\\$/, "");
    try {
      body = JSON.parse(`"${body}"`);
    } catch {
      /* 풀지 못하면 그대로 둔다 */
    }
    return { translation: body.trim(), notes: "", status: body.trim() ? "recovered" : "empty" };
  }
  return { translation: s, notes: "", status: s ? "plain" : "empty" };
}

/**
 * 번역 한 번. 입력: provider, { key, model, prompt(translation-prompt.json), text }.
 * 출력: { translation, notes, status, truncated, ms }. 실패하면 한국어 안내를 담은 Error.
 */
export async function translateText(provider, { key, model, prompt, text }, env = {}) {
  const r = await callLlm(
    provider,
    {
      key,
      model,
      system: prompt.system,
      user: prompt.user.replace("{text}", text),
      maxTokens: translateMaxTokens(prompt, text),
    },
    env,
  );
  return { ...parseTranslation(r.text), truncated: r.truncated, ms: r.ms };
}

// ── 마크다운 다듬기(「깔끔한 마크다운」의 선택 단계) ─────────────────────
//
// 규칙(mdclean.js)이 만든 마크다운을 보내 문단 잇기·제목 수준만 고치게 한다. 글자를 바꾸지 말라고 지시하지만
// 모델이 지킨다는 보장은 없으므로, 호출부가 compareMarkdown()으로 글자열을 견주어 사람에게 고르게 한다.

export const POLISH_SYSTEM = [
  "너는 OCR로 읽은 글을 옮긴 마크다운의 모양만 정리한다.",
  "할 일: 쪽 조판 때문에 끊긴 줄을 이어 문단을 바로잡고, 문단을 알맞게 나누고, 제목(#·##·###) 수준을 고친다.",
  "글자는 한 자도 더하거나 빼거나 바꾸지 마라 — 오탈자·OCR 오류도 고치지 마라. 띄어쓰기만 고쳐도 된다.",
  // 규칙 판(mdclean)이 줄을 이을 때 문서 안 증거·조사 목록으로 붙이거나 띄우지만 틀리는 자리가 남는다.
  // 공백만 바꾼 답은 글자 대조(plainOf가 공백을 뺀다)에서 「같음」이라 고르기 창 없이 저장된다
  "특히 줄을 이은 자리의 띄어쓰기를 바로잡아라 — 한 낱말이 줄 끝에서 갈려 「아 직」「문인 들의」처럼 띄어졌으면 붙이고, 두 낱말이 붙었으면 띄운다.",
  "[p.12] 같은 쪽 표지는 그 자리에 그대로 둔다. 설명을 붙이지 마라.",
  // 정리본이 마크다운 각주([^7] 참조·[^7]: 정의)를 낼 수 있다 — 지우거나 옮기면 각주가 본문과 끊긴다
  "[^7] 같은 각주 참조와 [^7]: 로 시작하는 각주 정의는 그 자리·그 모양 그대로 둔다.",
  '답은 JSON 하나: {"markdown": "정리한 마크다운 전체"}',
].join("\n");

/** 다듬기 답 길이 상한 — 보낸 글만큼 돌아온다(한국어·한자는 한 자가 한 토큰 안팎) */
export function polishMaxTokens(markdown) {
  return Math.min(16000, 1200 + Array.from(String(markdown || "")).length * 2);
}

/** 다듬기 답 읽기: JSON {"markdown"} → ```markdown 울타리 → 그냥 글. 출력: { markdown, status } */
export function parsePolish(raw) {
  const s = String(raw || "").trim();
  const a = s.indexOf("{");
  const b = s.lastIndexOf("}");
  if (a >= 0 && b > a) {
    try {
      const obj = JSON.parse(s.slice(a, b + 1));
      if (obj && typeof obj.markdown === "string") return { markdown: obj.markdown, status: "ok" };
    } catch {
      /* 아래로 */
    }
  }
  const fence = s.match(/```(?:markdown|md)?\s*([\s\S]*?)(?:```|$)/i);
  if (fence) return { markdown: fence[1], status: "plain" };
  return { markdown: s, status: s ? "plain" : "empty" };
}

/**
 * 마크다운 한 조각 다듬기. 입력: provider, { key, model, markdown }. 출력: { markdown, status, truncated, ms }.
 * 실패하면 한국어 안내를 담은 Error.
 */
export async function polishMarkdown(provider, { key, model, markdown }, env = {}) {
  const r = await callLlm(
    provider,
    { key, model, system: POLISH_SYSTEM, user: markdown, maxTokens: polishMaxTokens(markdown) },
    env,
  );
  return { ...parsePolish(r.text), truncated: r.truncated, ms: r.ms };
}

/** 모델 목록. 실패하면 null(그때는 직접 적는다). */
export async function listModels(provider, key, { fetchImpl = globalThis.fetch } = {}) {
  try {
    const { url, init } = buildModelsRequest(provider, key);
    const res = await fetchImpl(url, init);
    if (!res.ok) return null;
    return parseModels(provider.id, await res.json());
  } catch {
    return null;
  }
}

// ── 키 보관(이 브라우저의 localStorage만) ─────────────────────────

const KEY_PREFIX = "ctb-web.llm-key.";
const MODEL_PREFIX = "ctb-web.llm-model.";

function store() {
  try {
    return globalThis.localStorage || null;
  } catch {
    return null; // 사생활 보호 모드 등에서는 접근만 해도 예외가 난다
  }
}

export function getKey(id) {
  try {
    return store()?.getItem(KEY_PREFIX + id) || "";
  } catch {
    return "";
  }
}

/** 출력: 저장했으면 true */
export function setKey(id, key) {
  try {
    store().setItem(KEY_PREFIX + id, key);
    return true;
  } catch {
    return false;
  }
}

export function clearKey(id) {
  try {
    store()?.removeItem(KEY_PREFIX + id);
  } catch {
    /* 지울 것이 없으면 그만이다 */
  }
}

export function getModel(id) {
  try {
    return store()?.getItem(MODEL_PREFIX + id) || "";
  } catch {
    return "";
  }
}

export function setModel(id, model) {
  try {
    store()?.setItem(MODEL_PREFIX + id, model);
  } catch {
    /* 기억 못 해도 쓰는 데는 문제없다 */
  }
}

/** 키 원문은 다시 그리지 않는다 — 끝 4글자만. */
export function maskKey(key) {
  const k = String(key || "");
  if (!k) return "";
  return `••••${k.slice(-4)}`;
}

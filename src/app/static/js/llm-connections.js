/**
 * 설정 「LLM 연결」 — ① 연결 고르기 → ② 키·주소 넣기 → ③ 모델 고르기 → ④ 확인 (2026-11-29 재구성).
 *
 * 왜 다시 짰는가:
 *   전에는 공급자 카드 열 몇 장이 한 줄로 늘어서 있고, 카드마다 키 칸·확인 단추·기본 모델 칸·받기 칸이
 *   섞여 있었다. 처음 쓰는 사람은 《어디를 눌러야 하나》를 알 수 없었다. 이제 한 번에 연결 하나만
 *   보이고, 그 연결에 할 일을 위에서 아래로 네 단계로 보인다.
 *
 * 지키는 것(사용자 결정 2026-11-29):
 *   - 연결은 종류로 묶는다: 자사 전용 / 중계 / 이 PC에서 도는 것 / 구독 로그인. 묶음은 서버가 준
 *     `group`(llm/providers/*.group)을 쓴다 — 화면이 표를 따로 두지 않는다.
 *   - 키·주소·모델 칸이 있는지는 서버가 준 `connection`(공급자의 connection_info)을 쓴다.
 *   - 키는 이 브라우저(localStorage `ctb.llmKeys` = {키 id: 키})에 둔다. toast.js의 fetch 감싸기가
 *     같은 출처 `/api/`에만 머리로 붙여 보낸다(D-153). 화면에는 키 값을 다시 그리지 않는다(끝 4글자).
 *     서고 .env 저장(/api/settings/llm-keys)은 접힌 《고급》으로 남긴다.
 *   - 주소·기본 모델·「자동」 순서는 서고 .env(/api/settings/llm-keys)에 저장한다 — 고르면 바로.
 *   - ④ 확인은 상태를 보이기만 한다. 한 번 불러 보는 호출을 하지 않는다.
 *
 * 구조: 위쪽은 화면 없이 시험하는 순수 함수(HTML 문자열을 만든다 — 모든 값은 lcEsc를 거친다),
 *   아래쪽은 그것을 화면에 붙이고 단추를 잇는 부분이다. 시험: tests/test_llm_connections_js.py.
 *
 * 의존성(부를 때 있으면 쓴다): showToast(toast.js) · _llmKeyRow·_oauthRow·_ollamaRow·
 *   _loadDecisionModels(setup-panel.js) · _ollamaPullRow(workspace.js)
 */

// 이 화면의 작은 상수들. 한 객체에 둔다 — 시험 도구(tests/js_harness.py)가 정의를 `};`까지 잘라 내므로
// 한 줄짜리 const를 여럿 두면 다음 정의까지 함께 잘린다.
const LC_CONST = {
  // 묶음 차례 — 위에서 아래로 이 순서로 보인다
  groupOrder: ["vendor", "relay", "local", "signin"],
  // 브라우저 키 저장 자리 — toast.js의 _llmCredentialHeader가 같은 이름을 읽는다(D-153)
  keysStorage: "ctb.llmKeys",
  // 마지막으로 고른 연결(사람 손의 편의 — 서고 설정이 아니다)
  selectedStorage: "ctb.llmConnSelected",
};

// 묶음 이름과 한 줄 설명. 서버의 group 값(vendor·relay·local·signin)이 열쇠다
const LC_GROUP_INFO = {
  vendor: { title: "자사 전용", desc: "모델을 만든 회사에 바로 붙습니다 — 그 회사 모델만, 그 회사 키로." },
  relay: { title: "중계", desc: "키 하나로 여러 회사 모델을 씁니다 — 요청이 중계 업체를 한 번 거칩니다." },
  local: { title: "이 PC에서 도는 것", desc: "이 컴퓨터에서 모델을 돌립니다 — 키가 없고, 받아 둔 모델만 씁니다." },
  signin: { title: "구독 로그인", desc: "쓰고 있는 구독 계정으로 로그인합니다 — 금액은 0이지만 구독 한도를 씁니다." },
};

const LC_STATUS_LABEL = {
  ready: "연결됨",
  needs_signin: "로그인 필요",
  needs_key: "키 필요",
  offline: "실행 안 됨",
  no_model: "모델 없음",
  checking: "확인 중",
  needs_url: "주소 필요",
  needs_model: "모델 필요",
};

// 과금 방식 — 구독형이 《무료》로 오해되지 않게 늘 보인다(D-056)
const LC_BILLING_LABEL = {
  metered: "종량 과금",
  subscription: "구독 한도",
  free: "로컬 무료",
  unknown: "확인 중",
};

/* ── 순수 함수(화면 없이 시험한다) ─────────────────────────────── */

/** 글을 HTML에 넣을 수 있게 바꾼다 — 속성 안에도 쓰므로 따옴표까지. 입력: 아무 값. 출력: 문자열. */
function lcEsc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * 연결 목록을 종류로 묶는다.
 * 입력: /api/llm/accounts의 providers. 출력: [{id, title, desc, items}] — LC_CONST.groupOrder 차례, 빈 묶음은 뺀다.
 * 모르는 group 값은 자사 전용으로 둔다(서버의 provider_group과 같은 규칙).
 */
function lcGroupConnections(providers) {
  const out = [];
  for (const gid of LC_CONST.groupOrder) {
    const items = (providers || []).filter((p) => (LC_GROUP_INFO[p.group] ? p.group : "vendor") === gid);
    if (items.length) {
      out.push({ id: gid, title: LC_GROUP_INFO[gid].title, desc: LC_GROUP_INFO[gid].desc, items });
    }
  }
  return out;
}

/** ① 연결 고르기 — 묶음마다 제목·한 줄 설명·연결 단추. 입력: lcGroupConnections 결과, 고른 id. */
function lcPickHtml(groups, selectedId) {
  return (groups || [])
    .map((g) => {
      const items = g.items
        .map((p) => {
          const on = p.provider_id === selectedId;
          const st = LC_STATUS_LABEL[p.status] || p.status || "";
          const cls = p.status === "ready" ? "ready" : p.status === "needs_signin" ? "warn" : "off";
          return (
            `<button type="button" class="lc-pick-item${on ? " is-selected" : ""}" data-lc-act="pick"` +
            ` data-id="${lcEsc(p.provider_id)}" aria-pressed="${on ? "true" : "false"}">` +
            `<span class="lc-dot lc-dot-${cls}" aria-hidden="true"></span>` +
            `<span class="lc-pick-name">${lcEsc(p.display_name)}</span>` +
            `<span class="lc-pick-state">${lcEsc(st)}</span></button>`
          );
        })
        .join("");
      return (
        `<div class="lc-group" data-group="${lcEsc(g.id)}">` +
        `<div class="lc-group-title">${lcEsc(g.title)}</div>` +
        `<div class="lc-group-desc">${lcEsc(g.desc)}</div>` +
        `<div class="lc-pick-items">${items}</div></div>`
      );
    })
    .join("");
}

/** 브라우저에 저장한 키 전부 {키 id: 키}. 저장소가 막혔거나 망가졌으면 빈 객체. */
function lcKeysRead() {
  try {
    const raw = window.localStorage ? window.localStorage.getItem(LC_CONST.keysStorage) : null;
    const obj = raw ? JSON.parse(raw) : {};
    return obj && typeof obj === "object" && !Array.isArray(obj) ? obj : {};
  } catch (_) {
    return {};
  }
}

/**
 * 키 하나를 이 브라우저에 저장한다. 다른 연결의 키는 그대로 둔다.
 * 입력: 키 id(anthropic·openai·gemini·openrouter·openai_compat …), 키. 출력: {ok, error?}.
 * 서버(llm/credentials.py)는 공백·제어 문자·한글이 든 키를 받지 않는다 — 저장할 때 미리 막는다.
 */
function lcKeySave(id, key) {
  const v = String(key == null ? "" : key).trim();
  if (!v) return { ok: false, error: "키를 입력하세요." };
  if (!/^[\x21-\x7e]+$/.test(v)) {
    return { ok: false, error: "키에 공백이나 한글이 들어 있습니다 — 받은 키를 그대로 붙여 넣으세요." };
  }
  const obj = lcKeysRead();
  obj[id] = v;
  try {
    window.localStorage.setItem(LC_CONST.keysStorage, JSON.stringify(obj));
  } catch (_) {
    return { ok: false, error: "이 브라우저가 저장을 막았습니다(사생활 보호 창 등) — 고급의 《서버(.env)에 저장》을 쓰세요." };
  }
  return { ok: true };
}

/** 키 하나를 이 브라우저에서 지운다. 마지막 키면 저장 항목째 지운다. */
function lcKeyRemove(id) {
  const obj = lcKeysRead();
  delete obj[id];
  try {
    if (Object.keys(obj).length) window.localStorage.setItem(LC_CONST.keysStorage, JSON.stringify(obj));
    else window.localStorage.removeItem(LC_CONST.keysStorage);
  } catch (_) {
    /* 막힌 저장소 — 지울 것도 없다 */
  }
}

/** 브라우저에 저장된 키의 끝 4글자(《…abcd》). 없으면 빈 글. 키 전체는 돌려주지 않는다. */
function lcKeyHint(id) {
  const v = lcKeysRead()[id];
  if (typeof v !== "string" || !v.trim()) return "";
  const t = v.trim();
  return t.length > 4 ? `…${t.slice(-4)}` : "…";
}

/**
 * ② 키 칸 — 브라우저 저장이 기본, 서버(.env) 저장은 접힌 고급.
 * 입력: 키 id, 사람이 읽을 이름, 흐린 예시, 서버 상태({set, hint} — /api/settings/llm-keys), 키 받는 곳 주소.
 * 출력: HTML. **키 값은 그리지 않는다** — 브라우저 키도 서버 키도 끝 4글자만.
 */
function lcKeyHtml(keyId, label, placeholder, serverState, helpUrl) {
  const hint = lcKeyHint(keyId);
  const server = serverState || {};
  const id = `lc-key-input-${lcEsc(keyId)}`;
  // 좁은 사이드바(약 260px)에서 단추가 입력 칸과 겹치지 않게: 입력 칸이 한 줄 전체, 그 아래 줄에 단추.
  // 「지우기」는 지울 것이 있을 때만 그린다(없는데 흐린 단추를 두면 눌러야 할 것처럼 보인다).
  let html =
    `<div class="lc-field">` +
    `<label class="lc-label" for="${id}">${lcEsc(label)}</label>` +
    `<input type="password" id="${id}" class="bib-input lc-key-input lc-full" autocomplete="off"` +
    ` placeholder="${lcEsc(hint ? `저장됨 (${hint}) — 바꾸려면 새 키` : placeholder)}" aria-label="${lcEsc(label)}" />` +
    `<div class="lc-row lc-btns">` +
    `<button type="button" class="text-btn text-btn-sm text-btn-primary" data-lck="save">이 브라우저에 저장</button>` +
    (hint ? `<button type="button" class="text-btn text-btn-sm" data-lck="clear">이 브라우저에서 지우기</button>` : "") +
    `</div>` +
    `<div class="lc-note">${hint ? `이 브라우저에 저장됨 (${lcEsc(hint)}) · ` : ""}키는 이 브라우저에만 저장됩니다.</div>`;
  if (server.set) {
    html +=
      `<div class="lc-note lc-note-info">서버에 저장된 키가 있습니다 (${lcEsc(server.hint || "…")}) — ` +
      `브라우저 키를 넣으면 그것이 먼저 쓰입니다.</div>`;
  }
  if (helpUrl && /^https:\/\//i.test(String(helpUrl))) {
    html += `<div class="lc-note"><a href="${lcEsc(helpUrl)}" target="_blank" rel="noopener">키 받는 곳 열기</a></div>`;
  }
  html +=
    `<details class="lc-adv"><summary>고급: 서버(.env)에 저장</summary>` +
    `<div class="lc-note">서고 폴더의 .env에 둡니다 — 이 PC의 다른 브라우저에서도 쓰이고, 앱을 갈아도 남습니다.</div>` +
    `<div data-lc-slot="server-key"></div></details></div>`;
  return html;
}

/**
 * ③ 드롭다운에 넣을 모델 — /api/llm/models에서 그 연결의 것만, 지금 쓸 수 있는 것만.
 * Ollama는 이 목록이 곧 /api/tags(받아 둔 모델)다 — 받기 후보(카탈로그)는 섞지 않는다.
 * 은퇴한 모델(available=false)과 《(조회 실패)》 자리값은 뺀다.
 * 출력: [{name, vision: true|false|null, cost}]
 */
function lcModelChoices(providerId, models) {
  return (models || [])
    .filter((m) => m && m.provider === providerId && m.available && m.model && m.model !== "(조회 실패)")
    .map((m) => ({ name: m.model, vision: m.vision === undefined ? null : m.vision, cost: m.cost }));
}

/**
 * ③ 모델 칸의 모양. 출력: "dropdown"(목록에서) | "input"(직접 입력) | "fixed"(앱이 정한다 — 칸 없음).
 * 목록을 못 받는 연결(호환 주소 — connection.model_list=false)과 목록이 빈 연결은 직접 입력.
 * manual=true면 사람이 《목록에 없으면 직접 입력》을 누른 것이다.
 */
function lcModelMode(p, choices, manual) {
  const c = (p && p.connection) || {};
  if (!c.model_field) return "fixed";
  if (!c.model_list || manual) return "input";
  return (choices || []).length ? "dropdown" : "input";
}

/** 이미지 입력 표시. true → [비전], false → 없음, 모름(null·undefined) → [이미지 입력 여부 모름]. */
function lcVisionTag(v) {
  if (v === true) return " [비전]";
  if (v === false) return "";
  return " [이미지 입력 여부 모름]";
}

/**
 * ③ 모델 고르기 HTML. 입력: 연결, lcModelChoices 결과, /api/settings/llm-keys의 keys, 직접 입력 여부.
 * OpenRouter는 「일반 모델」과 「판정 모델」 두 줄 — 판정 칸(#lc-judge)은 화면 쪽이 judge 자리로 옮긴다.
 */
function lcModelHtml(p, choices, keyState, manual, loading) {
  const c = (p && p.connection) || {};
  const ks = keyState || {};
  const mode = lcModelMode(p, choices, manual);
  const builtin = c.builtin_model || (p && p.default_model && p.default_model.builtin) || "";
  const current = c.model_field ? (ks[c.model_field] && ks[c.model_field].value) || "" : "";
  const list = choices || [];
  let body = "";
  if (mode === "fixed") {
    body =
      `<div class="lc-note">기본 모델은 앱이 정합니다${builtin ? ` — ${lcEsc(builtin)}` : ""}. ` +
      `작업마다 다른 모델은 작업 화면의 「모델」 칸에서 고릅니다.</div>` +
      (list.length ? `<div class="lc-note">이 연결에서 받은 모델 ${list.length}개가 「모델」 칸에 보입니다.</div>` : "");
  } else if (mode === "dropdown") {
    const opts = [`<option value=""${current ? "" : " selected"}>${lcEsc(builtin ? `앱 기본 (${builtin})` : "(모델을 고르세요)")}</option>`];
    for (const m of list) {
      const sel = m.name === current ? " selected" : "";
      opts.push(`<option value="${lcEsc(m.name)}"${sel}>${lcEsc(m.name + lcVisionTag(m.vision))}</option>`);
    }
    if (current && !list.some((m) => m.name === current)) {
      opts.push(`<option value="${lcEsc(current)}" selected>${lcEsc(`${current} (목록에 없음)`)}</option>`);
    }
    body =
      `<select class="bib-input lc-model-select" data-lc-change="model" data-saved="${lcEsc(current)}"` +
      ` aria-label="기본 모델">${opts.join("")}</select>` +
      `<button type="button" class="lc-link" data-lc-act="model-manual">목록에 없으면 직접 입력</button>`;
  } else {
    body =
      `<input type="text" id="lc-model-input" class="bib-input lc-full" data-lc-keep="1"` +
      ` value="${lcEsc(current)}" placeholder="${lcEsc(builtin ? `비우면 앱 기본 (${builtin})` : "모델 이름")}"` +
      ` aria-label="모델 이름" />` +
      `<div class="lc-row lc-btns"><button type="button" class="text-btn text-btn-sm" data-lc-act="model-save">모델 저장</button>` +
      (c.model_list && list.length ? `<button type="button" class="lc-link" data-lc-act="model-list">목록에서 고르기</button>` : "") +
      `</div>`;
    if (c.model_list && !list.length && loading) {
      body += `<div class="lc-note">모델 목록을 받는 중… 이름을 알면 바로 넣어도 됩니다.</div>`;
    } else if (c.model_list && !list.length) {
      body += `<div class="lc-note">목록을 아직 받지 못했습니다 — ②를 마치면 보입니다.</div>`;
    } else if (!c.model_list) {
      body += `<div class="lc-note">목록을 받지 않는 연결입니다 — 모델 이름을 그대로 넣으세요.</div>`;
    }
  }
  if (mode !== "fixed") {
    // 한 줄만 — 「모델」 칸에서 따로 고른 호출과의 관계는 「자동」 순서 아래 설명이 맡는다
    const now = current || builtin;
    body += now
      ? `<div class="lc-note">「자동」에서 쓰는 모델: ${lcEsc(now)}</div>`
      : `<div class="lc-note lc-note-warn">모델을 고르지 않으면 「자동」에서 이 연결은 건너뜁니다.</div>`;
  }
  const dm = (p && p.default_model) || null;
  if (dm && dm.effort_key) {
    const cur = dm.effort_source === "env" ? dm.effort : "";
    const eo = [`<option value=""${cur ? "" : " selected"}>${lcEsc(`앱 기본 (${dm.effort_builtin})`)}</option>`]
      .concat((dm.efforts || []).map((e) => `<option value="${lcEsc(e)}"${e === cur ? " selected" : ""}>${lcEsc(e)}</option>`))
      .join("");
    body +=
      `<label class="lc-label">추론 강도 <select class="bib-input" data-lc-change="effort" data-field="${lcEsc(dm.effort_key)}"` +
      ` data-saved="${lcEsc(cur)}" aria-label="추론 강도">${eo}</select></label>`;
  }
  if (dm && !dm.listed && mode !== "fixed") {
    body += dm.substitute
      ? `<div class="lc-note lc-note-warn">기본 모델 ${lcEsc(dm.model)}이(가) 목록에 없어 ${lcEsc(dm.substitute)}(으)로 대신 갑니다.</div>`
      : `<div class="lc-note lc-note-warn">기본 모델 ${lcEsc(dm.model)}이(가) 목록에 없어 「자동」에서 이 연결을 건너뜁니다 — 위에서 고르세요.</div>`;
  }
  if (p && p.provider_id === "ollama") {
    body +=
      `<div class="lc-note">목록에는 이 PC에 받아 둔 모델만 보입니다.</div>` +
      `<details class="lc-adv"><summary>모델 더 받기</summary><div data-lc-slot="ollama-pull"></div></details>`;
  }
  if (p && p.provider_id === "openrouter") {
    return (
      `<div class="lc-sub"><div class="lc-sub-title">일반 모델</div>${body}</div>` +
      `<div class="lc-sub"><div class="lc-sub-title">판정 모델</div>` +
      `<div class="lc-note">같은 키로 《예·아니오》 확률만 답하는 모델입니다.</div>` +
      `<div data-lc-slot="judge"></div></div>`
    );
  }
  return body;
}

/**
 * ④ 확인 — 상태를 보이기만 한다(한 번 불러 보는 호출을 하지 않는다).
 * 입력: 연결, 「자동」 순서 id 목록, /api/settings/llm-keys의 keys. 출력: HTML.
 */
function lcCheckHtml(p, autoIds, keyState) {
  const st = LC_STATUS_LABEL[p.status] || p.status || "";
  const badge = p.status === "ready" ? "ready" : p.status === "needs_signin" ? "needs_signin" : "needs_key";
  const billing = LC_BILLING_LABEL[p.billing_model] || p.billing_model || "";
  const c = p.connection || {};
  const pos = (autoIds || []).indexOf(p.provider_id);
  // 보이는 것은 두 줄: 상태(배지·과금·자동 순번) + 다음에 할 일. 서버의 긴 안내(환경변수 이름·다른 화면
  // 경로)는 「자세히」에 접는다 — 사용자 요구(2026-11-29): 시각적으로 단순하게.
  const auto = pos >= 0 ? `「자동」 ${pos + 1}번` : "「자동」 밖";
  let html =
    `<div class="lc-row"><span class="settings-llm-badge llm-badge-${badge}">${lcEsc(st)}</span>` +
    `<span class="settings-llm-billing">${lcEsc(billing)}</span>` +
    `<span class="lc-note">${lcEsc(auto)}</span></div>` +
    `<div class="lc-note${p.status === "ready" ? "" : " lc-note-warn"}">${lcEsc(lcNextStep(p, keyState))}</div>`;
  const more = [String(p.note || "").replace(/\*\*/g, "")]; // 서버가 **강조**를 마크다운처럼 보내므로 벗긴다
  more.push(
    pos >= 0
      ? `「자동」 순서 ${pos + 1}번째${c.overflow_only ? " — 앞 연결이 넘칠 때만 씁니다" : ""}.`
      : "「자동」에 들어 있지 않습니다 — 작업 화면 「모델」 칸에서 고를 때만 씁니다(아래 「자동」 순서에서 넣을 수 있습니다).",
  );
  html +=
    `<details class="lc-adv"><summary>자세히</summary>` +
    more.filter(Boolean).map((t) => `<div class="lc-note">${lcEsc(t)}</div>`).join("") +
    `</details>`;
  return html;
}

/**
 * ④의 《다음에 할 일》 한 줄. 입력: 연결, /api/settings/llm-keys의 keys. 출력: 한국어 한 줄.
 * 다 됐으면 어떤 키로 도는지를 적는다(브라우저 키가 서버 키를 이긴다, D-153).
 */
function lcNextStep(p, keyState) {
  const c = p.connection || {};
  if (p.status === "ready") {
    if (!c.key_id) return "쓸 수 있습니다.";
    const ks = (keyState || {})[c.key_id] || {};
    const src = lcKeyHint(c.key_id) ? "이 브라우저의 키" : ks.set ? "서버(.env)의 키" : "키 없음";
    return `쓸 수 있습니다 — 쓰는 키: ${src}`;
  }
  const local = p.group === "local";
  const steps = {
    needs_key: "② 칸에 키를 넣으세요.",
    needs_url: "② 칸에 주소를 넣으세요.",
    needs_model: "③ 칸에 모델 이름을 넣으세요.",
    needs_signin: "② 칸에서 로그인하세요.",
    no_model: "③ 칸에서 모델을 고르거나 받으세요.",
    checking: "확인하는 중입니다 — 잠시 뒤 다시 봅니다.",
    offline: local ? "그 프로그램(서버)을 켜고 「다시 확인」을 누르세요." : "② 칸에서 로그인·실행을 확인하세요.",
  };
  return steps[p.status] || "「자세히」를 보세요.";
}

/** 「자동」 순서 — 서버가 준 목록에서 in_auto인 것을 그 차례대로(서버는 자동 순서를 먼저 싣는다). */
function lcAutoIds(providers) {
  return (providers || []).filter((p) => p.in_auto).map((p) => p.provider_id);
}

/**
 * 「자동」 순서를 고친 새 목록. 입력: id 목록, 대상 id, "up"|"down"|"remove"|"add". 원래 목록은 건드리지 않는다.
 * 맨 위의 up·맨 아래의 down은 그대로, 이미 있는 것의 add는 그대로.
 */
function lcAutoMove(ids, id, action) {
  const a = (ids || []).slice();
  const i = a.indexOf(id);
  if (action === "add") {
    if (i < 0 && id) a.push(id);
    return a;
  }
  if (i < 0) return a;
  if (action === "remove") a.splice(i, 1);
  else if (action === "up" && i > 0) [a[i - 1], a[i]] = [a[i], a[i - 1]];
  else if (action === "down" && i < a.length - 1) [a[i + 1], a[i]] = [a[i], a[i + 1]];
  return a;
}

/** 저장할 값(서고 .env LLM_AUTO_ORDER) — 쉼표로 잇는다. 빈 목록은 빈 글(= 앱 기본 순서로). */
function lcAutoOrderValue(ids) {
  return (ids || []).join(",");
}

/**
 * 「자동」 순서 편집 HTML. 입력: 연결 목록, 사람이 순서를 정해 두었는가(LLM_AUTO_ORDER가 있는가).
 */
function lcAutoHtml(providers, isCustom) {
  const ps = providers || [];
  const name = (id) => {
    const p = ps.find((x) => x.provider_id === id);
    return p ? p.display_name : id;
  };
  const ids = lcAutoIds(ps);
  const rows = ids
    .map((id, i) => {
      const p = ps.find((x) => x.provider_id === id) || {};
      const over = p.connection && p.connection.overflow_only ? ` <span class="lc-note">(넘칠 때만)</span>` : "";
      const n = lcEsc(name(id));
      return (
        `<li class="lc-auto-item"><span class="lc-auto-name">${i + 1}. ${n}${over}</span>` +
        `<span class="lc-auto-btns">` +
        `<button type="button" class="text-btn text-btn-sm" data-lc-act="auto-up" data-id="${lcEsc(id)}"` +
        ` aria-label="위로: ${n}"${i === 0 ? " disabled" : ""}>↑</button>` +
        `<button type="button" class="text-btn text-btn-sm" data-lc-act="auto-down" data-id="${lcEsc(id)}"` +
        ` aria-label="아래로: ${n}"${i === ids.length - 1 ? " disabled" : ""}>↓</button>` +
        `<button type="button" class="text-btn text-btn-sm" data-lc-act="auto-remove" data-id="${lcEsc(id)}"` +
        ` aria-label="빼기: ${n}">빼기</button></span></li>`
      );
    })
    .join("");
  const outside = ps.filter((p) => !p.in_auto);
  let html = `<ol class="lc-auto-list">${rows || '<li class="lc-note">비어 있습니다.</li>'}</ol>`;
  if (outside.length) {
    html +=
      `<div class="lc-row"><select id="lc-auto-add" class="bib-input" aria-label="「자동」에 넣을 연결">` +
      outside.map((p) => `<option value="${lcEsc(p.provider_id)}">${lcEsc(p.display_name)}</option>`).join("") +
      `</select><button type="button" class="text-btn text-btn-sm" data-lc-act="auto-add">넣기</button></div>`;
  }
  html +=
    `<div class="lc-note">「모델」 칸이 《자동》이면 위에서부터 차례로 시도합니다. 모두 빼면 앱 기본 순서로 돌아갑니다.</div>`;
  if (isCustom) {
    html += `<button type="button" class="lc-link" data-lc-act="auto-reset">앱 기본 순서로 되돌리기</button>`;
  }
  return html;
}

/* ── 화면에 붙이기 ──────────────────────────────────────────────── */

// 지금 그린 상태. gen은 늦게 온 응답이 새 것을 덮지 않게 센다
const lcState = {
  providers: [],
  keyState: {},
  models: [],
  modelsLoading: false,
  selected: null,
  manual: {},
  gen: 0,
  recheck: 0,
  bound: false,
  busy: false,
};

function lcToast(msg, kind) {
  if (typeof showToast === "function") showToast(msg, kind);
}

/** 고를 연결 — 기억한 것이 있으면 그것, 없으면 연결된 첫 연결, 그것도 없으면 첫 연결. */
function lcPickDefault(providers, remembered) {
  const ps = providers || [];
  if (remembered && ps.some((p) => p.provider_id === remembered)) return remembered;
  const ready = ps.find((p) => p.status === "ready");
  return (ready || ps[0] || {}).provider_id || null;
}

function lcRemembered() {
  try {
    return window.localStorage.getItem(LC_CONST.selectedStorage);
  } catch (_) {
    return null;
  }
}

/**
 * 브라우저 키 칸 하나(요소). 설정 ②와 처음 설정 마법사가 같이 쓴다.
 * 입력: 키 id, 이름, 흐린 예시, 서버 상태({set, hint}), 키 받는 곳. 출력: 요소.
 * 저장·지우기 뒤에는 llm-accounts-changed를 쏜다 — 연결 상태·모델 목록이 새 키로 다시 그려진다.
 */
function lcBrowserKeyRow(keyId, label, placeholder, serverState, helpUrl) {
  const wrap = document.createElement("div");
  wrap.className = "lc-keyrow";
  const draw = () => {
    wrap.innerHTML = lcKeyHtml(keyId, label, placeholder, serverState, helpUrl);
    const slot = wrap.querySelector('[data-lc-slot="server-key"]');
    if (slot && typeof _llmKeyRow === "function") {
      slot.appendChild(_llmKeyRow(keyId, { [keyId]: serverState || {} }));
    }
  };
  const save = () => {
    const input = wrap.querySelector("input.lc-key-input");
    const r = lcKeySave(keyId, input ? input.value : "");
    if (!r.ok) {
      lcToast(r.error, "warning");
      return;
    }
    lcToast("이 브라우저에 키를 저장했습니다.", "success");
    draw();
    document.dispatchEvent(new CustomEvent("llm-accounts-changed"));
  };
  wrap.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-lck]");
    if (!b || !wrap.contains(b)) return;
    if (b.dataset.lck === "save") save();
    else if (b.dataset.lck === "clear") {
      if (!confirm(`${label}를 이 브라우저에서 지울까요?`)) return;
      lcKeyRemove(keyId);
      lcToast("이 브라우저에서 지웠습니다.", "success");
      draw();
      document.dispatchEvent(new CustomEvent("llm-accounts-changed"));
    }
  });
  wrap.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.classList && ev.target.classList.contains("lc-key-input")) save();
  });
  draw();
  return wrap;
}

/** ② 키·주소 칸의 뼈대. 실제 키 칸·로그인 단추는 lcFillSlots가 자리에 넣는다. */
function lcKeyStepHtml(p) {
  const c = p.connection || {};
  let html = "";
  if (c.key_id) html += `<div data-lc-slot="browser-key"></div>`;
  if (c.url_field) {
    const val = c.url_value || "";
    html +=
      `<div class="lc-field"><label class="lc-label" for="lc-url-input">주소</label>` +
      `<input type="text" id="lc-url-input" class="bib-input lc-full" data-lc-keep="1" value="${lcEsc(val)}"` +
      ` placeholder="${lcEsc(c.url_default || "http://127.0.0.1:포트/v1")}" aria-label="주소" />` +
      `<div class="lc-row lc-btns"><button type="button" class="text-btn text-btn-sm" data-lc-act="url-save">주소 저장</button></div>` +
      `<div class="lc-note">서고 .env에 저장됩니다.${c.url_default ? ` 비우면 기본 주소(${lcEsc(c.url_default)}).` : ""}</div></div>`;
  }
  if (p.provider_id === "openai_oauth") html += `<div data-lc-slot="oauth"></div>`;
  if (p.provider_id === "ollama") html += `<div data-lc-slot="ollama-check"></div>`;
  if (!c.key_id && p.status !== "ready" && (p.setup_steps || []).length) {
    // 설치·실행 순서는 처음 한 번 읽는 글이라 접어 둔다
    html +=
      `<details class="lc-adv"><summary>설정 방법</summary><ol class="settings-llm-steps">` +
      p.setup_steps.map((s) => `<li>${lcEsc(s)}</li>`).join("") +
      `</ol></details>`;
  }
  return html || `<div class="lc-note">이 연결은 넣을 것이 없습니다.</div>`;
}

/** 판정 칸(#lc-judge)을 숨은 집으로 돌려 둔다 — ③을 다시 그리면 그 안의 요소가 사라지므로 먼저. */
function lcParkJudge() {
  const judge = document.getElementById("lc-judge");
  const home = document.getElementById("lc-judge-home");
  if (judge && home && judge.parentElement !== home) home.appendChild(judge);
}

/** 사람이 치던 칸(키·주소·모델 이름)을 다시 그리기 전에 챙긴다. */
function lcKeepTyped(root) {
  const kept = {};
  root.querySelectorAll("input.lc-key-input, input[data-lc-keep]").forEach((el) => {
    if (el.id && el.value !== el.defaultValue) kept[el.id] = el.value;
  });
  return kept;
}

function lcRestoreTyped(kept) {
  for (const [id, v] of Object.entries(kept || {})) {
    const el = document.getElementById(id);
    if (el) el.value = v;
  }
}

/** 그린 HTML의 자리(data-lc-slot)에 다른 파일의 단추 줄을 넣는다. */
function lcFillSlots(root, p) {
  const c = p.connection || {};
  const slot = (name) => root.querySelector(`[data-lc-slot="${name}"]`);
  const ks = lcState.keyState || {};
  const bk = slot("browser-key");
  if (bk && c.key_id) {
    bk.appendChild(
      lcBrowserKeyRow(c.key_id, `${p.display_name} 키`, c.key_placeholder || "키", ks[c.key_id] || {}, c.help_url),
    );
  }
  const oa = slot("oauth");
  if (oa && typeof _oauthRow === "function") oa.appendChild(_oauthRow());
  const oc = slot("ollama-check");
  if (oc && typeof _ollamaRow === "function") oc.appendChild(_ollamaRow());
  const op = slot("ollama-pull");
  if (op && typeof _ollamaPullRow === "function" && p.status !== "offline") op.appendChild(_ollamaPullRow(p));
  const jd = slot("judge");
  const judge = document.getElementById("lc-judge");
  if (jd && judge) {
    jd.appendChild(judge);
    judge.hidden = false;
  }
}

/** 지금 상태로 ①~④와 「자동」 순서를 그린다. */
function lcRender() {
  const root = document.getElementById("settings-llm-accounts");
  if (!root) return;
  const el = (id) => document.getElementById(id);
  lcParkJudge();
  const kept = lcKeepTyped(root);
  const ps = lcState.providers;
  if (!ps.length) {
    el("lc-pick").innerHTML = '<div class="placeholder">등록된 연결이 없습니다.</div>';
    for (const id of ["lc-key", "lc-model", "lc-check", "lc-auto-order"]) el(id).innerHTML = "";
    return;
  }
  const sel = lcPickDefault(ps, lcState.selected || lcRemembered());
  lcState.selected = sel;
  const p = ps.find((x) => x.provider_id === sel);
  el("lc-pick").innerHTML = lcPickHtml(lcGroupConnections(ps), sel);
  el("lc-key").innerHTML = lcKeyStepHtml(p);
  el("lc-model").innerHTML = "";
  el("lc-check").innerHTML = lcCheckHtml(p, lcAutoIds(ps), lcState.keyState);
  const order = lcState.keyState.llm_auto_order;
  el("lc-auto-order").innerHTML = lcAutoHtml(ps, !!(order && order.set));
  lcFillSlots(root, p);
  lcRenderModel();
  lcRestoreTyped(kept);
}

/**
 * ③만 다시 그린다 — 모델 목록(/api/llm/models)은 공급자마다 목록을 받느라 수십 초 걸릴 수 있어
 * ①②④를 먼저 그리고 목록이 오면 이 칸만 채운다(②에 치던 키가 사라지지 않게).
 */
function lcRenderModel() {
  const box = document.getElementById("lc-model");
  const p = lcState.providers.find((x) => x.provider_id === lcState.selected);
  if (!box || !p) return;
  lcParkJudge();
  const kept = lcKeepTyped(box);
  const choices = lcModelChoices(p.provider_id, lcState.models);
  box.innerHTML = lcModelHtml(p, choices, lcState.keyState, !!lcState.manual[p.provider_id], lcState.modelsLoading);
  lcFillSlots(box, p);
  lcRestoreTyped(kept);
}

/** 연결 하나를 고른다 — 다른 화면(「말로 지시」의 키 안내)도 부른다. */
function lcSelectConnection(id) {
  lcState.selected = id;
  try {
    window.localStorage.setItem(LC_CONST.selectedStorage, id);
  } catch (_) {
    /* 기억하지 못해도 이번에는 고른다 */
  }
  if (lcState.providers.length) lcRender();
  else llmConnLoad();
}

/**
 * 서고 .env에 저장(주소·기본 모델·추론 강도·「자동」 순서). 입력: {칸 이름: 값}, 성공 알림.
 * 출력: 성공 여부. 성공하면 llm-accounts-changed를 쏴 연결·모델 목록을 다시 받는다.
 */
async function lcPost(payload, okMessage) {
  lcState.busy = true;
  try {
    const res = await fetch("/api/settings/llm-keys", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      // 서버 검사(400)는 error, FastAPI 형식 검사(422)는 detail(목록)에 까닭을 싣는다
      const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : data.detail;
      throw new Error(data.error || detail || `HTTP ${res.status}`);
    }
    lcToast(okMessage, "success");
    // 저장 응답이 곧 새 .env 상태다 — 연결 목록을 다시 받기(느리다) 전에 ③의 《「자동」에서 쓰는 모델》을
    // 바로 고친다. 안 그러면 방금 고른 모델과 다른 이름이 몇 초 동안 보였다(2026-11-29 headless 실측)
    if (data && data.keys) {
      lcState.keyState = data.keys;
      lcRenderModel();
    }
    document.dispatchEvent(new CustomEvent("llm-accounts-changed"));
    return true;
  } catch (e) {
    lcToast(`저장하지 못했습니다: ${e.message}`, "error");
    return false;
  } finally {
    lcState.busy = false;
  }
}

function lcSaveAuto(ids) {
  const value = lcAutoOrderValue(ids);
  return lcPost(
    { llm_auto_order: value },
    value ? "「자동」 순서를 저장했습니다." : "「자동」 순서를 비웠습니다 — 앱 기본 순서로 돌아갑니다.",
  );
}

/** 단추 하나(data-lc-act)를 눌렀을 때. */
function lcAct(act, el) {
  if (lcState.busy) return;
  const p = lcState.providers.find((x) => x.provider_id === lcState.selected);
  const c = (p && p.connection) || {};
  const ids = lcAutoIds(lcState.providers);
  if (act === "pick") lcSelectConnection(el.dataset.id);
  else if (act === "url-save") {
    const v = (document.getElementById("lc-url-input")?.value || "").trim();
    if (v && !/^https?:\/\//i.test(v)) {
      lcToast("주소는 http:// 또는 https://로 시작해야 합니다.", "warning");
      return;
    }
    lcPost({ [c.url_field]: v }, v ? "주소를 저장했습니다." : "주소를 지웠습니다 — 기본 주소로 갑니다.");
  } else if (act === "model-save") {
    const v = (document.getElementById("lc-model-input")?.value || "").trim();
    lcPost({ [c.model_field]: v }, v ? "모델을 저장했습니다." : "모델을 비웠습니다.");
  } else if (act === "model-manual" || act === "model-list") {
    lcState.manual[lcState.selected] = act === "model-manual";
    lcRender();
  } else if (act === "auto-up" || act === "auto-down" || act === "auto-remove") {
    lcSaveAuto(lcAutoMove(ids, el.dataset.id, act.slice(5)));
  } else if (act === "auto-add") {
    const id = document.getElementById("lc-auto-add")?.value;
    if (id) lcSaveAuto(lcAutoMove(ids, id, "add"));
  } else if (act === "auto-reset") {
    lcPost({ llm_auto_order: "" }, "앱 기본 순서로 되돌렸습니다.");
  }
}

/** 드롭다운(data-lc-change)을 바꿨을 때 — 고르면 바로 저장한다. 실패하면 앞 값으로 되돌린다. */
async function lcChange(kind, el) {
  const p = lcState.providers.find((x) => x.provider_id === lcState.selected);
  const c = (p && p.connection) || {};
  const field = kind === "effort" ? el.dataset.field : c.model_field;
  if (!field) return;
  el.disabled = true;
  const ok = await lcPost({ [field]: el.value }, kind === "effort" ? "추론 강도를 저장했습니다." : "기본 모델을 저장했습니다.");
  if (!ok) el.value = el.dataset.saved || "";
  el.disabled = false;
}

function lcBind(root) {
  if (lcState.bound) return;
  lcState.bound = true;
  // 「자동」 순서 칸은 ①~④ 상자 밖(아래 별도 제목)에 있다 — 거기도 같은 단추 규약으로 잇는다
  const auto = document.getElementById("lc-auto-order");
  for (const box of [root, auto]) {
    if (!box) continue;
    box.addEventListener("click", (ev) => {
      const t = ev.target.closest("[data-lc-act]");
      if (t && box.contains(t) && !t.disabled) lcAct(t.dataset.lcAct, t);
    });
  }
  root.addEventListener("change", (ev) => {
    const t = ev.target.closest("[data-lc-change]");
    if (t && root.contains(t)) lcChange(t.dataset.lcChange, t);
  });
  root.addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter") return;
    if (ev.target.id === "lc-url-input") lcAct("url-save", ev.target);
    else if (ev.target.id === "lc-model-input") lcAct("model-save", ev.target);
  });
}

/**
 * 연결·키 상태·모델 목록을 받아 그린다. 설정을 열 때, 「다시 확인」, 저장 뒤에 부른다.
 * 한 번 불러 보는 LLM 호출은 하지 않는다 — /api/llm/accounts는 닿는가·키가 있는가만 본다.
 */
async function llmConnLoad() {
  const root = document.getElementById("settings-llm-accounts");
  if (!root) return;
  lcBind(root);
  const gen = ++lcState.gen;
  let accounts;
  let keys = {};
  // 모델 목록은 따로 기다린다(느리다) — 오면 ③만 다시 그린다
  lcState.modelsLoading = true;
  fetch("/api/llm/models")
    .then((r) => (r.ok ? r.json() : []))
    .catch(() => [])
    .then((models) => {
      if (gen !== lcState.gen) return;
      lcState.models = Array.isArray(models) ? models : [];
      lcState.modelsLoading = false;
      lcRenderModel();
    });
  try {
    const [ar, kr] = await Promise.all([
      fetch("/api/llm/accounts"),
      fetch("/api/settings/llm-keys").catch(() => null),
    ]);
    if (!ar.ok) throw new Error(`HTTP ${ar.status}`);
    accounts = await ar.json();
    if (kr && kr.ok) keys = (await kr.json()).keys || {};
  } catch (e) {
    if (gen === lcState.gen) {
      const pick = document.getElementById("lc-pick");
      if (pick) pick.innerHTML = `<div class="placeholder">연결 상태를 확인하지 못했습니다: ${lcEsc(e.message)}</div>`;
    }
    return;
  }
  if (gen !== lcState.gen) return; // 더 새 요청이 있다
  lcState.providers = accounts.providers || [];
  lcState.keyState = keys;
  lcRender();
  // 《확인 중》(Ollama가 쓸 모델을 뒤에서 고르는 중)이면 몇 초 뒤 다시 받는다(최대 3번)
  if (lcState.providers.some((p) => p.status === "checking")) {
    lcState.recheck += 1;
    if (lcState.recheck <= 3) setTimeout(llmConnLoad, 3000);
  } else {
    lcState.recheck = 0;
  }
}

// 키·설정을 바꾸면(이 화면·마법사·OAuth 로그인 완료) 다시 받는다. 겹친 신호는 한 번으로 묶는다
let _lcReloadTimer = null;
document.addEventListener("llm-accounts-changed", () => {
  if (!document.getElementById("settings-llm-accounts")) return;
  clearTimeout(_lcReloadTimer);
  _lcReloadTimer = setTimeout(llmConnLoad, 150);
});

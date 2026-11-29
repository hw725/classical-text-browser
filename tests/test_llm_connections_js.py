"""설정 「LLM 연결」 화면 — ① 연결 고르기 → ② 키·주소 → ③ 모델 → ④ 확인 (2026-11-29 재구성).

무엇을 지키는가(사용자 결정, 바꾸지 않는다):
    1. 연결을 종류로 묶어 보인다 — 자사 전용 / 중계 / 이 PC에서 도는 것 / 구독 로그인. 묶음은
       서버가 준 `group`을 쓴다(화면이 표를 따로 두지 않는다).
    2. 모델 칸은 목록을 받을 수 있으면 드롭다운, 못 받으면(호환 주소 등) 직접 입력. Ollama는 받아 둔
       모델만 드롭다운에 보인다.
    3. 키는 이 브라우저(localStorage `ctb.llmKeys`)에 둔다. 화면에 키 값을 다시 그리지 않는다(끝 4글자만).
       서고 .env에 키가 있으면 《브라우저 키가 먼저 쓰인다》를 알린다.
    4. 「자동」 순서를 위·아래로 옮기고 넣고 빼면 `llm_auto_order` 문자열이 된다. 비우면 앱 기본 순서.
    5. 이미지 입력 여부가 모름(`vision: null`)인 모델은 이미지용 목록에서 빼지 않고 《모름》으로 보인다.
    6. 화면에 넣는 서버·사용자 값(모델 이름·안내문)은 이스케이프한다.

화면 JS의 실제 함수를 잘라 node로 돌린다(tests/js_harness.py) — 베끼면 화면과 시험이 갈라진다.
바깥 네트워크·실제 LLM은 부르지 않는다.
"""

# ruff: noqa: E501 — 스텁·본문 JS를 그대로 넣은 문자열이라 줄 길이 규칙을 이 파일에서는 끈다

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.js_harness import run_js

REPO = Path(__file__).resolve().parent.parent
JS = "llm-connections.js"
SECRET = "sk-test-SECRETVALUE-9876"

PURE = [
    "LC_CONST",
    "LC_GROUP_INFO",
    "LC_STATUS_LABEL",
    "LC_BILLING_LABEL",
    "lcEsc",
    "lcGroupConnections",
    "lcPickHtml",
    "lcKeysRead",
    "lcKeySave",
    "lcKeyRemove",
    "lcKeyHint",
    "lcKeyHtml",
    "lcModelChoices",
    "lcModelMode",
    "lcVisionTag",
    "lcModelHtml",
    "lcCheckHtml",
    "lcNextStep",
    "lcAutoIds",
    "lcAutoMove",
    "lcAutoOrderValue",
    "lcAutoHtml",
]

SETUP = r"""
const store = {};
globalThis.window = {
  localStorage: {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: (k) => { delete store[k]; },
  },
};
const conn = (o) => Object.assign({
  key_id: null, key_required: false, key_placeholder: "", help_url: null, url_field: null,
  url_value: null, url_default: null, model_field: null, model_list: true, builtin_model: null,
  overflow_only: false,
}, o || {});
const P = (id, group, extra) => Object.assign({
  provider_id: id, display_name: id, group, in_auto: true, status: "ready", note: "",
  billing_model: "metered", setup_kind: "env_key", setup_steps: [], connection: conn(),
}, extra || {});
const PROVIDERS = [
  P("ollama", "local", { connection: conn({ url_field: "ollama_url", model_field: "ollama_text_model",
    builtin_model: "kimi-k3:cloud", url_default: "http://127.0.0.1:11434" }) }),
  P("openai_oauth", "signin", { connection: conn({ model_field: "openai_oauth_model", builtin_model: "gpt-6.1-sol" }) }),
  P("claude_cli", "signin", { connection: conn({ model_list: false, model_field: "claude_cli_model", builtin_model: "claude (CLI 기본)", overflow_only: true }) }),
  P("gemini", "vendor", { connection: conn({ key_id: "gemini", key_required: true, model_field: "gemini_model", builtin_model: "gemini-2.5-flash" }) }),
  P("openai", "vendor", { connection: conn({ key_id: "openai", key_required: true, model_field: "openai_model", builtin_model: "gpt-5.4-mini" }) }),
  P("anthropic", "vendor", { connection: conn({ key_id: "anthropic", key_required: true, model_field: "anthropic_model", builtin_model: "claude-sonnet-5" }) }),
  P("openrouter", "relay", { in_auto: false, connection: conn({ key_id: "openrouter", key_required: true, model_field: "openrouter_model" }) }),
  P("lmstudio", "local", { in_auto: false, connection: conn({ url_field: "lmstudio_url", model_field: "lmstudio_model",
    url_default: "http://127.0.0.1:1234/v1" }) }),
  P("openai_compat", "relay", { in_auto: false, connection: conn({ key_id: "openai_compat", url_field: "openai_compat_url",
    model_field: "openai_compat_model", model_list: false }) }),
];
const byId = (id) => PROVIDERS.find((p) => p.provider_id === id);
"""


def _run(tmp_path, body: str) -> dict:
    return run_js(tmp_path, JS, PURE, SETUP, body)


# ── 1. 종류로 묶기 ──────────────────────────────────────────────────────


def test_groups_by_kind_in_fixed_order(tmp_path):
    r = _run(
        tmp_path,
        """
        const g = lcGroupConnections(PROVIDERS);
        const html = lcPickHtml(g, "openrouter");
        console.log(JSON.stringify({
          ids: g.map((x) => x.id),
          items: g.map((x) => x.items.map((p) => p.provider_id)),
          titles: g.map((x) => x.title),
          descs: g.map((x) => x.desc),
          html,
          empty: lcGroupConnections([P("x", "relay")]).map((x) => x.id),
          unknown: lcGroupConnections([P("y", "???")]).map((x) => x.id),
        }));
        """,
    )
    assert r["ids"] == ["vendor", "relay", "local", "signin"]
    assert r["items"] == [
        ["gemini", "openai", "anthropic"],
        ["openrouter", "openai_compat"],
        ["ollama", "lmstudio"],
        ["openai_oauth", "claude_cli"],
    ]
    assert r["titles"] == ["자사 전용", "중계", "이 PC에서 도는 것", "구독 로그인"]
    assert all(r["descs"]) and len(set(r["descs"])) == 4
    # 빈 묶음은 보이지 않는다. 모르는 묶음은 자사 전용으로
    assert r["empty"] == ["relay"] and r["unknown"] == ["vendor"]
    # 고른 연결 하나만 눌린 상태
    assert r["html"].count('aria-pressed="true"') == 1
    assert re.search(r'data-id="openrouter"[^>]*aria-pressed="true"', r["html"])


def test_vendor_and_relay_difference_is_said_in_one_line():
    html = (REPO / "src" / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="lc-relay-note"' in html
    line = re.search(r'id="lc-relay-note"[^>]*>(.*?)</div>', html, re.S).group(1)
    assert "자사 전용" in line and "중계" in line


# ── 2. 드롭다운과 직접 입력 ───────────────────────────────────────────────


def test_model_mode_dropdown_or_input(tmp_path):
    r = _run(
        tmp_path,
        """
        const list = [{ name: "a/b", vision: true }];
        console.log(JSON.stringify({
          openrouter: lcModelMode(byId("openrouter"), list, false),
          openrouterManual: lcModelMode(byId("openrouter"), list, true),
          lmstudioEmpty: lcModelMode(byId("lmstudio"), [], false),
          compat: lcModelMode(byId("openai_compat"), list, false),
          anthropic: lcModelMode(byId("anthropic"), list, false),
          anthropicNoList: lcModelMode(byId("anthropic"), [], false),
          cli: lcModelMode(byId("claude_cli"), [], false),
          unknown: lcModelMode(P("fake", "vendor"), list, false),
        }));
        """,
    )
    assert r == {
        "openrouter": "dropdown",
        "openrouterManual": "input",
        "lmstudioEmpty": "input",
        "compat": "input",  # 목록을 못 받는 연결
        # 자사 전용도 ③에서 고른다(2026-11-29) — 목록이 있으면 드롭다운, 키가 없어 목록이 비면 입력
        "anthropic": "dropdown",
        "anthropicNoList": "input",
        "cli": "input",  # 목록을 받을 길이 없다
        "unknown": "fixed",  # 칸 정의가 없는 공급자만
    }


def test_every_real_connection_has_a_model_field(monkeypatch, tmp_path):
    """「기본 모델은 앱이 정합니다」만 보이는 연결이 남지 않는다 — 실제 공급자 전부가 저장 칸을 낸다."""
    from app.routers.llm_ocr import _connection_info
    from llm.config import LlmConfig
    from llm.router import LlmRouter

    monkeypatch.setenv("CTB_CONFIG_DIR", str(tmp_path / "cfg"))
    router = LlmRouter(LlmConfig())
    missing = [p.provider_id for p in router.all_providers() if not _connection_info(p)["model_field"]]
    assert missing == []


def test_vendor_default_model_reads_library_env(monkeypatch, tmp_path):
    """③에서 저장한 값(서고 .env)이 「자동」 호출의 모델이 된다. 비우면 앱 기본."""
    from llm.config import LlmConfig
    from llm.router import LlmRouter

    for name in ("ANTHROPIC_MODEL", "OPENAI_MODEL", "GEMINI_MODEL", "CLAUDE_CLI_MODEL", "OPENAI_OAUTH_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CTB_CONFIG_DIR", str(tmp_path / "cfg"))
    cfg = LlmConfig()
    cfg._env_cache = {}
    router = LlmRouter(cfg)
    get = router._get_provider
    builtin = {pid: get(pid).default_model() for pid in ("anthropic", "openai", "gemini", "openai_oauth")}
    assert builtin["anthropic"] == get("anthropic").DEFAULT_MODEL
    assert builtin["openai"] == get("openai").DEFAULT_MODEL
    assert builtin["gemini"] == get("gemini").DEFAULT_MODEL
    cfg._env_cache = {
        "ANTHROPIC_MODEL": "claude-opus-5", "OPENAI_MODEL": "gpt-x", "GEMINI_MODEL": "gemini-x",
        "CLAUDE_CLI_MODEL": "opus",
    }
    assert get("anthropic").default_model() == "claude-opus-5"
    assert get("openai").default_model() == "gpt-x"
    assert get("gemini").default_model() == "gemini-x"
    assert get("claude_cli").default_model() == "opus"
    # OpenAI 계정(OAuth)은 자기 칸(OPENAI_OAUTH_MODEL)을 읽는다 — OPENAI_MODEL에 끌려가지 않는다(D-143)
    assert get("openai_oauth").default_model() == builtin["openai_oauth"]


def test_vendor_model_saves_to_library_env(tmp_path):
    """POST /api/settings/llm-keys가 새 칸 넷을 서고 .env에 쓰고, 값은 비밀이 아니라 그대로 돌려준다."""
    from core.env_settings import read_status, write_values

    write_values(tmp_path, {"anthropic_model": "claude-opus-5", "openai_model": "gpt-x",
                            "gemini_model": "gemini-x", "claude_cli_model": "opus"})
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    for line in ("ANTHROPIC_MODEL=claude-opus-5", "OPENAI_MODEL=gpt-x", "GEMINI_MODEL=gemini-x",
                 "CLAUDE_CLI_MODEL=opus"):
        assert line in text
    st = read_status(tmp_path)
    assert st["keys"]["anthropic_model"]["value"] == "claude-opus-5"
    import pytest

    with pytest.raises(ValueError):
        write_values(tmp_path, {"openai_model": "bad name with space"})
    from app.routers.library import LlmKeysRequest

    assert {"anthropic_model", "openai_model", "gemini_model", "claude_cli_model"} <= set(
        LlmKeysRequest.model_fields
    )


def test_dropdown_has_switch_to_input_and_input_has_save(tmp_path):
    r = _run(
        tmp_path,
        """
        const ks = { openrouter_model: { set: true, value: "x/old" } };
        const choices = [{ name: "a/b", vision: true }, { name: "c/d", vision: false }];
        const dd = lcModelHtml(byId("openrouter"), choices, ks, false);
        const inp = lcModelHtml(byId("openai_compat"), [], { openai_compat_model: { value: "m1" } }, false);
        console.log(JSON.stringify({ dd, inp }));
        """,
    )
    assert "<select" in r["dd"] and 'data-lc-act="model-manual"' in r["dd"]
    assert "x/old (목록에 없음)" in r["dd"]  # 저장값이 목록에 없어도 사라지지 않는다
    assert "<select" not in r["inp"] and 'data-lc-act="model-save"' in r["inp"]
    assert 'value="m1"' in r["inp"]


def test_ollama_shows_only_pulled_models(tmp_path):
    """Ollama 드롭다운은 /api/llm/models의 Ollama 항목(= /api/tags, 받아 둔 것)만. 은퇴·조회 실패·남의 것은 뺀다."""
    r = _run(
        tmp_path,
        """
        const models = [
          { provider: "ollama", model: "kimi-k3:cloud", available: true, vision: false },
          { provider: "ollama", model: "qwen3-vl:4b", available: true, vision: true },
          { provider: "ollama", model: "old:cloud", available: false, vision: false },  // 은퇴
          { provider: "ollama", model: "(조회 실패)", available: false, vision: false },
          { provider: "gemini", model: "gemini-2.5-flash", available: true, vision: true },
        ];
        const ch = lcModelChoices("ollama", models);
        const html = lcModelHtml(byId("ollama"), ch, {}, false);
        console.log(JSON.stringify({ names: ch.map((m) => m.name), html }));
        """,
    )
    assert r["names"] == ["kimi-k3:cloud", "qwen3-vl:4b"]
    assert "old:cloud" not in r["html"] and "gemini" not in r["html"]
    assert "받아 둔 모델만" in r["html"]
    assert 'data-lc-slot="ollama-pull"' in r["html"]  # 더 받기는 접힌 자리에 남는다


def test_judge_model_lives_inside_openrouter(tmp_path):
    r = _run(
        tmp_path,
        """
        const ch = [{ name: "a/b", vision: true }];
        console.log(JSON.stringify({
          or: lcModelHtml(byId("openrouter"), ch, {}, false),
          lm: lcModelHtml(byId("lmstudio"), ch, {}, false),
        }));
        """,
    )
    assert "일반 모델" in r["or"] and "판정 모델" in r["or"]
    assert 'data-lc-slot="judge"' in r["or"]
    assert 'data-lc-slot="judge"' not in r["lm"]


# ── 3. 브라우저 키 ─────────────────────────────────────────────────────────


def test_browser_key_save_and_clear(tmp_path):
    r = _run(
        tmp_path,
        f"""
        store["ctb.llmKeys"] = JSON.stringify({{ gemini: "AIza-keep-1111" }});
        const a = lcKeySave("openai", "  {SECRET}  ");
        const afterSave = JSON.parse(store["ctb.llmKeys"]);
        const hint = lcKeyHint("openai");
        const bad = lcKeySave("openai", "키 에 공백");
        const empty = lcKeySave("openai", "   ");
        lcKeyRemove("openai");
        const afterClear = JSON.parse(store["ctb.llmKeys"]);
        lcKeyRemove("gemini");
        const gone = "ctb.llmKeys" in store;
        store["ctb.llmKeys"] = "not json";
        const broken = lcKeysRead();
        console.log(JSON.stringify({{ a, afterSave, hint, bad, empty, afterClear, gone, broken }}));
        """,
    )
    assert r["a"]["ok"] is True
    assert r["afterSave"] == {"gemini": "AIza-keep-1111", "openai": SECRET}  # 다른 키는 그대로
    assert r["hint"] == "…" + SECRET[-4:]
    assert r["bad"]["ok"] is False and r["bad"]["error"]
    assert r["empty"]["ok"] is False
    assert r["afterClear"] == {"gemini": "AIza-keep-1111"}
    assert r["gone"] is False  # 마지막 키를 지우면 항목째 지운다
    assert r["broken"] == {}


def test_key_is_never_redrawn(tmp_path):
    r = _run(
        tmp_path,
        f"""
        lcKeySave("openai", "{SECRET}");
        const withServer = lcKeyHtml("openai", "OpenAI 키", "sk-…", {{ set: true, hint: "…wxyz" }}, null);
        const noServer = lcKeyHtml("openai", "OpenAI 키", "sk-…", {{ set: false, hint: "" }}, null);
        lcKeyRemove("openai");
        const none = lcKeyHtml("openai", "OpenAI 키", "sk-…", {{ set: false }}, null);
        console.log(JSON.stringify({{ withServer, noServer, none }}));
        """,
    )
    for html in (r["withServer"], r["noServer"]):
        assert SECRET not in html and SECRET[:-4] not in html
        assert "…" + SECRET[-4:] in html
    assert "키는 이 브라우저에만 저장됩니다" in r["noServer"]
    assert "이 브라우저에서 지우기" in r["noServer"]
    assert "서버에 저장된 키가 있습니다" in r["withServer"]
    assert "브라우저 키를 넣으면 그것이 먼저 쓰입니다" in r["withServer"]
    assert "서버에 저장된 키가 있습니다" not in r["noServer"]
    # 서버 저장은 접힌 고급 항목 — 기본은 브라우저
    assert "<details" in r["noServer"] and "서버(.env)에 저장" in r["noServer"]
    # 브라우저 키가 없으면 지우기 단추 자체가 없다(2026-11-29 — 흐린 단추도 두지 않는다)
    assert 'data-lck="clear"' not in r["none"]
    assert 'data-lck="clear"' in r["noServer"]
    # 260px 사이드바: 입력 칸은 한 줄 전체, 단추는 그 아래 줄 — 입력과 단추가 같은 줄(.lc-row)에 있지 않다
    for html in (r["noServer"], r["none"]):
        assert re.search(r'<input[^>]*class="[^"]*lc-full', html)
        assert not re.search(r'<div class="lc-row[^"]*"><input', html)
        assert re.search(r'class="lc-row lc-btns"><button[^>]*data-lck="save"', html)
    # 상태 글은 한 줄(.lc-note 하나에 저장 여부와 《이 브라우저에만》)
    assert "저장된 키 없음" not in r["none"]
    # 공용 PC 경고·저장 차단 같은 장치는 넣지 않는다(사용자 결정)
    assert "공용" not in r["noServer"]


# ── 4. 「자동」 순서 ───────────────────────────────────────────────────────


def test_auto_order_editing_yields_setting_string(tmp_path):
    r = _run(
        tmp_path,
        """
        let ids = lcAutoIds(PROVIDERS);
        const start = ids.slice();
        ids = lcAutoMove(ids, "gemini", "up");
        const up = lcAutoOrderValue(ids);
        ids = lcAutoMove(ids, "ollama", "down");
        const down = lcAutoOrderValue(ids);
        ids = lcAutoMove(ids, "claude_cli", "remove");
        ids = lcAutoMove(ids, "openrouter", "add");
        ids = lcAutoMove(ids, "openrouter", "add");  // 두 번 넣어도 한 번
        const added = lcAutoOrderValue(ids);
        const topUp = lcAutoOrderValue(lcAutoMove(ids, ids[0], "up"));
        const lastDown = lcAutoOrderValue(lcAutoMove(ids, ids[ids.length - 1], "down"));
        let all = ids.slice();
        for (const id of ids) all = lcAutoMove(all, id, "remove");
        const html = lcAutoHtml(PROVIDERS, false);
        console.log(JSON.stringify({ start, up, down, added, topUp, lastDown, emptied: lcAutoOrderValue(all), html }));
        """,
    )
    assert r["start"] == ["ollama", "openai_oauth", "claude_cli", "gemini", "openai", "anthropic"]
    assert r["up"] == "ollama,openai_oauth,gemini,claude_cli,openai,anthropic"
    assert r["down"] == "openai_oauth,ollama,gemini,claude_cli,openai,anthropic"
    assert r["added"] == "openai_oauth,ollama,gemini,openai,anthropic,openrouter"
    assert r["topUp"] == r["added"] and r["lastDown"] == r["added"]
    assert r["emptied"] == ""
    html = r["html"]
    # 자동에 든 것은 순서대로, 새 셋은 넣기 목록에만
    assert html.index('data-id="ollama"') < html.index('data-id="anthropic"')
    assert 'data-lc-act="auto-up"' in html and 'data-lc-act="auto-down"' in html
    assert 'data-lc-act="auto-remove"' in html and 'data-lc-act="auto-add"' in html
    add_sel = re.search(r'<select id="lc-auto-add".*?</select>', html, re.S).group(0)
    assert set(re.findall(r'value="([^"]+)"', add_sel)) == {"openrouter", "lmstudio", "openai_compat"}
    assert "앱 기본 순서" in html  # 비우면 기본 순서로 돌아간다고 알린다
    assert "넘칠 때만" in html  # claude_cli


# ── 5. 이미지 입력 여부 모름 ──────────────────────────────────────────────


def test_vision_unknown_is_labelled_not_dropped(tmp_path):
    r = _run(
        tmp_path,
        """
        const html = lcModelHtml(byId("lmstudio"),
          [{ name: "local-a", vision: null }, { name: "local-b", vision: true }], {}, false);
        console.log(JSON.stringify({ t: lcVisionTag(true), f: lcVisionTag(false), n: lcVisionTag(null),
          u: lcVisionTag(undefined), html }));
        """,
    )
    assert "이미지 입력 여부 모름" in r["n"] and "이미지 입력 여부 모름" in r["u"]
    assert r["f"] == "" and "비전" in r["t"]
    assert "local-a" in r["html"] and "이미지 입력 여부 모름" in r["html"]


_WS_SETUP = r"""
globalThis.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
globalThis.window = { showToast: () => {} };
globalThis.showToast = () => {};
globalThis.document = { createElement: () => ({ value: "", textContent: "", disabled: false, title: "" }) };
function makeSelect(id, visionOnly) {
  return {
    id, dataset: {}, options: [], _value: "",
    get value() { return this._value; }, set value(v) { this._value = v; },
    hasAttribute: (a) => visionOnly && a === "data-vision-only", getAttribute: () => null,
    set innerHTML(h) { this.options = [{ value: "auto", textContent: "자동" }]; this._value = "auto"; },
    appendChild(o) { this.options.push(o); },
    addEventListener() {},
  };
}
const MODELS = [
  { provider: "lmstudio", model: "local-a", display: "LM Studio — local-a", available: true, cost: "free", vision: null },
  { provider: "openrouter", model: "x/text", display: "OpenRouter — x/text", available: true, cost: "paid", vision: false },
  { provider: "openrouter", model: "x/vl", display: "OpenRouter — x/vl", available: true, cost: "paid", vision: true },
];
"""


def test_work_screen_vision_select_keeps_unknown(tmp_path):
    """작업 화면 「모델」 칸(이미지용)은 《모름》을 빼지 않는다 — 전에는 `!m.vision`으로 빠졌다."""
    r = run_js(
        tmp_path,
        "workspace.js",
        ["_fillLlmSelect", "_restoreLlmChoice", "_llmChoiceLoad", "_llmChoiceSave"],
        _WS_SETUP,
        """
        const s = makeSelect("ocr-llm-model-select", true);
        _fillLlmSelect(s, MODELS);
        console.log(JSON.stringify(s.options.map((o) => [o.value, o.textContent])));
        """,
    )
    values = [v for v, _ in r]
    assert "lmstudio:local-a" in values and "openrouter:x/vl" in values
    assert "openrouter:x/text" not in values
    label = dict(r)["lmstudio:local-a"]
    assert "이미지 입력 여부 모름" in label


def test_extract_panel_keeps_unknown(tmp_path):
    r = run_js(
        tmp_path,
        "extract-panel.js",
        ["_loadExtractModels", "_billingLabel"],
        _WS_SETUP
        + r"""
        const sel = makeSelect("extract-model-select", false);
        globalThis.document.getElementById = (id) => (id === "extract-model-select" ? sel : null);
        globalThis.fetch = async () => ({ ok: true, json: async () => MODELS });
        """,
        """
        await _loadExtractModels();
        console.log(JSON.stringify(sel.options.map((o) => [o.value, o.textContent])));
        """,
    )
    values = [v for v, _ in r]
    assert "lmstudio:local-a" in values and "openrouter:x/vl" in values
    assert "openrouter:x/text" not in values
    assert "이미지 입력 여부 모름" in dict(r)["lmstudio:local-a"]


def test_extract_panel_billing_follows_model_cost(tmp_path):
    """과금 표시는 서버가 모델마다 정한 cost를 따른다 — LM Studio(이 PC)는 「종량」이 아니다."""
    r = run_js(
        tmp_path,
        "extract-panel.js",
        ["_billingLabel"],
        "",
        """
        console.log(JSON.stringify(["free", "subscription", "unknown", "paid", undefined].map(_billingLabel)));
        """,
    )
    assert r == ["로컬 무료", "구독 한도", "단가 모름", "종량 과금", "종량 과금"]
    src = (REPO / "src" / "app" / "static" / "js" / "extract-panel.js").read_text(encoding="utf-8")
    body = src[src.index("async function _loadExtractModels"):]
    body = body[: body.index("\n}\n")]
    assert "_billingLabel(m.cost)" in body and '"종량 과금"' not in body


def test_compat_status_says_what_is_missing(monkeypatch, tmp_path):
    """「OpenAI 호환 주소」는 키가 선택 — 모자란 것(주소·모델)을 말하고, 다 있으면 상태를 덮지 않는다."""
    from llm.config import LlmConfig
    from llm.providers.openai_compat_provider import LMSTUDIO, OPENAI_COMPAT, OpenAiCompatProvider

    for name in ("OPENAI_COMPAT_URL", "OPENAI_COMPAT_MODEL", "OPENAI_COMPAT_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CTB_CONFIG_DIR", str(tmp_path / "cfg"))
    cfg = LlmConfig()
    cfg._env_cache = {}
    p = OpenAiCompatProvider(cfg, OPENAI_COMPAT)
    assert p.status_override()[0] == "needs_url"
    cfg._env_cache = {"OPENAI_COMPAT_URL": "https://example.invalid/v1"}
    assert p.status_override()[0] == "needs_model"
    cfg._env_cache["OPENAI_COMPAT_MODEL"] = "m1"
    assert p.status_override() is None  # 키 없이도 쓸 수 있음 — 일반 규칙(ready)
    assert OpenAiCompatProvider(cfg, LMSTUDIO).status_override() is None  # 다른 둘은 그대로


def test_compat_ready_without_key_in_accounts(monkeypatch, tmp_path):
    """accounts 조립부가 덮어쓰기를 반영한다 — 주소·모델만 있으면 「키 필요」가 아니라 연결됨."""
    import asyncio

    from app.routers import llm_ocr
    from llm.config import LlmConfig
    from llm.providers.openai_compat_provider import OPENAI_COMPAT, OpenAiCompatProvider

    monkeypatch.setenv("CTB_CONFIG_DIR", str(tmp_path / "cfg"))
    for name in ("OPENAI_COMPAT_URL", "OPENAI_COMPAT_MODEL", "OPENAI_COMPAT_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    def make(env):
        cfg = LlmConfig()
        cfg._env_cache = env
        return OpenAiCompatProvider(cfg, OPENAI_COMPAT)

    class _R:
        def __init__(self, ps):
            self.providers = ps

        def all_providers(self):
            return self.providers

    out = {}
    for label, env in {
        "none": {},
        "url": {"OPENAI_COMPAT_URL": "https://example.invalid/v1"},
        "both": {"OPENAI_COMPAT_URL": "https://example.invalid/v1", "OPENAI_COMPAT_MODEL": "m1"},
    }.items():
        monkeypatch.setattr(llm_ocr, "_get_llm_router", lambda ps=[make(env)]: _R(ps), raising=False)
        res = asyncio.run(llm_ocr.api_llm_accounts())
        out[label] = res["providers"][0]["status"]
    assert out == {"none": "needs_url", "url": "needs_model", "both": "ready"}


# ── 6. 이스케이프 ──────────────────────────────────────────────────────────


def test_server_and_user_values_are_escaped(tmp_path):
    evil = '<img src=x onerror="alert(1)">'
    r = _run(
        tmp_path,
        f"""
        const evil = {json.dumps(evil)};
        const p = P("lmstudio", "local", {{ display_name: evil, note: evil, status: evil,
          connection: conn({{ url_field: "lmstudio_url", model_field: "lmstudio_model", url_value: evil }}) }});
        const out = {{
          pick: lcPickHtml(lcGroupConnections([p]), "lmstudio"),
          model: lcModelHtml(p, [{{ name: evil, vision: null }}], {{ lmstudio_model: {{ value: evil }} }}, false),
          modelInput: lcModelHtml(p, [], {{ lmstudio_model: {{ value: evil }} }}, true),
          check: lcCheckHtml(p, ["lmstudio"], {{}}),
          auto: lcAutoHtml([p], false),
          key: lcKeyHtml("openai", evil, evil, {{ set: true, hint: evil }}, "javascript:alert(1)"),
        }};
        console.log(JSON.stringify(out));
        """,
    )
    for name, html in r.items():
        assert "<img" not in html, (name, html)
        assert "javascript:" not in html, name
    assert "&lt;img" in r["model"] and "&lt;img" in r["check"] and "&lt;img" in r["pick"]


# ── 7. ④ 확인은 상태 표시만 ────────────────────────────────────────────────


def test_check_step_shows_status_without_calling(tmp_path):
    r = _run(
        tmp_path,
        """
        let called = 0;
        globalThis.fetch = () => { called++; };
        lcKeySave("openai", "sk-browser-1234");
        const p = Object.assign({}, byId("openai"), { status: "needs_key", note: "OpenAI: **키** 없음" });
        const html = lcCheckHtml(p, lcAutoIds(PROVIDERS), { openai: { set: true, hint: "…9999" } });
        const or = lcCheckHtml(byId("openrouter"), lcAutoIds(PROVIDERS), {});
        const ready = lcCheckHtml(byId("openai"), lcAutoIds(PROVIDERS), { openai: { set: true, hint: "…9999" } });
        const longNote = "OpenRouter (여러 회사 중계): 키가 없습니다 — 설정 ▸ LLM 연결에 넣으세요(OPENROUTER_API_KEY, 판정 모델과 같은 키).";
        const nk = lcCheckHtml(Object.assign({}, byId("openrouter"), { status: "needs_key", note: longNote }), [], {});
        const url = lcCheckHtml(Object.assign({}, byId("openai_compat"), { status: "needs_url" }), [], {});
        const model = lcCheckHtml(Object.assign({}, byId("openai_compat"), { status: "needs_model" }), [], {});
        console.log(JSON.stringify({ html, or, ready, nk, url, model, called }));
        """,
    )
    assert r["called"] == 0
    assert "키 필요" in r["html"] and "**" not in r["html"]
    assert "이 브라우저의 키" in r["ready"]  # 브라우저 키가 서버 키보다 먼저
    assert "「자동」 5번" in r["html"]
    assert "「자동」 밖" in r["or"]
    # 보이는 것은 두 줄(상태 + 다음에 할 일) — 환경변수 이름·긴 안내는 「자세히」 안
    visible = r["nk"].split("<details")[0]
    assert "OPENROUTER_API_KEY" not in visible and "OPENROUTER_API_KEY" in r["nk"]
    assert "② 칸에 키를 넣으세요" in visible
    assert visible.count('class="lc-note') <= 3  # 자동 순번 칸 + 다음 할 일
    assert "주소 필요" in r["url"] and "② 칸에 주소를" in r["url"]
    assert "모델 필요" in r["model"] and "③ 칸에 모델" in r["model"]


# ── 8. 서버가 주는 칸 정의 ─────────────────────────────────────────────────


def test_accounts_carry_connection_fields(monkeypatch, tmp_path):
    """화면이 칸을 정하는 값은 공급자가 준다 — 화면과 서버에 표를 두 번 적지 않는다."""
    from app.routers.llm_ocr import _connection_info
    from llm.config import LlmConfig
    from llm.router import LlmRouter

    for name in ("LLM_AUTO_ORDER", "OPENAI_COMPAT_URL", "LMSTUDIO_URL", "OLLAMA_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CTB_CONFIG_DIR", str(tmp_path / "cfg"))
    cfg = LlmConfig()
    cfg._env_cache = {"LMSTUDIO_URL": "http://127.0.0.1:4321/v1"}
    router = LlmRouter(cfg)
    info = {p.provider_id: _connection_info(p) for p in router.all_providers()}
    assert info["anthropic"]["key_id"] == "anthropic"
    assert info["anthropic"]["model_field"] == "anthropic_model"
    assert info["openai"]["model_field"] == "openai_model"
    assert info["gemini"]["model_field"] == "gemini_model"
    assert info["claude_cli"]["model_field"] == "claude_cli_model"
    # 키 칸 안내 글에 키 앞머리를 넣지 않는다 — accounts 응답의 유출 검사가 그것을 새는 키로 본다
    for c in info.values():
        for marker in ("sk-", "AIza"):
            assert marker not in (c["key_placeholder"] or "")
    assert info["openai"]["key_id"] == "openai"
    assert info["gemini"]["key_id"] == "gemini"
    assert info["openai_oauth"]["key_id"] is None  # 부모(OpenAI 키)를 물려받지 않는다
    assert info["openai_oauth"]["model_field"] == "openai_oauth_model"
    assert info["ollama"]["model_field"] == "ollama_text_model"
    assert info["ollama"]["url_field"] == "ollama_url"
    assert info["openrouter"]["key_id"] == "openrouter"
    assert info["openrouter"]["model_field"] == "openrouter_model" and info["openrouter"]["model_list"]
    assert info["lmstudio"]["url_value"] == "http://127.0.0.1:4321/v1"
    assert info["lmstudio"]["key_id"] is None
    assert info["openai_compat"]["model_list"] is False  # 직접 입력
    assert info["openai_compat"]["key_id"] == "openai_compat"
    assert info["claude_cli"]["overflow_only"] is True
    # 키 id는 서고 .env 저장 칸과 요청 머리가 같은 이름을 쓴다
    from core.env_settings import MANAGED_KEYS

    for pid, c in info.items():
        for field in ("key_id", "url_field", "model_field"):
            if c[field]:
                assert c[field] in MANAGED_KEYS, (pid, field, c[field])
    # Ollama는 《이 PC에서 도는 것》
    assert router._get_provider("ollama").group() == "local"


# ── 9. 조작 단추에 사람이 닿는가 ──────────────────────────────────────────


def test_settings_controls_are_reachable():
    from tests.test_ui_reachability import INDEX, WORKSPACE_JS, _Ancestry, assert_reachable

    parser = _Ancestry()
    html = INDEX.read_text(encoding="utf-8")
    parser.feed(html)
    js = WORKSPACE_JS.read_text(encoding="utf-8")
    m = re.search(r"panelSections\s*=\s*\{(.*?)\n\s*\};", js, re.S)
    sections = {
        name: re.findall(r'"([^"]+)"', body)
        for name, body in re.findall(r"(\w+)\s*:\s*\[([^\]]*)\]", m.group(1))
    }
    for cid in (
        "settings-llm-accounts", "lc-pick", "lc-key", "lc-model", "lc-check", "lc-auto-order",
        "btn-refresh-llm-accounts", "lc-judge", "btn-check-decision-models", "settings-decision-models",
    ):
        assert_reachable(cid, parser.ancestors, html, sections)
    # 네 단계가 차례로
    order = [html.index(f'id="{i}"') for i in ("lc-pick", "lc-key", "lc-model", "lc-check")]
    assert order == sorted(order)
    # 새 모듈이 적재된다
    assert 'src="/static/js/llm-connections.js' in html

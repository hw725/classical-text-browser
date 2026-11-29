"""OpenAI 호환 공통 프로바이더(OpenRouter·LM Studio·호환 주소)와 사용자가 정하는 「자동」 순서.

왜 이 시험이 있는가:
    OpenAI Chat Completions 꼴을 받는 곳은 많다(OpenRouter 중계, LM Studio, vLLM 같은 자체 서버).
    그 셋을 `OpenAiProvider`를 상속한 클래스 하나로 붙이되, 지키는 것이 서로 다르다.
      - 주소(base_url)가 실제로 그 클라이언트에 들어가는가.
      - 모델 목록을 OpenAI 정규식(`^gpt-5…`)으로 거르면 `vendor/model` 꼴이 다 사라진다.
      - 모델을 안 정했으면 아무 모델이나 부르지 않고 한국어로 멈춘다.
      - 원격 요청(다른 기기·터널)에서는 이 PC의 LM Studio·서버에 저장된 주소를 쓰지 않는다.
      - 「자동」 순서는 `LLM_AUTO_ORDER`가 없으면 예전 여섯 그대로이고, 새 셋은 고를 때만 쓰인다.

모든 시험은 가짜 클라이언트로 돈다 — 바깥 네트워크·실제 LLM·로컬 모델을 부르지 않는다.
"""

from __future__ import annotations

import asyncio
import logging

import httpx
import openai
import pytest
from openai.types import Model

from llm import credentials
from llm.config import LlmConfig
from llm.providers.base import LlmProviderError

OLD_AUTO = ["ollama", "openai_oauth", "claude_cli", "gemini", "openai", "anthropic"]
NEW_IDS = {"openrouter", "lmstudio", "openai_compat"}
_ENV_NAMES = (
    "LLM_AUTO_ORDER",
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODEL",
    "LMSTUDIO_URL",
    "LMSTUDIO_MODEL",
    "OPENAI_COMPAT_URL",
    "OPENAI_COMPAT_API_KEY",
    "OPENAI_COMPAT_MODEL",
    "OPENAI_API_KEY",
)


# ── 가짜 클라이언트 ─────────────────────────────────────────────────────


class _Resp:
    """chat.completions.create의 답 흉내."""

    def __init__(self, text="{}", model="m"):
        msg = type("M", (), {"content": text})()
        self.choices = [type("C", (), {"message": msg, "finish_reason": "stop"})()]
        self.usage = type("U", (), {"prompt_tokens": 10, "completion_tokens": 5})()
        self.model = model
        self.id = "resp-1"


def _bad_request(msg="response_format json_object is not supported"):
    req = httpx.Request("POST", "http://127.0.0.1:1/v1/chat/completions")
    return openai.BadRequestError(msg, response=httpx.Response(400, request=req), body=None)


class _FakeClient:
    """AsyncOpenAI 흉내 — 생성 인자와 호출 인자를 적어 둔다."""

    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls: list[dict] = []
        self.fail_json = 0  # response_format이 있으면 이 횟수만큼 400을 낸다
        self.fail_always = False
        self.model_rows: list = []
        self.models_error: Exception | None = None
        outer = self

        class _Completions:
            async def create(self, **kw):
                outer.calls.append(kw)
                if outer.fail_always:
                    raise _bad_request("bad request")
                if "response_format" in kw and outer.fail_json > 0:
                    outer.fail_json -= 1
                    raise _bad_request()
                return _Resp(model=kw.get("model"))

        class _Chat:
            completions = _Completions()

        class _Models:
            async def list(self):
                if outer.models_error:
                    raise outer.models_error
                return type("Page", (), {"data": outer.model_rows})()

        self.chat = _Chat()
        self.models = _Models()
        _FakeClient.instances.append(self)


@pytest.fixture()
def fake_openai(monkeypatch):
    _FakeClient.instances = []
    monkeypatch.setattr(openai, "AsyncOpenAI", _FakeClient)
    return _FakeClient


@pytest.fixture()
def clean_env(monkeypatch, tmp_path):
    for name in _ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CTB_CONFIG_DIR", str(tmp_path / "cfg"))
    return monkeypatch


def _config(env: dict | None = None) -> LlmConfig:
    """프로젝트 .env의 영향을 끊은 설정. env는 .env에 적힌 값처럼 넣는다."""
    cfg = LlmConfig()
    cfg._env_cache = dict(env or {})
    return cfg


def _compat(pid: str, env: dict | None = None):
    from llm.providers.openai_compat_provider import make_compat_provider

    return make_compat_provider(pid, _config(env))


def _model_row(mid, modalities=None):
    data = {"id": mid, "created": 0, "object": "model", "owned_by": "x"}
    if modalities is not None:
        data["architecture"] = {"input_modalities": modalities}
    return Model.model_validate(data)


def _remote(keys=None):
    return credentials.begin(keys or {}, remote=True)


# ── 1. 주소 ─────────────────────────────────────────────────────────────


def test_base_url_is_used_for_each_instance(clean_env, fake_openai):
    p = _compat("openrouter", {"OPENROUTER_API_KEY": "sk-or-test-1234567890"})
    p._create_client()
    assert fake_openai.instances[-1].kwargs["base_url"] == "https://openrouter.ai/api/v1"
    assert fake_openai.instances[-1].kwargs["api_key"] == "sk-or-test-1234567890"

    p = _compat("lmstudio")
    p._create_client()
    assert fake_openai.instances[-1].kwargs["base_url"] == "http://127.0.0.1:1234/v1"

    p = _compat("lmstudio", {"LMSTUDIO_URL": "http://127.0.0.1:5555/v1"})
    p._create_client()
    assert fake_openai.instances[-1].kwargs["base_url"] == "http://127.0.0.1:5555/v1"

    p = _compat("openai_compat", {"OPENAI_COMPAT_URL": "https://llm.example.org/v1"})
    p._create_client()
    assert fake_openai.instances[-1].kwargs["base_url"] == "https://llm.example.org/v1"


def test_openai_compat_without_url_is_unavailable(clean_env, fake_openai):
    p = _compat("openai_compat")
    assert asyncio.run(p.is_available()) is False
    with pytest.raises(LlmProviderError) as ei:
        p._create_client()
    assert "OPENAI_COMPAT_URL" in str(ei.value)
    assert not fake_openai.instances


# ── 2. 모델 목록 ─────────────────────────────────────────────────────────


def test_openrouter_list_keeps_vendor_model_and_reads_modalities(clean_env, fake_openai):
    p = _compat("openrouter", {"OPENROUTER_API_KEY": "sk-or-test-1234567890"})
    rows = [
        _model_row("anthropic/claude-sonnet-4.5", ["text", "image"]),
        _model_row("deepseek/deepseek-chat-v3:free", ["text"]),
        _model_row("someone/no-arch"),
    ]
    orig_init = _FakeClient.__init__

    def _init(self, **kw):
        orig_init(self, **kw)
        self.model_rows = rows

    clean_env.setattr(_FakeClient, "__init__", _init)
    got = {m["name"]: m for m in asyncio.run(p.list_models())}
    assert set(got) == {
        "anthropic/claude-sonnet-4.5", "deepseek/deepseek-chat-v3:free", "someone/no-arch",
    }
    assert got["anthropic/claude-sonnet-4.5"]["vision"] is True
    assert got["deepseek/deepseek-chat-v3:free"]["vision"] is False
    assert got["someone/no-arch"]["vision"] is None  # 모름 — 지어내지 않는다


def test_lmstudio_list_is_not_filtered(clean_env, fake_openai):
    p = _compat("lmstudio")
    rows = [_model_row("qwen2.5-7b-instruct"), _model_row("gemma-3-12b"), _model_row("o-mini-x")]
    orig_init = _FakeClient.__init__

    def _init(self, **kw):
        orig_init(self, **kw)
        self.model_rows = rows

    clean_env.setattr(_FakeClient, "__init__", _init)
    got = asyncio.run(p.list_models())
    assert sorted(m["name"] for m in got) == ["gemma-3-12b", "o-mini-x", "qwen2.5-7b-instruct"]
    assert all(m["vision"] is None for m in got)


def test_list_failure_does_not_show_openai_fallback(clean_env, fake_openai):
    """목록을 못 받았을 때 OpenAI의 손 목록(gpt-5…)을 보이면 거짓이다."""
    p = _compat("lmstudio")
    orig_init = _FakeClient.__init__

    def _init(self, **kw):
        orig_init(self, **kw)
        self.models_error = RuntimeError("연결 거부")

    clean_env.setattr(_FakeClient, "__init__", _init)
    got = asyncio.run(p.list_models())
    assert not any(m["name"].startswith("gpt-") for m in got)


# ── 3. JSON 형식 거부 뒤 한 번만 다시 ─────────────────────────────────────


def test_json_object_400_retries_once_without_it(clean_env, fake_openai):
    p = _compat("lmstudio", {"LMSTUDIO_MODEL": "qwen2.5-7b-instruct"})
    orig_init = _FakeClient.__init__

    def _init(self, **kw):
        orig_init(self, **kw)
        self.fail_json = 1

    clean_env.setattr(_FakeClient, "__init__", _init)
    resp = asyncio.run(p.call("묻기", response_format="json"))
    calls = fake_openai.instances[-1].calls
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]
    assert resp.model == "qwen2.5-7b-instruct"


def test_json_retry_happens_only_once(clean_env, fake_openai):
    p = _compat("lmstudio", {"LMSTUDIO_MODEL": "qwen2.5-7b-instruct"})
    orig_init = _FakeClient.__init__

    def _init(self, **kw):
        orig_init(self, **kw)
        self.fail_always = True

    clean_env.setattr(_FakeClient, "__init__", _init)
    with pytest.raises(openai.BadRequestError):
        asyncio.run(p.call("묻기", response_format="json"))
    assert len(fake_openai.instances[-1].calls) == 2


def test_plain_openai_does_not_retry_json_400(clean_env, fake_openai):
    """OpenAI 본가는 예전 그대로 — json_object 400을 빼고 다시 부르지 않는다."""
    from llm.providers.openai_provider import OpenAiProvider

    p = OpenAiProvider(_config({"OPENAI_API_KEY": "sk-test-1234567890"}))
    orig_init = _FakeClient.__init__

    def _init(self, **kw):
        orig_init(self, **kw)
        self.fail_json = 1

    clean_env.setattr(_FakeClient, "__init__", _init)
    with pytest.raises(openai.BadRequestError):
        asyncio.run(p.call("묻기", response_format="json"))
    assert len(fake_openai.instances[-1].calls) == 1


# ── 4. 모델 없음 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("pid,env", [
    ("openrouter", {"OPENROUTER_API_KEY": "sk-or-test-1234567890"}),
    ("lmstudio", {}),
    ("openai_compat", {"OPENAI_COMPAT_URL": "https://llm.example.org/v1"}),
])
def test_no_model_is_korean_error_and_no_call(clean_env, fake_openai, pid, env):
    p = _compat(pid, env)
    with pytest.raises(LlmProviderError) as ei:
        asyncio.run(p.call("묻기"))
    assert "모델을 고르세요" in str(ei.value)
    with pytest.raises(LlmProviderError):
        asyncio.run(p.call_with_image("읽기", b"\x89PNG"))
    assert all(not c.calls for c in fake_openai.instances)


def test_configured_model_is_used(clean_env, fake_openai):
    p = _compat("openai_compat", {
        "OPENAI_COMPAT_URL": "https://llm.example.org/v1",
        "OPENAI_COMPAT_MODEL": "meta-llama/llama-3.3-70b-instruct:free",
    })
    asyncio.run(p.call("묻기"))
    assert fake_openai.instances[-1].calls[0]["model"] == "meta-llama/llama-3.3-70b-instruct:free"
    # 사람이 넣은 주소는 키가 없어도 된다 — SDK가 빈 키를 거부하므로 자리값을 넣는다
    assert fake_openai.instances[-1].kwargs["api_key"]


def test_unknown_price_is_zero_and_marked(clean_env, fake_openai):
    p = _compat("openai_compat", {
        "OPENAI_COMPAT_URL": "https://llm.example.org/v1", "OPENAI_COMPAT_MODEL": "x-model",
    })
    resp = asyncio.run(p.call("묻기"))
    assert resp.cost_usd == 0.0
    assert resp.raw.get("pricing") == "단가 모름"


# ── 5. 원격 요청 ─────────────────────────────────────────────────────────


def test_remote_blocks_lmstudio_and_openai_compat(clean_env, fake_openai):
    lm = _compat("lmstudio", {"LMSTUDIO_MODEL": "qwen"})
    oc = _compat("openai_compat", {
        "OPENAI_COMPAT_URL": "https://llm.example.org/v1", "OPENAI_COMPAT_MODEL": "x",
    })

    async def _run():
        token = _remote({"openai_compat": "user-key-1234567890"})
        try:
            avail = (await lm.is_available(), await oc.is_available())
            errs = []
            for p in (lm, oc):
                try:
                    await p.call("묻기")
                except LlmProviderError as e:
                    errs.append(str(e))
            return avail, errs
        finally:
            credentials.end(token)

    avail, errs = asyncio.run(_run())
    assert avail == (False, False)
    assert len(errs) == 2 and all("다른 기기" in e for e in errs)
    assert all(not c.calls for c in fake_openai.instances)
    assert credentials.subscription_blocked_reason("lmstudio") is None  # 요청 밖은 막지 않는다


def test_remote_openrouter_uses_only_request_key(clean_env, fake_openai):
    p = _compat("openrouter", {"OPENROUTER_API_KEY": "sk-or-server-1234567890"})

    async def _run():
        out = []
        token = _remote()
        try:
            out.append(await p.is_available())  # 서버 키는 원격에 쓰지 않는다
        finally:
            credentials.end(token)
        token = _remote({"openrouter": "sk-or-user-1234567890"})
        try:
            out.append(await p.is_available())
            p._create_client()
        finally:
            credentials.end(token)
        return out

    assert asyncio.run(_run()) == [False, True]
    assert fake_openai.instances[-1].kwargs["api_key"] == "sk-or-user-1234567890"


def test_router_force_provider_blocks_remote_lmstudio(clean_env, fake_openai):
    from llm.router import LlmRouter

    r = LlmRouter(_config({"LMSTUDIO_MODEL": "qwen"}))

    async def _run():
        token = _remote()
        try:
            await r.call("묻기", force_provider="lmstudio")
        finally:
            credentials.end(token)

    with pytest.raises(LlmProviderError) as ei:
        asyncio.run(_run())
    assert "다른 기기" in str(ei.value)


# ── 6. 「자동」 순서 ──────────────────────────────────────────────────────


def test_auto_order_default_is_old_six_and_new_are_excluded(clean_env):
    from llm.router import LlmRouter

    r = LlmRouter(_config())
    assert [p.provider_id for p in r.providers] == OLD_AUTO
    all_ids = [p.provider_id for p in r.all_providers()]
    assert all_ids[:6] == OLD_AUTO and set(all_ids[6:]) == NEW_IDS
    for pid in NEW_IDS:  # force_provider로는 찾는다
        assert r._get_provider(pid) is not None
        assert r.in_auto(pid) is False
    assert r.in_auto("ollama") is True


def test_auto_order_follows_setting(clean_env):
    from llm.router import LlmRouter

    r = LlmRouter(_config({"LLM_AUTO_ORDER": "openrouter, gemini ,anthropic"}))
    assert [p.provider_id for p in r.providers] == ["openrouter", "gemini", "anthropic"]
    # 자동에서 빠진 것도 고를 수는 있다
    assert r._get_provider("ollama") is not None
    assert [p.provider_id for p in r.all_providers()][:3] == ["openrouter", "gemini", "anthropic"]


def test_auto_order_ignores_unknown_ids_and_warns_once(clean_env, caplog):
    from llm import router as router_mod
    from llm.router import LlmRouter

    router_mod._WARNED_UNKNOWN_AUTO_IDS.clear()
    caplog.set_level(logging.WARNING, logger="llm.router")
    cfg = _config({"LLM_AUTO_ORDER": "gemini,nosuch,openai,nosuch"})
    r1 = LlmRouter(cfg)
    r2 = LlmRouter(cfg)
    assert [p.provider_id for p in r1.providers] == ["gemini", "openai"]
    assert [p.provider_id for p in r2.providers] == ["gemini", "openai"]
    warned = [rec for rec in caplog.records if "nosuch" in rec.getMessage()]
    assert len(warned) == 1


def test_auto_order_keeps_claude_cli_overflow_only(clean_env):
    """순서를 바꿔도 claude_cli는 넘침 전용 그대로다(ProviderQueue)."""
    from llm.router import LlmRouter, ProviderQueue

    r = LlmRouter(_config({"LLM_AUTO_ORDER": "claude_cli,gemini"}))
    q = ProviderQueue((p, True) for p in r.providers)
    assert [p.provider_id for p in q] == ["gemini"]


# ── 7. call_with_image 기본 모델(기존 결함) ──────────────────────────────


def test_call_with_image_uses_default_model_method(clean_env, fake_openai):
    from llm.providers.openai_provider import OpenAiProvider

    class _Custom(OpenAiProvider):
        def default_model(self):
            return "custom-vision-model"

    p = _Custom(_config({"OPENAI_API_KEY": "sk-test-1234567890"}))
    asyncio.run(p.call_with_image("읽기", b"\x89PNG"))
    assert fake_openai.instances[-1].calls[0]["model"] == "custom-vision-model"


# ── 8. 설정 값 검증(.env) ────────────────────────────────────────────────


@pytest.mark.parametrize("url", [
    "ftp://llm.example.org/v1",
    "https://user:pw@llm.example.org/v1",
    "https://llm.example.org/v1?key=abc",
    "llm.example.org/v1",
    "https://",
])
def test_url_validation_rejects(tmp_path, url):
    from core.env_settings import write_values

    with pytest.raises(ValueError):
        write_values(tmp_path, {"openai_compat_url": url})
    assert not (tmp_path / ".env").exists()


def test_url_model_and_order_accepted(tmp_path):
    from core.env_settings import read_status, write_values

    write_values(tmp_path, {
        "openai_compat_url": "https://llm.example.org/v1",
        "lmstudio_url": "http://127.0.0.1:1234/v1",
        "openai_compat_model": "meta-llama/llama-3.3-70b-instruct:free",
        "openrouter_model": "anthropic/claude-sonnet-4.5",
        "openai_compat": "sk-compat-1234567890",
        "llm_auto_order": " ollama , openrouter ",
    })
    st = read_status(tmp_path)["keys"]
    assert st["openai_compat_url"]["value"] == "https://llm.example.org/v1"
    assert st["openai_compat_model"]["value"] == "meta-llama/llama-3.3-70b-instruct:free"
    assert st["llm_auto_order"]["value"] == "ollama,openrouter"
    assert "value" not in st["openai_compat"]  # 키는 값을 돌려주지 않는다
    assert st["openai_compat"]["hint"] == "…7890"


@pytest.mark.parametrize("order", ["ollama;gemini", "Ollama", "ollama,,gemini x"])
def test_auto_order_shape_rejected(tmp_path, order):
    from core.env_settings import write_values

    with pytest.raises(ValueError):
        write_values(tmp_path, {"llm_auto_order": order})


# ── 9. Gemini 모델 목록 ──────────────────────────────────────────────────


class _GenaiModel:
    def __init__(self, name, actions):
        self.name = name
        self.supported_actions = actions


def _fake_genai(monkeypatch, rows=None, error=None):
    from google import genai

    class _Pager:
        def __init__(self):
            self._it = iter(rows or [])

        def __aiter__(self):
            return self

        async def __anext__(self):
            try:
                return next(self._it)
            except StopIteration:
                raise StopAsyncIteration from None

    class _Models:
        async def list(self, config=None):
            if error:
                raise error
            return _Pager()

    class _Client:
        def __init__(self, api_key=None, **kw):
            self.aio = type("Aio", (), {"models": _Models()})()

    monkeypatch.setattr(genai, "Client", _Client)


def test_gemini_list_falls_back_to_fixed_list_on_error(clean_env, monkeypatch):
    from llm.providers.gemini_provider import GeminiProvider

    _fake_genai(monkeypatch, error=RuntimeError("403"))
    p = GeminiProvider(_config({"GOOGLE_API_KEY": "AIza-test-1234567890"}))
    got = [m["name"] for m in asyncio.run(p.list_models())]
    assert got == [m["name"] for m in GeminiProvider.MODELS]


def test_gemini_list_reads_api(clean_env, monkeypatch):
    from llm.providers.gemini_provider import GeminiProvider

    _fake_genai(monkeypatch, rows=[
        _GenaiModel("models/gemini-3.5-flash", ["generateContent", "countTokens"]),
        _GenaiModel("models/gemini-2.5-flash", ["generateContent"]),
        _GenaiModel("models/text-embedding-004", ["embedContent"]),
    ])
    p = GeminiProvider(_config({"GOOGLE_API_KEY": "AIza-test-1234567890"}))
    got = {m["name"]: m for m in asyncio.run(p.list_models())}
    assert set(got) == {"gemini-3.5-flash", "gemini-2.5-flash"}
    assert got["gemini-2.5-flash"]["cost"] == "lowest"  # 손 목록의 힌트는 그대로


def test_openai_list_keeps_gpt6_generation(clean_env, fake_openai):
    """API 목록 거르개가 gpt-6 세대를 버리면 새 기본(gpt-6.1-terra)이 드롭다운에 없다(D-159)."""
    from llm.providers.openai_provider import OpenAiProvider

    clean_env.setattr(OpenAiProvider, "_models_cache", None)
    rows = [_model_row(i) for i in (
        "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-5.4-mini",
        "gpt-realtime-2.1", "gpt-image-2.6-flare",
    )]
    orig_init = _FakeClient.__init__

    def _init(self, **kw):
        orig_init(self, **kw)
        self.model_rows = rows

    clean_env.setattr(_FakeClient, "__init__", _init)
    p = OpenAiProvider(_config({"OPENAI_API_KEY": "sk-test-1234567890"}))
    got = {m["name"]: m for m in asyncio.run(p.list_models())}
    assert set(got) == {
        "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-5.4-mini",
    }
    assert got["gpt-6.1-terra"]["vision"] is True


# ── 10. 화면 라우트의 새 칸 ───────────────────────────────────────────────


def test_accounts_and_models_carry_group_and_in_auto(clean_env, tmp_path):
    from fastapi.testclient import TestClient

    import app._state as st
    from app.server import app
    from llm.router import LlmRouter

    home = tmp_path / "home"
    home.mkdir()
    clean_env.setenv("USERPROFILE", str(home))
    clean_env.setenv("HOME", str(home))
    router = LlmRouter(_config({"OPENROUTER_API_KEY": "sk-or-test-1234567890"}))

    async def _no_models():
        return []

    clean_env.setattr(router._get_provider("openrouter"), "list_models", _no_models)
    with TestClient(app) as c:
        # 앱 시작이 라우터를 비울 수 있어 그 뒤에 넣는다
        clean_env.setattr(st, "_llm_router", router)
        accounts = {p["provider_id"]: p for p in c.get("/api/llm/accounts").json()["providers"]}
        models = c.get("/api/llm/models").json()
    assert NEW_IDS | set(OLD_AUTO) <= set(accounts)
    assert accounts["openrouter"]["group"] == "relay"
    assert accounts["lmstudio"]["group"] == "local"
    # Ollama는 《이 PC에서 도는 것》(설정 화면 재구성, 사용자 결정 2026-11-29 — 전에는 signin)
    assert accounts["ollama"]["group"] == "local"
    assert accounts["openai_oauth"]["group"] == "signin"
    assert accounts["anthropic"]["group"] == "vendor"
    assert accounts["openrouter"]["in_auto"] is False
    assert accounts["ollama"]["in_auto"] is True
    assert accounts["openai_compat"]["reachable"] is False
    assert "OPENAI_COMPAT_URL" in accounts["openai_compat"]["note"]
    for m in models:
        assert m["group"] in ("vendor", "relay", "local", "signin")
        assert isinstance(m["in_auto"], bool)

"""LLM 키를 요청마다 받는 길 — 원격 요청에는 서버의 키·구독 로그인을 절대 쓰지 않는다.

왜 있는가:
    앱을 다른 기기·터널로 열면 그 요청도 같은 서버 프로세스가 받는다. 지금까지는 그 요청이
    서버의 `.env` 키와 이 PC의 구독 로그인(Ollama·ChatGPT 프록시·Claude Code)을 그대로 썼다 —
    남의 기기가 이 PC 주인의 돈과 한도로 LLM을 부른다. 이제 브라우저가 요청 머리
    `X-CTB-LLM-Credentials`(base64url JSON `{프로바이더: 키}`)로 보낸 키만 쓰고,
    서버는 저장하지 않는다. 이 PC(루프백)에서 온 요청만 지금처럼 서버의 키·로그인을 쓴다
    (브라우저 키가 있으면 그것이 이긴다).

지키는 것:
    - 로컬 판정(소켓 상대·Host·전달 머리 셋 다)과 기형 머리 400
    - 원격이면 environ·`.env`·개인 키 파일을 한 번도 읽지 않는다
    - 키가 오류 응답·서버 기록·폴백 머리·사용 기록에 남지 않는다
    - 가용성 캐시·결과 캐시가 요청끼리 섞이지 않는다
    - create_task·to_thread에 키가 따라간다
    - 컨텍스트가 없는 호출(CLI·시험·스크립트)은 예전과 똑같다
    - 화면 fetch 감싸기는 같은 출처 `/api/`에만 머리를 붙인다
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from llm import credentials
from llm.config import LlmConfig
from llm.providers.base import BaseLlmProvider, LlmProviderError, LlmResponse

HEADER = "X-CTB-LLM-Credentials"
SECRET = "sk-test-REQUEST-KEY-abcdefgh1234"
SECRET_B = "sk-test-OTHER-KEY-zyxwvuts9876"
SERVER_KEY = "sk-test-SERVER-ENV-KEY-00000000"


def _enc(obj) -> str:
    raw = json.dumps(obj).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


REMOTE_CLIENT = ("203.0.113.7", 40000)
LOCAL_CLIENT = ("127.0.0.1", 40000)


# ── 1. 로컬 판정(순수 함수) ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "peer,host,headers,expected",
    [
        ("127.0.0.1", "127.0.0.1:8000", {}, True),
        ("127.0.0.1", "localhost:8000", {}, True),
        ("::1", "[::1]:8000", {}, True),
        ("::ffff:127.0.0.1", "127.0.0.1", {}, True),
        ("::1", "localhost", {}, True),
        # 소켓 상대가 다른 기기
        ("192.168.0.5", "127.0.0.1:8000", {}, False),
        ("10.0.0.2", "localhost:8000", {}, False),
        # 터널(cloudflared·ngrok·tailscale serve)은 127.0.0.1로 붙지만 머리를 남긴다
        ("127.0.0.1", "127.0.0.1:8000", {"x-forwarded-for": "198.51.100.1"}, False),
        ("127.0.0.1", "127.0.0.1:8000", {"forwarded": "for=198.51.100.1"}, False),
        ("127.0.0.1", "127.0.0.1:8000", {"x-real-ip": "198.51.100.1"}, False),
        ("127.0.0.1", "127.0.0.1:8000", {"cf-connecting-ip": "198.51.100.1"}, False),
        ("127.0.0.1", "127.0.0.1:8000", {"tailscale-user-login": "a@b.c"}, False),
        ("127.0.0.1", "127.0.0.1:8000", {"x-forwarded-host": "ctb.example"}, False),
        # 터널이 Host를 바꿔 넘기는 경우·DNS 재바인딩
        ("127.0.0.1", "ctb.example.com", {}, False),
        ("127.0.0.1", "evil.localhost.example", {}, False),
        ("127.0.0.1", "", {}, False),
        ("127.0.0.1", None, {}, False),
        (None, "127.0.0.1", {}, False),
        ("testclient", "testserver", {}, False),
    ],
)
def test_is_local_request(peer, host, headers, expected):
    assert credentials.is_local_request(peer, host, headers) is expected


# ── 2. 머리 해석 ─────────────────────────────────────────────────────────


def test_parse_header_roundtrip_keeps_unknown_ids():
    keys = credentials.parse_header(
        _enc({"openai": SECRET, "lmstudio": "lm-key-1", "openai_compat": "cmp-key-2"})
    )
    assert keys == {"openai": SECRET, "lmstudio": "lm-key-1", "openai_compat": "cmp-key-2"}


def test_parse_header_absent_is_empty():
    assert credentials.parse_header(None) == {}
    assert credentials.parse_header("") == {}


@pytest.mark.parametrize(
    "raw",
    [
        "!!!not-base64!!!",
        base64.urlsafe_b64encode(b"not json " + SECRET.encode()).decode(),
        _enc([SECRET]),
        _enc({"openai": 123}),
        _enc({"openai": [SECRET]}),
        _enc({"Bad Id!": SECRET}),
        _enc({"openai": SECRET + "\n"}),
        _enc({"openai": "x" * 5000}),
    ],
)
def test_parse_header_malformed_raises_without_echoing_key(raw):
    with pytest.raises(credentials.CredentialHeaderError) as ei:
        credentials.parse_header(raw)
    msg = str(ei.value)
    assert SECRET not in msg
    assert any("가" <= ch <= "힣" for ch in msg), msg  # 한국어 사유


# ── 3. 서버 미들웨어(실제 앱) ───────────────────────────────────────────


@pytest.fixture
def app_client_factory():
    from app.server import app

    def make(client=LOCAL_CLIENT, base_url="http://127.0.0.1:8000"):
        return TestClient(app, client=client, base_url=base_url)

    return make


def test_malformed_header_is_400_korean(app_client_factory):
    c = app_client_factory()
    bad = base64.urlsafe_b64encode(b"{not json " + SECRET.encode()).decode()
    r = c.get("/api/app/version", headers={HEADER: bad})
    assert r.status_code == 400
    assert SECRET not in r.text
    assert "X-CTB-LLM-Credentials" in r.json()["error"]


def test_query_string_is_not_a_channel(tmp_path, monkeypatch):
    """쿼리 문자열의 키는 받지 않는다 — 머리만."""
    router = _fake_router(tmp_path, monkeypatch)
    c = TestClient(_mini_app(router), client=LOCAL_CLIENT, base_url="http://127.0.0.1:8000")
    enc = _enc({"openai": SECRET})
    for name in (HEADER, "llm_credentials", "credentials"):
        r = c.get("/api/t/has", params={name: enc})
        assert r.json() == {"has": False}
    assert c.get("/api/t/has", headers={HEADER: enc}).json() == {"has": True}


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/settings/llm-keys"),
        ("post", "/api/settings/llm-keys"),
        ("get", "/api/settings/decision-models"),
        ("get", "/api/settings/oauth"),
        ("get", "/api/settings"),
        ("post", "/api/app/update"),
        # 설정만이 아니다 — 화면·정적 파일·서고 읽기·쓰기·없는 경로까지 전부(서고를 공유하지 않는다)
        ("get", "/"),
        ("get", "/static/js/toast.js"),
        ("get", "/api/library"),
        ("get", "/api/documents"),
        ("post", "/api/library/switch"),
        ("get", "/api/llm/status"),
        ("get", "/api/no-such-route"),
        ("get", "/docs"),
        ("get", "/openapi.json"),
    ],
)
def test_remote_requests_are_all_403(app_client_factory, method, path):
    c = app_client_factory(client=REMOTE_CLIENT, base_url="http://ctb.example.com")
    r = getattr(c, method)(path, **({"json": {"openai": "x"}} if method == "post" else {}))
    assert r.status_code == 403, r.text
    assert "다른 기기" in r.json()["error"]


def test_remote_ollama_probe_does_not_connect(app_client_factory, monkeypatch):
    """요청이 준 주소로 서버가 접속하는 자리 — 원격이면 접속 자체를 하지 않는다."""
    import core.env_settings as es

    def _boom(*a, **k):
        raise AssertionError("원격 요청인데 detect_ollama가 불렸다")

    monkeypatch.setattr(es, "detect_ollama", _boom)
    c = app_client_factory(client=LOCAL_CLIENT, base_url="http://127.0.0.1:8000")
    r = c.get(
        "/api/settings/ollama",
        params={"base_url": "http://169.254.169.254"},
        headers={"X-Forwarded-For": "198.51.100.9"},
    )
    assert r.status_code == 403


def test_local_settings_route_still_works(app_client_factory, monkeypatch):
    import app._state as _st

    monkeypatch.setattr(_st, "_library_path", None)
    c = app_client_factory()
    r = c.get("/api/settings/llm-keys")
    assert r.status_code == 409  # 서고 없음 — 예전과 같은 응답(403이 아니다)


def test_ipv6_loopback_is_local(app_client_factory, monkeypatch):
    import app._state as _st

    monkeypatch.setattr(_st, "_library_path", None)
    # starlette TestClient는 base_url의 [::1]:포트를 못 풀어 Host 머리를 직접 준다
    c = app_client_factory(client=("::1", 40000))
    assert c.get("/api/settings/llm-keys", headers={"host": "[::1]:8000"}).status_code == 409


def test_tunnel_via_loopback_is_remote(app_client_factory):
    c = app_client_factory()
    r = c.get("/api/settings/llm-keys", headers={"CF-Connecting-IP": "198.51.100.1"})
    assert r.status_code == 403


def test_uvicorn_runs_without_proxy_headers():
    """uvicorn 기본(proxy_headers=True, 127.0.0.1 신뢰)은 X-Forwarded-For로 소켓 상대를 바꾼다."""
    import ast
    from pathlib import Path

    src = Path(__file__).parent.parent / "src" / "app" / "__main__.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    runs = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "run"
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "uvicorn"
    ]
    assert runs
    for call in runs:
        kw = {k.arg: k.value for k in call.keywords}
        assert "proxy_headers" in kw and isinstance(kw["proxy_headers"], ast.Constant)
        assert kw["proxy_headers"].value is False


# ── 4. LlmConfig.get_api_key ────────────────────────────────────────────


class _SpyEnv(dict):
    """읽힌 이름을 적는 dict — os.environ·_env_cache 대신 끼운다."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.reads: list = []

    def get(self, key, default=None):
        self.reads.append(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self.reads.append(key)
        return super().__getitem__(key)

    def __contains__(self, key):
        self.reads.append(key)
        return super().__contains__(key)


def _cfg_with_spies(monkeypatch, tmp_path):
    import llm.config as cfg_mod

    env = _SpyEnv(OPENAI_API_KEY=SERVER_KEY, GOOGLE_API_KEY=SERVER_KEY)
    monkeypatch.setattr(cfg_mod.os, "environ", env)
    cfg = LlmConfig(library_root=tmp_path)
    cache = _SpyEnv(ANTHROPIC_API_KEY=SERVER_KEY, OPENAI_API_KEY=SERVER_KEY)
    cfg._env_cache = cache
    return cfg, env, cache


def test_remote_never_reads_environ_or_dotenv(monkeypatch, tmp_path):
    cfg, env, cache = _cfg_with_spies(monkeypatch, tmp_path)
    token = credentials.begin({"openai": SECRET}, remote=True)
    try:
        assert cfg.get_api_key("openai") == SECRET
        assert cfg.get_api_key("anthropic") is None
        assert cfg.get_api_key("gemini") is None
        assert cfg.get_api_key("openrouter") is None
    finally:
        credentials.end(token)
    assert env.reads == [] and cache.reads == [], (env.reads, cache.reads)


def test_local_browser_key_beats_dotenv(monkeypatch, tmp_path):
    cfg, _env, _cache = _cfg_with_spies(monkeypatch, tmp_path)
    token = credentials.begin({"openai": SECRET}, remote=False)
    try:
        assert cfg.get_api_key("openai") == SECRET
        assert cfg.get_api_key("anthropic") == SERVER_KEY  # 브라우저 키 없으면 서버 키
    finally:
        credentials.end(token)


def test_no_context_is_unchanged(monkeypatch, tmp_path):
    cfg, env, _cache = _cfg_with_spies(monkeypatch, tmp_path)
    assert credentials.current() is None
    assert cfg.get_api_key("openai") == SERVER_KEY
    assert cfg.get_api_key("anthropic") == SERVER_KEY
    assert cfg.get_api_key("unknown") is None
    assert "OPENAI_API_KEY" in env.reads


# ── 5. 구독형은 원격이면 사용 불가 ───────────────────────────────────────


def test_subscription_providers_unavailable_when_remote(monkeypatch, tmp_path):
    import httpx

    from llm.providers.claude_cli_provider import ClaudeCliProvider
    from llm.providers.ollama import OllamaProvider
    from llm.providers.openai_oauth_provider import OpenAiOAuthProvider

    class _NoNet:
        def __init__(self, *a, **k):
            raise AssertionError("원격 요청인데 구독형 공급자가 접속을 시도했다")

    monkeypatch.setattr(httpx, "AsyncClient", _NoNet)
    import llm.providers.claude_cli_provider as cc

    monkeypatch.setattr(cc, "find_claude", lambda: "claude.exe")
    cfg = LlmConfig(library_root=tmp_path)

    async def _run():
        out = {}
        for p in (OllamaProvider(cfg), OpenAiOAuthProvider(cfg), ClaudeCliProvider(cfg)):
            out[p.provider_id] = await p.is_available()
            with pytest.raises(LlmProviderError) as ei:
                await p.call("안녕")
            assert "다른 기기" in str(ei.value)
        return out

    token = credentials.begin({}, remote=True)
    try:
        out = asyncio.run(_run())
    finally:
        credentials.end(token)
    assert out == {"ollama": False, "openai_oauth": False, "claude_cli": False}


def test_router_force_subscription_remote_says_why(monkeypatch, tmp_path):
    monkeypatch.setenv("CTB_CONFIG_DIR", str(tmp_path))
    from llm.router import LlmRouter

    r = LlmRouter(LlmConfig(library_root=tmp_path))
    token = credentials.begin({}, remote=True)
    try:
        with pytest.raises(LlmProviderError) as ei:
            asyncio.run(r.call("안녕", force_provider="ollama"))
    finally:
        credentials.end(token)
    assert "다른 기기" in str(ei.value)


# ── 6. 가짜 공급자 ───────────────────────────────────────────────────────


class _KeyEcho(BaseLlmProvider):
    """설정에서 키를 읽어 실패 문구에 그대로 넣는 공급자 — 누출 경로를 일부러 만든다."""

    supports_image = False

    def __init__(self, config, pid="openai", fail=True):
        super().__init__(config)
        self.provider_id = pid
        self.display_name = pid
        self._fail = fail

    async def is_available(self):
        return bool(self.config.get_api_key(self.provider_id))

    async def list_models(self):
        return []

    async def call(self, prompt, **kw):
        key = self.config.get_api_key(self.provider_id)
        if self._fail:
            logging.getLogger("tests.keyecho").warning("공급자 실패 key=%s", key)
            raise LlmProviderError(f"401 Incorrect API key provided: {key}")
        return LlmResponse(text=f"답 {prompt}", provider=self.provider_id, model="m", cost_usd=0.0)

    async def call_with_image(self, prompt, image, **kw):
        raise LlmProviderError("이미지 없음")


def _fake_router(tmp_path, monkeypatch):
    monkeypatch.setenv("CTB_CONFIG_DIR", str(tmp_path))
    from llm.router import LlmRouter
    from llm.usage_tracker import UsageTracker

    cfg = LlmConfig(library_root=tmp_path)
    r = LlmRouter(cfg)
    r.usage_tracker = UsageTracker(cfg, log_path=tmp_path / "usage.jsonl")
    r.providers = [_KeyEcho(cfg, "openai", fail=True), _KeyEcho(cfg, "gemini", fail=False)]
    return r


def _mini_app(router):
    """실제 미들웨어 두 개(요청 키 + 폴백 머리)를 실제 앱과 같은 순서로 붙인 작은 앱."""
    from app.server import _llm_fallback_header, _request_credentials

    mini = FastAPI()

    @mini.get("/api/t/call")
    async def _call():
        resp = await router.call("안녕")
        return {"text": resp.text}

    @mini.get("/api/t/fail")
    async def _fail():
        try:
            await router.call("안녕", force_provider="openai")
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"error": str(e)}, status_code=502)
        return {}

    @mini.get("/api/t/raise")
    async def _raise():
        from fastapi import HTTPException

        key = router.config.get_api_key("openai")
        raise HTTPException(status_code=500, detail=f"키 {key} 로 실패")

    @mini.get("/api/t/has")
    async def _has():
        return {"has": credentials.request_key("openai") is not None}

    @mini.get("/api/t/bg")
    async def _bg():
        seen = {}

        async def _task():
            seen["task"] = credentials.request_key("openai")

        def _thread():
            return credentials.request_key("openai")

        await asyncio.create_task(_task())
        seen["thread"] = await asyncio.to_thread(_thread)
        # 키 값 자체는 응답에 싣지 않는다 — 받았는지만
        return {k: v == SECRET for k, v in seen.items()}

    @mini.get("/api/t/sse")
    async def _sse():
        """배치 OCR처럼 SSE 생성기 안에서 create_task로 일을 띄우는 꼴."""
        from fastapi.responses import StreamingResponse

        async def _gen():
            async def _work():
                return credentials.request_key("openai")

            got = await asyncio.create_task(_work())
            yield f"data: {json.dumps({'has': got == SECRET})}\n\n"
            # 오류문에 키가 섞인 사건 — 조각 단위로 가려져야 한다
            yield f"data: {json.dumps({'error': f'401 key={got}'})}\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

    mini.middleware("http")(_llm_fallback_header)
    mini.middleware("http")(_request_credentials)
    return mini


def test_key_does_not_leak_to_header_log_usage_or_errors(tmp_path, monkeypatch, caplog):
    from llm import fallback_notice

    router = _fake_router(tmp_path, monkeypatch)
    c = TestClient(_mini_app(router), client=LOCAL_CLIENT, base_url="http://127.0.0.1:8000")
    hdr = {HEADER: _enc({"openai": SECRET, "gemini": SECRET_B})}
    caplog.set_level(logging.DEBUG)

    r = c.get("/api/t/call", headers=hdr)
    assert r.status_code == 200, r.text
    fb = r.headers.get(fallback_notice.HEADER) or ""
    assert fb, "앞 순위 실패가 머리에 실려야 한다"
    assert SECRET not in fb and SECRET[-4:] in fb  # 가린 꼴(…끝4글자)

    r2 = c.get("/api/t/fail", headers=hdr)
    assert r2.status_code == 502
    assert SECRET not in r2.text and "…" + SECRET[-4:] in r2.text

    r3 = c.get("/api/t/raise", headers=hdr)
    assert r3.status_code == 500
    assert SECRET not in r3.text

    log_text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert SECRET not in log_text and SECRET_B not in log_text
    assert "…" + SECRET[-4:] in log_text  # 기록은 남되 가려진다
    usage = (tmp_path / "usage.jsonl").read_text(encoding="utf-8")
    assert SECRET not in usage and SECRET_B not in usage


def test_background_task_and_thread_carry_the_key(tmp_path, monkeypatch):
    router = _fake_router(tmp_path, monkeypatch)
    c = TestClient(_mini_app(router), client=LOCAL_CLIENT, base_url="http://127.0.0.1:8000")
    r = c.get("/api/t/bg", headers={HEADER: _enc({"openai": SECRET})})
    assert r.json() == {"task": True, "thread": True}
    assert credentials.current() is None  # 요청 밖으로 새지 않는다


def test_sse_generator_tasks_carry_key_and_events_are_scrubbed(tmp_path, monkeypatch):
    router = _fake_router(tmp_path, monkeypatch)
    c = TestClient(_mini_app(router), client=LOCAL_CLIENT, base_url="http://127.0.0.1:8000")
    r = c.get("/api/t/sse", headers={HEADER: _enc({"openai": SECRET})})
    assert r.status_code == 200
    assert '"has": true' in r.text
    assert SECRET not in r.text and "…" + SECRET[-4:] in r.text


def test_copy_context_and_create_task_follow_scope():
    async def _run():
        token = credentials.begin({"openai": SECRET}, remote=True)
        try:
            task = asyncio.create_task(asyncio.sleep(0, result=None))
            await task
            got_task = await asyncio.create_task(_get())
            got_thread = await asyncio.to_thread(credentials.request_key, "openai")
        finally:
            credentials.end(token)
        after = await asyncio.create_task(_get())
        return got_task, got_thread, after

    async def _get():
        return credentials.request_key("openai")

    assert asyncio.run(_run()) == (SECRET, SECRET, None)


# ── 7. 캐시가 섞이지 않는다 ──────────────────────────────────────────────


def test_availability_cache_not_shared_with_request_keys(tmp_path, monkeypatch):
    router = _fake_router(tmp_path, monkeypatch)
    p = router.providers[0]  # openai — 서버에 키 없음(이 시험 환경)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    router.config._env_cache = {}

    async def _run():
        token = credentials.begin({"openai": SECRET}, remote=False)
        try:
            with_key = await router.is_available_cached(p)
        finally:
            credentials.end(token)
        cached_after = dict(router._avail_cache)
        without = await router.is_available_cached(p)  # 컨텍스트 없음 → 서버 키 없음
        # 서버 판정이 캐시에 있어도 원격 요청은 그것을 읽지 않는다
        router._avail_cache["openai"] = (True, 10**12)
        token = credentials.begin({}, remote=True)
        try:
            remote_view = await router.is_available_cached(p)
        finally:
            credentials.end(token)
        return with_key, cached_after, without, remote_view

    with_key, cached_after, without, remote_view = asyncio.run(_run())
    assert with_key is True
    assert cached_after == {}
    assert without is False
    assert remote_view is False


def test_result_cache_key_separates_key_sources():
    from app._state import _make_llm_cache_key

    base = _make_llm_cache_key("punctuation", "學而時習之")
    t = credentials.begin({"openai": SECRET}, remote=False)
    try:
        a = _make_llm_cache_key("punctuation", "學而時習之")
    finally:
        credentials.end(t)
    t = credentials.begin({"openai": SECRET_B}, remote=False)
    try:
        b = _make_llm_cache_key("punctuation", "學而時習之")
    finally:
        credentials.end(t)
    t = credentials.begin({"openai": SECRET}, remote=True)
    try:
        ra = _make_llm_cache_key("punctuation", "學而時習之")
    finally:
        credentials.end(t)
    t = credentials.begin({}, remote=True)
    try:
        rn = _make_llm_cache_key("punctuation", "學而時習之")
    finally:
        credentials.end(t)
    assert len({base, a, b, ra, rn}) == 5
    for k in (a, b, ra):
        assert SECRET not in k and SECRET_B not in k
    assert "server" in base


# ── 8. 판정 모델 — 원격이면 개인 키 파일을 읽지 않는다 ───────────────────


def test_remote_decision_clients_skip_personal_key_file(tmp_path, monkeypatch):
    import llm.clef_cf as clef
    import llm.jev as jev
    from llm.openrouter_decider import OpenRouterDecisionClient

    keyfile = tmp_path / "triage.env"
    keyfile.write_text(
        "OPENROUTER_API_KEY=file-openrouter-key\nTYPESAFE_API_KEY=file-typesafe-key\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(jev, "KEY_ENV_FILE", keyfile)
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-openrouter-key")
    monkeypatch.setenv("TYPESAFE_API_KEY", "env-typesafe-key")

    read_files = []
    orig_read = jev._read_key_file

    def _spy(env_file, fallback_file):
        read_files.append((env_file, fallback_file))
        return orig_read(env_file, fallback_file)

    monkeypatch.setattr(jev, "_read_key_file", _spy)

    def _no_winreg(name):
        raise AssertionError("원격 요청인데 Windows 사용자 환경변수를 읽었다")

    monkeypatch.setattr(clef, "_win_user_env", _no_winreg)

    token = credentials.begin({"openrouter": SECRET}, remote=True)
    try:
        orc = OpenRouterDecisionClient(library_root=tmp_path)
        direct = jev.JevClient(library_root=tmp_path)
        via = jev.make_jev_client(library_root=tmp_path)
        cf = clef.ClefClient(library_root=tmp_path)
    finally:
        credentials.end(token)
    assert orc._key == SECRET
    assert direct._key == ""  # TypeSafe 직결에는 요청 키가 없다 — 서버 키를 쓰지 않는다
    assert via._key == SECRET and via.PROVIDER == "openrouter"
    assert cf._key == "" and not cf.has_key
    assert read_files == []


def test_decision_client_without_context_unchanged(tmp_path, monkeypatch):
    import llm.jev as jev
    from llm.openrouter_decider import OpenRouterDecisionClient

    keyfile = tmp_path / "triage.env"
    keyfile.write_text("OPENROUTER_API_KEY=file-openrouter-key\n", encoding="utf-8")
    monkeypatch.setattr(jev, "KEY_ENV_FILE", keyfile)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert OpenRouterDecisionClient(library_root=tmp_path)._key == "file-openrouter-key"


def test_local_browser_openrouter_key_beats_server(tmp_path, monkeypatch):
    from llm.openrouter_decider import OpenRouterDecisionClient

    monkeypatch.setenv("OPENROUTER_API_KEY", "env-openrouter-key")
    token = credentials.begin({"openrouter": SECRET}, remote=False)
    try:
        assert OpenRouterDecisionClient(library_root=tmp_path)._key == SECRET
    finally:
        credentials.end(token)


# ── 9. 파서 싱글턴이 옛 라우터를 붙잡지 않는다 ──────────────────────────


def test_generic_llm_fetcher_follows_current_router(monkeypatch):
    import app._state as _st
    from parsers.generic_llm import _fetcher

    a, b = object(), object()
    monkeypatch.setattr(_st, "_llm_router", a)
    assert _fetcher._get_router() is a
    monkeypatch.setattr(_st, "_llm_router", b)
    assert _fetcher._get_router() is b


# ── 10. scrub ────────────────────────────────────────────────────────────


def test_scrub_masks_only_inside_scope():
    text = f"오류: key={SECRET}"
    assert credentials.scrub(text) == text  # 컨텍스트 없음 → 그대로
    t = credentials.begin({"openai": SECRET}, remote=False)
    try:
        out = credentials.scrub(text)
    finally:
        credentials.end(t)
    assert SECRET not in out and out.endswith("…" + SECRET[-4:])


# ── 11. 화면 fetch 감싸기 ───────────────────────────────────────────────


_JS_SETUP = (
    "const store = {};"
    "globalThis.window = {"
    "  location: { href: 'http://127.0.0.1:8000/index.html', origin: 'http://127.0.0.1:8000' },"
    "  localStorage: { getItem: (k) => (k in store ? store[k] : null) },"
    "};"
    "function _hdr(args) {"
    "  const init = args[1];"
    "  if (!init || !init.headers) return null;"
    "  return new Headers(init.headers).get('X-CTB-LLM-Credentials');"
    "}"
)
_JS_NAMES = ["_llmCredentialHeader", "_isSameOriginApi", "_withLlmCredentials"]


def test_fetch_wrapper_adds_header_only_to_same_origin_api(tmp_path):
    from tests.js_harness import run_js

    body = (
        "store['ctb.llmKeys'] = JSON.stringify({ openai: '" + SECRET + "', lmstudio: 'lm-1' });"
        "const cases = {"
        "  api: _hdr(_withLlmCredentials(['/api/llm/status'])),"
        "  apiAbs: _hdr(_withLlmCredentials(['http://127.0.0.1:8000/api/x', { method: 'POST' }])),"
        "  keepHeaders: (() => {"
        "    const a = _withLlmCredentials(['/api/x', { headers: { 'X-A': '1' } }]);"
        "    return new Headers(a[1].headers).get('X-A'); })(),"
        "  otherOrigin: _hdr(_withLlmCredentials(['https://api.openai.com/api/v1'])),"
        "  protoRel: _hdr(_withLlmCredentials(['//evil.example/api/x'])),"
        "  otherPort: _hdr(_withLlmCredentials(['http://127.0.0.1:9999/api/x'])),"
        "  staticPath: _hdr(_withLlmCredentials(['/static/js/toast.js'])),"
        "  dotdot: _hdr(_withLlmCredentials(['/api/../static/x.js'])),"
        "  apiLike: _hdr(_withLlmCredentials(['/apix/y'])),"
        "};"
        "store['ctb.llmKeys'] = 'not json';"
        "cases.badStore = _hdr(_withLlmCredentials(['/api/x']));"
        "delete store['ctb.llmKeys'];"
        "cases.noStore = _hdr(_withLlmCredentials(['/api/x']));"
        "console.log(JSON.stringify(cases));"
    )
    out = run_js(tmp_path, "toast.js", _JS_NAMES, _JS_SETUP, body)
    assert out["api"] and out["apiAbs"]
    pad = "=" * (-len(out["api"]) % 4)
    decoded = json.loads(base64.urlsafe_b64decode(out["api"] + pad))
    assert decoded == {"openai": SECRET, "lmstudio": "lm-1"}
    assert "=" not in out["api"] and "+" not in out["api"] and "/" not in out["api"]
    assert out["keepHeaders"] == "1"
    for k in ("otherOrigin", "protoRel", "otherPort", "staticPath", "dotdot", "apiLike"):
        assert out[k] is None, (k, out[k])
    assert out["badStore"] is None and out["noStore"] is None


def test_server_accepts_what_the_screen_sends(tmp_path):
    """화면이 만든 머리 값을 서버 해석기가 그대로 받는다(두 구현의 형식 일치)."""
    from tests.js_harness import run_js

    body = (
        "store['ctb.llmKeys'] = JSON.stringify({ openrouter: '" + SECRET + "' });"
        "console.log(JSON.stringify({ v: _llmCredentialHeader() }));"
    )
    out = run_js(tmp_path, "toast.js", _JS_NAMES, _JS_SETUP, body)
    assert credentials.parse_header(out["v"]) == {"openrouter": SECRET}

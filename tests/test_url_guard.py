"""서버가 요청 받은 주소로 이 PC·내부망에 접속하지 않는다 — core/url_guard.py.

2026-11-29 보안 감사.

DNS는 가짜로 바꾼다(바깥 네트워크 금지 — tests/conftest.py가 소켓 연결을 막는다).
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from core import url_guard as ug


@pytest.fixture()
def fake_dns(monkeypatch):
    """이름 → IP 목록 표. 표에 없는 이름은 풀리지 않는다(OSError)."""
    table: dict[str, list[str]] = {
        "public.example": ["93.184.216.34"],
        "rebind.example": ["93.184.216.34", "127.0.0.1"],  # 답 하나라도 내부면 거부
        "lan.example": ["192.168.0.1"],
        "v6mapped.example": ["::ffff:127.0.0.1"],
        "meta.example": ["169.254.169.254"],
    }

    def _fake(host, port):
        if host not in table:
            raise OSError("no such host")
        return list(table[host])

    monkeypatch.setattr(ug, "_getaddrinfo", _fake)
    return table


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost:11434/api/tags",
        "http://foo.localhost/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:7f00:1]/",
        "http://0.0.0.0/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[fe80::1]/",
        "http://224.0.0.1/",
        "http://240.0.0.1/",
        "http://[2002:7f00:1::]/",  # 6to4 속 127.0.0.1
        "http://2130706433/",  # 정수 꼴 127.0.0.1 — 이름으로 보여 DNS로 가지만 풀리지 않는다
        "http://user:pw@public.example/",
        "http://public.example@127.0.0.1/",
        "ftp://public.example/",
        "file:///C:/Windows/win.ini",
        "javascript:alert(1)",
        "http://lan.example/",
        "http://rebind.example/",
        "http://v6mapped.example/",
        "http://meta.example/",
        "http://pub\\lic.example/",
        "",
    ],
)
def test_private_and_odd_urls_are_rejected(fake_dns, url):
    with pytest.raises(ug.UnsafeUrlError):
        ug.check_public_url(url)


def test_public_url_passes(fake_dns):
    assert ug.check_public_url(" https://public.example/a?b=1 ") == "https://public.example/a?b=1"


def test_detect_parser_rejects_internal_and_anchors_host():
    """서지 주소 판별: 내부 주소는 판별 전에 거부, 기관 주소는 **호스트**가 같을 때만."""
    from parsers.base import detect_parser_from_url

    with pytest.raises(ug.UnsafeUrlError):
        detect_parser_from_url("http://127.0.0.1/?u=https://jsg.aks.ac.kr/")
    # 예전 re.search는 아무 주소 뒤에 기관 주소를 붙이면 그 기관으로 판별했다
    assert detect_parser_from_url("https://evil.example/?u=https://jsg.aks.ac.kr/") == "generic_llm"
    assert detect_parser_from_url("https://jsg.aks.ac.kr.evil.example/") == "generic_llm"
    assert detect_parser_from_url("https://jsg.aks.ac.kr/dir/view?x=1") == "jsg"
    assert detect_parser_from_url("https://www.nl.go.kr/korcis/search/x") == "korcis"
    assert detect_parser_from_url("https://www.nl.go.kr/other/") == "generic_llm"
    assert detect_parser_from_url("https://ndlsearch.ndl.go.jp/books/R1") == "ndl"


def _run(coro):
    return asyncio.run(coro)


def test_guarded_client_blocks_before_connecting(fake_dns, monkeypatch):
    """전송 계층이 막는다 — 파서가 어떤 주소를 부르든(IIIF·이미지·리다이렉트) 같은 검사를 받는다."""

    async def go(url):
        async with ug.async_client(timeout=5) as c:
            return await c.get(url)

    for url in ("http://127.0.0.1:11434/api/tags", "http://lan.example/", "http://rebind.example/"):
        with pytest.raises(ug.UnsafeUrlError):
            _run(go(url))


def test_redirect_to_internal_is_blocked(fake_dns, monkeypatch):
    """공인 주소가 내부 주소로 리다이렉트하면 그 홉에서 막힌다(홉마다 전송 계층을 다시 지난다)."""
    seen = []

    class _Fake(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            seen.append(str(request.url))
            if request.url.host == "public.example":
                return httpx.Response(
                    302, headers={"Location": "http://127.0.0.1:8000/api/library"}
                )
            return httpx.Response(200, text="내부 응답")

    # GuardedTransport의 검사 뒤에 가짜 연결을 둔다 — 검사는 진짜, 접속만 가짜
    async def fake_super(self, request):
        return await _Fake().handle_async_request(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fake_super)

    async def go():
        async with ug.async_client(follow_redirects=True) as c:
            return await c.get("http://public.example/start")

    with pytest.raises(ug.UnsafeUrlError):
        _run(go())
    assert seen == ["http://public.example/start"]  # 내부 주소로는 한 번도 나가지 않았다


def test_pinned_backend_connects_to_checked_ip(fake_dns):
    """재바인딩: 접속 계층은 검사한 IP로 접속한다(이름을 다시 풀지 않는다)."""
    calls = []

    class _Inner:
        async def connect_tcp(self, host, port, **kw):
            calls.append((host, port))
            raise ConnectionError("stop")

        async def sleep(self, s):
            pass

    backend = ug._PinnedBackend(_Inner())
    with pytest.raises(ConnectionError):
        _run(backend.connect_tcp("public.example", 443))
    assert calls == [("93.184.216.34", 443)]
    with pytest.raises(ug.UnsafeUrlError):
        _run(backend.connect_tcp("rebind.example", 443))


def test_parsers_use_guarded_client():
    """파서 모듈은 httpx.AsyncClient를 직접 만들지 않는다(새 파서에서 빠지지 않게)."""
    from pathlib import Path

    src = Path(__file__).resolve().parent.parent / "src" / "parsers"
    bad = [
        f"{f.name}:{i}"
        for f in src.glob("*.py")
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if "httpx.AsyncClient(" in line or "httpx.Client(" in line
    ]
    assert not bad, bad


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("http://127.0.0.1:11434", True),
        ("http://localhost:11434/", True),
        ("http://[::1]:11434", True),
        ("http://192.168.0.5:11434", False),
        ("http://169.254.169.254", False),
        ("http://evil.example:11434", False),
        ("http://user@127.0.0.1:11434", False),
    ],
)
def test_ollama_probe_is_loopback_only(url, ok):
    if ok:
        assert ug.check_loopback_url(url).startswith("http")
    else:
        with pytest.raises(ug.UnsafeUrlError):
            ug.check_loopback_url(url)


def test_ollama_probe_route_rejects_non_loopback(monkeypatch):
    from fastapi.testclient import TestClient

    import core.env_settings as es
    from app.server import app

    called = []
    monkeypatch.setattr(
        es, "detect_ollama", lambda base=None: called.append(base) or {"running": False}
    )
    c = TestClient(app)
    r = c.get("/api/settings/ollama", params={"base_url": "http://192.168.0.1:11434"})
    assert r.status_code == 400 and not called, r.text
    r = c.get("/api/settings/ollama", params={"base_url": "http://127.0.0.1:11434"})
    assert r.status_code == 200 and called == ["http://127.0.0.1:11434"], r.text


def test_bibliography_routes_reject_internal_url(monkeypatch, tmp_path):
    """서지 가져오기 라우트는 내부 주소를 받으면 400이고 파서를 부르지 않는다."""
    from fastapi.testclient import TestClient

    from app._state import set_library_path
    from app.server import app
    from core.library import init_library

    init_library(tmp_path / "lib")
    set_library_path((tmp_path / "lib").resolve())
    c = TestClient(app)
    for url, body in (
        ("/api/documents/preview-from-url", {"url": "http://127.0.0.1:11434/"}),
        ("/api/bibliography/from-url", {"url": "http://192.168.0.1/"}),
        ("/api/documents/create-from-url", {"url": "http://localhost/", "doc_id": "d1"}),
    ):
        r = c.post(url, json=body)
        assert r.status_code == 400, (url, r.status_code, r.text)

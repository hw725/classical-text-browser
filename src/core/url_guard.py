"""서버가 요청 받은 주소로 접속해도 되는가 — SSRF(서버를 시켜 내부망을 부르기)를 한 곳에서 막는다.

왜 이 모듈이 있는가:
    서지 가져오기(《주소 붙여 넣기》)는 사용자가 준 URL을 **서버가** 받아 온다. 검사가 없으면
    `http://127.0.0.1:11434/…`(Ollama)·`http://169.254.169.254/`(클라우드 메타데이터)·공유기 관리
    화면
    같은 이 PC·내부망 주소를 서버가 대신 부르고, 범용 LLM 파서는 받은 본문을 응답에 실어 돌려준다
    (2026-11-29 감사). 파서가 여럿이고 파서마다 httpx 클라이언트를 따로 만들어 한 곳씩 막으면 새
    파서에서 또 빠진다 — 그래서 **전송 계층**(httpx transport)에서 막는다.

무엇을 막는가:
    - http·https 밖의 스킴, 주소 안의 사용자 정보(`http://user:pw@host` — 눈속임에 쓰인다).
    - 호스트를 DNS로 풀어 나온 **모든** 주소 중 하나라도 공인 주소가 아니면 거부한다: 루프백·사설·
      링크로컬·멀티캐스트·예약·미지정(0.0.0.0·::), IPv4 매핑 IPv6(`::ffff:127.0.0.1`)·6to4·Teredo
      속에 든 IPv4까지 본다.
    - **DNS 재바인딩**: 검사할 때와 접속할 때 이름을 따로 풀면, 그 사이에 이름이 127.0.0.1로 바뀔 수
      있다. 그래서 접속 계층(`_PinnedBackend`)이 이름을 **한 번** 풀어 검사한 그 IP로만 접속한다
      (TLS 인증서 확인은 원래 호스트 이름으로 한다 — httpcore가 SNI에 원래 이름을 쓴다).
    - 리다이렉트: httpx는 리다이렉트 홉마다 전송 계층을 다시 지나므로 홉마다 같은 검사를 받는다.

일부러 하지 않는 것:
    - 프록시 환경변수(HTTP_PROXY 등)는 쓰지 않는다(trust_env=False). 프록시를 거치면 실제 접속
    주소를
      프록시가 정해 이 검사가 무의미해진다. 사내 프록시가 꼭 필요한 PC는 서지 가져오기가 실패한다 —
      그 경우는 알려진 한계로 둔다.

Ollama처럼 **이 PC의 서비스**에 접속하는 것이 목적인 주소는 반대로 루프백만 허용한다
(`check_loopback_url`).
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Iterable, Optional
from urllib.parse import urlsplit

import httpcore
import httpx

ALLOWED_SCHEMES = ("http", "https")


class UnsafeUrlError(ValueError):
    """서버가 접속하면 안 되는 주소다. 메시지는 한국어이고 사용자가 할 일을 담는다.

    httpx.HTTPError가 아니라 ValueError다 — 호출부의 《네트워크 오류면 다음 방법으로》 분기
    (`except httpx.HTTPError`)가 이것을 삼키고 다른 경로(markdown.new 등)로 같은 주소를 다시
    시도하지 않게 하려는 것이다. server.py의 공통 처리기가 400으로 바꾼다.
    """


# DNS 풀이 — 시험이 가짜로 바꾼다(바깥 네트워크 금지, tests/conftest.py).
def _getaddrinfo(host: str, port: int) -> list[str]:
    """호스트 이름을 IP 문자열 목록으로 푼다(중복 제거, 순서 유지)."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    out: list[str] = []
    for info in infos:
        ip = info[4][0]
        if ip not in out:
            out.append(ip)
    return out


def _embedded_v4(ip: ipaddress.IPv6Address) -> Optional[ipaddress.IPv4Address]:
    """IPv6 안에 IPv4가 들어 있는 꼴(매핑·6to4·Teredo)이면 그 IPv4."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip.teredo is not None:
        return ip.teredo[1]
    return None


def is_public_ip(value: str) -> bool:
    """공인 주소인가 — 루프백·사설·링크로컬·멀티캐스트·예약·미지정이면 False.

    입력: value — IP 문자열(IPv6 영역 꼬리 `%eth0`는 떼고 본다).
    """
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        inner = _embedded_v4(ip)
        if inner is not None and not is_public_ip(str(inner)):
            return False
    if ip.is_multicast or ip.is_unspecified or ip.is_reserved or ip.is_loopback:
        return False
    if ip.is_link_local or ip.is_private:
        return False
    return ip.is_global


def _split(url: str):
    """URL을 나누고 스킴·사용자 정보·호스트를 검사한다. 출력: (스킴, 호스트, 포트)."""
    if not isinstance(url, str) or not url.strip():
        raise UnsafeUrlError("주소가 비어 있습니다.")
    raw = url.strip()
    if "\\" in raw or any(ord(ch) < 0x21 for ch in raw):
        raise UnsafeUrlError(
            "주소에 역슬래시·공백·제어 문자가 있습니다 — 주소창의 주소를 그대로 붙여 넣으세요."
        )
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        raise UnsafeUrlError("주소 형식이 올바르지 않습니다.") from None
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeUrlError("http:// 또는 https:// 로 시작하는 주소만 쓸 수 있습니다.")
    if parts.username is not None or parts.password is not None or "@" in (parts.netloc or ""):
        raise UnsafeUrlError("주소에 사용자 이름·비밀번호(…@)가 들어 있으면 쓸 수 없습니다.")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UnsafeUrlError("주소에 호스트(사이트 이름)가 없습니다.")
    if port is None:
        port = 443 if scheme == "https" else 80
    return scheme, host, port


_PRIVATE_MESSAGE = (
    "이 PC·내부망 주소(127.0.0.1·192.168.x·10.x·localhost 등)에서는 서지를 가져올 수 없습니다 — "
    "공개 웹사이트의 주소를 넣으세요."
)


def _check_host_name(host: str) -> None:
    """DNS를 풀기 전에 이름만으로 알 수 있는 내부 이름을 거부한다."""
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        raise UnsafeUrlError(_PRIVATE_MESSAGE)
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return  # 이름 — DNS 단계에서 본다
    if not is_public_ip(host.strip("[]")):
        raise UnsafeUrlError(_PRIVATE_MESSAGE)


def check_url_syntax(url: str) -> str:
    """DNS 없이 볼 수 있는 것만 검사한다(스킴·사용자 정보·내부 이름·사설 IP 글자).

    출력: 앞뒤 공백을 뗀 주소. 서지 주소 판별(parsers.base.detect_parser_from_url)이 쓴다 —
    판별은 순수 함수라 DNS를 부르지 않는다. 실제 접속은 GuardedTransport가 다시 본다.
    """
    _, host, _ = _split(url)
    _check_host_name(host)
    return url.strip()


def resolve_public(host: str, port: int) -> list[str]:
    """호스트를 풀어 **모든** 주소가 공인일 때만 그 목록을 돌려준다. 아니면 UnsafeUrlError."""
    _check_host_name(host)
    literal = host.strip("[]")
    try:
        ipaddress.ip_address(literal)
        return [literal]
    except ValueError:
        pass
    try:
        ips = _getaddrinfo(host, port)
    except OSError:
        raise UnsafeUrlError(f"사이트 이름을 찾을 수 없습니다: {host}") from None
    if not ips:
        raise UnsafeUrlError(f"사이트 이름을 찾을 수 없습니다: {host}")
    if not all(is_public_ip(ip) for ip in ips):
        raise UnsafeUrlError(_PRIVATE_MESSAGE)
    return ips


def check_public_url(url: str) -> str:
    """주소 전체 검사(DNS 포함). 출력: 앞뒤 공백을 뗀 주소."""
    _, host, port = _split(url)
    resolve_public(host, port)
    return url.strip()


class _PinnedBackend(httpcore.AsyncNetworkBackend):
    """접속 직전에 이름을 한 번 풀어 검사하고, 검사한 그 IP로만 접속하는 네트워크 계층.

    왜: 검사와 접속이 이름을 따로 풀면 그 사이에 DNS 답이 바뀌는 재바인딩으로 내부망에 닿는다.
    """

    def __init__(self, inner: httpcore.AsyncNetworkBackend):
        self._inner = inner

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        import anyio

        ips = await anyio.to_thread.run_sync(resolve_public, str(host), int(port))
        return await self._inner.connect_tcp(
            ips[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise UnsafeUrlError("유닉스 소켓으로는 접속하지 않습니다.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class GuardedTransport(httpx.AsyncHTTPTransport):
    """요청(리다이렉트 홉 포함)마다 주소를 검사하고, 검사한 IP로만 접속하는 httpx 전송."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # httpx는 network_backend 인자를 받지 않아 만든 뒤에 바꾼다(httpcore 연결 풀의 속성).
        pool = self._pool
        pool._network_backend = _PinnedBackend(pool._network_backend)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        _, host, _ = _split(url)
        _check_host_name(host)
        return await super().handle_async_request(request)


def async_client(**kwargs) -> httpx.AsyncClient:
    """바깥 사이트를 부르는 httpx.AsyncClient — 내부망 주소로는 접속하지 않는다.

    입력: httpx.AsyncClient와 같은 키워드(timeout·follow_redirects·headers 등). `transport`·
          `trust_env`는 이 함수가 정한다(모듈 머리말).
    호출 시점에 `httpx.AsyncClient`를 찾는다 — 시험이 `httpx.AsyncClient`를 가짜로 바꾸면 그대로
    따른다.
    """
    kwargs.pop("transport", None)
    kwargs["trust_env"] = False
    return httpx.AsyncClient(transport=GuardedTransport(), **kwargs)


_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})


def check_loopback_url(url: str, what: str = "주소") -> str:
    """이 PC의 서비스 주소(루프백)인가. 아니면 UnsafeUrlError. 출력: 앞뒤 공백·끝 `/`를 뗀 주소.

    왜: Ollama 연결 확인(`GET /api/settings/ollama?base_url=`)은 요청이 준 주소로 서버가 접속한다.
    이 PC의 Ollama를 찾는 것이 목적이라 루프백 밖은 받지 않는다(다른 PC의 Ollama를 쓰려면 설정
    파일의
    주소로 — 그 경로는 이 검사를 거치지 않는다).
    """
    _, host, _ = _split(url)
    h = host.strip("[]")
    ok = h in _LOOPBACK_NAMES
    if not ok:
        try:
            ok = ipaddress.ip_address(h).is_loopback
        except ValueError:
            ok = False
    if not ok:
        raise UnsafeUrlError(
            f"{what}는 이 PC의 주소(http://127.0.0.1:포트)여야 합니다 — 다른 컴퓨터의 주소로는 "
            "연결 확인을 하지 않습니다."
        )
    return url.strip().rstrip("/")


def host_matches(host: str, names: Iterable[str]) -> bool:
    """호스트가 이름 목록 중 하나와 **정확히** 같은가(대소문자·끝 점 무시)."""
    h = (host or "").rstrip(".").lower()
    return any(h == n.lower() for n in names)

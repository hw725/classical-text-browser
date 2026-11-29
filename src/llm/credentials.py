"""요청마다 받는 LLM 키 — 이 PC에서 온 요청과 다른 기기에서 온 요청을 가른다.

왜 필요한가:
    앱을 다른 기기·터널(cloudflared·ngrok·tailscale serve 등)로 열면 그 요청도 같은 서버
    프로세스가 받는다. 지금까지 LLM 키는 서버의 환경변수·`.env`에서만 왔고, 구독 로그인
    (Ollama·ChatGPT OAuth 프록시·Claude Code)도 이 PC의 것이었다. 그러면 남의 기기가 이 PC
    주인의 돈과 한도로 LLM을 부른다. 그래서:

    - **이 PC(루프백) 요청**만 지금처럼 서버의 키와 구독 로그인을 쓴다. 브라우저가 키를 보내면
      그 키가 서버 키를 이긴다.
    - **원격 요청**은 미들웨어가 경로를 가리지 않고 전부 403으로 돌려보낸다(서고를 공유하지 않는다).
      아래의 《원격이면 서버 키·구독 로그인을 쓰지 않는다》는 그 문이 뚫렸을 때의 둘째 방어선이다 —
      정상 경로로는 닿지 않는다. 서버는 받은 키를 저장하지 않는다(요청이 끝나면 사라진다).

전달:
    요청 머리 `X-CTB-LLM-Credentials` = base64url(JSON `{프로바이더 id: 키}`).
    쿼리 문자열로는 받지 않는다 — 주소는 서버 접속 기록·브라우저 기록·Referer에 남는다.
    기형 머리는 조용히 무시하지 않고 400으로 돌려준다(키 값은 사유에 넣지 않는다). 무시하면
    사용자는 《키를 넣었는데 왜 서버 키로 도는가》를 알 수 없다.

어떻게 요청 단위로 두는가:
    `contextvars.ContextVar` 하나에 (키 dict, 원격인가)를 둔다. 미들웨어가 요청마다 깔고
    끝나면 되돌린다(`fallback_notice`와 같은 방식). `asyncio.create_task`·`asyncio.to_thread`·
    `contextvars.copy_context()`는 컨텍스트를 **복사**하므로 그 요청이 띄운 작업에도 키가 따라간다
    (tests/test_request_credentials.py가 고정한다). 반대로 컨텍스트가 깔리지 않은 호출
    (CLI·시험·스크립트)은 `current()`가 None이라 예전과 똑같이 돈다.
"""

from __future__ import annotations

import base64
import binascii
import contextvars
import hashlib
import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Optional

HEADER = "X-CTB-LLM-Credentials"

# 구독 로그인·이 PC의 실행 파일로 도는 공급자. 원격 요청에는 절대 쓰지 않는다.
SUBSCRIPTION_PROVIDERS = frozenset({"openai_oauth", "ollama", "claude_cli"})
# 이 PC(서버)의 자원으로 도는 OpenAI 호환 공급자 — 원격 요청에는 쓰지 않는다.
#   lmstudio      : 이 PC에서 도는 LM Studio(로컬 모델·이 PC의 GPU).
#   openai_compat : 서버 주인이 .env에 적어 둔 주소. 원격 요청이 그 주소를 쓰면 서버 주인의 내부
#                   서버·계정을 남이 쓰고, 요청이 준 주소로 바꿔 받으면 서버가 남이 정한 곳에
#                   접속한다(SSRF) — 둘 다 막으려고 원격이면 통째로 사용 불가다.
SERVER_RESOURCE_PROVIDERS = frozenset({"lmstudio", "openai_compat"})
REMOTE_BLOCKED_PROVIDERS = SUBSCRIPTION_PROVIDERS | SERVER_RESOURCE_PROVIDERS

# 머리 한도 — 키 서넛이면 1KB도 안 된다. 커다란 머리로 서버를 붙잡지 못하게.
_MAX_HEADER_CHARS = 8192
_MAX_KEY_CHARS = 1024
_MAX_PROVIDERS = 16
# 프로바이더 id는 모르는 것도 그대로 보관한다(이후 lmstudio·openai_compat 추가 예정) — 모양만 본다.
_PROVIDER_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}\Z")
# 키에 공백·제어 문자가 있으면 머리 주입이나 잘못 붙여 넣은 값이다.
_KEY_CHARS = re.compile(r"^[\x21-\x7e]+\Z")

# 로컬로 볼 소켓 상대와 Host 이름. 셋 다 맞아야 로컬이다(is_local_request).
_LOOPBACK_PEERS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})

# 이 머리가 하나라도 있으면 프록시·터널을 거친 요청이다. 이 PC의 브라우저는 보내지 않는다.
# 설계가 정한 것(Forwarded·X-Forwarded-*·X-Real-IP·CF-Connecting-IP·Tailscale-*)보다 넓게 잡았다 —
# Cloudflare는 cf-ray·cf-visitor도, 다른 프록시는 Via·True-Client-IP·X-Client-IP도 남긴다.
# 넓게 잡아서 틀리는 쪽은 《로컬을 원격으로》뿐이고, 그 대가는 서버 키를 못 쓰는 것이다.
_FORWARDING_EXACT = frozenset(
    {"forwarded", "x-real-ip", "via", "true-client-ip", "x-client-ip", "x-original-forwarded-for"}
)
_FORWARDING_PREFIXES = ("x-forwarded-", "cf-", "tailscale-")

# 원격 요청은 경로를 가리지 않고 **전부** 403이다(사용자 결정 2026-11-29). 이 앱은 이 PC 전용이고
# 서고는 다른 기기와 공유하지 않는다 — 접속 암호가 없으므로 한 경로라도 열면 주소를 아는 누구나
# 서고를 읽고 고친다. 다른 기기·다른 사람은 서버 없는 웹 판을 쓴다(자료와 키가 각자 브라우저에만).
# 《위험한 경로만 골라 막기》는 새 라우트가 생길 때마다 빠진다 — 그래서 목록을 두지 않는다.
REMOTE_FORBIDDEN_MESSAGE = (
    "이 앱은 서버를 띄운 PC에서만 쓸 수 있습니다 — 다른 기기에서 온 요청은 받지 않습니다. "
    "그 PC에서 http://127.0.0.1 로 여세요. (서고는 다른 기기와 공유되지 않습니다.)"
)
REMOTE_SUBSCRIPTION_MESSAGE = (
    "다른 기기에서 온 요청이라 이 PC의 구독 로그인({pid})을 쓰지 않습니다. "
    "자기 API 키를 브라우저 설정에 넣거나, 서버를 띄운 PC에서 쓰세요."
)
REMOTE_SERVER_RESOURCE_MESSAGE = (
    "다른 기기에서 온 요청이라 이 PC의 자원({pid} — 이 PC의 LM Studio나 서버에 적어 둔 주소)을 "
    "쓰지 않습니다. 자기 API 키로 쓰는 공급자(OpenRouter 등)를 고르거나, 서버를 띄운 PC에서 쓰세요."
)
REMOTE_NO_KEY_HINT = (
    "이 요청은 다른 기기에서 왔으므로 서버의 키와 구독 로그인을 쓰지 않습니다 — "
    "브라우저 설정에 자기 API 키를 넣으세요."
)


class CredentialHeaderError(ValueError):
    """머리 `X-CTB-LLM-Credentials`가 기형이다. 사유는 한국어이고 키 값을 담지 않는다."""


@dataclass(frozen=True)
class RequestScope:
    """요청 하나의 키 상태. keys는 {프로바이더 id: 키}, remote는 다른 기기에서 왔는가."""

    keys: Mapping[str, str] = field(default_factory=dict)
    remote: bool = False


_scope: contextvars.ContextVar[Optional[RequestScope]] = contextvars.ContextVar(
    "ctb_llm_request_credentials", default=None
)


# ── 판정·해석(순수 함수) ────────────────────────────────────────────────


def _host_name(host_header: str) -> str:
    """Host 머리에서 포트를 뗀 이름(소문자).

    예: `[::1]:8000` → `[::1]`, `localhost:8000` → `localhost`.
    """
    h = host_header.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        return h[: end + 1] if end != -1 else h
    return h.split(":", 1)[0] if h.count(":") == 1 else h


def has_forwarding_headers(header_names: Iterable[str]) -> bool:
    """프록시·터널이 남기는 머리가 있는가. 입력: 머리 이름들(대소문자 무관)."""
    for name in header_names:
        n = str(name).lower()
        if n in _FORWARDING_EXACT or n.startswith(_FORWARDING_PREFIXES):
            return True
    return False


def is_local_request(
    client_host: Optional[str], host_header: Optional[str], headers: Iterable[str]
) -> bool:
    """이 PC(루프백)에서 온 요청인가 — 셋 다 맞아야 True.

    입력: client_host — 소켓 상대 주소(uvicorn이 proxy_headers=False로 돌아 고쳐 쓰지 않은 값),
          host_header — Host 머리 값, headers — 요청 머리 이름들(또는 머리 dict).
    출력: True면 로컬.

    왜 셋인가:
        ① 소켓 상대만 보면 같은 PC에서 도는 터널(cloudflared 등)이 127.0.0.1로 붙어 로컬로 보인다.
        ② Host가 루프백 이름이 아니면 터널이 바깥 이름을 넘긴 것이거나 DNS 재바인딩(악성 사이트가
           자기 이름을 127.0.0.1로 풀어 이 서버를 부름)이다.
        ③ 전달 머리가 있으면 프록시를 거쳤다.
    """
    if not client_host or client_host not in _LOOPBACK_PEERS:
        return False
    if not host_header or _host_name(host_header) not in _LOOPBACK_HOSTS:
        return False
    return not has_forwarding_headers(headers)


def parse_header(raw: Optional[str]) -> dict[str, str]:
    """머리 값 → {프로바이더 id: 키}. 없거나 빈 값이면 {}.

    기형이면 CredentialHeaderError(한국어 사유, 키 값 없음). 빈 문자열 키는 《그 키 없음》으로 뺀다.
    모르는 프로바이더 id도 모양만 맞으면 그대로 보관한다.
    """
    if raw is None:
        return {}
    raw = raw.strip()
    if not raw:
        return {}
    where = f"요청 머리 {HEADER}"
    if len(raw) > _MAX_HEADER_CHARS:
        raise CredentialHeaderError(f"{where}가 너무 깁니다({_MAX_HEADER_CHARS}자 넘음).")
    try:
        padded = raw + "=" * (-len(raw) % 4)
        data = base64.b64decode(padded, altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise CredentialHeaderError(
            f"{where}를 base64url로 풀지 못했습니다 — 화면이 보낸 값이 아니면 지우고 다시 넣으세요."
        ) from None
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CredentialHeaderError(
            f"{where}의 내용이 JSON이 아닙니다 — {{\"프로바이더\": \"키\"}} 꼴이어야 합니다."
        ) from None
    if not isinstance(obj, dict):
        raise CredentialHeaderError(
            f"{where}의 내용이 객체가 아닙니다 — {{\"프로바이더\": \"키\"}} 꼴이어야 합니다."
        )
    if len(obj) > _MAX_PROVIDERS:
        raise CredentialHeaderError(
            f"{where}에 프로바이더가 너무 많습니다({_MAX_PROVIDERS}개 넘음)."
        )
    out: dict[str, str] = {}
    for pid, key in obj.items():
        if not isinstance(pid, str) or not _PROVIDER_ID.fullmatch(pid):
            raise CredentialHeaderError(
                f"{where}의 프로바이더 이름이 올바르지 않습니다(영문 소문자·숫자·밑줄만)."
            )
        if not isinstance(key, str):
            raise CredentialHeaderError(f"{where}의 '{pid}' 값이 문자열이 아닙니다.")
        key = key.strip(" ")
        if not key:
            continue
        if len(key) > _MAX_KEY_CHARS:
            raise CredentialHeaderError(f"{where}의 '{pid}' 키가 너무 깁니다.")
        # fullmatch — `$`는 끝 줄바꿈 앞에서도 맞아 `키\n`을 통과시킨다
        if not _KEY_CHARS.fullmatch(key):
            raise CredentialHeaderError(
                f"{where}의 '{pid}' 키에 공백·줄바꿈 같은 쓸 수 없는 글자가 있습니다 — "
                "키를 다시 붙여 넣으세요."
            )
        out[pid] = key
    return out


# ── 요청 컨텍스트 ────────────────────────────────────────────────────────


def begin(keys: Mapping[str, str], remote: bool) -> contextvars.Token:
    """요청 하나를 시작한다. 출력: 되돌릴 토큰(end에 넘긴다)."""
    return _scope.set(RequestScope(keys=dict(keys), remote=bool(remote)))


def end(token: contextvars.Token) -> None:
    _scope.reset(token)


def current() -> Optional[RequestScope]:
    """지금 요청의 키 상태. 요청 밖(CLI·시험·스크립트)이면 None."""
    return _scope.get()


def is_remote() -> bool:
    s = _scope.get()
    return bool(s and s.remote)


def request_key(provider_id: str) -> Optional[str]:
    """이 요청이 브라우저로 보낸 그 프로바이더의 키. 없으면 None."""
    s = _scope.get()
    if s is None:
        return None
    return s.keys.get(provider_id) or None


def request_scoped() -> bool:
    """이 요청의 결과가 서버 공용 캐시와 섞이면 안 되는가 — 원격이거나 요청 키가 있을 때.

    로컬이고 요청 키가 없으면 예전과 같은 길(서버 키)이라 공용 캐시를 그대로 쓴다.
    """
    s = _scope.get()
    return bool(s and (s.remote or s.keys))


def subscription_blocked_reason(provider_id: str) -> Optional[str]:
    """원격 요청에서 이 PC의 것(구독 로그인·LM Studio·저장된 주소)을 쓰려 하면 그 사유(한국어).

    아니면 None. 이름은 처음 셋(구독형) 때의 것이다 — 호출자가 여럿이라 그대로 두고 범위만 넓혔다.
    """
    if provider_id not in REMOTE_BLOCKED_PROVIDERS or not is_remote():
        return None
    if provider_id in SERVER_RESOURCE_PROVIDERS:
        return REMOTE_SERVER_RESOURCE_MESSAGE.format(pid=provider_id)
    return REMOTE_SUBSCRIPTION_MESSAGE.format(pid=provider_id)


def cache_tag() -> str:
    """LLM 결과 캐시 열쇠에 넣을 《키 출처》. 키 값은 들어가지 않는다(지문 해시 앞 12자).

    값: `server`(요청 밖·로컬이고 요청 키 없음) / `local:req-<지문>` /
    `remote:req-<지문>` / `remote:none`.
    왜: 같은 글을 다른 키로 물은 답이 10분 동안 서로에게 돌아가면, 원격 요청이 서버 키로 얻은
    답을 공짜로 받거나 남의 키로 얻은 답을 받는다.
    """
    s = _scope.get()
    if s is None or (not s.remote and not s.keys):
        return "server"
    where = "remote" if s.remote else "local"
    if not s.keys:
        return f"{where}:none"
    blob = json.dumps(sorted(s.keys.items()), ensure_ascii=True).encode("ascii")
    return f"{where}:req-{hashlib.sha256(blob).hexdigest()[:12]}"


# ── 가리기 ───────────────────────────────────────────────────────────────


def _mask(key: str) -> str:
    """키 하나를 가린 꼴. 12자 이상이면 `…끝4글자`, 짧으면 `…`만(끝 넷이 키의 대부분이 된다)."""
    return "…" + key[-4:] if len(key) >= 12 else "…"


def _known_keys(keys: Optional[Mapping[str, str]] = None) -> list[str]:
    """가릴 키 값들. keys를 주면 그것을, 아니면 지금 요청의 키를 쓴다."""
    if keys is None:
        s = _scope.get()
        keys = s.keys if s is not None else {}
    if not keys:
        return []
    # 긴 키부터 — 한 키가 다른 키를 품고 있으면 짧은 것부터 바꾸면 긴 것의 나머지가 남는다
    return sorted({k for k in keys.values() if len(k) >= 4}, key=len, reverse=True)


def scrub(text):
    """이 요청이 보낸 키 값을 `…끝4글자`로 가린다. 요청 밖이거나 키가 없으면 그대로 돌려준다.

    입력: 문자열(문자열이 아니면 그대로). 출력: 가린 문자열.
    """
    if not isinstance(text, str) or not text:
        return text
    for key in _known_keys():
        if key in text:
            text = text.replace(key, _mask(key))
    return text


def scrub_bytes(data: bytes, keys: Optional[Mapping[str, str]] = None) -> bytes:
    """scrub의 바이트판 — 응답 본문·머리용. 키는 ASCII라 UTF-8 바이트로 그대로 찾는다.

    keys: 가릴 키 dict. 응답 본문은 요청 컨텍스트가 끝난 뒤에 흘러 나갈 수 있어(스트리밍)
    미들웨어가 키 목록을 직접 넘긴다. 주지 않으면 지금 요청의 키.
    """
    if not data:
        return data
    for key in _known_keys(keys):
        kb = key.encode("utf-8")
        if kb in data:
            data = data.replace(kb, _mask(key).encode("utf-8"))
    return data


_log_factory_installed = False


def install_log_scrubber() -> None:
    """모든 로그 기록에서 이 요청의 키를 가린다 — 한 번만 깐다(여러 번 불러도 같다).

    왜 기록 공장(setLogRecordFactory)인가: 로거마다 필터를 달면 새 로거에서 또 빠지고, 핸들러에
    달면 pytest caplog·uvicorn처럼 나중에 붙는 핸들러를 못 덮는다. 기록이 만들어지는 자리 한
    곳에서 가리면 어느 핸들러로 나가든 같다. 요청 밖·키 없는 요청은 아무것도 하지 않는다.
    한계: 예외 추적(traceback) 안의 지역 변수 값은 다루지 않는다 — 추적 문구는 가린다.
    """
    global _log_factory_installed
    if _log_factory_installed:
        return
    base_factory = logging.getLogRecordFactory()

    def _factory(*args, **kwargs):
        record = base_factory(*args, **kwargs)
        if not _known_keys():
            return record
        try:
            msg = record.getMessage()
            clean = scrub(msg)
            if clean != msg:
                record.msg, record.args = clean, None
            if record.exc_info and not record.exc_text:
                record.exc_text = scrub(logging.Formatter().formatException(record.exc_info))
        except Exception:  # noqa: BLE001 — 가리기 실패로 기록 자체가 죽으면 안 된다
            pass
        return record

    logging.setLogRecordFactory(_factory)
    _log_factory_installed = True

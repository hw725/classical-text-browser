"""이 PC 브라우저를 거쳐 오는 요청을 한 곳에서 거른다 — 경로 탈출·다른 출처 요청(CSRF).

server.py의 가장 바깥 미들웨어(`_request_credentials`)가 《이 PC에서 온 요청》으로 판정한 뒤
이 모듈의 순수 함수들을 차례로 부른다. 다른 기기에서 온 요청은 그 앞에서 이미 전부 403이다.

남은 위협과 막는 자리:
    1. **악성 웹사이트가 이 PC 브라우저를 시켜** `http://127.0.0.1:<포트>/api/…`를 부른다.
       CORS 미들웨어가 없어 응답은 못 읽지만 요청은 실행된다 — `fetch(u, {method:"POST",
       mode:"no-cors", body: Blob([JSON])})`는 Content-Type 없이 나가고, FastAPI는 Content-Type이
       없으면 본문을 JSON으로 푼다(fastapi/routing.py). HTML form 하나로 multipart 라우트도 돈다.
       → `origin_problem`(Sec-Fetch-Site·Origin), `content_type_problem`(무타입 본문 415).
    2. **경로 인자 탈출**: Starlette 경로 인자는 `/`만 막아 `%5C`(`\\`)·`%2E%2E`(`..`)·`C:`가
    통과한다.
       → `path_problem`이 디코드한 경로를 통째로 본다.
    3. **쿼리·JSON 본문의 이름 값**(`?part_id=..\\..`, `{"part_id": "C:/x"}`):
       → `query_id_problem`·`body_id_problem`이 이름 칸으로 쓰이는 키만 core.safe_path 규칙으로
       본다.
       파일 이름을 조립하는 core 함수도 safe_path를 다시 부른다(CLI·새 라우트에서 빠지지 않게 — 이
       층은 첫 그물이고 마지막 방어선은 core다).

왜 머리가 둘 다 없는 요청은 통과시키는가:
    명령줄(curl)·스크립트·시험(TestClient)·옛 브라우저는 Sec-Fetch-Site도 Origin도 보내지 않는다.
    이 PC의 프로그램은 이미 서버에 마음대로 접속할 수 있으므로 막아서 얻는 것이 없다. 위협은
    《브라우저가 다른 출처의 페이지를 대신해 보내는 요청》이고, 2020년 이후의 브라우저는 모든 요청에
    Sec-Fetch-Site를, 상태를 바꾸는 교차 출처 요청에는 Origin을 붙인다.
"""

from __future__ import annotations

from typing import Iterable, Mapping, Optional
from urllib.parse import urlsplit

from core.safe_path import is_unc_path, segment_problem

# 상태를 바꿀 수 있는 메서드.
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# 이 서버의 출처로 인정하는 이름(루프백). Host 머리는 앞 단계(is_local_request)에서 이미 이 중
# 하나다.
_LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost", "::1"})

# 쿼리·JSON 본문에서 **파일·폴더 이름 한 칸**으로 쓰이는 키. 값이 문자열이면 safe_path 규칙으로
# 본다.
# 일부러 넣지 않은 것: `name`(태그·엔티티 표시 이름은 `/`를 담을 수 있다), `interp_branch`·
# `original_branch`(git 가지 이름은 `/`를 담는다), `path`·`backup_path`(임의 경로를 받는 설계 —
# UNC만 따로 막는다, _PATH_KEYS).
ID_KEYS = frozenset(
    {
        "part_id",
        "doc_id",
        "document_id",
        "interp_id",
        "interpretation_id",
        "source_document_id",
        "repo_id",
        "block_id",
        "unit_id",
        "layer",
        "sub_type",
        "entity_id",
        "entity_type",
        "tag_id",
        "filename",
        "trash_name",
        "trash_type",
    }
)
# 값이 이름 목록인 키.
ID_LIST_KEYS = frozenset({"block_ids", "ref_filenames", "unit_ids", "mark_ids", "source_ids"})
# 임의 경로를 받는 키 — 경로 자체는 사용자가 고르는 것이라 막지 않지만 UNC(네트워크 공유)는
# 거부한다.
PATH_KEYS = frozenset({"path", "library_path", "backup_path", "restore_path", "file_paths"})

# 본문을 풀어 볼 최대 크기. 이보다 큰 JSON은 이름 검사를 건너뛴다(core 쪽 검사가 남는다) —
# 이 앱의 JSON 본문은 쪽 단위라 수 MB를 넘지 않는다. 큰 업로드는 multipart라 여기 오지 않는다.
MAX_INSPECT_BYTES = 8 * 1024 * 1024
# JSON 트리를 훑는 최대 마디 수(깊은 중첩으로 CPU를 묶지 않게).
_MAX_NODES = 200_000

FORBIDDEN_ORIGIN_MESSAGE = (
    "다른 웹사이트(또는 같은 PC의 다른 앱)에서 보낸 요청이라 거부했습니다 — 이 앱의 화면에서 "
    "누른 것이 아닙니다. 이 앱은 http://127.0.0.1 에서 연 화면의 요청만 받습니다."
)
NO_CONTENT_TYPE_MESSAGE = (
    "요청 본문의 형식(Content-Type)이 없어 거부했습니다. JSON이면 "
    "`Content-Type: application/json` 머리를 붙여 보내세요."
)


def _seg_value_problem(key: str, value) -> Optional[str]:
    """키 하나의 값 검사. None·빈 문자열은 《고르지 않음》으로 보고 넘긴다(라우트가 판단한다)."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        return None  # 숫자·불값 등 — 이름이 아니다(스키마 검증은 라우트가 한다)
    why = segment_problem(value)
    if why:
        return (
            f"요청 값 《{key}》를 쓸 수 없습니다 — {why}. "
            "(이름 규칙: 폴더 한 칸이 되는 이름만 — 경로·드라이브 문자는 안 된다)"
        )
    return None


def path_problem(path: str) -> Optional[str]:
    """디코드한 요청 경로에 경로 탈출 조각이 있으면 한국어 사유, 없으면 None.

    입력: path — ASGI scope의 `path`(서버가 %XX를 푼 값).
    거부: `\\`·NUL·제어 문자, `.`·`..` 조각, 콜론(`C:`·NTFS 스트림). 라우트 주소에는 이것들이
    필요 없다 — 문헌·권·사전 이름은 모두 safe_path 규칙(콜론·역슬래시 금지)을 따른다.
    """
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in path):
        return "주소에 제어 문자가 있습니다"
    if "\\" in path:
        return "주소에 역슬래시(\\, %5C)가 있습니다"
    for seg in path.split("/"):
        if seg in (".", ".."):
            return "주소에 《.》·《..》 조각이 있습니다"
        if ":" in seg:
            return "주소에 콜론(:)이 있습니다(드라이브 문자로 서고 밖을 가리킬 수 있습니다)"
    return None


def _server_port(host_header: Optional[str], scheme: str) -> Optional[int]:
    """Host 머리의 포트(없으면 스킴 기본값)."""
    h = (host_header or "").strip()
    if not h:
        return None
    try:
        port = urlsplit(f"//{h}").port
    except ValueError:
        return None
    if port is None:
        return 443 if scheme == "https" else 80
    return port


def is_same_origin(origin: str, host_header: Optional[str], scheme: str = "http") -> bool:
    """Origin 머리가 이 서버의 출처(루프백 이름 + 이 요청의 포트)인가.

    왜 이름 셋을 다 받는가: 같은 서버를 `localhost`로 열든 `127.0.0.1`로 열든 이 PC의 같은 앱이다
    (브라우저에는 서로 다른 출처지만 공격자가 고를 수 있는 이름이 아니다 — 루프백이다).
    포트는 반드시 같아야 한다 — 같은 PC의 다른 포트는 다른 앱(개발 서버·다른 로컬 도구)이다.
    """
    if not origin or origin == "null":
        return False
    try:
        u = urlsplit(origin)
        o_port = u.port
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or (u.hostname or "") not in _LOOPBACK_NAMES:
        return False
    if o_port is None:
        o_port = 443 if u.scheme == "https" else 80
    return o_port == _server_port(host_header, scheme)


def origin_problem(
    method: str, path: str, headers: Mapping[str, str], scheme: str = "http"
) -> Optional[str]:
    """브라우저가 다른 출처를 대신해 보낸 요청이면 403 사유, 아니면 None.

    판정표(시험 tests/test_origin_guard.py가 고정한다):
      ① `Sec-Fetch-Site`가 있으면 `same-origin`·`none`(주소창·북마크)만 통과. `same-site`(같은 PC의
         다른 포트 앱)·`cross-site`는 거부 — 메서드를 가리지 않는다(쓰기를 하는 GET이 있다).
         예외: `/api/`가 아닌 경로(`/`·`/static/…`)의 GET·HEAD이면서 `Sec-Fetch-Mode: navigate` —
         다른 곳의 링크로 앱 첫 화면을 여는 것은 막지 않는다.
      ② 그 머리가 없고 상태를 바꾸는 메서드인데 `Origin`이 있으면 이 서버 출처여야 한다.
      ③ 둘 다 없으면 통과(명령줄·스크립트·시험 — 모듈 머리말 참조).
    """
    m = method.upper()
    site = (headers.get("sec-fetch-site") or "").strip().lower()
    if site:
        if site in ("same-origin", "none"):
            return None
        if (
            m in ("GET", "HEAD")
            and not path.startswith("/api/")
            and (headers.get("sec-fetch-mode") or "").strip().lower() == "navigate"
        ):
            return None
        return FORBIDDEN_ORIGIN_MESSAGE
    origin = headers.get("origin")
    if m in UNSAFE_METHODS and origin is not None:
        if not is_same_origin(origin.strip(), headers.get("host"), scheme):
            return FORBIDDEN_ORIGIN_MESSAGE
    return None


def has_body(headers: Mapping[str, str]) -> bool:
    """요청에 본문이 있는가(Content-Length > 0 또는 Transfer-Encoding)."""
    if headers.get("transfer-encoding"):
        return True
    try:
        return int(headers.get("content-length") or "0") > 0
    except ValueError:
        return True  # 기형 길이 — 본문이 있다고 보고 형식을 요구한다


def content_type_problem(method: str, path: str, headers: Mapping[str, str]) -> Optional[str]:
    """`/api/` 아래 상태를 바꾸는 요청에 본문이 있는데 Content-Type이 없으면 415 사유.

    왜: FastAPI 0.129까지는 Content-Type이 없는 본문을 JSON으로 풀었다. 브라우저의 `no-cors`
    요청은 Content-Type을 고를 수 없지만 **빼는 것**은 된다(Blob 본문) — 그 길 하나로 JSON 라우트
    전부가 다른 출처에서 실행됐다. 이 앱의 화면은 JSON에 언제나 Content-Type을 붙이고, 파일 올리기는
    FormData라 브라우저가 multipart 머리를 붙인다(src/app/static/js 전수 확인, 2026-11-29).

    FastAPI 0.132부터는 스스로 막는다(`strict_content_type` 기본 켬 — 무타입 본문을 JSON으로 풀지
    않아 본문 모델 라우트는 422). 그래도 이 검사는 남긴다: 그 검사는 **FastAPI가 본문을 푸는
    라우트**에만 걸리고, 본문을 직접 읽어 `json.loads`하는 라우트(`version.py`의 해석 가져오기)는
    여전히 무타입 본문을 받는다. 여기서 막으면 라우트 모양과 무관하게 한 곳에서 415로 끝난다
    (2026-11-29 웹 서버 묶음을 올리며 확인).
    """
    if method.upper() not in UNSAFE_METHODS or not path.startswith("/api/"):
        return None
    if not has_body(headers):
        return None
    if (headers.get("content-type") or "").strip():
        return None
    return NO_CONTENT_TYPE_MESSAGE


# 요청 본문 크기 상한(MB). 근거: 이 앱이 받는 가장 큰 것은 스캔 PDF 올리기다 — 실측 문헌 하나가
# 78.9MB였고(server.py `_no_store_api` 주석), 여러 권을 한 번에 올리면 수백 MB가 된다. 기본 4096MB는
# 그 열 배를 넘겨 정상 사용을 막지 않으면서, 끝없는 본문으로 임시 폴더(디스크)를 채우는 것만 막는다.
# 더 큰 파일을 올려야 하면 환경변수 CTB_MAX_UPLOAD_MB로 올린다.
MAX_BODY_MB_DEFAULT = 4096


def max_body_bytes() -> int:
    """본문 크기 상한(바이트) — 환경변수 CTB_MAX_UPLOAD_MB(정수 MB), 기본 4096MB."""
    import os

    try:
        mb = int(os.environ.get("CTB_MAX_UPLOAD_MB") or MAX_BODY_MB_DEFAULT)
    except ValueError:
        mb = MAX_BODY_MB_DEFAULT
    return max(1, mb) * 1024 * 1024


def body_size_problem(headers: Mapping[str, str]) -> Optional[str]:
    """Content-Length가 상한을 넘으면 413 사유(본문을 읽기 전에 끊는다). 길이 머리가 없는 요청
    (chunked)은 여기서 보지 않는다 — 읽히는 대로 세는 BodySizeLimit(server.py 가장 바깥)이
    맡는다."""
    try:
        n = int(headers.get("content-length") or "0")
    except ValueError:
        return None
    limit = max_body_bytes()
    if n > limit:
        return (
            f"올린 내용이 너무 큽니다({n // (1024 * 1024)}MB > 상한 {limit // (1024 * 1024)}MB). "
            "파일을 나눠 올리거나 환경변수 CTB_MAX_UPLOAD_MB로 상한을 올리세요."
        )
    return None


def _too_large_message(limit: int) -> str:
    return (
        f"올린 내용이 너무 큽니다(상한 {limit // (1024 * 1024)}MB를 넘었습니다). "
        "파일을 나눠 올리거나 환경변수 CTB_MAX_UPLOAD_MB로 상한을 올리세요."
    )


class _BodyTooLarge(Exception):
    """본문이 상한을 넘었다 — BodySizeLimit이 receive에서 던지고 스스로 받는다."""


class BodySizeLimit:
    """요청 본문을 **읽히는 대로 세어** 상한을 넘으면 413으로 끊는 순수 ASGI 감싸개(2026-11-29,
    B-091).

    왜 있는가: body_size_problem은 Content-Length만 본다. `Transfer-Encoding: chunked`(길이 없음)
    본문은 그 검사를 지나 끝없이 흘러 들어와 임시 폴더(디스크)를 채울 수 있었다.
    왜 BaseHTTPMiddleware가 아니라 ASGI인가: 그 미들웨어는 본문 스트림을 감싸 넘길 길이 없다.
        여기서는 앱에 넘기는 `receive`를 감싸 조각마다 바이트를 더한다.
    넘었을 때: receive가 예외를 던져 앱의 읽기를 멈춘다. 앱이 그 예외를 다른 오류(FastAPI의 《본문
        해석 실패》 400 등)로 바꿔 답하려 해도, 응답 시작을 가로채 413을 대신 보낸다 — 사용자에게는
        언제나 같은 413과 같은 문구가 간다. 응답이 이미 나간 뒤면(앱이 본문을 다 읽기 전에 답을
        시작한
        드문 경우) 더 받지 않고 끊는다.
    상한: max_body_bytes()를 요청마다 읽는다(시험이 환경변수로 바꾼다).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        limit = max_body_bytes()
        state = {"seen": 0, "exceeded": False, "started": False, "replaced": False}

        async def counted_receive():
            if state["exceeded"]:
                raise _BodyTooLarge()
            message = await receive()
            if message.get("type") == "http.request":
                state["seen"] += len(message.get("body") or b"")
                if state["seen"] > limit:
                    state["exceeded"] = True
                    raise _BodyTooLarge()
            return message

        async def send_413():
            import json

            body = json.dumps({"error": _too_large_message(limit)}, ensure_ascii=False).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 413,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"connection", b"close"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})

        async def guarded_send(message):
            if state["exceeded"] and not state["started"]:
                # 앱이 다른 상태 번호로 답하려는 것을 413으로 바꿔 보낸다(한 번만)
                if not state["replaced"]:
                    state["replaced"] = True
                    state["started"] = True
                    await send_413()
                return
            if state["replaced"]:
                return  # 앱의 나머지 응답 조각은 버린다
            if message.get("type") == "http.response.start":
                state["started"] = True
            await send(message)

        try:
            await self.app(scope, counted_receive, guarded_send)
        except _BodyTooLarge:
            if not state["started"]:
                state["started"] = True
                state["replaced"] = True
                await send_413()
        except Exception:
            # 앱이 _BodyTooLarge를 다른 예외로 감싸 올렸다(예외 묶음 등) — 넘은 것이 원인이면 413
            if state["exceeded"] and not state["started"]:
                state["started"] = True
                state["replaced"] = True
                await send_413()
                return
            raise


def query_id_problem(items: Iterable[tuple[str, str]]) -> Optional[str]:
    """쿼리 문자열의 이름 값 검사. 입력: (키, 값) 쌍들. 출력: 사유 또는 None."""
    for key, value in items:
        if key in ID_KEYS or key in ID_LIST_KEYS:
            why = _seg_value_problem(key, value)
            if why:
                return why
        elif key in PATH_KEYS and is_unc_path(value):
            return f"요청 값 《{key}》에 네트워크 경로(\\\\서버\\공유)는 쓸 수 없습니다."
    return None


def body_id_problem(data) -> Optional[str]:
    """JSON 본문 트리에서 이름 칸 키의 값을 검사한다. 출력: 첫 사유 또는 None.

    왜 트리 전체인가: `{"items": [{"part_id": …}]}`처럼 목록 안에 이름이 들어가는 라우트가 있다.
    키 이름만 보고 판정하므로 라우트를 몰라도 된다 — 새 라우트도 같은 이름을 쓰면 저절로 걸린다.
    """
    stack = [data]
    seen = 0
    while stack:
        node = stack.pop()
        seen += 1
        if seen > _MAX_NODES:
            return None
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ID_KEYS:
                    why = _seg_value_problem(key, value)
                    if why:
                        return why
                elif key in ID_LIST_KEYS and isinstance(value, list):
                    for v in value:
                        why = _seg_value_problem(key, v)
                        if why:
                            return why
                elif key in PATH_KEYS:
                    values = value if isinstance(value, list) else [value]
                    if any(isinstance(v, str) and is_unc_path(v) for v in values):
                        return (
                            f"요청 값 《{key}》에 네트워크 경로(\\\\서버\\공유)는 쓸 수 없습니다."
                        )
                if isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(node, list):
            stack.extend(v for v in node if isinstance(v, (dict, list)))
    return None


def wants_body_inspection(method: str, path: str, headers: Mapping[str, str]) -> bool:
    """본문을 읽어 이름 검사를 할 요청인가 — `/api/`의 JSON 본문이고 너무 크지 않을 때."""
    if method.upper() not in UNSAFE_METHODS or not path.startswith("/api/"):
        return False
    ctype = (headers.get("content-type") or "").lower()
    if "json" not in ctype:
        return False
    try:
        n = int(headers.get("content-length") or "0")
    except ValueError:
        return False
    return 0 < n <= MAX_INSPECT_BYTES

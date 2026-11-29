"""웹 앱 서버 — 라우터 조립 및 정적 파일 서빙.

FastAPI 기반. 서고 데이터를 API로 제공하고 정적 파일(HTML/CSS/JS)을 서빙한다.
D-001: 이 플랫폼의 주 인터페이스는 GUI이며, CLI는 보조 도구다.

아키텍처:
    이 파일은 FastAPI 앱 생성과 라우터 마운트, 미들웨어만 담당한다.
    실제 API 엔드포인트 235개가 app/routers/ 패키지의 9개 모듈에 분산된다
    (2026-10-17 실측):

    routers/documents.py     — 문헌·교정·서지·파서·권·회전·경계·강독 들이기·내보내기·틀 (48 라우트)
    routers/annotation.py    — L7 주석·사전형·인용마크 + AI보조 (34 라우트)
    routers/reading.py       — L5 표점·현토 + L6 번역 + 비고 + AI보조 (24 라우트)
    routers/composition.py   — 편성: 내용 트리·경계·제안·목차·자동 트리·신호 도출·LLM 표지 묻기·
                               구조 통째로 묻기·애매한 후보 2차 판정·규칙 미리 보기·
                               말로 규칙 넣기·쪼개기·리셋 (20 라우트)
    routers/interpretations.py — 해석 CRUD·레이어·의존·엔티티·관계·태그·
                               개념 병합·커넥톰 대조 (24 라우트)
    routers/llm_ocr.py       — LLM 상태 + OCR 실행·일괄·되돌리기·교정 패스·판독 계획·작업 계획
                               (27 라우트)
    routers/alignment.py     — 이체자 사전/정렬/일괄교정/문헌별 승인 (20 라우트)
    routers/library.py       — 서고·설정·백업·휴지통·검증·연결·업데이트·엔진·로그인·모델 후보·
                               판정 모델 (31 라우트)
    routers/version.py       — Git 그래프/되돌리기/스냅샷/가져오기 (7 라우트)

    공유 상태 및 헬퍼는 app/_state.py에 집약.

    이 수치는 scripts/check_doc_drift.py가 검사한다
    (D-079 — 줄을 넘긴 《(N 라우트)》도 본다). 라우트를 늘리거나 줄이면
    여기와 AGENTS.md(지침 정본 — CLAUDE.md는 가져오기 포인터)를 함께 고쳐야 pytest가 통과한다.
"""

import os
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

# src/ 디렉토리를 Python 경로에 추가
_src_dir = str(Path(__file__).resolve().parent.parent)
if _src_dir not in sys.path:
    sys.path.insert(0, _src_dir)

from app._state import (  # noqa: E402,F401
    RepoPathError,
    configure_library,
    set_library_path,
)
from app.routers import (  # noqa: E402,F401
    alignment,
    annotation,
    composition,
    documents,
    interpretations,
    library,
    llm_ocr,
    reading,
    version,
)


# 앱 버전.
#
# 왜 pyproject.toml을 직접 읽는가: **버전을 적는 곳은 하나여야 한다.**
# 여러 곳에 적으면 릴리스 때 일부만 고쳐져 화면이 옛 버전을 말하게 된다.
# 설치된 배포판의 메타데이터(dist-info)는 《실행 중인 인터프리터》의 것이라, GPU PC(.venv-gpu)에서는
# uv sync가 갱신하는 .venv와 어긋나 화면 아래에 옛 판(1.2.1)이 남았다(2026-09-06 보고).
# core.updater.current_version()이 pyproject → dist-info 순으로 읽는 정본이다.
def _app_version() -> str:
    """pyproject.toml의 판 번호. 실패하면 《unknown》."""
    try:
        from core.updater import current_version

        return current_version()
    except Exception:  # noqa: BLE001 — 저장소 밖에서 임포트될 때 등
        return "unknown"


APP_VERSION = _app_version()

app = FastAPI(
    title="고전서지 통합 브라우저",
    description="사람과 LLM이 함께 고전 텍스트를 읽고 번역하고 연구하는 통합 작업 환경",
    version=APP_VERSION,
)


@app.get("/api/app/version")
async def api_app_version():
    """앱 버전을 알려준다.

    목적: 화면 아래 상태바가 버전을 **하드코딩하지 않도록** 한다.
    출력: {"version": "1.2.0"}
    """
    return {"version": APP_VERSION}


# ── 저장소 경로 오류 → 표준 에러 응답 변환 ─────────────
# require_repo_path()(_state.py)가 던지는 RepoPathError를 이 프로젝트의
# 에러 규약({"error": ...} + 상태코드)으로 바꾼다. 라우터 각 지점에
# 오류 분기를 복제하지 않기 위한 단일 변환 지점이다.
@app.exception_handler(RepoPathError)
async def _repo_path_error_handler(request, exc: RepoPathError):
    from fastapi.responses import JSONResponse

    return JSONResponse({"error": str(exc)}, status_code=exc.status_code)


# ── 경로 탈출 → 400 ─────────────────────────────
# core.safe_path가 던지는 UnsafePathError(ValueError의 하위)를 라우트가 따로 잡지 않았으면 여기서
# 400으로
# 바꾼다. 문구는 한국어이고 절대 경로를 담지 않는다(safe_path가 그렇게 만든다). 이 처리기가 없으면
# 잡히지 않은 예외가 500이 되어 《서버 고장》처럼 보인다.
from core.safe_path import UnsafePathError  # noqa: E402
from core.url_guard import UnsafeUrlError  # noqa: E402


@app.exception_handler(UnsafePathError)
@app.exception_handler(UnsafeUrlError)
async def _unsafe_value_error_handler(request, exc: ValueError):
    """경로 탈출(UnsafePathError)·내부망 주소(UnsafeUrlError) → 400.

    문구는 한국어이고 절대 경로를 싣지 않는다.
    """
    from fastapi.responses import JSONResponse

    return JSONResponse({"error": str(exc)}, status_code=400)


# ── 라우터 마운트 ─────────────────────────────────
app.include_router(library.router)
app.include_router(documents.router)
app.include_router(composition.router)
app.include_router(interpretations.router)
app.include_router(llm_ocr.router)
app.include_router(alignment.router)
app.include_router(reading.router)
app.include_router(annotation.router)
app.include_router(version.router)

# ── 정적 파일 서빙 ───────────────────────────────
# 서고 유무와 관계없이 항상 마운트한다.

# MIME 형식을 직접 등록한다. StaticFiles는 파이썬 mimetypes를 쓰고, Windows에서는 그것이
# 레지스트리를 따라간다 — 이 PC에서 `.mjs`가 text/plain으로 나갔다(2026-10-11 실측). 브라우저는
# 모듈 스크립트를 text/plain이면 거부하므로 함께 실은 onnxruntime-web(static/vendor)이 깨진다.
# PC마다 레지스트리가 달라 `.js`도 틀어질 수 있어 셋을 모두 못박는다.
import mimetypes  # noqa: E402

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("application/wasm", ".wasm")


class _NoCacheStaticFiles(StaticFiles):
    """정적 파일에 재검증을 강제하는 StaticFiles.

    왜 필요한가:
        기본 StaticFiles는 Cache-Control을 붙이지 않는다. 그러면 브라우저가
        Last-Modified를 근거로 스스로 캐시 기간을 추정해(heuristic caching)
        **고친 JS·CSS를 다시 받지 않는다.** `?v=` 쿼리를 손으로 올려도
        올리는 것을 잊으면 같은 일이 벌어진다. 실제로 그 사고가 있었다:
        코드는 고쳐졌는데 화면은 옛 동작 그대로였다.

    왜 no-store가 아니라 no-cache인가:
        no-cache는 《캐시하되 쓸 때마다 서버에 물어보라》는 뜻이다.
        ETag가 함께 나가므로 내용이 그대로면 서버가 304를 돌려주어
        본문 전송이 없다. 로컬에서 도는 앱이라 이 왕복은 무시할 수준이고,
        대신 《고쳤는데 반영이 안 된다》가 원천적으로 사라진다.
    """

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


_static_dir = Path(__file__).parent / "static"
app.mount("/static", _NoCacheStaticFiles(directory=str(_static_dir)), name="static")


async def _llm_fallback_header(request, call_next):
    """자동 폴백에서 앞 순위가 실패했으면 응답 머리 `X-CTB-LLM-Fallback`에 싣는다 (D-143).

    왜 미들웨어인가: LLM을 부르는 라우트가 여럿이라 라우트마다 꼬리표를 붙이면 새 라우트에서 또
    빠진다. 요청마다 빈 목록을 깔고(라우터가 적는다) 응답에 옮긴다. 화면은 toast.js가 fetch 한
    곳에서 이 머리를 보고 알린다. 스트리밍 응답은 머리가 먼저 나가 실리지 않는다
    (llm/fallback_notice.py).
    """
    from llm import fallback_notice

    bucket, token = fallback_notice.begin()
    try:
        response = await call_next(request)
    finally:
        fallback_notice.end(token)
    if bucket:
        response.headers[fallback_notice.HEADER] = fallback_notice.header_value(bucket)
    return response


app.middleware("http")(_llm_fallback_header)


async def _commit_blocked_header(request, call_next):
    """이 요청 안에서 git 훅이 서고 저장소 커밋을 막았으면 응답 머리에 그 수를 싣는다.

    머리 이름은 `X-CTB-Commit-Blocked`.
    왜(D-149 후속): 표점·현토·번역·주석 저장 라우트 다수가 `except Exception: pass`로 커밋
    결과를 버려, 막힌 커밋이 서버 기록에만 남고 연구자는 몰랐다. LLM 폴백 머리와 같은 이유로
    한 곳에서 싣는다.
    값은 막힌 커밋 수(ASCII) — 화면 문구는 toast.js가 만든다.
    """
    from core import git_commit_guard

    bucket, token = git_commit_guard.begin_request()
    try:
        response = await call_next(request)
    finally:
        git_commit_guard.end_request(token)
    if bucket:
        response.headers[git_commit_guard.BLOCKED_HEADER] = str(len(bucket))
    return response


app.middleware("http")(_commit_blocked_header)


@app.middleware("http")
async def _no_store_api(request, call_next):
    """API 응답에 캐시 금지를 붙인다.

    왜 필요한가:
        API가 돌려주는 것은 **작업 중에 바뀌는 데이터**다 — OCR 결과, 레이아웃,
        교정, 진행 상황. 그런데 응답에 Cache-Control이 없으면 브라우저가
        스스로 캐시 기간을 추정한다(heuristic caching).

        실제로 그 사고가 있었다: 배치 OCR이 L3 전면 블록을 새로 만들었는데
        레이아웃 탭에는 《블록이 없던 시절》이 남아 있었다. 교정 탭은 요청마다
        `cache: "no-store"`를 붙여 두어 바로 반영됐고, 레이아웃만 빠져 있었다.

    왜 호출부가 아니라 여기인가:
        점검해 보니 프론트에서 **변하는 데이터를 캐시 지정 없이 읽는 곳이
        47군데**였다. 한 곳씩 고치면 새로 쓰는 코드에서 또 빠진다.
        서버가 한 번 붙이면 그 부류가 통째로 사라진다.

    정적 파일과 달리 no-store인 이유:
        정적 파일은 내용이 그대로면 304로 끝나 이득이 있다(위 참조).
        API 응답은 매번 달라지는 것이 정상이라 재검증할 값이 없다.

    빼는 것 하나 — 원본 PDF:
        `/pdf/{part}`는 《작업 중에 바뀌는 데이터》가 아니라 **원본 파일**이다. 78.9MB짜리
        문헌에 no-store를 붙이면 쪽을 넘길 때마다 조각을 다시 받는다. ETag가 함께 나가므로
        no-cache(《쓸 때마다 물어보라》)면 바뀌지 않은 동안 304로 끝난다 —
        《고쳤는데 반영이 안 된다》는 그대로 막으면서 재전송만 없앤다.
    """
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/api/"):
        if "/pdf/" in path:
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        else:
            response.headers["Cache-Control"] = "no-store"
    return response


# 로그 기록에서 요청 키를 가린다 — 서버 기록·pytest caplog 어디로 나가든(llm/credentials.py).
from llm import credentials as _credentials  # noqa: E402

_credentials.install_log_scrubber()

# 응답 본문을 다시 쓸(가릴) 형식. 그 밖(PDF·이미지 등 바이너리)은 손대지 않는다 — 키가 들어갈
# 자리가 아니고, 큰 파일을 메모리에 다시 담으면 안 된다.
_SCRUB_BUFFERED_TYPES = ("application/json", "text/plain", "text/html", "application/problem+json")


async def _scrub_response(response, keys):
    """요청 키가 응답 머리·본문에 섞였으면 가린다. 출력: 같은 응답(또는 본문을 다시 쓴 새 응답).

    입력: response — call_next가 돌려준 응답, keys — 이 요청이 보낸 {프로바이더: 키}.
    왜 응답 전체인가: 라우트 수백 곳이 `{"error": str(e)}`·`HTTPException(detail=str(e))`로 공급자
    오류문을 그대로 싣는다. 공급자 SDK 오류에는 키가 섞여 나올 수 있다(주소에 `?key=`를 다는
    API가 있다). 한 곳씩 고치면 새 라우트에서 또 빠진다 — 키를 보낸 요청의 응답만 여기서 한 번 본다.
    키 목록을 인자로 받는 까닭: 스트리밍 본문은 요청 컨텍스트를 되돌린 뒤에 흘러 나간다.
    """
    from starlette.responses import Response

    raw_headers = [(k, _credentials.scrub_bytes(v, keys)) for k, v in response.raw_headers]
    ctype = (response.headers.get("content-type") or "").lower()
    if ctype.startswith("text/event-stream"):
        # 스트리밍(SSE)은 사건 하나가 조각 하나다 — 조각마다 가린다(길이 머리가 없다)
        inner = response.body_iterator

        async def _gen():
            async for chunk in inner:
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8")
                yield _credentials.scrub_bytes(chunk, keys)

        response.body_iterator = _gen()
        response.raw_headers = raw_headers
        return response
    if not ctype.startswith(_SCRUB_BUFFERED_TYPES):
        response.raw_headers = raw_headers
        return response
    body = b""
    async for chunk in response.body_iterator:
        body += chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
    body = _credentials.scrub_bytes(body, keys)
    new = Response(content=body, status_code=response.status_code)
    new.raw_headers = [(k, v) for k, v in raw_headers if k.lower() != b"content-length"] + [
        (b"content-length", str(len(body)).encode("ascii"))
    ]
    new.background = response.background
    return new


async def _local_request_problem(request):
    """이 PC에서 온 요청을 한 번 더 거른다(app/request_guard.py). 출력: 거부 응답 또는 None.

    차례: ① 다른 출처가 브라우저를 시켜 보낸 요청(403) — 경로·본문을 보기 전에 끝낸다.
    ② 주소의 경로 탈출 조각(400) — 경로 인자(`{part_id}` 등)는 여기서 통째로 끊긴다.
    ③ 본문은 있는데 Content-Type이 없는 요청(415), 본문 크기 상한(413). ④ 쿼리·JSON 본문의 이름
    값(400).
    왜 이 순서인가: 다른 출처 요청에는 무엇이 틀렸는지 알려 줄 까닭이 없다(403 하나로 끝).
    본문을 읽은 뒤에도 라우트가 같은 본문을 다시 읽는다 — Starlette의 http 미들웨어는 미들웨어가
    읽은
    본문을 캐시해 안쪽에 다시 흘려 준다(starlette 0.28+ `_CachedRequest`).
    """
    import json

    from fastapi.responses import JSONResponse

    from app import request_guard as rg

    method = request.method
    path = request.scope.get("path", "")
    headers = request.headers
    why = rg.origin_problem(method, path, headers, request.url.scheme)
    if why:
        return JSONResponse({"error": why}, status_code=403)
    why = rg.path_problem(path)
    if why:
        return JSONResponse({"error": f"{why} — 요청을 거부했습니다."}, status_code=400)
    why = rg.content_type_problem(method, path, headers)
    if why:
        return JSONResponse({"error": why}, status_code=415)
    why = rg.body_size_problem(headers)
    if why:
        return JSONResponse({"error": why}, status_code=413)
    why = rg.query_id_problem(request.query_params.multi_items())
    if why:
        return JSONResponse({"error": why}, status_code=400)
    if rg.wants_body_inspection(method, path, headers):
        raw = await request.body()
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            data = None  # 기형 JSON은 라우트가 422로 답한다
        why = rg.body_id_problem(data) if data is not None else None
        if why:
            return JSONResponse({"error": why}, status_code=400)
    return None


async def _request_credentials(request, call_next):
    """요청마다 LLM 키 상태를 깐다 — 이 PC 요청인가, 브라우저가 키를 보냈는가 (llm/credentials.py).

    - 로컬 판정: 소켓 상대·Host 머리·전달 머리 셋 다 루프백이어야 로컬. 원격이면 서버의 키·
      구독 로그인을 쓰지 않는다(`LlmConfig.get_api_key`·구독형 공급자가 이 상태를 본다).
    - 머리 `X-CTB-LLM-Credentials`(base64url JSON)만 받는다. 기형이면 400(키 값은 사유에 없다).
    - **원격이면 경로를 가리지 않고 전부 403이다**(화면·정적 파일·API 모두). 이 앱은 이 PC 전용이고
      서고는 다른 기기와 공유하지 않는다(사용자 결정 2026-11-29) — 접속 암호가 없으니 한 경로라도
      열면 주소를 아는 누구나 서고를 읽고 고친다.
    - 키를 보낸 요청이면 응답 머리·본문에서 그 키를 가린다(_scrub_response).
    - 로컬 요청도 다른 출처·경로 탈출·무타입 본문·이름 값을 한 번 더 거른다(_local_request_problem).

    왜 가장 바깥 미들웨어인가: 400·403은 다른 미들웨어·라우트에 닿기 전에 끝나야 하고, 안쪽
    미들웨어가 단 머리(폴백 알림)까지 가리려면 그보다 바깥이어야 한다. 안쪽 태스크는 컨텍스트를
    복사해 받으므로 여기서 깐 상태가 라우트·백그라운드 작업에 그대로 보인다.
    """
    from fastapi.responses import JSONResponse

    client_host = request.client.host if request.client else None
    remote = not _credentials.is_local_request(
        client_host, request.headers.get("host"), request.headers.keys()
    )
    if remote:
        # 머리 해석(400)보다 먼저 — 원격에는 이 서버에 대해 아무것도 알려 주지 않는다
        return JSONResponse({"error": _credentials.REMOTE_FORBIDDEN_MESSAGE}, status_code=403)
    rejected = await _local_request_problem(request)
    if rejected is not None:
        return rejected
    try:
        keys = _credentials.parse_header(request.headers.get(_credentials.HEADER))
    except _credentials.CredentialHeaderError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    token = _credentials.begin(keys, remote)
    try:
        response = await call_next(request)
    finally:
        _credentials.end(token)
    if keys:
        response = await _scrub_response(response, keys)
    return response


app.middleware("http")(_request_credentials)

# 본문 크기 상한의 둘째 그물 — 길이 머리 없는(chunked) 본문을 읽히는 대로 세어 넘으면 413
# (app/request_guard.BodySizeLimit, B-091). 가장 바깥에 둔다: 안쪽 어느 미들웨어·라우트가 본문을
# 읽든 이 감싸개의 receive를 거친다. Content-Length가 붙은 요청은 _local_request_problem이 먼저
# 끊는다.
from app.request_guard import BodySizeLimit as _BodySizeLimit  # noqa: E402

app.add_middleware(_BodySizeLimit)


# CTB_LIBRARY 환경변수가 있으면 그 서고로 시작한다(스크립트·컨테이너에서 서고를 넘길 때). 없으면
# serve --library 또는 브라우저에서 고른다.
_env_library = os.environ.get("CTB_LIBRARY")
if _env_library and Path(_env_library).exists():
    configure_library(_env_library)
    print(f"서고(자동 재적재): {_env_library}")


def configure(library_path: str | Path) -> FastAPI:
    """서고 경로를 설정한다(정적 파일은 모듈을 읽을 때 이미 마운트된다).

    목적: 서버 시작 전(또는 런타임에 서고 전환 시) 서고 경로를 지정한다.
    입력: library_path — 서고 디렉토리 경로.
    출력: 설정된 FastAPI 앱 인스턴스.

    서고 전환 시 주의:
        - LLM 라우터 캐시를 초기화한다 (서고별 .env가 다를 수 있음).
        - 최근 서고 목록에 추가한다.
    """
    configure_library(library_path)
    return app


# ── 하위 호환: parsers/generic_llm.py 등에서 사용 ──
# 기존에 `from app.server import _get_llm_router` 형태로 접근하는 코드 지원
from app._state import _get_llm_router  # noqa: E402,F401

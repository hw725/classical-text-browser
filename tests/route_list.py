"""앱의 라우트를 평평한 목록으로 꺼낸다 — 라우트를 훑는 시험이 함께 쓴다.

왜 따로 두는가:
    FastAPI 0.137부터 `app.routes`는 평평한 목록이 아니다. `include_router()`한 라우터는
    라우트를 복사해 넣지 않고 `_IncludedRouter` 한 칸으로 남는다(경로 없음). 예전처럼
    `for r in app.routes`로 훑으면 문서 경로 몇 개만 보이고 /api/ 라우트는 **하나도 안 보인다.**
    예외가 나지 않는다 — 《모든 라우트에 나쁜 값》 시험이 0건을 돌고 초록으로 끝난다(2026-11-29,
    웹 서버 묶음을 올리며 실측). 그래서 훑는 자리를 이 함수 하나로 모으고, 개수가 터무니없이
    적으면 여기서 실패하게 했다.

    FastAPI가 공개한 길은 `fastapi.routing.iter_route_contexts`다(0.137.2+). 돌려주는
    `RouteContext`는 `path`·`methods`·`endpoint`를 주고, 나머지 속성(`dependant` 등)은 실제
    라우트로 넘겨 준다. 그 함수가 없는 옛 판에서는 `app.routes`가 이미 평평하므로 그대로 쓴다.
"""

from __future__ import annotations

# /api/ 라우트 수의 하한. 실제는 235개(AGENTS.md 라우터 트리, D-079가 기계로 맞춘다).
# 정확한 수는 그쪽 시험이 지키고, 여기서는 《훑기가 통째로 비었다》만 잡는다.
_MIN_API_ROUTES = 200


def iter_routes(app):
    """앱의 모든 라우트(포함한 라우터 속까지)를 하나씩 낸다.

    입력: app — FastAPI 앱.
    출력: 라우트 객체(새 판은 RouteContext, 옛 판은 APIRoute 등). `path`·`methods`·`endpoint`·
          `dependant`를 읽을 수 있다. 원래 라우트 종류는 `original_route(r)`로 본다.
    """
    try:
        from fastapi.routing import iter_route_contexts
    except ImportError:  # 0.137.2 전 — app.routes가 평평하다
        yield from app.routes
        return
    yield from iter_route_contexts(app.routes)


def original_route(r):
    """RouteContext면 감싼 원래 라우트를, 아니면 그대로 돌려준다(isinstance 검사용)."""
    return getattr(r, "original_route", r)


def api_routes(app):
    """`/api/` 아래 라우트 목록. 너무 적으면(훑기가 비면) 바로 실패한다."""
    out = [r for r in iter_routes(app) if (getattr(r, "path", None) or "").startswith("/api/")]
    assert len(out) >= _MIN_API_ROUTES, (
        f"/api/ 라우트가 {len(out)}개만 보인다 — 라우트 훑기가 비었다(FastAPI 라우트 구조 변경?)."
    )
    return out

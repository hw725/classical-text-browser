"""라우터 공통 상태 및 헬퍼.

모든 라우터가 이 모듈에서 get_library_path(), _get_llm_router() 등을 import한다.
순환 import 방지를 위해 이 모듈은 core/llm/ocr 모듈만 lazy-import한다.
"""

import copy
import hashlib
import logging
import re
import time
from pathlib import Path

from core.safe_path import check_not_unc

logger = logging.getLogger(__name__)

# ── 전역 상태 ─────────────────────────────────

_library_path: Path | None = None
_llm_router = None
_ocr_registry = None
_ocr_pipeline = None
_llm_result_cache: dict[str, tuple[float, dict]] = {}

# 저장소 ID 패턴 — 단일 진실원은 core/repo_id.py.
# 경로 탈출(../ 등)을 원천 차단하기 위해 API 계층에서도 검증한다.
from core.repo_id import REPO_ID_PATTERN as _REPO_ID_PATTERN  # noqa: E402
from core.repo_id import REPO_ID_RULE_TEXT as _REPO_ID_RULE_TEXT  # noqa: E402


class RepoPathError(Exception):
    """저장소 경로 확보 실패 — require_repo_path()가 던진다.

    server.py에 등록된 예외 핸들러가 이 예외를
    JSONResponse({"error": ...}, status_code)로 변환한다.

    왜 예외 방식인가:
        라우터 ~95곳이 `_library_path / "documents" / doc_id` 식으로 경로를
        인라인 조립하면서 ID 검증이 누락돼 있었다 (2026-07-17 감사 축②).
        반환값 None을 검사하는 방식이면 95곳마다 오류 분기가 복제되지만,
        예외 방식이면 각 지점이 한 줄 치환으로 끝나고 오류 응답 형식이
        핸들러 한 곳에 모인다.
    """

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def require_repo_path(repo_type: str, repo_id) -> Path:
    """검증된 저장소 경로를 반환한다. 실패 시 RepoPathError를 던진다.

    입력: repo_type — "documents" 또는 "interpretations".
          repo_id — 문헌/해석 저장소 ID (형식 검증됨).
    출력: <서고>/<repo_type>/<repo_id> 경로 (존재 여부는 검사하지 않음 —
          존재 검사와 404 응답은 호출부의 책임이다).
    예외: RepoPathError — 서고 미설정(409), 유형/ID 형식 위반(400).
          409 인 이유: 서고가 없는 것은 처음 켠 사람의 **정상 상태**다
          (PDF 를 떨어뜨리면 quick-start 가 자동으로 만든다). 500 으로 답하면
          처음 화면의 콘솔이 늘 빨갛고 그 속에서 진짜 오류가 묻힌다.
          ID 검증이 경로 탈출(../)을 원천 차단한다.
    """
    if _library_path is None:
        raise RepoPathError("서고가 설정되지 않았습니다.", 409)
    if repo_type not in ("documents", "interpretations"):
        raise RepoPathError(f"알 수 없는 저장소 유형입니다: {repo_type}", 400)
    rid = str(repo_id or "")
    if not _REPO_ID_PATTERN.match(rid):
        label = "문헌" if repo_type == "documents" else "해석 저장소"
        raise RepoPathError(
            f"{label} ID 형식이 올바르지 않습니다: {rid!r}\n→ {_REPO_ID_RULE_TEXT}",
            400,
        )
    return _library_path / repo_type / rid


# ── 상태 접근 함수 ───────────────────────────


def get_library_path() -> Path | None:
    """현재 서고 경로를 반환한다."""
    return _library_path


def set_library_path(path: Path | None):
    """서고 경로를 설정한다. LLM 라우터·OCR 파이프라인 캐시도 리셋된다."""
    global _library_path, _llm_router, _llm_result_cache, _ocr_registry, _ocr_pipeline
    _library_path = path
    _llm_router = None  # 서고 전환 시 LLM 라우터 리셋
    _ocr_registry = None  # 서고 전환 시 OCR 파이프라인도 리셋
    _ocr_pipeline = None  # (library_root가 달라지므로 재생성 필요)
    _llm_result_cache.clear()


def configure_library(library_path: str | Path):
    """서고 경로를 설정하고 건강 검사를 수행한다.

    목적: 서버 시작 전(또는 런타임에 서고 전환 시) 서고 경로를 지정한다.

    서고 전환 시 주의:
        - LLM 라우터 캐시를 초기화한다 (서고별 .env가 다를 수 있음).
        - 최근 서고 목록에 추가한다.
        - Git 건강 검사를 수행한다.
    """
    # UNC(\\서버\공유)는 resolve·존재 확인만으로 SMB 접속과 NTLM 인증이 나간다 — 먼저 거부한다
    # (2026-11-29 감사, core.safe_path.check_not_unc)
    check_not_unc(library_path, "서고 경로")
    resolved = Path(library_path).resolve()
    set_library_path(resolved)

    # 최근 서고 목록에 추가
    try:
        from core.app_config import add_recent_library

        lib_name = resolved.name
        # library_manifest.json에서 이름 읽기 (있으면)
        manifest_path = resolved / "library_manifest.json"
        if manifest_path.exists():
            import json

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            lib_name = manifest.get("name", lib_name)
        add_recent_library(str(resolved), lib_name)
    except Exception as e:
        logger.debug(f"최근 서고 기록 실패 (무시): {e}")

    # Git 건강 검사 — .git 내부 파일 오염 자동 탐지 및 수리
    try:
        from core.library import check_git_health, repair_git_contamination

        contaminated = check_git_health(resolved)
        if contaminated:
            logger.warning(
                "Git 오염 발견: %d개 저장소에서 .git/ 파일이 추적 중",
                len(contaminated),
            )
            for item in contaminated:
                logger.warning(
                    "  - %s/%s: %d개 파일 오염",
                    item["repo_type"],
                    item["repo_id"],
                    len(item["contaminated_files"]),
                )
                repair_result = repair_git_contamination(item["repo_path"])
                if repair_result["repaired"]:
                    logger.info(
                        "  → 자동 수리 완료 (%s): %d개 파일 제거",
                        repair_result["method"],
                        repair_result["files_removed"],
                    )
                else:
                    logger.error(
                        "  → 자동 수리 실패: %s",
                        repair_result.get("error", "알 수 없는 오류"),
                    )
    except Exception as e:
        logger.debug(f"Git 건강 검사 실패 (무시): {e}")


# ── LLM 라우터 ────────────────────────────────


def _get_llm_router():
    """LLM Router를 lazy-init한다.

    왜 lazy-init인가:
        _library_path는 serve 명령에서 설정된다.
        LlmConfig가 서고의 .env를 읽으려면 경로가 필요하다.
    """
    global _llm_router
    if _llm_router is None:
        from llm.config import LlmConfig
        from llm.router import LlmRouter

        config = LlmConfig(library_root=_library_path)
        _llm_router = LlmRouter(config)
    return _llm_router


# ── 외부 표점 마이크로서비스 ─────────────────────

_DEFAULT_EXTERNAL_PUNCT_HOST = "127.0.0.1"
_DEFAULT_EXTERNAL_PUNCT_PORT = "8765"
_DISABLED_EXTERNAL_PUNCT_VALUES = {"0", "false", "no", "none", "off", "disabled"}


def _default_external_punctuation_url() -> str:
    """Return the local punctuation-service URL used when no explicit URL is set."""
    import os as _os

    host = _os.getenv("PUNCT_HOST", _DEFAULT_EXTERNAL_PUNCT_HOST).strip()
    if host in ("", "0.0.0.0", "::"):
        host = _DEFAULT_EXTERNAL_PUNCT_HOST

    port = _os.getenv("PUNCT_PORT", _DEFAULT_EXTERNAL_PUNCT_PORT).strip()
    if not port:
        port = _DEFAULT_EXTERNAL_PUNCT_PORT

    return f"http://{host}:{port}"


def get_external_punctuation_url() -> str | None:
    """외부 표점 마이크로서비스(punctuation-service)의 base URL을 반환.

    왜 이렇게 하는가:
        SikuRoBERTa 같은 무거운 표점 모델을 본체 의존성에서 격리하기 위해
        별도 프로세스(마이크로서비스)로 분리했다. 본체는 HTTP로만 호출한다.

    설정:
        환경변수 EXTERNAL_PUNCT_URL (예: "http://127.0.0.1:8765")가 있으면 우선한다.
        미설정이면 로컬 기본값 http://127.0.0.1:8765 를 사용한다.
        명시적으로 끄려면 EXTERNAL_PUNCT_URL=off 를 설정한다.
    """
    import os as _os

    url = _os.getenv("EXTERNAL_PUNCT_URL", "").strip()
    if url.lower() in _DISABLED_EXTERNAL_PUNCT_VALUES:
        return None
    return url or _default_external_punctuation_url()


# ── OCR 파이프라인 ────────────────────────────


def _get_ocr_pipeline():
    """OCR Pipeline과 Registry를 lazy-init한다.

    왜 lazy-init인가:
        _library_path는 serve 명령에서 설정된다.
        OcrPipeline은 library_root가 필요하므로 앱 초기화 후에 생성해야 한다.
    """
    global _ocr_registry, _ocr_pipeline
    if _ocr_registry is None:
        from ocr.pipeline import OcrPipeline
        from ocr.registry import OcrEngineRegistry

        _ocr_registry = OcrEngineRegistry()
        _ocr_registry.auto_register()

        # LLM Vision OCR 엔진에 라우터 주입
        # auto_register()에서 LlmOcrEngine이 등록되었으면, 라우터를 연결한다.
        # register() 시점에는 라우터가 없어 is_available()=False였으므로
        # 기본 엔진도 여기서 설정한다.
        llm_engine = _ocr_registry._engines.get("llm_vision")
        if llm_engine is not None:
            router = _get_llm_router()
            llm_engine.set_router(router)
            if _ocr_registry._default_engine_id is None and llm_engine.is_available():
                _ocr_registry._default_engine_id = "llm_vision"

        _ocr_pipeline = OcrPipeline(_ocr_registry, library_root=str(_library_path))

    return _ocr_pipeline, _ocr_registry


# ── 경로 해석 ────────────────────────────────


def _resolve_repo_path(repo_type: str, repo_id: str) -> Path | None:
    """repo_type("documents"/"interpretations")과 repo_id로 저장소 경로를 결정한다.

    왜 이렇게 하는가:
        원본 저장소와 해석 저장소를 단일 엔드포인트로 처리하기 위해
        repo_type 문자열을 검증하고 경로를 반환한다.
        repo_id도 정규식으로 검증하여 경로 탈출(path traversal)을 방지한다.
    """
    if _library_path is None:
        return None
    if repo_type not in ("documents", "interpretations"):
        return None
    if not _REPO_ID_PATTERN.match(repo_id):
        return None
    return _library_path / repo_type / repo_id


# ===========================================================================
#  LLM 공통 프롬프트 + 호출 헬퍼
# ===========================================================================
#
# 왜 여기에 모아두는가:
#   reading, annotation 라우터가 공유하는 LLM 호출 로직이다.
#   _get_llm_router()가 프로바이더 폴백(ollama → gemini → openai → anthropic)을
#   관리하므로, 각 기능은 프롬프트만 다르고 호출 방식은 동일하다.
#
# 커스텀 방법:
#   1. 프롬프트 수정: _LLM_PROMPTS 딕셔너리를 수정
#   2. 프로바이더 변경: force_provider 파라미터로 특정 프로바이더 지정
#   3. 모델 변경: force_model 파라미터로 특정 모델 지정
#   4. 새 기능 추가: _get_llm_router().call() 또는 .call_with_image() 호출
# ===========================================================================

# ─── LLM 프롬프트 템플릿 (수정 용이하도록 분리) ──────────────

_LLM_PROMPTS = {
    "punctuation": {
        "system": (
            "당신은 고전 한문 표점(句讀) 전문가입니다.\n"
            "주어진 원문에 현대 학술 표점부호를 삽입하세요.\n\n"
            "사용 가능한 부호: 。，、；：？！《》〈〉「」『』\n\n"
            "규칙:\n"
            "- 문장이 끝나면(句) 。\n"
            "- 절이 이어지면(讀) ，\n"
            "- 단순 나열·병렬(竝列)은 、\n"
            "- 대구·열거가 길면 ；\n"
            "- 서명은 《》, 편명은 〈〉\n"
            "- 인용은 「」\n"
            "- 의문문은 ？, 감탄문은 ！\n\n"
            "중요:\n"
            "- start/end는 0-based 글자 인덱스 (inclusive)\n"
            "- 단일 글자 뒤에 부호를 넣으면 start == end\n"
            "- 부호를 글자 뒤에 넣으려면 after에, 앞에 넣으려면 before에 넣으세요\n"
            "- 원문 글자를 절대 변경하지 마세요\n"
            "- JSON만 반환하세요. 설명 텍스트를 넣지 마세요.\n\n"
            "출력 형식:\n"
            '{"marks": [{"start": 1, "end": 1, "before": null, "after": "，"}, '
            '{"start": 3, "end": 3, "before": null, "after": "。"}]}'
        ),
        "user": "다음 고전 한문에 표점을 삽입하세요:\n\n원문({char_count}자): {text}",
    },
    "translation": {
        "system": (
            # 규칙 1~5는 사용자가 CCTI 번역에 쓰던 지침을 옮긴 것이다(D-131). 한문뿐 아니라
            # 일본어 문어문·候文에도 쓰이므로 《고전 문헌》으로 넓혔다.
            "당신은 고전 문헌(한문·일본어 문어문·候文)을 한국어로 옮기는 번역 도우미입니다.\n"
            "주어진 문장을 한국어로 번역하세요.\n"
            "규칙:\n"
            "1. [확정 용어 풀이]가 함께 오면 그것은 이 문장을 올바르게 해석하기 위해 검토·확정된 "
            "기준이다. 인물·지명·사건·시기·물건·기록·개념은 그 정의대로 옮기고, 문법(Grammar) 항목"
            "(문형·허사·조동사)은 그 해석 원칙을 우선 적용한다 — 특히 의도·희망·전언, 완료 여부, "
            "반문·판단에 관한 문형은 풀이를 그대로 반영한다. [같은 문헌의 다른 기사에서 확정한 "
            "일반 풀이]는 같은 책의 다른 글에서 확정한 것이다 — 이 문장의 문맥과 맞으면 같은 말로 "
            "옮겨 책 안에서 번역어가 흔들리지 않게 하고, 맞지 않으면 따르지 않는다.\n"
            "2. 고전에 익숙하지 않은 대학생·일반 학습자도 이해할 수 있는 "
            "평이한 현대 한국어로 쓴다.\n"
            "3. 필요하면 문장을 나누되, 원문에 없는 뜻을 임의로 더하지 않는다.\n"
            "4. 이두(한국어 조사·어미의 한자 표기)는 한국어 조사·어미로 옮긴다.\n"
            "5. 고유명사(인명, 지명)는 한자를 병기합니다. 예: 왕융(王戎)\n"
            "6. 용어 풀이 목록은 번역하지 말고 [원문]만 번역한다. "
            "[검토 전 용어 풀이]는 참고일 뿐이다.\n"
            "7. 반드시 순수 JSON만 출력하세요.\n"
            "출력 형식:\n"
            '{"translation": "번역문", "notes": "번역 참고사항(선택)"}'
        ),
        "user": "다음 고전 문헌을 한국어로 번역하세요:\n\n{text}",
    },
    "annotation": {
        "system": (
            "당신은 고전 한문 주석 전문가입니다.\n"
            "주어진 텍스트에서 주석이 필요한 항목을 태깅하세요.\n"
            "규칙:\n"
            "1. 인명(person), 지명(place), 용어(term), 전고(allusion), "
            "관직(official_title), 서명(book_title), 문법(grammar)를 식별합니다.\n"
            "2. 각 항목에 간단한 설명을 덧붙이세요.\n"
            "3. 원문의 시작 인덱스(start)와 끝 인덱스(end)를 포함하세요.\n"
            "4. 반드시 순수 JSON만 출력하세요.\n"
            "출력 형식:\n"
            '{"annotations": [{"text": "王戎", "type": "person", '
            '"start": 0, "end": 2, '
            '"label": "왕융(王戎)", "description": "竹林七賢의 한 사람"}]}'
        ),
        "user": "다음 고전 한문에서 주석 대상을 태깅하세요:\n\n{text}",
    },
}


_LLM_MAX_TOKENS_DEFAULT = 4096
_LLM_MAX_TOKENS_BY_PURPOSE = {
    "punctuation": 1024,
    "translation": 2048,
    # annotation은 항목 배열이 길어지기 쉬워 잘림 방지를 위해 여유를 둔다.
    "annotation": 8192,
}

_LLM_RESULT_CACHE_TTL_SEC = 600
_LLM_RESULT_CACHE_MAX_SIZE = 256


def _clamp_int(value: int, min_value: int, max_value: int) -> int:
    return max(min_value, min(max_value, value))


def _get_max_tokens_for_purpose(purpose: str, text_len: int) -> int:
    """목적/입력 길이에 따라 max_tokens를 동적으로 계산한다."""
    if text_len < 0:
        text_len = 0

    if purpose == "punctuation":
        # 출력은 marks JSON 위주로 짧은 편
        dynamic = 768 + int(text_len * 0.35)
        return _clamp_int(dynamic, 768, 2048)

    if purpose == "translation":
        # 번역문 + notes를 고려하되 과도한 상한은 제한
        dynamic = 1400 + int(text_len * 0.8)
        return _clamp_int(dynamic, 1400, 4096)

    if purpose == "annotation":
        # 항목 배열(JSON) 길이가 입력 대비 빠르게 커질 수 있음
        dynamic = 2800 + int(text_len * 1.6)
        return _clamp_int(dynamic, 4096, 16384)

    default = _LLM_MAX_TOKENS_BY_PURPOSE.get(purpose, _LLM_MAX_TOKENS_DEFAULT)
    return _clamp_int(default, 1024, 8192)


def _get_annotation_max_items(text_len: int) -> int:
    # Prevent over-long JSON outputs while keeping enough headroom.
    return _clamp_int(max(6, text_len // 8), 6, 24)


def _is_retryable_llm_error(error: Exception) -> bool:
    msg = str(error).lower()
    retry_signals = (
        "503",
        "unavailable",
        "timeout",
        "temporarily",
        "rate limit",
        "429",
        "connection reset",
        "json",
        "parse",
        "truncated",
        "empty response",
        "빈 응답",
    )
    return any(sig in msg for sig in retry_signals)


def _next_retry_max_tokens(purpose: str, current: int) -> int:
    if purpose == "annotation":
        return _clamp_int(int(current * 1.5), 4096, 24576)
    if purpose == "translation":
        return _clamp_int(int(current * 1.35), 1400, 8192)
    return _clamp_int(int(current * 1.25), 768, 4096)


def _make_llm_cache_key(
    purpose: str,
    text: str,
    force_provider=None,
    force_model=None,
) -> str:
    """결과 캐시 열쇠. 《키 출처》(서버 키 / 요청 키 지문 / 원격)를 함께 넣는다.

    왜: 같은 글을 다른 키로 물은 답이 10분 동안 서로에게 돌아가면 안 된다 — 원격 요청이 서버 키로
    얻은 답을 공짜로 받거나, 남의 키로 얻은 답을 받는다. 키 값은 넣지 않는다(지문 해시 일부,
    llm/credentials.cache_tag).
    """
    from llm import credentials

    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return (
        f"{credentials.cache_tag()}|{purpose}|{force_provider or 'auto'}|"
        f"{force_model or 'auto'}|{len(text)}|{text_hash}"
    )


def _prune_llm_result_cache(now: float):
    expired = [
        k for k, (ts, _) in _llm_result_cache.items() if now - ts > _LLM_RESULT_CACHE_TTL_SEC
    ]
    for k in expired:
        _llm_result_cache.pop(k, None)

    if len(_llm_result_cache) <= _LLM_RESULT_CACHE_MAX_SIZE:
        return

    sorted_items = sorted(_llm_result_cache.items(), key=lambda item: item[1][0])
    overflow = len(_llm_result_cache) - _LLM_RESULT_CACHE_MAX_SIZE
    for k, _ in sorted_items[:overflow]:
        _llm_result_cache.pop(k, None)


def _get_cached_llm_result(cache_key: str) -> dict | None:
    now = time.monotonic()
    _prune_llm_result_cache(now)
    cached = _llm_result_cache.get(cache_key)
    if not cached:
        return None
    ts, data = cached
    if now - ts > _LLM_RESULT_CACHE_TTL_SEC:
        _llm_result_cache.pop(cache_key, None)
        return None
    return copy.deepcopy(data)


def _set_cached_llm_result(cache_key: str, result: dict):
    now = time.monotonic()
    _llm_result_cache[cache_key] = (now, copy.deepcopy(result))
    _prune_llm_result_cache(now)


async def _call_llm_text(purpose: str, text: str, force_provider=None, force_model=None) -> dict:
    """공통 LLM 텍스트 호출. 프롬프트 템플릿 + JSON 파싱.

    왜 이렇게 하는가:
        표점, 번역, 주석 모두 동일한 패턴이다:
        1. 시스템 프롬프트 + 사용자 프롬프트 구성
        2. LLM 라우터로 호출
        3. JSON 응답 파싱
        4. 결과 반환

    커스텀:
        _LLM_PROMPTS 딕셔너리를 수정하면 프롬프트를 바꿀 수 있다.

    폴백 전략:
        자동 모드(force_provider 없음)에서 프로바이더가 JSON이 아닌
        거절 응답을 반환하면 다음 프로바이더로 자동 재시도한다.
        일부 프로바이더가 자유 형식 텍스트 요청을 거절할 수 있다.
    """
    import asyncio as _asyncio
    import json as _json

    prompts = _LLM_PROMPTS.get(purpose)
    if not prompts:
        raise ValueError(f"알 수 없는 LLM purpose: {purpose}")

    router = _get_llm_router()
    system_prompt = prompts["system"]
    max_items = _get_annotation_max_items(len(text)) if purpose == "annotation" else 0
    if purpose == "annotation":
        system_prompt += (
            f"\n5. Return at most {max_items} items in annotations."
            "\n6. description must be one line and <= 40 characters."
            "\n7. If uncertain, skip instead of adding speculative items."
        )
    user_prompt = prompts["user"].format(
        text=text,
        char_count=len(text),
        max_items=max_items,
    )
    cache_key = _make_llm_cache_key(purpose, text, force_provider, force_model)
    cached = _get_cached_llm_result(cache_key)
    if cached is not None:
        logger.info(f"LLM {purpose} cache hit")
        return cached

    # thinking 모델(kimi-k2.5 등)은 사고 토큰 + 출력 토큰이 합산되므로
    # 4096으로는 사고에 다 쓰고 출력이 빈 응답이 될 수 있다.
    _MAX_TOKENS = _get_max_tokens_for_purpose(purpose, len(text))

    # 표점·번역·주석 모두 JSON 출력을 기대한다.
    # response_format="json"을 전달하면 각 프로바이더가 네이티브 JSON 모드를 활성화:
    #   Gemini: response_mime_type="application/json" (thinking 유출 방지)
    #   OpenAI: response_format={"type":"json_object"}
    #   Ollama: format="json"
    _RESPONSE_FORMAT = "json"

    # ── force_provider가 지정된 경우: 해당 프로바이더만 시도 (빈 응답·에러 시 1회 재시도) ──
    if force_provider:
        response = None
        last_error = None
        max_tokens = _MAX_TOKENS
        attempts = 3 if purpose == "annotation" else 2
        for _attempt in range(attempts):
            try:
                response = await router.call(
                    user_prompt,
                    system=system_prompt,
                    response_format=_RESPONSE_FORMAT,
                    force_provider=force_provider,
                    force_model=force_model,
                    purpose=purpose,
                    max_tokens=max_tokens,
                )
                last_error = None
                if response.text.strip():
                    parsed = _parse_llm_json(response, _json)
                    _set_cached_llm_result(cache_key, parsed)
                    return parsed
                last_error = ValueError("empty response")
                logger.warning(
                    f"LLM {purpose} — {force_provider}/{force_model or 'auto'} "
                    f"빈 응답 (시도 {_attempt + 1}/{attempts}), "
                    f"tokens_out={getattr(response, 'tokens_out', '?')}"
                )
                max_tokens = _next_retry_max_tokens(purpose, max_tokens)
            except Exception as e:
                last_error = e
                if _is_retryable_llm_error(e):
                    max_tokens = _next_retry_max_tokens(purpose, max_tokens)
                    try:
                        await _asyncio.sleep(0.6 + (_attempt * 0.4))
                    except Exception:
                        pass
                logger.warning(
                    f"LLM {purpose} — {force_provider} 에러 (시도 {_attempt + 1}/2): {e}"
                )
        # 재시도 후에도 에러가 남아 있으면 전파
        if last_error and _is_retryable_llm_error(last_error):
            logger.warning(
                f"LLM {purpose} forced provider fallback to auto providers: {force_provider}"
            )
            return await _call_llm_text(
                purpose=purpose,
                text=text,
                force_provider=None,
                force_model=None,
            )
        if last_error:
            raise last_error
        raise ValueError(f"LLM {purpose} {force_provider} 응답을 생성하지 못했습니다.")

    # ── 자동 모드: 프로바이더 순서대로 시도, JSON 파싱 실패 시 다음으로 ──
    # 가용성을 병렬로 사전 체크 (캐시 활용).
    # Ollama(HTTP 3s) 등 순차 체크 시 낭비 방지.
    avail_results = await _asyncio.gather(
        *[router.is_available_cached(p) for p in router.providers],
        return_exceptions=True,
    )

    errors = []
    tried = []
    # 라우터와 같은 순서 규칙 — OAuth 가 남은 사용량 때문에 막히면 Claude 쪽을 앞으로 당기고,
    # OAuth 넘침 전용 공급자(claude_cli)는 그때만 쓴다(2026-10-27)
    from llm.router import ProviderQueue

    queue = ProviderQueue(zip(router.providers, avail_results))
    for provider in queue:
        try:
            tried.append(provider.provider_id)
            logger.info(f"LLM {purpose} — {provider.provider_id} 시도 중...")

            response = await provider.call(
                user_prompt,
                system=system_prompt,
                response_format=_RESPONSE_FORMAT,
                max_tokens=_MAX_TOKENS,
                purpose=purpose,
            )
            router.usage_tracker.log(response, purpose=purpose)

            logger.info(
                f"LLM {purpose} — {provider.provider_id}/{response.model} 응답 수신 "
                f"(길이={len(response.text)}, tokens_out={response.tokens_out})"
            )

            # JSON 파싱 시도 — 실패하면 다음 프로바이더로
            parsed = _parse_llm_json(response, _json)
            _set_cached_llm_result(cache_key, parsed)
            return parsed

        except Exception as e:
            logger.warning(f"LLM {purpose} — {provider.provider_id} 실패: {e}")
            errors.append(f"{provider.provider_id}: {e}")
            queue.failed(e)
            continue

    raise ValueError(
        f"모든 LLM 프로바이더가 {purpose} 요청에 실패했습니다 "
        f"(시도: {', '.join(tried) if tried else '없음'}):\n"
        + "\n".join(f"  - {e}" for e in errors)
    )


async def _call_llm_text_stream(
    purpose: str, text: str, queue, force_provider=None, force_model=None
):
    """스트리밍 LLM 호출. asyncio.Queue에 SSE 이벤트를 넣는다.

    왜 별도 함수인가:
        기존 _call_llm_text()를 수정하지 않고, SSE 엔드포인트 전용으로 추가.
        queue에 {"type":"progress",...}, {"type":"complete",...}, {"type":"error",...}를 넣는다.
        엔드포인트는 queue에서 꺼내 StreamingResponse로 전달한다.

    이벤트 형식:
        progress: {"type":"progress","elapsed_sec":N,"tokens":N,"provider":"..."}
        complete: {"type":"complete","result":{...파싱된 JSON...}}
        error:    {"type":"error","error":"에러 메시지"}
    """
    import asyncio as _asyncio
    import json as _json

    prompts = _LLM_PROMPTS.get(purpose)
    if not prompts:
        await queue.put({"type": "error", "error": f"알 수 없는 LLM purpose: {purpose}"})
        return

    router = _get_llm_router()
    system_prompt = prompts["system"]
    max_items = _get_annotation_max_items(len(text)) if purpose == "annotation" else 0
    if purpose == "annotation":
        system_prompt += (
            f"\n5. Return at most {max_items} items in annotations."
            "\n6. description must be one line and <= 40 characters."
            "\n7. If uncertain, skip instead of adding speculative items."
        )
    user_prompt = prompts["user"].format(
        text=text,
        char_count=len(text),
        max_items=max_items,
    )
    cache_key = _make_llm_cache_key(purpose, text, force_provider, force_model)
    cached = _get_cached_llm_result(cache_key)
    if cached is not None:
        await queue.put({"type": "complete", "result": cached})
        return
    _MAX_TOKENS = _get_max_tokens_for_purpose(purpose, len(text))
    _RESPONSE_FORMAT = "json"
    attempts = 3 if purpose == "annotation" else 2
    max_tokens = _MAX_TOKENS

    def _progress_cb(event):
        """provider의 progress_callback → queue에 넣기.

        왜 call_soon_threadsafe가 아닌가:
            progress_callback은 같은 이벤트 루프의 async for 내에서 호출되므로
            put_nowait()으로 충분하다.
        """
        try:
            queue.put_nowait(event)
        except Exception:
            pass  # queue full — 무시 (progress는 best-effort)

    try:
        if force_provider:
            response = await router.call_stream(
                user_prompt,
                system=system_prompt,
                response_format=_RESPONSE_FORMAT,
                force_provider=force_provider,
                force_model=force_model,
                purpose=purpose,
                max_tokens=_MAX_TOKENS,
                progress_callback=_progress_cb,
            )
        else:
            # 자동 모드에서도 call_stream 사용
            response = await router.call_stream(
                user_prompt,
                system=system_prompt,
                response_format=_RESPONSE_FORMAT,
                purpose=purpose,
                max_tokens=_MAX_TOKENS,
                progress_callback=_progress_cb,
            )

        # JSON 파싱 (_parse_llm_json 재사용)
        result = _parse_llm_json(response, _json)
        _set_cached_llm_result(cache_key, result)
        await queue.put({"type": "complete", "result": result})
        return

    except Exception as e:
        if _is_retryable_llm_error(e):
            retry_error = e
            for _attempt in range(1, attempts):
                try:
                    max_tokens = _next_retry_max_tokens(purpose, max_tokens)
                    await _asyncio.sleep(0.6 + ((_attempt - 1) * 0.4))
                    if force_provider:
                        response = await router.call_stream(
                            user_prompt,
                            system=system_prompt,
                            response_format=_RESPONSE_FORMAT,
                            force_provider=force_provider,
                            force_model=force_model,
                            purpose=purpose,
                            max_tokens=max_tokens,
                            progress_callback=_progress_cb,
                        )
                    else:
                        response = await router.call_stream(
                            user_prompt,
                            system=system_prompt,
                            response_format=_RESPONSE_FORMAT,
                            purpose=purpose,
                            max_tokens=max_tokens,
                            progress_callback=_progress_cb,
                        )
                    result = _parse_llm_json(response, _json)
                    _set_cached_llm_result(cache_key, result)
                    await queue.put({"type": "complete", "result": result})
                    return
                except Exception as re:
                    retry_error = re
            e = retry_error
            if force_provider:
                try:
                    logger.warning(
                        f"LLM stream {purpose} forced provider fallback to auto providers: "
                        f"{force_provider}"
                    )
                    response = await router.call_stream(
                        user_prompt,
                        system=system_prompt,
                        response_format=_RESPONSE_FORMAT,
                        purpose=purpose,
                        max_tokens=max_tokens,
                        progress_callback=_progress_cb,
                    )
                    result = _parse_llm_json(response, _json)
                    _set_cached_llm_result(cache_key, result)
                    await queue.put({"type": "complete", "result": result})
                    return
                except Exception as auto_e:
                    e = auto_e
        logger.error(f"LLM stream {purpose} 실패: {e}")
        await queue.put({"type": "error", "error": str(e)})


def _salvage_truncated_array_payload(raw: str, key: str, _json) -> dict | None:
    """Recover completed dict items from a truncated JSON array payload."""
    key_token = f'"{key}"'
    key_pos = raw.find(key_token)
    if key_pos < 0:
        return None

    arr_start = raw.find("[", key_pos)
    if arr_start < 0:
        return None

    body = raw[arr_start + 1 :]
    decoder = _json.JSONDecoder()
    items: list[dict] = []
    i = 0
    n = len(body)

    while i < n:
        ch = body[i]
        if ch in " \r\n\t,":
            i += 1
            continue
        if ch == "]":
            break
        if ch != "{":
            i += 1
            continue
        try:
            obj, next_i = decoder.raw_decode(body, i)
        except _json.JSONDecodeError:
            break
        if isinstance(obj, dict):
            items.append(obj)
        i = next_i

    if not items:
        return None

    logger.warning(f"LLM truncated JSON recovered: key={key}, items={len(items)}")
    # 잘림 사실을 데이터에 실어 다운스트림(라우터·UI)이 조용히 넘어가지 않게 한다.
    # LLM 응답이 중간에 끊겨 완성된 항목만 건졌다는 뜻이므로, 연구자가 누락 가능성을
    # 알 수 있어야 한다. (_truncated·_recovered_count는 _provider/_model처럼 메타 필드라
    # 실제 annotations/marks 항목과 섞이지 않는다.)
    return {key: items, "_truncated": True, "_recovered_count": len(items)}


def _sanitize_json_control_chars(raw: str) -> str:
    """Escape raw control chars inside JSON strings (common LLM formatting errors)."""
    out: list[str] = []
    in_string = False
    escaped = False
    for ch in raw:
        if in_string:
            if escaped:
                out.append(ch)
                escaped = False
                continue
            if ch == "\\":
                out.append(ch)
                escaped = True
                continue
            if ch == '"':
                out.append(ch)
                in_string = False
                continue
            if ch == "\n":
                out.append("\\n")
                continue
            if ch == "\r":
                out.append("\\r")
                continue
            if ch == "\t":
                out.append("\\t")
                continue
            out.append(ch)
            continue

        out.append(ch)
        if ch == '"':
            in_string = True

    return "".join(out)


def _parse_llm_json(response, _json) -> dict:
    """Robust JSON parser for occasionally truncated / malformed LLM outputs."""
    raw = (response.text or "").strip()

    if not raw:
        logger.warning(
            f"LLM empty response ({response.provider}/{response.model}) "
            f"tokens_out={getattr(response, 'tokens_out', '?')}, "
            f"raw={getattr(response, 'raw', '?')}"
        )
        raise ValueError(f"{response.provider}({response.model}) returned empty response.")

    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    if not raw:
        raise ValueError(f"{response.provider}({response.model}) returned thinking-only output.")

    if "```" in raw:
        parts = raw.split("```")
        if len(parts) >= 3:
            raw = parts[1].strip()
            if raw.startswith("json"):
                raw = raw[4:].strip()

    if "{" not in raw:
        raise ValueError(f"{response.provider}({response.model}) response has no JSON: {raw[:200]}")

    def _attempt_parse(candidate: str) -> dict | None:
        try:
            return _json.loads(candidate)
        except _json.JSONDecodeError:
            start = candidate.rfind('{"')
            if start < 0:
                start = candidate.find("{")
            end = candidate.rfind("}") + 1
            if start >= 0 and end > start:
                try:
                    return _json.loads(candidate[start:end])
                except _json.JSONDecodeError:
                    pass

            for key in ("annotations", "marks"):
                recovered = _salvage_truncated_array_payload(candidate, key, _json)
                if recovered is not None:
                    return recovered
            return None

    candidates = [raw]
    sanitized = _sanitize_json_control_chars(raw)
    if sanitized != raw:
        candidates.append(sanitized)

    data: dict | None = None
    for candidate in candidates:
        data = _attempt_parse(candidate)
        if data is not None:
            break

    if data is None:
        raise ValueError(f"LLM response JSON parse failed ({response.provider}): {raw[:200]}")

    data["_provider"] = response.provider
    data["_model"] = response.model
    return data

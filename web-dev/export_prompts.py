"""웹 판의 LLM 지시문 두 파일을 로컬 앱 원본에서 만든다(손으로 옮겨 적지 않는다).

- web/data/ocr-prompt.json ← src/ocr/ocr_prompt.py
  (이미지 판독 — 문헌·영역 조각 없는 기본형)
- web/data/translation-prompt.json ← src/app/_state.py의
  _LLM_PROMPTS["translation"](D-131)와 _get_max_tokens_for_purpose("translation", …)의 셈

왜: 같은 모델이면 로컬 앱과 같은 지시를 받게 하려는 것이다.
원본이 바뀌면 이 스크립트를 다시 돌린다 — tests/test_web_static.py가
두 파일이 원본과 같은지 본다(어긋나면 시험이 깨진다).

쓰는 법(저장소 루트에서): uv run python web-dev/export_prompts.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from app._state import _LLM_PROMPTS, _get_max_tokens_for_purpose  # noqa: E402
from ocr import ocr_prompt  # noqa: E402


def ocr_prompt_doc() -> dict:
    """이미지 판독 지시문.

    사용자 프롬프트는 머리·서사 방향/언어·꼬리 세 조각으로 나눠 둔다(웹 판이 조립)."""
    return {
        "source": (
            "src/ocr/ocr_prompt.py (build_system_prompt·build_user_prompt — "
            "문헌·영역·이체자·문맥 조각 없는 기본형)"
        ),
        "system": ocr_prompt.build_system_prompt(),
        "directions": dict(ocr_prompt._DIRECTION_DESC),
        "languages": dict(ocr_prompt._LANGUAGE_DESC),
        "user_head": "이 이미지의 텍스트를 읽어 JSON으로 반환하세요.",
        "user_tail": "JSON으로만 응답하세요.",
        "uncertain_mark": ocr_prompt.UNCERTAIN_MARK,
        "illegible_char": ocr_prompt.ILLEGIBLE_CHAR,
    }


def translation_prompt_doc() -> dict:
    """번역 지시문.

    max_tokens는 로컬 앱의 셈(1400 + 글자 수×0.8, 1400~4096)을 그대로 적어 둔다."""
    p = _LLM_PROMPTS["translation"]
    lo = _get_max_tokens_for_purpose("translation", 0)
    hi = _get_max_tokens_for_purpose("translation", 10**7)
    return {
        "source": (
            'src/app/_state.py _LLM_PROMPTS["translation"] (D-131) · '
            '_get_max_tokens_for_purpose("translation")'
        ),
        "system": p["system"],
        "user": p["user"],
        "max_tokens": {"base": 1400, "per_char": 0.8, "min": lo, "max": hi},
    }


def main() -> None:
    out = ROOT / "web" / "data"
    docs = (
        ("ocr-prompt.json", ocr_prompt_doc()),
        ("translation-prompt.json", translation_prompt_doc()),
    )
    for name, doc in docs:
        text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
        (out / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"썼다: web/data/{name} ({len(text.encode('utf-8'))}바이트)")


if __name__ == "__main__":
    main()

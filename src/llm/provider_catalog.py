"""LLM 연결 정의(`src/llm/providers.json`)를 읽어 공급자에 얹는다.

왜 JSON 한 곳인가(D-157):
    연결마다 《키 칸이 있는가·주소 칸과 기본 주소·기본 모델을 어느 이름으로 저장하는가·과금·묶음·
    웹 판에서 브라우저가 직접 부를 수 있는가》를 서버(공급자 클래스)·설정 화면·서버 없는 웹 판이
    같이 알아야 한다. 웹 판에는 파이썬이 없으므로 값을 파이썬 클래스에 적으면 웹 판에 한 벌 더
    적어야 하고, 그러면 한쪽만 고쳐진다. 그래서 정적 값은 JSON에만 적고 클래스는 여기서 읽는다.
    웹 판은 같은 파일의 사본(`web/data/llm-providers.json`, `scripts/sync_web_shared.py`)을 읽는다.

    형식은 `schemas/config/llm_providers.schema.json`이 정하고,
    `tests/test_llm_provider_catalog.py`가 스키마·등록 공급자와의 일치·사본 일치를 본다.

무엇을 JSON에 두지 않는가: 지금 상태·키 값·지금 쓰는 주소(설정에서 읽는 값).
그것은 실행할 때 정해진다.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

CATALOG_PATH = Path(__file__).resolve().parent / "providers.json"

# JSON 필드 → 공급자 속성 이름. 기본 모델(builtin_model)은 여기 없다 — 공급자마다 속성 이름이
# 다르고(Ollama는 DEFAULT_TEXT_MODEL) 클래스 본문 안에서 다른 값(DEFAULT_MODELS)을 만들 때
# 이미 있어야 해서, 각 클래스가 builtin_model()로 직접 읽는다.
_ATTRS = {
    "display_name": "display_name",
    "billing": "billing_model",
    "setup_kind": "setup_kind",
    "group": "GROUP",
    "key_id": "KEY_ID",
    "key_required": "KEY_REQUIRED",
    "key_placeholder": "KEY_PLACEHOLDER",
    "help_url": "HELP_URL",
    "url_field": "URL_FIELD",
    "url_default": "URL_DEFAULT",
    "model_field": "MODEL_FIELD",
    "model_list": "MODEL_LIST",
    "overflow_only": "OVERFLOW_ONLY",
}


@lru_cache(maxsize=1)
def _load() -> dict[str, dict]:
    """정본 JSON을 한 번 읽어 {id: 항목}으로. 순서는 파일 순서(라우터 등록 순서)."""
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return {e["id"]: e for e in data["providers"]}


def entry(provider_id: str) -> Optional[dict]:
    """공급자 하나의 정의(사본). 정본에 없는 id(시험용 가짜 공급자)면 None."""
    e = _load().get(provider_id)
    return dict(e) if e is not None else None


def ids() -> tuple[str, ...]:
    """정본에 있는 id 전부(파일 순서)."""
    return tuple(_load())


def builtin_model(provider_id: str) -> str:
    """앱에 든 기본 모델. 없으면 빈 문자열(사람이 고른다)."""
    e = _load()[provider_id]
    return e["builtin_model"] or ""


def apply(target, provider_id: str) -> None:
    """정의의 값을 공급자 클래스(또는 인스턴스)의 속성으로 얹는다.

    입력: target — 클래스나 인스턴스. provider_id — 정본의 id(없으면 KeyError: 등록할 공급자가
          정본에 빠졌다는 뜻이라 조용히 넘기지 않는다).
    """
    e = _load()[provider_id]
    for key, attr in _ATTRS.items():
        setattr(target, attr, e[key])
    setattr(target, "setup_steps", tuple(e["setup_steps"]))

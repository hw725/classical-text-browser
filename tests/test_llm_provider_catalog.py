"""LLM 연결 정의 한 곳(`src/llm/providers.json`)이 공급자 클래스·웹 판 사본과 어긋나지 않는가.

왜 이 시험이 있는가:
    연결 정의(키 칸·주소 칸·기본 모델·과금·묶음·웹 판에서 부를 수 있는가)는 서버(공급자 클래스)·
    설정 화면(`/api/llm/accounts`의 `connection`)·서버 없는 웹 판(`web/data/llm-providers.json`)이
    같이 읽는다. 값을 두 곳에 적으면 공급자를 늘리거나 고칠 때 한쪽만 바뀐다 — 그래서 정본은
    JSON 하나이고, 클래스는 그 파일에서 읽고, 웹 판은 바이트까지 같은 사본을 쓴다.
    이 시험은 그 세 가지 약속(스키마·클래스 일치·사본 일치)이 깨지면 빨갛게 된다.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "src" / "llm" / "providers.json"
SCHEMA = ROOT / "schemas" / "config" / "llm_providers.schema.json"
WEB_COPY = ROOT / "web" / "data" / "llm-providers.json"
SYNC_SCRIPT = ROOT / "scripts" / "sync_web_shared.py"


def _entries() -> list[dict]:
    return json.loads(CATALOG.read_text(encoding="utf-8"))["providers"]


def _registered(tmp_path):
    """라우터에 등록되는 공급자 전부(「자동」 순서와 무관하게). 서고 없는 빈 설정."""
    from llm.config import LlmConfig
    from llm.router import LlmRouter

    cfg = LlmConfig(library_root=tmp_path)
    cfg._env_cache = {}  # 이 PC의 .env 값이 섞이지 않게
    return LlmRouter(cfg)._registered


def test_catalog_validates_against_schema():
    """정본 JSON은 스키마를 통과한다(웹 판 사본도 같은 파일이므로 같이 통과)."""
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(json.loads(CATALOG.read_text(encoding="utf-8")), schema)


def test_ids_are_unique():
    ids = [e["id"] for e in _entries()]
    assert len(ids) == len(set(ids)), ids


def test_registered_providers_equal_catalog_ids(tmp_path):
    """등록된 공급자는 모두 JSON에 있고, JSON에는 등록되지 않은 id가 없다."""
    registered = [p.provider_id for p in _registered(tmp_path)]
    assert sorted(registered) == sorted(e["id"] for e in _entries())


def test_provider_values_come_from_catalog(tmp_path):
    """공급자가 화면·라우터에 내는 정적 값이 JSON과 같다 — 클래스에 따로 적힌 값이 없다는 증거."""
    by_id = {e["id"]: e for e in _entries()}
    for p in _registered(tmp_path):
        e = by_id[p.provider_id]
        assert p.display_name == e["display_name"], p.provider_id
        assert p.billing_model == e["billing"], p.provider_id
        assert p.setup_kind == e["setup_kind"], p.provider_id
        assert tuple(p.setup_steps) == tuple(e["setup_steps"]), p.provider_id
        info = p.connection_info()
        for key in (
            "key_id",
            "key_required",
            "key_placeholder",
            "help_url",
            "url_field",
            "url_default",
            "model_field",
            "model_list",
            "builtin_model",
            "overflow_only",
        ):
            assert info[key] == e[key], (p.provider_id, key, info[key], e[key])
        if e["group"] is not None:  # null은 주소로 가린다(OpenAI 호환 주소)
            assert p.group() == e["group"], p.provider_id


def test_vendor_defaults_are_current_generation_and_in_hand_lists():
    """API 키 세 회사의 기본 모델은 2026-11-29 공식 문서의 현행 세대이고(D-159), 각 공급자의
    손 목록(API를 못 부를 때의 폴백)에 들어 있다 — 기본이 드롭다운에서 사라지지 않게.

    옛 기본(claude-sonnet-5·gpt-5.4-mini·gemini-2.5-flash)도 손 목록에 남는다 —
    사용자 .env에 그 이름이 적혀 있을 수 있다.
    """
    from llm.providers.anthropic_provider import AnthropicProvider
    from llm.providers.gemini_provider import GeminiProvider
    from llm.providers.openai_provider import OpenAiProvider

    by_id = {e["id"]: e for e in _entries()}
    expect = {
        "anthropic": ("claude-sonnet-5-5", "claude-sonnet-5", AnthropicProvider),
        "openai": ("gpt-6.1-terra", "gpt-5.4-mini", OpenAiProvider),
        "gemini": ("gemini-4-hydrogen", "gemini-2.5-flash", GeminiProvider),
    }
    for pid, (new, old, cls) in expect.items():
        assert by_id[pid]["builtin_model"] == new, pid
        assert cls.DEFAULT_MODEL == new, pid
        names = [m["name"] for m in cls.MODELS]
        assert new in names, (pid, names)
        assert old in names, (pid, old)
        assert names.index(new) < names.index(old), (pid, "새 세대가 앞")


def test_compat_default_url_comes_from_catalog():
    """호환 공급자가 주소 설정이 비었을 때 부르는 주소 = JSON의 url_default 또는 api_base."""
    from llm.providers.openai_compat_provider import COMPAT_SPECS

    by_id = {e["id"]: e for e in _entries()}
    for pid, spec in COMPAT_SPECS.items():
        e = by_id[pid]
        assert spec.default_url == (e["url_default"] or e["api_base"]), pid
        assert spec.url_key == e["url_field"], pid
        assert spec.key_id == e["key_id"], pid
        assert spec.model_key == e["model_field"], pid


def test_web_flags_are_explained():
    """웹 판에서 못 쓰는 연결은 이유가 있고, 쓰는 연결은 https 공식 주소가 있다."""
    for e in _entries():
        if e["web"]:
            assert (e["api_base"] or "").startswith("https://"), e["id"]
        else:
            assert e["web_note"], e["id"]
    off = {e["id"] for e in _entries() if not e["web"]}
    assert {"openai_oauth", "claude_cli", "lmstudio", "openai_compat", "ollama"} <= off


def test_web_copy_is_byte_identical():
    """웹 판 사본은 정본과 바이트까지 같다 — 다르면 `uv run python scripts/sync_web_shared.py`."""
    assert WEB_COPY.read_bytes() == CATALOG.read_bytes()


def test_sync_check_passes_now():
    r = subprocess.run(
        [sys.executable, str(SYNC_SCRIPT), "--check"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 0, r.stdout + r.stderr


def _load_sync():
    spec = importlib.util.spec_from_file_location("sync_web_shared", SYNC_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sync_check_fails_on_difference_and_copy_fixes_it(tmp_path):
    """사본이 다르면 --check가 1로 끝나고, 복사하면 같아진다(임시 파일로)."""
    mod = _load_sync()
    src = tmp_path / "a.json"
    dst = tmp_path / "out" / "b.json"
    src.write_bytes(b'{"x": 1}\n')
    pairs = [(src, dst)]
    assert mod.main(["--check"], pairs=pairs) == 1  # 사본이 없다
    dst.parent.mkdir()
    dst.write_bytes(b'{"x": 2}\n')
    assert mod.main(["--check"], pairs=pairs) == 1  # 사본이 다르다
    assert mod.main([], pairs=pairs) == 0
    assert dst.read_bytes() == src.read_bytes()
    assert mod.main(["--check"], pairs=pairs) == 0


@pytest.mark.parametrize("pid", ["openai_oauth", "claude_cli", "ollama"])
def test_signin_and_local_have_no_key_field(pid):
    """로그인·이 PC 연결은 키 칸이 없다(JSON이 그렇게 말하는지)."""
    e = {x["id"]: x for x in _entries()}[pid]
    assert e["key_id"] is None and e["key_required"] is False

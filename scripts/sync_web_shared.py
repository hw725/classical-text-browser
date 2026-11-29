"""서버 없는 웹 판(`web/`)이 읽는 공유 자료를 정본에서 복사한다.

사용:
    uv run python scripts/sync_web_shared.py           # 정본 → 사본 복사
    uv run python scripts/sync_web_shared.py --check   # 다르면 어느 것인지 말하고 종료 코드 1

왜 복사인가(D-157):
    웹 판은 정적 파일만 올라가므로 `src/`를 읽을 수 없다. 그렇다고 값을 웹 판에 따로 적으면
    한쪽만 고쳐진다. 그래서 정본은 `src/` 쪽 하나이고, 웹 판에는 바이트까지 같은 사본을 둔다.
    `tests/test_llm_provider_catalog.py`가 둘이 같은지 보므로, 정본을 고치고 이 스크립트를
    돌리지 않으면 시험이 빨갛게 된다.

복사할 것(정본, 사본) — 늘리려면 PAIRS에 더한다.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PAIRS: list[tuple[Path, Path]] = [
    # LLM 연결 정의 — 공급자 클래스·설정 화면·웹 판이 같이 읽는다
    (ROOT / "src" / "llm" / "providers.json", ROOT / "web" / "data" / "llm-providers.json"),
]


def _same(src: Path, dst: Path) -> bool:
    return dst.is_file() and dst.read_bytes() == src.read_bytes()


def main(argv: list[str] | None = None, pairs: list[tuple[Path, Path]] | None = None) -> int:
    """입력: argv(명령줄 인자), pairs(시험용 — 없으면 PAIRS).

    출력: 종료 코드 — 0(같음·복사함), 1(--check에서 다름).
    """
    ap = argparse.ArgumentParser(description="웹 판 공유 자료를 정본에서 복사한다.")
    ap.add_argument("--check", action="store_true", help="복사하지 않고 같은지만 본다(다르면 1)")
    args = ap.parse_args(argv)
    pairs = PAIRS if pairs is None else pairs

    differ = [(s, d) for s, d in pairs if not _same(s, d)]
    if args.check:
        for s, d in differ:
            state = "없음" if not d.is_file() else "다름"
            print(f"[{state}] {d} — 정본 {s}와 같지 않습니다.")
            print("  고치려면: uv run python scripts/sync_web_shared.py")
        if not differ:
            print(f"웹 판 공유 자료 {len(pairs)}개가 정본과 같습니다.")
        return 1 if differ else 0

    for s, d in differ:
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(s, d)  # 바이트 그대로(줄바꿈·BOM을 바꾸지 않는다)
        print(f"복사: {s} → {d}")
    if not differ:
        print("이미 같습니다 — 복사할 것이 없습니다.")
    return 0


if __name__ == "__main__":
    # 배포되는 진입점이 아니라 개발용이지만, 한국어 Windows 콘솔(cp949)에서 —·《》가 죽지 않게
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    sys.exit(main())

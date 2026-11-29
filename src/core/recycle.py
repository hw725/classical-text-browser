"""파일·폴더를 OS 휴지통으로 보낸다 — 되돌릴 수 없이 지우는 대신 쓰는 한 곳(2026-11-29,
B-090·B-091).

왜 이 모듈이 있는가:
    이체자 사전 지우기는 Windows 휴지통으로 보냈지만, 참조 사전 지우기는 `unlink()`로, 서고 백업의
    옛 세대는 `rmtree()`로 바로 지웠다. 한 번 잘못 누르면 되돌릴 길이 없었다. 지우는 자리를 이 모듈
    하나로 모아 《휴지통으로 보낼 수 있으면 보내고, 못 보내면 지우지 않는다》를 지킨다.

어떻게:
    Windows에서 PowerShell로 `Microsoft.VisualBasic.FileIO.FileSystem`의
    DeleteFile·DeleteDirectory를
    `SendToRecycleBin`으로 부른다. **경로는 명령 글자에 넣지 않고 환경 변수로 넘긴다** — 이름에
    작은따옴표가 든 파일이 PowerShell 명령이 되던 사고가 있었다(2026-11-29 감사, 이체자 사전).

못 보내는 경우(예외 RecycleUnavailable — 호출부가 정한다: 이름만 바꿔 남기거나 그대로 둔다):
    - Windows가 아니다.
    - 고정 디스크(DRIVE_FIXED)가 아니다. 네트워크 드라이브·USB 메모리에는 휴지통이 없어 같은 명령이
      **영구 삭제**가 된다(Windows 셸 동작 — 이 PC에서 재 본 것은 아니다). 그래서 부르지 않는다.
    - 명령이 실패했거나, 끝난 뒤에도 그 자리에 파일이 남아 있다.

시험: 시험이 사용자의 진짜 휴지통을 채우지 않도록 tests/conftest.py가 `_backend`를 가짜(임시 폴더로
옮기기)로 바꾼다. 진짜 명령의 모양(경로를 명령 글자에 넣지 않음)은 tests/test_path_escape.py가 본다.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


class RecycleUnavailable(OSError):
    """휴지통으로 보낼 수 없었다(파일은 그대로 있다)."""


# 파일·폴더를 보내는 PowerShell 명령. 경로·종류는 환경 변수로만 받는다(위 머리말).
_RECYCLE_PS = (
    "Add-Type -AssemblyName Microsoft.VisualBasic; "
    "if ($env:CTB_RECYCLE_KIND -eq 'dir') { "
    "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory("
    "$env:CTB_RECYCLE_PATH, 'OnlyErrorDialogs', 'SendToRecycleBin') } else { "
    "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("
    "$env:CTB_RECYCLE_PATH, 'OnlyErrorDialogs', 'SendToRecycleBin') }"
)

_DRIVE_FIXED = 3  # GetDriveTypeW의 고정 디스크 값


def _is_fixed_drive(path: Path) -> bool:
    """그 경로의 드라이브가 고정 디스크인가(휴지통이 있는 디스크). Windows 밖에서는 False."""
    if sys.platform != "win32":
        return False
    import ctypes

    anchor = Path(path).resolve().anchor  # 예: "C:\\"
    if not anchor or anchor.startswith("\\\\"):
        return False  # UNC — 네트워크 공유
    try:
        return ctypes.windll.kernel32.GetDriveTypeW(anchor) == _DRIVE_FIXED
    except (AttributeError, OSError):
        return False


def _run_shell_recycle(path: Path) -> None:
    """진짜 휴지통 보내기(Windows PowerShell). 실패하면 RecycleUnavailable."""
    if sys.platform != "win32":
        raise RecycleUnavailable("이 운영체제에서는 휴지통으로 보내지 못합니다(Windows 전용).")
    if not _is_fixed_drive(path):
        raise RecycleUnavailable(
            "고정 디스크가 아니라 휴지통이 없습니다(네트워크 드라이브·USB 등) — 지우지 않았습니다."
        )
    env = dict(
        os.environ,
        CTB_RECYCLE_PATH=str(path),
        CTB_RECYCLE_KIND="dir" if path.is_dir() else "file",
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _RECYCLE_PS],
            check=True,
            capture_output=True,
            env=env,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise RecycleUnavailable(f"휴지통으로 보내지 못했습니다: {e}") from e


# 시험이 가짜로 바꾸는 자리(tests/conftest.py). 받는 것: 존재하는 경로 하나.
_backend = _run_shell_recycle


def send_to_recycle_bin(path: str | Path) -> None:
    """파일·폴더 하나를 OS 휴지통으로 보낸다.

    입력: path — 보낼 파일 또는 폴더(있어야 한다).
    출력: 없음. 보내지 못하면 RecycleUnavailable(그 자리에 그대로 남는다).
    왜 끝에 다시 보는가: PowerShell이 0으로 끝나도 파일이 남는 경우(잠김 등)를 《지웠다》로
        알리지 않기 위해서다.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"휴지통으로 보낼 것이 없습니다: {p.name}")
    _backend(p)
    if p.exists():
        raise RecycleUnavailable(f"휴지통으로 보냈는데 그 자리에 남아 있습니다: {p.name}")


def discard(path: str | Path) -> str:
    """휴지통으로 보내고, 안 되면 이름만 바꿔 그 자리에 남긴다(지우지 않는다).

    입력: path — 버릴 파일 또는 폴더.
    출력: "recycle_bin"(휴지통으로 감) 또는 남긴 새 이름(예: "x.json.deleted-20261129T120000").
    왜 이름을 바꾸는가: 휴지통이 없는 환경(리눅스·네트워크 드라이브)에서도 목록에서는 빠져야 한다.
        목록은 `*.json`처럼 확장자로 찾으므로 뒤에 꼬리를 달면 보이지 않는다. 시각을 붙여 같은
        이름을 두 번 버려도 앞의 것을 덮지 않는다.
    """
    p = Path(path)
    try:
        send_to_recycle_bin(p)
        return "recycle_bin"
    except RecycleUnavailable:
        pass
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    dest = p.with_name(f"{p.name}.deleted-{stamp}")
    n = 1
    while dest.exists():
        n += 1
        dest = p.with_name(f"{p.name}.deleted-{stamp}-{n}")
    for attempt in range(3):
        try:
            os.rename(p, dest)
            return dest.name
        except OSError:
            if attempt == 2:
                raise
            time.sleep(0.2 * (attempt + 1))  # 다른 프로그램이 잠깐 잡은 파일을 놓을 시간
    return dest.name  # 닿지 않는다 — 위 for가 return 또는 raise로 끝난다

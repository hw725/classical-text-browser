"""요청에서 온 이름을 파일 경로에 붙여도 되는가 — 경로 탈출을 한 곳에서 막는다.

왜 이 모듈이 있는가:
    문헌·권·해석 저장소·엔티티·층·사전 이름은 화면(또는 악성 웹사이트가 이 PC 브라우저를 시켜
    보낸 요청)에서 와서 곧바로 폴더·파일 이름이 된다. Starlette의 경로 인자는 `/`만 막아
    `..\\..\\`(주소에서는 `%5C`)가 그대로 통과하고, 쿼리·본문 인자는 `/`·`..`·절대 경로·드라이브
    문자(`C:`)까지 담는다. Windows에서 `Path("서고") / "C:x"`는 서고와 상관없는 C 드라이브 경로가
    된다.
    2026-11-29 감사에서 그런 자리가 수십 곳 나왔다 — 라우트마다 거르면 새 라우트에서 또 빠지므로
    **이름을 파일 이름으로 조립하는 함수가 이 모듈을 부른다.**

무엇을 막고 무엇을 두는가:
    - 문헌·해석 저장소 id는 이미 엄격한 규칙이 있다(core/repo_id.py) — 그대로 쓴다.
    - 권 id·블록 id·엔티티 id 같은 나머지 이름은 기존 서고에 어떤 글자가 쓰였는지 다 알 수 없어
      **허용 글자를 좁히지 않고** 위험한 것만 거부한다: 빈 값, `.`·`..`, 경로 구분자(`/`·`\\`),
      드라이브·스트림 콜론(`:`), 제어 문자, glob 문자(`* ? [ ]` — `{권}_page_*` 꼴 glob에 들어가면
      남의 권까지 잡힌다), Windows가 파일 이름에 못 쓰는 `< > | "`, 끝 점·끝 공백(Windows가 조용히
      떼어 다른 파일을 가리킨다), 예약 이름(CON·NUL·COM1…), 지나치게 긴 이름.
    - 그래서 한글·한자·공백이 든 이름(기존 사전 파일 등)은 그대로 통과한다.

`inside(root, *parts)`는 마지막 방어선이다 — 이름 검사가 빠진 자리가 있어도 합친 경로를
풀어(resolve)
root 밖이면 거부한다(심볼릭 링크·정션까지 따라간 뒤 비교한다).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from core.repo_id import REPO_ID_RULE_TEXT

# 이름 한 칸의 최대 길이. Windows 경로 전체 한도(260자)를 서고 경로와 나눠 써야 하므로 넉넉하되 끝이
# 있다.
MAX_SEGMENT_LEN = 128

# 이름에 들어가면 안 되는 글자: 경로 구분자, 드라이브·NTFS 스트림 콜론, glob 문자, Windows 금지
# 글자.
_FORBIDDEN_CHARS = frozenset('/\\:*?[]<>|"')
# Windows 예약 장치 이름 — 확장자가 붙어도(CON.json) 장치를 가리킨다.
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?\Z")


class UnsafePathError(ValueError):
    """요청 값이 서고 밖을 가리키거나 파일 이름으로 쓸 수 없다.

    ValueError를 물려받는다 — 기존 호출부의 `except ValueError`(400 응답)가 그대로 잡는다.
    메시지는 한국어이고 **절대 경로를 담지 않는다**(응답에 PC의 폴더 구조가 새지 않게).
    server.py의 공통 처리기가 잡히지 않은 것을 400으로 바꾼다.
    """


def _preview(value) -> str:
    """오류 문구에 넣을 값 미리보기 — 제어 문자를 보이는 꼴로, 길면 자른다."""
    s = repr(str(value))
    return s if len(s) <= 60 else s[:57] + "…'"


def segment_problem(value) -> str | None:
    """이름 한 칸으로 쓸 수 없는 까닭(한국어). 쓸 수 있으면 None.

    입력: value — 검사할 값(문자열이 아니면 문자열로 본다).
    출력: 사유 문구 또는 None. 검사만 하고 예외는 던지지 않는다(미들웨어·시험이 쓴다).
    """
    if not isinstance(value, str):
        return "문자열이 아닙니다"
    if not value:
        return "빈 값입니다"
    if len(value) > MAX_SEGMENT_LEN:
        return f"{MAX_SEGMENT_LEN}자를 넘습니다"
    if value in (".", ".."):
        return "《.》·《..》는 폴더를 거슬러 올라갑니다"
    if any(ch in _FORBIDDEN_CHARS for ch in value):
        return '경로 구분자(/ \\)·콜론(:)·glob 문자(* ? [ ])·< > | " 는 쓸 수 없습니다'
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return "제어 문자(줄바꿈·NUL 등)는 쓸 수 없습니다"
    if value[-1] in ". " or value[0] == " ":
        return "앞뒤 공백·끝 점은 쓸 수 없습니다(Windows가 떼어 내 다른 파일을 가리킵니다)"
    if _RESERVED.match(value):
        return "Windows 예약 이름(CON·NUL·COM1 등)입니다"
    return None


def check_segment(value, what: str = "이름") -> str:
    """value가 파일·폴더 이름 한 칸으로 안전하면 그대로 돌려준다. 아니면 UnsafePathError.

    입력: value — 요청에서 온 이름(권 id·블록 id·엔티티 id·층 이름 등), what — 오류 문구의 주어.
    출력: 같은 문자열.
    """
    why = segment_problem(value)
    if why:
        raise UnsafePathError(
            f"{what} {_preview(value)}를 쓸 수 없습니다 — {why}. "
            "화면에 보이는 이름을 그대로 쓰거나 영문·숫자·밑줄로 된 이름을 쓰세요."
        )
    return value


def check_part_id(part_id, what: str = "권 id") -> str:
    """권 id 검사. 권 id는 manifest 스키마가 `^[a-z][a-z0-9_]{0,31}$`로 정하지만, 손으로 만든 옛
    서고에 다른 꼴이 있을 수 있어 여기서는 위험한 글자만 막는다(check_segment)."""
    return check_segment(part_id, what)


def check_repo_id(repo_id, what: str = "문헌 id") -> str:
    """문헌·해석 저장소 id로 폴더 이름을 만들기 전의 검사 — **탈출만** 막는다.

    왜 core/repo_id.py의 생성 규칙(소문자·숫자·밑줄)을 쓰지 않는가: 그 규칙은 **새로 만들 때**의
    규칙이다. 규칙 전에 만든 저장소(`docA`처럼 대문자가 든 것)는 열기·내보내기에서 계속 쓰여야
    한다 — 여기서 생성 규칙을 걸면 기존 서고의 문헌이 열리지 않는다. 그래서 한 칸 규칙
    (check_segment: 구분자·콜론·`..`·예약 이름 거부)만 본다.
    """
    rid = repo_id if isinstance(repo_id, str) else ""
    problem = segment_problem(rid)
    if problem:
        raise UnsafePathError(
            f"{what}를 쓸 수 없습니다: {_preview(repo_id)} — {problem}\n→ {REPO_ID_RULE_TEXT}"
        )
    return rid


def check_segments(values: Iterable, what: str = "이름") -> list[str]:
    """여러 이름을 한꺼번에 검사한다. 출력: 같은 순서의 목록."""
    return [check_segment(v, what) for v in values]


def inside(root, *parts) -> Path:
    """root 아래에 parts를 붙인 경로. 풀어 본 결과가 root 밖이면 UnsafePathError.

    입력: root — 기준 폴더(서고·문헌 폴더 등), parts — 붙일 이름들(각자 `/`를 담아도 된다 —
          《폴더/파일》처럼 코드가 정한 하위 경로를 한 번에 붙이는 호출이 있다. 요청에서 온 한 칸은
          check_segment로 먼저 거른다).
    출력: 합친 경로(풀지 않은 원래 꼴 — 호출부가 기대하는 모양을 바꾸지 않는다).

    왜 resolve 후 비교인가: `..`·절대 경로·드라이브 문자·정션은 글자만 보아서는 다 잡을 수 없다.
    운영체제가 실제로 가리키는 자리를 비교해야 빠짐이 없다. 존재하지 않는 경로도 풀 수
    있다(strict=False).
    """
    base = Path(root)
    target = base.joinpath(*[str(p) for p in parts])
    try:
        rb = base.resolve()
        rt = target.resolve()
    except (OSError, RuntimeError, ValueError) as e:  # 기형 경로(NUL 등)
        raise UnsafePathError(f"경로를 해석할 수 없습니다: {type(e).__name__}") from None
    if rt != rb and not rt.is_relative_to(rb):
        shown = "/".join(str(p) for p in parts)
        raise UnsafePathError(
            f"요청한 이름 {_preview(shown)}이(가) 서고 밖을 가리켜 거부했습니다. "
            "이름에 《..》·경로 구분자·드라이브 문자를 쓰지 마세요."
        )
    return target


def is_unc_path(value) -> bool:
    """`\\\\서버\\공유`·`//서버/공유`(UNC) 꼴인가.

    왜 거부하는가: Windows는 UNC 경로의 존재를 확인하는 것만으로 그 서버에 SMB로 접속하며 사용자의
    NTLM 인증을 보낸다. 서고 열기·백업 경로처럼 임의 경로를 받는 라우트에 악성 웹사이트가 바깥
    서버 주소를 넣으면 비밀번호 해시가 샌다. `\\\\?\\C:\\…`(긴 경로 접두사)도 같은 꼴이라 함께
    막는다 —
    이 앱 사용자가 손으로 그 꼴을 쓸 일은 없다.
    """
    s = str(value or "").strip()
    return s.startswith(("\\\\", "//", "\\/", "/\\"))


def check_not_unc(value, what: str = "경로") -> str:
    """UNC 경로면 UnsafePathError. 아니면 그대로 돌려준다(빈 값도 그대로)."""
    if is_unc_path(value):
        raise UnsafePathError(
            f"{what}에 네트워크 경로(\\\\서버\\공유)는 쓸 수 없습니다 — "
            "이 PC의 폴더(예: C:\\Users\\…)를 "
            "고르세요. 네트워크 드라이브는 드라이브 문자(Z: 등)로 연결한 뒤 그 문자로 고르세요."
        )
    return value


def relative_to_root(path, root) -> str:
    """응답에 실을 경로 — root 기준 상대 경로(`/` 구분). root 밖이면 파일 이름만.

    왜: 오류·응답에 절대 경로를 실으면 PC의 사용자 이름·폴더 구조가 화면 밖(악성 페이지가 읽는
    응답, 공유한 오류 캡처)으로 샌다. 화면은 서고 안 상대 경로만 있으면 된다.
    """
    p = Path(path)
    try:
        return p.resolve().relative_to(Path(root).resolve()).as_posix()
    except (ValueError, OSError):
        return p.name

"""외부 표점 서비스(SikuRoBERTa Docker)를 필요할 때 켠다.

왜 이 모듈이 있는가:
    예전에는 start_server.bat·start_server.sh가 서버를 켤 때마다 `docker compose up -d`로 표점
    컨테이너를 함께 띄웠고, compose의 `restart: unless-stopped` 때문에 Docker가 켜질 때마다도 떴다.
    표점을 쓰지 않는 날에도 시작이 느려지고 GPU 메모리를 잡았다(사용자 요청 2026-12-01 — 《속도
    때문에 punctuation 모델 같이 로드하는 걸 빼야겠어》). 이제 시작할 때는 띄우지 않고, 표점 탭에서
    외부 표점을 실제로 부를 때 이 함수가 띄운다.

다루는 범위:
    이 PC의 `punctuation-service/`(앱 폴더 안)만 켠다. EXTERNAL_PUNCT_URL이 다른 기계를 가리키면
    여기서 켤 수 없으므로 거절한다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def service_dir(app_root: Path) -> Path:
    """punctuation-service 폴더 경로."""
    return app_root / "punctuation-service"


def can_start_locally(url: str | None, app_root: Path) -> tuple[bool, str | None]:
    """이 PC에서 표점 컨테이너를 켤 수 있는가.

    입력: url — 본체가 부르는 외부 표점 주소(get_external_punctuation_url), app_root — 앱 폴더.
    출력: (켤 수 있는가, 못 켜면 그 이유 — 한국어 문장).
    """
    if not url:
        return False, "외부 표점 서비스가 꺼져 있습니다(EXTERNAL_PUNCT_URL=off)."
    host = urlparse(url).hostname or ""
    if host not in _LOCAL_HOSTS:
        return False, f"표점 서비스가 다른 기계({host})에 있어 여기서 켤 수 없습니다."
    d = service_dir(app_root)
    if not (d / "docker-compose.yml").is_file():
        return False, f"표점 서비스 폴더가 없습니다: {d}"
    if not (d / ".env").is_file() and not os.environ.get("PUNCT_MODEL_HOST_PATH"):
        return False, (
            "모델 경로가 설정되지 않았습니다 — punctuation-service/.env에 "
            "PUNCT_MODEL_HOST_PATH=<가중치 파일 경로>를 적으세요."
        )
    if shutil.which("docker") is None:
        return False, "Docker를 찾을 수 없습니다 — Docker Desktop을 설치하고 켠 뒤 다시 시도하세요."
    return True, None


def start_local_service(
    app_root: Path,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    timeout: float = 180.0,
) -> dict:
    """`docker compose up -d`로 표점 컨테이너를 띄운다(이미 떠 있으면 그대로 둔다).

    입력: app_root — 앱 폴더, runner — 시험에서 바꿔 끼우는 실행 함수, timeout — 초.
    출력: {"ok": True} 또는 {"ok": False, "error": 한국어 설명}.
    컨테이너가 떠도 모델 가중치는 첫 표점 호출 때 읽힌다 — 그 기다림은 화면이 보여 준다.
    """
    try:
        proc = runner(
            ["docker", "compose", "up", "-d"],
            cwd=str(service_dir(app_root)),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Docker가 {int(timeout)}초 안에 답하지 않았습니다."}
    except OSError as e:
        return {"ok": False, "error": f"Docker를 실행하지 못했습니다: {e}"}
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        hint = " / ".join(tail)
        return {
            "ok": False,
            "error": (
                "표점 컨테이너를 켜지 못했습니다"
                + (f" — {hint}" if hint else "")
                + ". Docker Desktop이 켜져 있는지 확인하세요."
            ),
        }
    return {"ok": True}

"""ONNX 모델 파일 내려받기 — NDL 계열 엔진 공용.

왜 따로 두는가:
  ndlocr·ndlkotenocr 두 패키지가 같은 내려받기 코드를 복제해 갖고 있었고, 둘 다
  《파일이 있으면 통과》만 보았다. 그런데 원본(ndlkotenocr-lite 1.4.0)이 **같은 파일명으로
  내용이 다른 모델**을 다시 냈다(「破損が疑われるモデルの更新」). 이름만 보면 옛 파일을
  그대로 쓰게 되고, 새 전처리(BGR 입력)와 어긋난 채 조용히 틀린 글자를 낸다.

  그래서 파일마다 (SHA-256, 바이트 크기)를 적어 두고
    - 있는지 볼 때는 크기를 본다(빠르다 — 화면이 엔진 목록을 그릴 때마다 불린다),
    - 받을 때는 임시 파일(.part)에 받아 SHA-256을 맞춰 본 뒤에 제자리로 옮긴다
      (받다가 끊긴 반쪽 파일이 모델 행세를 하지 못한다).
"""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
from typing import Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

# 파일명 → (SHA-256 16진 문자열, 바이트 크기)
ModelTable = Mapping[str, tuple[str, int]]


def sha256_of(path: Path) -> str:
    """파일의 SHA-256을 16진 문자열로 돌려준다(1MB씩 읽는다 — 모델은 40MB 안팎)."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_ok(path: Path, expected_size: int) -> bool:
    """파일이 있고 크기가 기대값과 같은가.

    왜 해시가 아니라 크기인가: 이 검사는 엔진 목록을 그릴 때마다 불린다. 해시는
    받을 때 한 번 맞춰 보았으므로, 그 뒤에는 《다른 판의 같은 이름 파일》만 가려내면 된다.
    """
    try:
        return path.is_file() and path.stat().st_size == expected_size
    except OSError:
        return False


def models_ok(model_dir: Path, models: ModelTable) -> bool:
    """표의 모든 모델이 제 크기로 있는가."""
    return all(file_ok(model_dir / name, size) for name, (_sha, size) in models.items())


def ensure_models(
    model_dir: Path,
    models: ModelTable,
    base_urls: Sequence[str],
    label: str,
    auto_download: bool = True,
) -> Optional[Path]:
    """모델을 확인하고, 없거나 다른 판이면 받는다.

    입력:
      model_dir: 모델을 둘 폴더.
      models: 파일명 → (SHA-256, 크기).
      base_urls: 받을 주소 후보(앞에서부터 시도). 끝이 `/`로 끝난다.
      label: 기록에 적을 엔진 이름.
      auto_download: False면 받지 않고 None.

    출력: 모델 폴더(성공), None(실패 — 호출부가 사용자에게 알린다).
    """
    if models_ok(model_dir, models):
        return model_dir

    if not auto_download:
        logger.warning(f"{label} 모델 파일이 없거나 옛 판입니다: {model_dir}")
        return None

    try:
        import httpx
    except ImportError:
        logger.error("httpx가 설치되지 않아 모델을 받을 수 없습니다. 설치: uv sync")
        return None

    logger.info(f"{label} 모델 내려받기 시작 → {model_dir}")
    model_dir.mkdir(parents=True, exist_ok=True)

    all_ok = True
    for name, (expected_sha, expected_size) in models.items():
        target = model_dir / name
        if file_ok(target, expected_size):
            continue
        if not _download_one(httpx, target, name, expected_sha, base_urls):
            all_ok = False

    if all_ok:
        logger.info(f"{label} 모델 내려받기 완료")
        return model_dir
    logger.error(f"{label} 모델 일부를 받지 못했습니다. 네트워크를 확인하고 다시 시도하세요.")
    return None


def _download_one(
    httpx, target: Path, name: str, expected_sha: str, base_urls: Sequence[str]
) -> bool:
    """파일 하나를 주소 후보에서 차례로 받아 해시가 맞으면 제자리에 놓는다."""
    part = target.with_name(target.name + ".part")
    for base in base_urls:
        url = base + name
        logger.info(f"  받는 중: {name} ({url})")
        try:
            with httpx.stream("GET", url, follow_redirects=True, timeout=300.0) as resp:
                resp.raise_for_status()
                with open(part, "wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                        f.write(chunk)
            actual = sha256_of(part)
            if actual != expected_sha:
                logger.error(
                    f"  해시가 다릅니다: {name} "
                    f"(받은 것 {actual[:12]}…, 기대 {expected_sha[:12]}…)"
                )
                continue
            # os.replace는 같은 볼륨 안에서 원자적이다 — 옛 판 파일이 있어도 한 번에 바뀐다.
            os.replace(part, target)
            logger.info(f"  완료: {name} ({target.stat().st_size / 1024 / 1024:.1f} MB)")
            return True
        except Exception as e:  # 네트워크·디스크 오류는 다음 주소로 넘어간다
            logger.warning(f"  받기 실패: {url} — {e}")
        finally:
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass
    return False

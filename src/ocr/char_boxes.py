"""글자 상자 — 줄 상자 안에서 글자 하나하나의 자리를 정한다.

왜: 사용자 지시 — 《가능한 한 글자 단위까지, 도저히 안 될 때만 줄 단위》(2026-12-01 재확인).
그 전에는 NDL 엔진 셋이 글자 상자를 비워 두고, PaddleOCR은 줄 상자를 글자 수로 똑같이 나눴다.

판정 차례:
  1. 엔진이 준 글자 상자 — 있으면 건드리지 않는다.
  2. ink  — 줄 그림의 먹 분포. 글자 수만큼 고르게 나눈 자리 근처(±0.4칸)에서
            먹이 가장 적은 곳(글자 사이 틈)을 자른다.
  3. even — 먹 대비가 없으면(빈 상자·단색) 줄 상자를 글자 수로 똑같이 나눈다.
  4. 줄 단위 — 글자를 나눌 수 없는 줄(이체자 선택자·결합 문자)은 characters를 비운 채 둔다.

웹 판 `web/js/engine/charbox.js`가 같은 규칙을 갖는다(웹 판은 PaddleOCR CTC 시점을 1순위로 더 쓴다).
한쪽을 바꾸면 다른 쪽도 바꾼다 — `tests/test_char_boxes.py`가 같은 합성 그림으로
두 쪽 결과를 맞춰 본다.
"""

from __future__ import annotations

import math
import unicodedata

import numpy as np

METHODS = ("ctc", "ink", "even", "line_only")


def _round_half_up(x: float) -> int:
    """JS Math.round와 같은 반올림(0.5는 올림). 파이썬 round는 짝수 쪽으로 가서 웹 판과 어긋난다."""
    return math.floor(x + 0.5)


def _r1(v: float) -> float:
    """소수 한 자리(JS Math.round(v*10)/10과 같게)."""
    return math.floor(v * 10 + 0.5) / 10


def joins_previous(ch: str) -> bool:
    """앞 글자에 붙어 한 글자를 이루는 코드포인트인가(이체자 선택자·결합 부호)."""
    cp = ord(ch)
    if 0xE0100 <= cp <= 0xE01EF or 0xFE00 <= cp <= 0xFE0F:
        return True
    return unicodedata.category(ch).startswith("M")


def line_is_vertical(bbox) -> bool:
    """상자가 폭의 1.5배 넘게 길면 세로 줄."""
    return (bbox[3] - bbox[1]) >= 1.5 * (bbox[2] - bbox[0])


def even_cuts(n: int) -> list[float]:
    """균등 분할 자리(0~1 비율), n+1개."""
    return [k / n for k in range(n + 1)]


def otsu(hist: np.ndarray, total: int):
    """Otsu 문턱. 대비가 없으면(최대−최소 < 40) None."""
    nz = np.nonzero(hist)[0]
    if not len(nz) or int(nz[-1]) - int(nz[0]) < 40:
        return None
    sum_all = float(np.dot(np.arange(256), hist))
    w_b = 0
    sum_b = 0.0
    best = -1.0
    thr = int(nz[0])
    for t in range(256):
        w_b += int(hist[t])
        if not w_b:
            continue
        w_f = total - w_b
        if not w_f:
            break
        sum_b += t * int(hist[t])
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        v = w_b * w_f * (m_b - m_f) * (m_b - m_f)
        if v > best:
            best = v
            thr = t
    return thr


def ink_profile(rgb: np.ndarray, bbox, vertical: bool):
    """먹 분포. rgb: (H, W, 3) uint8. 출력 (profile int 배열, cross) 또는 대비가 없으면 None."""
    h_img, w_img = rgb.shape[0], rgb.shape[1]
    x0 = max(0, math.floor(bbox[0]))
    y0 = max(0, math.floor(bbox[1]))
    x1 = min(w_img, math.ceil(bbox[2]))
    y1 = min(h_img, math.ceil(bbox[3]))
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    region = rgb[y0:y1, x0:x1, :3].astype(np.int32)
    gray = (region[:, :, 0] + region[:, :, 1] + region[:, :, 2]) // 3
    hist = np.bincount(gray.ravel(), minlength=256)
    thr = otsu(hist, int(gray.size))
    if thr is None:
        return None
    dark = gray <= thr
    if vertical:
        return dark.sum(axis=1).astype(np.int64), x1 - x0
    return dark.sum(axis=0).astype(np.int64), y1 - y0


def ink_cuts(profile, cross: int, n: int):
    """먹 분포로 자른 자리(0~1). 웹 판 inkCuts와 같은 셈."""
    L = len(profile)
    if not L or n < 1:
        return None
    min_ink = max(1, _round_half_up(0.05 * cross))
    a = 0
    while a < L and profile[a] < min_ink:
        a += 1
    b = L
    while b > a and profile[b - 1] < min_ink:
        b -= 1
    if b - a < 0.25 * L:
        a, b = 0, L
    pitch = (b - a) / n
    cuts: list[float] = [a]
    if n > 1:
        r = max(1, _round_half_up(pitch * 0.08))
        sm = [0.0] * L
        max_s = 0.0
        for i in range(L):
            lo_j = max(0, i - r)
            hi_j = min(L - 1, i + r)
            s = 0
            for j in range(lo_j, hi_j + 1):
                s += int(profile[j])
            sm[i] = s / (hi_j - lo_j + 1)
            if sm[i] > max_s:
                max_s = sm[i]
        for k in range(1, n):
            c = a + k * pitch
            lo = max(cuts[k - 1] + 0.3 * pitch, c - 0.4 * pitch)
            hi = c + 0.4 * pitch
            best = math.inf
            at = c
            i = math.ceil(lo)
            while i <= math.floor(hi) and i < L:
                cost = sm[i] + (0.15 * max_s * abs(i - c)) / pitch
                if cost < best - 1e-9:
                    best = cost
                    at = i
                i += 1
            cuts.append(at)
    cuts.append(b)
    return [v / L for v in cuts]


def boxes_from_cuts(bbox, vertical: bool, cuts) -> list[list[float]]:
    """비율 자리 → 글자 상자. 세로는 위→아래, 가로는 왼쪽→오른쪽."""
    x0, y0, x1, y1 = bbox
    out = []
    for k in range(len(cuts) - 1):
        if vertical:
            out.append(
                [_r1(x0), _r1(y0 + (y1 - y0) * cuts[k]), _r1(x1), _r1(y0 + (y1 - y0) * cuts[k + 1])]
            )
        else:
            out.append(
                [_r1(x0 + (x1 - x0) * cuts[k]), _r1(y0), _r1(x0 + (x1 - x0) * cuts[k + 1]), _r1(y1)]
            )
    return out


def line_char_boxes(text: str, bbox, rgb: np.ndarray | None):
    """줄 하나의 글자 상자. 출력 (상자 목록, 방법) 또는 None(줄 단위로 둔다)."""
    chars = list(text or "")
    if not chars or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    if any(joins_previous(c) for c in chars):
        return None
    if not (bbox[2] > bbox[0] and bbox[3] > bbox[1]):
        return None
    vertical = line_is_vertical(bbox)
    n = len(chars)
    if rgb is not None:
        prof = ink_profile(rgb, bbox, vertical)
        cuts = prof and ink_cuts(prof[0], prof[1], n)
        if cuts:
            return boxes_from_cuts(bbox, vertical, cuts), "ink"
    return boxes_from_cuts(bbox, vertical, even_cuts(n)), "even"


def _as_rgb(image) -> np.ndarray | None:
    """PIL 이미지·numpy 배열 → (H, W, 3) uint8. 흑백이면 세 채널로."""
    if image is None:
        return None
    arr = np.asarray(image.convert("RGB") if hasattr(image, "convert") else image)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=2)
    return arr.astype(np.uint8, copy=False)


def _has_char_boxes(line: dict, n: int) -> bool:
    chars = line.get("characters") or []
    return len(chars) == n and all(isinstance(c, dict) and c.get("bbox") for c in chars)


def fill_char_boxes(ocr_results: list[dict], image, replace_estimates: bool = False) -> dict:
    """L2 ocr_results(블록 목록)의 줄마다 글자 상자를 채운다(제자리). 엔진이 본 상자는 그대로 둔다.

    입력: ocr_results — [{"lines": [{"text","bbox","characters"}…]}…],
      image — 줄 bbox와 같은 좌표계의 그림.
      replace_estimates — 엔진의 글자 상자가 짐작값(줄 상자 균등 분할, PaddleOCR)이면 True: 먹
      분포로 다시 정한다.
    출력: 방법별 줄 수 {"ctc","ink","even","line_only","engine"} — ocr_config.char_boxes에 적는다.
    확신도는 글자 수가 맞으면 이어받는다.
    """
    rgb = _as_rgb(image)
    summary = {m: 0 for m in METHODS}
    summary["engine"] = 0
    for block in ocr_results or []:
        for line in block.get("lines") or []:
            text = line.get("text") or ""
            n = len(text)
            if n and not replace_estimates and _has_char_boxes(line, n):
                summary["engine"] += 1
                continue
            got = line_char_boxes(text, line.get("bbox"), rgb)
            if not got:
                summary["line_only"] += 1
                continue
            boxes, method = got
            old = line.get("characters") or []
            confs = (
                [c.get("confidence") if isinstance(c, dict) else None for c in old]
                if len(old) == n
                else [None] * n
            )
            line["characters"] = [
                {"char": ch, "bbox": boxes[i], "confidence": confs[i]} for i, ch in enumerate(text)
            ]
            summary[method] += 1
    return summary

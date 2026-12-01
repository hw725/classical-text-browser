#!/usr/bin/env bash
# 고전서지 통합 브라우저 — 서버 실행 스크립트

set -e

# ── uv 확인 ──────────────────────────────────
if ! command -v uv >/dev/null 2>&1; then
    echo "[오류] uv가 설치되어 있지 않습니다."
    echo ""
    echo "  먼저 ./install.sh 를 실행하세요."
    exit 1
fi

# ── 설정 ──────────────────────────────────────
# 서고 경로: 첫 번째 인자(선택)
# 비워두면 --library 없이 실행되어 GUI에서 서고를 선택/변경할 수 있다.
LIBRARY_PATH="${1:-}"

# 서버 포트: 두 번째 인자 또는 기본값 (사용 중이면 자동으로 다음 포트 시도)
PORT="${2:-8000}"

# ── 실행 환경 고르기 (D-078·D-165) ────────────────
# NVIDIA GPU가 보이고 .venv-gpu에서 torch가 뜨면 그 파이썬을 **직접** 부른다. 아니면 .venv(CPU)를
# uv run으로. start_server.bat과 같은 규칙이다 — 그동안 이 스크립트에는 이 단계가 없어 Linux에서
# GPU 환경을 만들어도 쓰이지 않았고, .venv에 GPU torch를 깔면 자동 업데이트의 uv sync가 지웠다.
#
# .venv-gpu에 uv run을 쓰지 않는 이유: 실행 전에 락 기준으로 환경을 되돌려 GPU 판을 지운다.
# Linux의 .venv-gpu는 torch(CUDA 13) + onnxruntime-gpu + PaddleOCR(CPU)다. paddlepaddle-gpu는
# torch와 한 환경에 들지 않아(nccl·cuDNN 고정 충돌) PaddleOCR은 CPU로 같은 프로세스에서 돈다 —
# Windows처럼 워커 프로세스를 따로 띄우지 않는다(CTB_PADDLE_PYTHON을 두지 않는다).
APP_PY=(uv run python)
if [ -x ".venv-gpu/bin/python" ] && command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
    if .venv-gpu/bin/python -c "import torch" >/dev/null 2>&1; then
        APP_PY=(.venv-gpu/bin/python)
        echo "[Env] NVIDIA GPU detected - using .venv-gpu"
    else
        echo "[Env] .venv-gpu에서 torch가 뜨지 않아 .venv(CPU)로 갑니다."
        echo "      까닭은 doctor로 봅니다: uv run python scripts/doctor.py"
    fi
fi

# ── 서고 확인 ─────────────────────────────────
if [ -n "$LIBRARY_PATH" ] && [ ! -f "$LIBRARY_PATH/library_manifest.json" ]; then
    echo "[오류] 서고를 찾을 수 없습니다: $LIBRARY_PATH"
    echo ""
    echo "사용법: ./start_server.sh [서고 경로] [포트]"
    echo "  예: ./start_server.sh"
    echo "  예: ./start_server.sh examples/monggu_library 8000"
    echo ""
    echo "서고 생성: uv run python -m cli init-library <경로>"
    exit 1
fi

# ── 빈 포트 찾기 ──────────────────────────────
MAX_TRIES=10
TRY=0
while [ $TRY -lt $MAX_TRIES ]; do
    if ! lsof -i ":$PORT" -sTCP:LISTEN >/dev/null 2>&1 && \
       ! ss -tlnp 2>/dev/null | grep -q ":$PORT "; then
        break  # 포트 사용 가능
    fi
    echo "[알림] 포트 $PORT가 이미 사용 중입니다. 다음 포트를 시도합니다..."
    PORT=$((PORT + 1))
    TRY=$((TRY + 1))
done

if [ $TRY -ge $MAX_TRIES ]; then
    # 루프가 마지막 실패 뒤에도 PORT를 한 번 올린다 — 실제로 시도한 끝은 PORT-1
    echo "[오류] 포트 ${2:-8000}~$((PORT - 1)) 모두 사용 중입니다."
    exit 1
fi

# ── 외부 표점 서비스 자동 시작(선택) ─────────────
# punctuation-service/.env 또는 PUNCT_MODEL_HOST_PATH가 있으면 Docker Compose로
# SikuRoBERTa 표점 서비스는 기본으로 여기서 띄우지 않는다(시작 속도 — 2026-12-01).
# 표점 탭에서 외부 표점을 처음 부를 때 화면이 켠다(POST /api/llm/punctuation/external/start).
# 예전처럼 여기서 띄우려면 PUNCT_AUTO_START=1 ./start_server.sh
PUNCT_SERVICE_CONFIGURED=0
if [ -f "punctuation-service/.env" ] || [ -n "${PUNCT_MODEL_HOST_PATH:-}" ]; then
    PUNCT_SERVICE_CONFIGURED=1
fi

if [ "${PUNCT_AUTO_START:-0}" != "1" ]; then
    if [ "$PUNCT_SERVICE_CONFIGURED" = "1" ]; then
        echo "[표점] 표점 탭에서 처음 쓸 때 켭니다."
    fi
elif [ "$PUNCT_SERVICE_CONFIGURED" = "1" ]; then
    if ! command -v docker >/dev/null 2>&1; then
        echo "[표점] Docker를 찾을 수 없습니다. 필요하면 표점 서비스를 수동으로 시작하세요."
    elif ! docker compose version >/dev/null 2>&1; then
        echo "[표점] Docker Compose를 사용할 수 없습니다. 필요하면 표점 서비스를 수동으로 시작하세요."
    else
        echo "[표점] http://127.0.0.1:8765 서비스를 시작합니다..."
        if (cd punctuation-service && docker compose up -d); then
            echo "[표점] 서비스가 백그라운드에서 시작 중입니다."
        else
            echo "[표점] 서비스 시작에 실패했습니다. 본체 서버는 계속 실행합니다."
        fi
    fi
else
    echo "[표점] 모델 경로가 설정되지 않아 외부 표점 서비스 자동 시작을 건너뜁니다."
    echo "       사용하려면 punctuation-service/.env에 PUNCT_MODEL_HOST_PATH=... 를 설정하세요."
fi

echo "============================================"
echo "  고전서지 통합 브라우저"
echo "============================================"
echo ""
if [ -n "$LIBRARY_PATH" ]; then
    echo "[서고] $LIBRARY_PATH"
else
    echo "[서고] (없음 - 시작 후 GUI에서 선택/변경)"
fi
echo "[서버] http://127.0.0.1:$PORT"
echo ""
echo "종료하려면 Ctrl+C를 누르세요."
echo ""

# ── 자동 업데이트 (D-112) ────────────────────────
# 서버를 켜기 전에 새 판(같은 판 번호의 고친 것 포함)이 있으면 받는다. 손으로 고친 파일이
# 있거나 오프라인이거나 CTB_NO_AUTO_UPDATE=1이면 건너뛴다. zip 설치는 먼저 git 사본으로 바꾼다.
if [ -z "${CTB_NO_AUTO_UPDATE:-}" ]; then
    echo "[update] 새 판 확인 중..."
    "${APP_PY[@]}" -c "import sys; sys.path.insert(0, 'src'); from core.updater import auto_update_cli; auto_update_cli()" || true
fi

# ── 브라우저 자동 열기 (2초 후) ────────────────
# 자동 업데이트 《뒤》에 둔다 — 앞에 두면 업데이트가 2초를 넘길 때 브라우저가 연결 실패 화면을 연다.
(
    sleep 2
    if command -v open >/dev/null 2>&1; then
        open "http://127.0.0.1:$PORT"           # macOS
    elif command -v xdg-open >/dev/null 2>&1; then
        xdg-open "http://127.0.0.1:$PORT"       # Linux (GNOME/KDE 등)
    else
        echo "[알림] 브라우저를 열 수 없습니다. 직접 http://127.0.0.1:$PORT 에 접속하세요."
    fi
) &

# ── 서버 실행 ─────────────────────────────────
if [ -n "$LIBRARY_PATH" ]; then
    "${APP_PY[@]}" -m app serve --library "$LIBRARY_PATH" --port "$PORT"
else
    "${APP_PY[@]}" -m app serve --port "$PORT"
fi

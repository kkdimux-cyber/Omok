#!/usr/bin/env bash
# 광포 보이스 서버 실행 (macOS·Linux·WSL). 엔진을 설치한 가상환경을 켠 뒤 실행한다.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p data
TOKEN_FILE=data/.token
if [ -z "${GWANGPO_TOKEN:-}" ]; then
  if [ ! -f "$TOKEN_FILE" ]; then
    "${PYTHON:-python3}" -c "import secrets; print(secrets.token_urlsafe(24))" > "$TOKEN_FILE"
    chmod 600 "$TOKEN_FILE"
  fi
  export GWANGPO_TOKEN="$(cat "$TOKEN_FILE")"
fi
export GWANGPO_DATA="${GWANGPO_DATA:-$PWD/data}"
export GWANGPO_STUDIO="${GWANGPO_STUDIO:-$PWD/studio}"
HOST="${GWANGPO_HOST:-127.0.0.1}"
PORT="${GWANGPO_PORT:-7788}"
echo "광포 보이스: http://$HOST:$PORT   (로그인 토큰은 data/.token)"
cd server
# 작업 큐와 GPU 모델을 한 프로세스가 들고 있어야 하므로 workers 는 1 로 둔다
exec "${PYTHON:-python3}" -m uvicorn app:app --host "$HOST" --port "$PORT" --workers 1

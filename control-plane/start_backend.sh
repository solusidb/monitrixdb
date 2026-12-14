#!/usr/bin/env bash
# Start the MonitrixDB control-plane API (local development).
# Usage: ./start_backend.sh

set -euo pipefail
cd "$(dirname "$0")"
export PYTHONPATH="$PWD:${PYTHONPATH:-}"

if [ -f .env ]; then
  set -a
  # shellcheck source=/dev/null
  source .env
  set +a
fi

if [ -d "venv" ] && [ -x "venv/bin/python" ]; then
  # shellcheck source=/dev/null
  source venv/bin/activate
elif [ -d ".venv" ] && [ -x ".venv/bin/python" ]; then
  # shellcheck source=/dev/null
  source .venv/bin/activate
else
  echo "No venv found. Run: python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
  exit 1
fi

HOST="${API_HOST:-0.0.0.0}"
PORT="${API_PORT:-8000}"
echo "=== Starting API on ${HOST}:${PORT} ==="
exec uvicorn app.main:app --host "$HOST" --port "$PORT"

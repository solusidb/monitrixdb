#!/usr/bin/env bash
# Start Celery Beat (periodic tasks: backups, alerts, sync, etc.).
# Usage: ./start_celery_beat.sh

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
  export VIRTUAL_ENV="$PWD/venv"
  export PATH="$VIRTUAL_ENV/bin:$PATH"
  CELERY_CMD="python -m celery"
elif [ -d ".venv" ] && [ -x ".venv/bin/python" ]; then
  export VIRTUAL_ENV="$PWD/.venv"
  export PATH="$VIRTUAL_ENV/bin:$PATH"
  CELERY_CMD="python -m celery"
else
  echo "No venv found. Run: python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
  exit 1
fi

echo "=== Starting Celery Beat ==="
exec $CELERY_CMD -A app.celery_app beat --loglevel=info

#!/usr/bin/env bash
# Start a Celery worker for the MonitrixDB control plane.
# Usage: ./start_celery.sh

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

CONCURRENCY="${CELERY_CONCURRENCY:-4}"
MAX_TASKS="${CELERY_MAX_TASKS_PER_CHILD:-40}"
echo "=== Starting Celery worker (concurrency=${CONCURRENCY}) ==="
exec $CELERY_CMD -A app.celery_app worker \
  --loglevel=info \
  --concurrency="$CONCURRENCY" \
  --max-tasks-per-child="$MAX_TASKS"

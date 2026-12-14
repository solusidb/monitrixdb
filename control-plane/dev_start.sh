#!/usr/bin/env bash
# One-shot local setup for the MonitrixDB control plane (venv + migrations).
# Usage: ./dev_start.sh

set -euo pipefail
cd "$(dirname "$0")"

echo "MonitrixDB control-plane — local setup"
echo "======================================"

if ! command -v python3 &>/dev/null; then
  echo "Python 3 not found. Install Python 3.12+."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "Creating .venv..."
  python3 -m venv .venv
fi

# shellcheck source=/dev/null
source .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.txt

if [ -f .env ]; then
  set -a
  # shellcheck source=/dev/null
  source .env
  set +a
fi

export DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://localhost/dbone}"
export CELERY_BROKER_URL="${CELERY_BROKER_URL:-redis://localhost:6379/0}"
export CELERY_RESULT_BACKEND="${CELERY_RESULT_BACKEND:-$CELERY_BROKER_URL}"

echo "Running Alembic migrations..."
alembic -c alembic.ini upgrade head

echo ""
echo "Setup complete."
echo "  API:    ./start_backend.sh"
echo "  Worker: ./start_celery.sh"
echo "  Beat:   ./start_celery_beat.sh"
echo ""
echo "DATABASE_URL=${DATABASE_URL}"
echo "CELERY_BROKER_URL=${CELERY_BROKER_URL}"

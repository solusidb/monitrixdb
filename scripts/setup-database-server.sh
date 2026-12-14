#!/usr/bin/env bash
# Run Alembic migrations on the control-plane host.
# Prerequisites: PostgreSQL reachable, control-plane/.env with DATABASE_URL,
# and a venv from scripts/install-requirements-server.sh (or equivalent).
#
# Usage (from repo root on the server):
#   bash scripts/setup-database-server.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="${REPO_ROOT}/control-plane"

if [ ! -d "$BACKEND_DIR" ]; then
  echo "Error: missing ${BACKEND_DIR}"
  exit 1
fi

if [ -f "${BACKEND_DIR}/.env" ]; then
  set -a
  # shellcheck source=/dev/null
  source "${BACKEND_DIR}/.env"
  set +a
fi

if [ -z "${DATABASE_URL:-}" ]; then
  echo "Error: DATABASE_URL is not set. Add it to ${BACKEND_DIR}/.env"
  echo "Example: DATABASE_URL=postgresql+psycopg://dbuser:CHANGE_ME@localhost/dbone"
  exit 1
fi

cd "$BACKEND_DIR"
if [ ! -f "venv/bin/activate" ]; then
  echo "Error: Python venv not found. Run: bash scripts/install-requirements-server.sh"
  exit 1
fi

# shellcheck source=/dev/null
source venv/bin/activate
echo "Running Alembic migrations..."
alembic upgrade head
echo "Database schema is up to date."
echo ""
echo "If the database/user do not exist yet, create them once (adjust names/password):"
echo "  sudo -u postgres psql -c \"CREATE USER dbuser WITH PASSWORD 'CHANGE_ME';\""
echo "  sudo -u postgres psql -c \"CREATE DATABASE dbone OWNER dbuser;\""
echo "  sudo -u postgres psql -c \"GRANT ALL PRIVILEGES ON DATABASE dbone TO dbuser;\""
echo "Then set DATABASE_URL in ${BACKEND_DIR}/.env and re-run this script."

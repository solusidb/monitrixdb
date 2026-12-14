#!/usr/bin/env bash
# Install MonitrixDB dependencies locally (Python venv + npm).
# Usage from repo root: ./scripts/install-requirements.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$REPO_ROOT/control-plane"
FRONTEND_DIR="$REPO_ROOT/frontend"

echo "=============================================="
echo "Install MonitrixDB requirements"
echo "=============================================="

echo ""
echo "[1/2] Backend (Python)"
echo "---"
cd "$BACKEND_DIR"

if [ ! -d "venv" ]; then
  echo "Creating venv..."
  python3 -m venv venv
fi
# shellcheck source=/dev/null
source venv/bin/activate
echo "Upgrading pip..."
pip install --upgrade pip -q
echo "Installing from requirements.txt..."
pip install -r requirements.txt
echo "Backend OK."

echo ""
echo "[2/2] Frontend (Node.js)"
echo "---"
cd "$FRONTEND_DIR"
if ! command -v node &>/dev/null; then
  echo "Node.js not found. Install LTS 18+ from https://nodejs.org/"
  exit 1
fi
echo "Running npm install..."
npm install
echo "Frontend OK."

echo ""
echo "Done. Example run commands:"
echo "  Backend:  cd control-plane && source venv/bin/activate && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000"
echo "  Frontend: cd frontend && npm run dev"

#!/usr/bin/env bash
# Install MonitrixDB dependencies on a deployed host (Python venv + frontend build).
#
# Usage (on the server, from repo root):
#   bash scripts/install-requirements-server.sh
#   # or with sudo if package installs are required:
#   sudo bash scripts/install-requirements-server.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="${REPO_ROOT}/control-plane"
FRONTEND_DIR="${REPO_ROOT}/frontend"

echo "=============================================="
echo "Install requirements: ${REPO_ROOT}"
echo "=============================================="

echo ""
echo "[1/2] Backend (Python)"
echo "---"
if [ ! -d "$BACKEND_DIR" ]; then
  echo "Error: missing ${BACKEND_DIR}. Deploy the repo first."
  exit 1
fi
cd "$BACKEND_DIR"

if ! command -v python3 &>/dev/null; then
  echo "Installing Python 3..."
  sudo apt-get update -qq
  sudo apt-get install -y python3 python3-pip python3-venv python3-dev
fi

VENV_OK=0
if [ ! -f "venv/bin/activate" ]; then
  echo "Ensuring python3-venv and python3-pip..."
  if sudo apt-get update -qq 2>/dev/null; then
    PY_DOT=$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:2])))' 2>/dev/null) || PY_DOT="3.12"
    if sudo apt-get install -y "python${PY_DOT}-venv" python3-pip python3-dev 2>/dev/null; then
      rm -rf venv
      python3 -m venv venv 2>/dev/null && VENV_OK=1
    fi
  fi
  if [ "$VENV_OK" -ne 1 ]; then
    echo "Apt packages unavailable or venv failed. Trying get-pip.py + virtualenv..."
    rm -rf venv
    export PATH="$HOME/.local/bin:$PATH"
    GET_PIP=""
    for f in "$SCRIPT_DIR/get-pip.py" "$REPO_ROOT/scripts/get-pip.py" /tmp/get-pip.py; do
      [ -f "$f" ] && GET_PIP="$f" && break
    done
    if [ -z "$GET_PIP" ]; then
      if curl -sS --connect-timeout 10 https://bootstrap.pypa.io/get-pip.py -o /tmp/get-pip.py 2>/dev/null; then
        GET_PIP="/tmp/get-pip.py"
      fi
    fi
    if [ -z "$GET_PIP" ] || [ ! -f "$GET_PIP" ]; then
      echo ""
      echo "  This host cannot reach the internet (curl timeout) and get-pip.py is missing."
      echo "  Options:"
      echo "  A) From a machine with internet: curl -sS https://bootstrap.pypa.io/get-pip.py -o get-pip.py"
      echo "     scp get-pip.py user@host:${REPO_ROOT}/scripts/"
      echo "     Then re-run: bash scripts/install-requirements-server.sh"
      echo "  B) Fix outbound HTTPS (443) from this host."
      echo "  C) Fix apt, then: sudo apt install python3-venv python3-pip"
      echo ""
      exit 1
    fi
    python3 "$GET_PIP" --user 2>/dev/null || sudo python3 "$GET_PIP"
    PIP_CMD="pip3"; command -v pip &>/dev/null && PIP_CMD="pip"
    $PIP_CMD install --user virtualenv 2>/dev/null || sudo $PIP_CMD install virtualenv
    VENV_BIN="virtualenv"; [ -x "$HOME/.local/bin/virtualenv" ] && VENV_BIN="$HOME/.local/bin/virtualenv"
    $VENV_BIN venv -p python3
  fi
fi
# shellcheck source=/dev/null
source venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt
if [ -f "alembic.ini" ] && [ -d "alembic" ]; then
  alembic upgrade head 2>/dev/null || echo "Warning: alembic skipped (set DATABASE_URL in .env first)"
fi
echo "Backend OK."

echo ""
echo "[2/2] Frontend (Node.js)"
echo "---"
if [ ! -d "$FRONTEND_DIR" ]; then
  echo "Error: missing ${FRONTEND_DIR}. Deploy the repo first."
  exit 1
fi
cd "$FRONTEND_DIR"

if ! command -v node &>/dev/null; then
  echo "Installing Node.js 18..."
  curl -fsSL https://deb.nodesource.com/setup_18.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi
npm install
npm run build
echo "Frontend OK."

echo ""
echo "Done. Example run commands:"
echo "  Backend:  cd ${BACKEND_DIR} && source venv/bin/activate && uvicorn app.main:app --host 0.0.0.0 --port 8000"
echo "  Frontend: cd ${FRONTEND_DIR} && npm run start"

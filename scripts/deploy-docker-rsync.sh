#!/usr/bin/env bash
# Sync ONLY Docker-deploy files to a VM (see docker/rsync-filter.txt).
#
# Usage (from repo root):
#   VM_HOST=1.2.3.4 VM_USER=ubuntu ./scripts/deploy-docker-rsync.sh
#   REMOTE_DIR=/op/dbone VM_HOST=... VM_USER=ubuntu ./scripts/deploy-docker-rsync.sh
#
# Default remote path: ~/dbOne (no sudo).

set -euo pipefail

VM_USER="${VM_USER:-ubuntu}"
VM_HOST="${VM_HOST:?Set VM_HOST to the target IP or hostname}"
REMOTE_DIR="${REMOTE_DIR:-\$HOME/dbOne}"
SSH_KEY="${SSH_KEY:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
FILTER_FILE="${REPO_ROOT}/docker/rsync-filter.txt"

if [[ ! -f "$FILTER_FILE" ]]; then
  echo "ERROR: missing filter file: $FILTER_FILE" >&2
  exit 1
fi

SSH_OPTS=(-o StrictHostKeyChecking=accept-new)
RSYNC_SSH="ssh -o StrictHostKeyChecking=accept-new"
if [[ -n "$SSH_KEY" && -f "$SSH_KEY" ]]; then
  SSH_OPTS+=(-i "$SSH_KEY")
  RSYNC_SSH="ssh -i ${SSH_KEY} -o StrictHostKeyChecking=accept-new"
fi

TARGET="${VM_USER}@${VM_HOST}"

REMOTE_RESOLVED="$(ssh "${SSH_OPTS[@]}" "$TARGET" "echo ${REMOTE_DIR}")"
echo "==> Remote directory: ${REMOTE_RESOLVED}"
echo "==> Using filter: docker/rsync-filter.txt (Docker stack only)"

needs_sudo=0
if [[ "${REMOTE_RESOLVED}" == /opt/* || "${REMOTE_RESOLVED}" == /op/* || "${REMOTE_RESOLVED}" == /var/* || "${REMOTE_RESOLVED}" == /usr/* ]]; then
  needs_sudo=1
fi

# If dir already exists and is writable, skip sudo entirely
if ssh "${SSH_OPTS[@]}" "$TARGET" "test -d '${REMOTE_RESOLVED}' && test -w '${REMOTE_RESOLVED}'"; then
  needs_sudo=0
  echo "==> Remote dir exists and is writable — no sudo"
fi

echo "==> Ensuring directory exists on ${TARGET}"
if [[ "$needs_sudo" -eq 1 ]]; then
  if ! ssh -t "${SSH_OPTS[@]}" "$TARGET" \
    "sudo mkdir -p '${REMOTE_RESOLVED}' && sudo chown -R \$(id -un):\$(id -gn) '${REMOTE_RESOLVED}'"; then
    echo
    echo "ERROR: sudo failed. Create/chown the dir once on the VM, then re-run:"
    echo "  sudo mkdir -p ${REMOTE_RESOLVED} && sudo chown -R \$USER: ${REMOTE_RESOLVED}"
    exit 1
  fi
else
  ssh "${SSH_OPTS[@]}" "$TARGET" "mkdir -p '${REMOTE_RESOLVED}'"
fi

echo "==> rsync (filtered) ${REPO_ROOT}/ → ${TARGET}:${REMOTE_RESOLVED}/"
# Dry-run summary first? skip — user wants real sync
rsync -avz --progress \
  -e "$RSYNC_SSH" \
  --filter="merge ${FILTER_FILE}" \
  "${REPO_ROOT}/" "${TARGET}:${REMOTE_RESOLVED}/"

echo
echo "Synced (included): docker-compose, docker/, control-plane/, frontend/,"
echo "  config-ansible/, monitoring/, deploy scripts"
echo "Skipped: docs, lab_*, venv, node_modules, .next, .env secrets, pkgs, logs"
echo
echo "Next on the VM:"
echo "  ssh ${TARGET}"
echo "  cd ${REMOTE_RESOLVED}"
echo "  cp -n .env.docker.example .env.docker && nano .env.docker"
echo "  docker compose --env-file .env.docker up -d --build"

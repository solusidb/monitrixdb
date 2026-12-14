#!/bin/bash

# Script to install Prometheus and Vault server using Ansible
# 
# Usage:
#   # Install di localhost
#   ./scripts/install_prometheus_vault.sh
#
#   # Install di server dari inventory
#   ./scripts/install_prometheus_vault.sh -i inventory.yml --limit backend
#
#   # Install hanya Prometheus
#   ./scripts/install_prometheus_vault.sh --prometheus-only -i inventory.yml --limit monitoring
#
#   # Install hanya Vault
#   ./scripts/install_prometheus_vault.sh --vault-only -i inventory.yml --limit vault

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ANSIBLE_PLAYBOOK_DIR="$PROJECT_ROOT/config-ansible/playbooks"

log_info() {
    echo -e "\033[0;32m[INFO]\033[0m $1"
}

log_error() {
    echo -e "\033[0;31m[ERROR]\033[0m $1"
}

# Parse arguments
PROMETHEUS_ONLY=false
VAULT_ONLY=false
INVENTORY=""
LIMIT=""
EXTRA_ARGS=()

while [[ $# -gt 0 ]]; do
    case $1 in
        --prometheus-only)
            PROMETHEUS_ONLY=true
            shift
            ;;
        --vault-only)
            VAULT_ONLY=true
            shift
            ;;
        -i|--inventory)
            INVENTORY="$2"
            shift 2
            ;;
        --limit)
            LIMIT="$2"
            shift 2
            ;;
        *)
            EXTRA_ARGS+=("$1")
            shift
            ;;
    esac
done

# Determine playbook
if [ "$PROMETHEUS_ONLY" = true ]; then
    PLAYBOOK="install_prometheus.yml"
    log_info "Installing Prometheus Server only..."
elif [ "$VAULT_ONLY" = true ]; then
    PLAYBOOK="install_vault.yml"
    log_info "Installing Vault Server only..."
else
    PLAYBOOK="install_prometheus_vault.yml"
    log_info "Installing Prometheus and Vault Server..."
fi

# Check if ansible is installed
if ! command -v ansible-playbook &> /dev/null; then
    log_error "ansible-playbook is not installed. Please install Ansible first."
    exit 1
fi

# Check if playbook exists
if [ ! -f "$ANSIBLE_PLAYBOOK_DIR/$PLAYBOOK" ]; then
    log_error "Playbook not found: $ANSIBLE_PLAYBOOK_DIR/$PLAYBOOK"
    exit 1
fi

# Determine inventory
if [ -z "$INVENTORY" ]; then
    # Default to localhost
    INVENTORY="localhost,"
    CONNECTION="-c local"
    log_info "Using localhost (no inventory specified)"
else
    CONNECTION=""
    log_info "Using inventory: $INVENTORY"
fi

# Build ansible-playbook command
cd "$PROJECT_ROOT"

ANSIBLE_CMD="ansible-playbook -i \"$INVENTORY\" $CONNECTION \"$ANSIBLE_PLAYBOOK_DIR/$PLAYBOOK\" --become"

if [ -n "$LIMIT" ]; then
    ANSIBLE_CMD="$ANSIBLE_CMD --limit \"$LIMIT\""
fi

if [ ${#EXTRA_ARGS[@]} -gt 0 ]; then
    ANSIBLE_CMD="$ANSIBLE_CMD ${EXTRA_ARGS[*]}"
fi

# Run Ansible playbook
log_info "Running Ansible playbook: $PLAYBOOK"
eval $ANSIBLE_CMD

if [ $? -eq 0 ]; then
    log_info "✅ Installation completed successfully!"
    echo ""
    echo "Next steps:"
    if [ "$VAULT_ONLY" = false ]; then
        echo "  - Check Prometheus: systemctl status prometheus"
        echo "  - Access Prometheus UI: http://<server-ip>:9090"
    fi
    if [ "$PROMETHEUS_ONLY" = false ]; then
        echo "  - Check Vault: systemctl status vault"
        echo "  - Initialize Vault: vault operator init"
        echo "  - Access Vault UI: http://<server-ip>:8200/ui"
    fi
else
    log_error "❌ Installation failed. Please check the errors above."
    exit 1
fi

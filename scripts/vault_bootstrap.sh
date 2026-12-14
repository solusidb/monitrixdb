#!/usr/bin/env bash
set -euo pipefail

# Defaults for local dev Vault from docker-compose.vault.yml
export VAULT_ADDR=${VAULT_ADDR:-http://127.0.0.1:8200}
export VAULT_TOKEN=${VAULT_TOKEN:-root}

echo "Using VAULT_ADDR=$VAULT_ADDR"

# Enable kv v2 at path kv/ if not exists
if ! vault secrets list | grep -q "^kv/"; then
  vault secrets enable -path=kv -version=2 kv
fi

# Enable approle auth
if ! vault auth list | grep -q "approle/"; then
  vault auth enable approle
fi

# Create policy with read/write to kv/infras/*
vault policy write dbaone-infras - <<'HCL'
path "kv/data/infras/*" {
  capabilities = ["read", "list"]
}
path "kv/metadata/infras/*" {
  capabilities = ["read", "list"]
}
path "kv/data/infras/*" {
  capabilities = ["create", "update", "read", "delete", "list"]
}
HCL

# Create role bound to that policy
vault write auth/approle/role/dbaone-role \
  token_policies="dbaone-infras" \
  token_ttl=4h token_max_ttl=24h

# Output ROLE_ID and SECRET_ID
ROLE_ID=$(vault read -field=role_id auth/approle/role/dbaone-role/role-id)
SECRET_ID=$(vault write -f -field=secret_id auth/approle/role/dbaone-role/secret-id)

echo ""
echo "Export these in the backend shell before starting FastAPI:"
echo "export VAULT_ADDR=$VAULT_ADDR"
echo "export VAULT_ROLE_ID=$ROLE_ID"
echo "export VAULT_SECRET_ID=$SECRET_ID"
echo "(Optional) export VAULT_NAMESPACE=...  # if using namespaced Vault"

































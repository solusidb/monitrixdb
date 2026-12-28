#!/usr/bin/env bash
# Generate .env.docker with random secrets and free host ports.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMPLATE="$ROOT/.env.docker.example"
OUT="$ROOT/.env.docker"
FORCE=0
DOMAIN=""
START=""

usage() {
  cat <<'EOF'
Usage: ./scripts/setup.sh [options]

  --domain HOST   Serve MonitrixDB over HTTPS on HOST via Caddy
  --output FILE   Write the env file to FILE (default: .env.docker)
  --force         Overwrite an existing env file
  --start         Start the stack after setup (builds from source)
  --start-ghcr    Start the stack using prebuilt GHCR images
  -h, --help      Show this help
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN="${2:?--domain needs a value}"; shift 2 ;;
    --output) OUT="${2:?--output needs a value}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    --start) START=build; shift ;;
    --start-ghcr) START=ghcr; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ -n "$DOMAIN" ] && ! printf '%s' "$DOMAIN" | grep -Eq '^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$'; then
  echo "Invalid domain: $DOMAIN (use a bare hostname such as db.example.com)" >&2
  exit 2
fi

if [ -e "$OUT" ] && [ "$FORCE" -ne 1 ]; then
  echo "$OUT already exists. Keeping it. Use --force to regenerate (new DB passwords will not match an existing Postgres volume)." >&2
  exit 1
fi

secret() {
  # Alphanumeric only, so values are safe inside URLs and env files.
  local len="${1:-40}"
  LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "$len" || true
}

LISTENERS=""
if command -v ss >/dev/null 2>&1; then
  LISTENERS="$(ss -ltnH 2>/dev/null | awk '{print $4}' | sed 's/.*://' || true)"
elif command -v lsof >/dev/null 2>&1; then
  LISTENERS="$(lsof -nP -iTCP -sTCP:LISTEN 2>/dev/null | awk 'NR>1 {print $9}' | sed 's/.*://' || true)"
fi
if command -v docker >/dev/null 2>&1; then
  LISTENERS="$LISTENERS
$(docker ps --format '{{.Ports}}' 2>/dev/null | grep -Eo ':[0-9]+->' | tr -dc '0-9\n' || true)"
fi

port_in_use() {
  local port="$1"
  if printf '%s\n' "$LISTENERS" | grep -qx "$port"; then return 0; fi
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then return 0; fi
  return 1
}

CHOSEN=" "
pick_port() {
  local port="$1"
  while port_in_use "$port" || case "$CHOSEN" in *" $port "*) true ;; *) false ;; esac; do
    if [ "$port" -lt 1024 ]; then port=$((port + 8000)); else port=$((port + 1)); fi
  done
  CHOSEN="$CHOSEN$port "
  PICKED="$port"
}

umask 077
TMP="$(mktemp "${OUT}.XXXXXX")"
trap 'rm -f "$TMP"' EXIT
cp "$TEMPLATE" "$TMP"
chmod 600 "$TMP"

set_var() {
  local key="$1" value="$2"
  if grep -q "^${key}=" "$TMP"; then
    awk -v k="$key" -v v="$value" 'index($0, k "=") == 1 { print k "=" v; next } { print }' "$TMP" > "$TMP.new"
    cat "$TMP.new" > "$TMP"
    rm -f "$TMP.new"
  else
    printf '%s=%s\n' "$key" "$value" >> "$TMP"
  fi
}

for key in POSTGRES_SUPER_PASSWORD DB_PASSWORD SECRET_KEY JWT_SECRET VAULT_DEV_TOKEN LICENSE_SIGNING_SECRET; do
  set_var "$key" "$(secret 48)"
done
ADMIN_PASSWORD="$(secret 20)"
set_var DEFAULT_PASSWORD "$ADMIN_PASSWORD"

REMAPPED=""
for entry in FRONTEND_HOST_PORT:3000 API_HOST_PORT:8000 PROMETHEUS_HOST_PORT:9090 VAULT_HOST_PORT:8200 \
             POSTGRES_HOST_PORT:5432 REDIS_HOST_PORT:6379 HTTP_HOST_PORT:80 HTTPS_HOST_PORT:443; do
  key="${entry%%:*}"
  want="${entry#*:}"
  pick_port "$want"
  set_var "$key" "$PICKED"
  eval "$key=$PICKED"
  if [ "$PICKED" != "$want" ]; then REMAPPED="$REMAPPED  $key: $want -> $PICKED
"; fi
done

if [ -n "$DOMAIN" ]; then
  UI_URL="https://$DOMAIN"
  API_URL="https://$DOMAIN"
  set_var CADDY_SITE "$DOMAIN"
  if [ "$HTTP_HOST_PORT" != 80 ] || [ "$HTTPS_HOST_PORT" != 443 ]; then
    echo "Warning: ports 80/443 are busy. HTTPS certificates need them forwarded to $HTTP_HOST_PORT/$HTTPS_HOST_PORT." >&2
  fi
else
  UI_URL="http://localhost:$FRONTEND_HOST_PORT"
  API_URL="http://localhost:$API_HOST_PORT"
fi
set_var FRONTEND_PUBLIC_URL "$UI_URL"
set_var BACKEND_PUBLIC_URL "$API_URL"
set_var GOOGLE_REDIRECT_URI "$API_URL/auth/google/callback"

mv "$TMP" "$OUT"
trap - EXIT
mkdir -p "$ROOT/docker/ssh"

echo "Created $OUT"
if [ -n "$REMAPPED" ]; then
  printf 'Remapped busy ports:\n%s' "$REMAPPED"
fi
cat <<EOF

UI:        $UI_URL
API:       $API_URL/health
Username:  admin
Password:  $ADMIN_PASSWORD
You will be asked to choose a new password on first login.

EOF

COMPOSE=(docker compose --env-file "$OUT" -f "$ROOT/docker-compose.yml")
case "$START" in
  build) "${COMPOSE[@]}" up -d --build ;;
  ghcr) "${COMPOSE[@]}" -f "$ROOT/docker-compose.ghcr.yml" up -d ;;
  *)
    echo "Start from source:  docker compose --env-file $OUT up -d --build"
    echo "Use prebuilt images: docker compose --env-file $OUT -f docker-compose.yml -f docker-compose.ghcr.yml up -d"
    ;;
esac

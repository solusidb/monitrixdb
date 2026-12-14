#!/bin/bash
# Create control-plane app role/db using DB_PASSWORD from compose env.
set -euo pipefail

: "${DB_PASSWORD:?DB_PASSWORD must be set for postgres init}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v pass="$DB_PASSWORD" <<'EOSQL'
SELECT format('CREATE USER user_dbaone WITH PASSWORD %L', :'pass') \gexec
CREATE DATABASE dbone OWNER user_dbaone;
GRANT ALL PRIVILEGES ON DATABASE dbone TO user_dbaone;
EOSQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname dbone <<'EOSQL'
GRANT ALL ON SCHEMA public TO user_dbaone;
ALTER SCHEMA public OWNER TO user_dbaone;
EOSQL

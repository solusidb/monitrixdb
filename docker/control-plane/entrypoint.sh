#!/bin/sh
set -e

role="${1:-api}"

echo "[entrypoint] waiting for postgres..."
python - <<'PY'
import os, time, sys
import psycopg
url = os.environ.get("DATABASE_URL", "")
# psycopg wants postgresql:// not postgresql+psycopg://
dsn = url.replace("postgresql+psycopg://", "postgresql://").replace("postgresql+psycopg2://", "postgresql://")
for i in range(60):
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        print("postgres ready")
        sys.exit(0)
    except Exception as e:
        print(f"  retry {i+1}/60: {e}")
        time.sleep(2)
print("postgres not ready", file=sys.stderr)
sys.exit(1)
PY

if [ "$role" = "api" ]; then
  echo "[entrypoint] bootstrap / migrate database..."
  cd /opt/dbOne/control-plane
  python - <<'PY'
import os
import psycopg
from alembic import command
from alembic.config import Config

url = os.environ.get("DATABASE_URL", "")
dsn = url.replace("postgresql+psycopg://", "postgresql://").replace("postgresql+psycopg2://", "postgresql://")

with psycopg.connect(dsn) as conn:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS alembic_version (
          version_num VARCHAR(128) NOT NULL PRIMARY KEY
        )
        """
    )
    conn.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.clusters')")
        has_clusters = cur.fetchone()[0] is not None
    conn.commit()

cfg = Config("alembic.ini")
cfg.set_main_option("sqlalchemy.url", url)

from app.database import Base, engine
from app import models  # noqa: F401
from app.services.app_users import ensure_rbac_columns

if not has_clusters:
    # Fresh Postgres: alembic chain has UUID/VARCHAR mismatches on greenfield.
    # Match local lab bootstrap (create_all) then stamp head.
    print("[entrypoint] fresh DB — create_all + alembic stamp head")
    Base.metadata.create_all(bind=engine)
    command.stamp(cfg, "head")
else:
    print("[entrypoint] existing DB — alembic upgrade head")
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:
        print(f"[entrypoint] alembic upgrade warning: {exc}")
        Base.metadata.create_all(bind=engine)

ensure_rbac_columns(engine)
print("[entrypoint] database ready")
PY
  echo "[entrypoint] starting uvicorn..."
  exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers "${UVICORN_WORKERS:-2}"
fi

if [ "$role" = "worker" ]; then
  echo "[entrypoint] starting celery worker..."
  cd /opt/dbOne/control-plane
  # Autoscale process pool: CELERY_AUTOSCALE=max,min (e.g. 10,2).
  # Grows under load, shrinks when idle; keeps at least `min` processes.
  # If unset, falls back to fixed --concurrency.
  if [ -n "${CELERY_AUTOSCALE:-}" ]; then
    echo "[entrypoint] celery autoscale=${CELERY_AUTOSCALE}"
    exec celery -A app.celery_app worker \
      --loglevel="${CELERY_LOGLEVEL:-info}" \
      --autoscale="${CELERY_AUTOSCALE}"
  fi
  exec celery -A app.celery_app worker \
    --loglevel="${CELERY_LOGLEVEL:-info}" \
    --concurrency="${CELERY_CONCURRENCY:-2}"
fi

if [ "$role" = "beat" ]; then
  echo "[entrypoint] starting celery beat..."
  cd /opt/dbOne/control-plane
  exec celery -A app.celery_app beat --loglevel="${CELERY_LOGLEVEL:-info}"
fi

echo "unknown role: $role (use api|worker|beat)" >&2
exit 1

"""
Central config: semua URL/IP layanan diambil dari environment (.env).
Jangan hardcode IP; set di .env (atau .env.example sebagai template).
"""
import os


def _env(key: str, default: str = "") -> str:
    return (os.getenv(key) or default).strip()


# --- Backend (control-plane) ---
# URL tempat API control-plane berjalan (untuk CORS, redirect, callback, dll)
BACKEND_URL = _env("BACKEND_URL") or "http://localhost:8000"

# IP server backend (untuk MySQL monitoring/management grants; bisa sama dengan host dari BACKEND_URL)
BACKEND_SERVER_IP = _env("BACKEND_SERVER_IP")
BACKEND_PUBLIC_IP = _env("BACKEND_PUBLIC_IP")


# --- Frontend ---
# URL aplikasi frontend (untuk CORS, redirect setelah login, dll)
FRONTEND_URL = _env("FRONTEND_URL") or "http://localhost:3000"


# --- Celery (broker/backend = Redis) ---
# Redis URL untuk Celery broker dan result backend. Set jika Redis di host lain.
def _celery_url(key: str, default: str) -> str:
    v = _env(key)
    # Reject values that look like a wrong env line (e.g. VAULT_URL=http://...)
    if not v or "=" in v.split("://")[0]:
        return default
    # Celery backend/broker must be a URL (redis://, amqp://, rpc://, etc.)
    if "://" not in v:
        return default
    return v

CELERY_BROKER_URL = _celery_url("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = _celery_url("CELERY_RESULT_BACKEND", CELERY_BROKER_URL)


# --- Vault ---
# URL HashiCorp Vault. Set jika Vault di host lain.
VAULT_URL = _env("VAULT_URL") or "http://localhost:8200"
VAULT_ROLE_ID = _env("VAULT_ROLE_ID")
VAULT_SECRET_ID = _env("VAULT_SECRET_ID")
VAULT_TOKEN = _env("VAULT_TOKEN")


# --- Prometheus ---
# URL Prometheus (untuk query metrics, health score, alert). Set jika Prometheus di host lain.
PROMETHEUS_URL = _env("PROMETHEUS_URL") or "http://localhost:9090"


# --- Database (control-plane metadata) ---
DATABASE_URL = _env("DATABASE_URL") or ""

# --- Multi-tenant (default off; Settings UI can override via app_settings) ---
# When true and no DB override: isolate clusters/users by organization.
MULTI_TENANT_ENABLED = (_env("MULTI_TENANT_ENABLED") or "false").lower() in ("1", "true", "yes", "on")


def get_prometheus_url() -> str:
    return PROMETHEUS_URL


def get_backend_server_ips() -> list:
    """IP backend untuk MySQL grants (dari env); bisa ditambah via payload saat provision."""
    ips = []
    if BACKEND_SERVER_IP:
        ips.append(BACKEND_SERVER_IP)
    if BACKEND_PUBLIC_IP and BACKEND_PUBLIC_IP not in ips:
        ips.append(BACKEND_PUBLIC_IP)
    return ips

<p align="center">
  <img src="frontend/public/logo.png" alt="MonitrixDB" width="420" />
</p>

<p align="center">
  <a href="https://github.com/solusidb/monitrixdb/actions/workflows/ci.yml">
    <img src="https://github.com/solusidb/monitrixdb/actions/workflows/ci.yml/badge.svg" alt="CI" />
  </a>
</p>

# MonitrixDB

**MonitrixDB** is a source-available, self-hosted DBaaS/MSP control plane for provisioning and operating multi-engine database fleets with Ansible.  
It is a **SolusiDB** project: free to use and modify for non-commercial purposes, with attribution required (see [License](#license)).

It manages database fleets on your own VMs (on‑prem or cloud) through a web UI, REST API, Celery workers, and Ansible automation.

| Component | Role |
|-----------|------|
| **MonitrixDB UI** | Operator console — clusters, monitoring, day‑2 operations |
| **Control-plane API** | FastAPI — auth, jobs, provisioning, health |
| **Celery workers** | Async provision / backup / repair / node actions |
| **Ansible roles** | Engine install, HA, exporters, cleanup |

---

## Table of contents

1. [Screenshots](#screenshots)
2. [Quick start (Docker)](#quick-start-docker)
3. [Supported engines](#supported-engines)
4. [Architecture](#architecture)
5. [Technology stack](#technology-stack)
6. [Repository layout](#repository-layout)
7. [Installation — Docker (full)](#installation--docker-full)
8. [Installation — local development](#installation--local-development)
9. [First login & provisioning](#first-login--provisioning)
10. [Configuration reference](#configuration-reference)
11. [Day‑2 operations](#day-2-operations)
12. [Troubleshooting](#troubleshooting)
13. [Security notes](#security-notes)
14. [Why this repository is public](#why-this-repository-is-public)
15. [License](#license)

---

## Screenshots

<p align="center">
  <img src="assets/screenshots/dashboard.png" alt="MonitrixDB Executive Dashboard" width="900" />
</p>
<p align="center"><em>Executive operations dashboard — fleet health score, active clusters, and recent automation jobs.</em></p>

<p align="center">
  <img src="assets/screenshots/clusters.png" alt="MonitrixDB Multi-Engine Cluster Fleet" width="900" />
</p>
<p align="center"><em>Multi-engine database fleet overview — PostgreSQL, MySQL/MariaDB, MongoDB, Redis, ClickHouse, SQL Server, and Elasticsearch.</em></p>

<p align="center">
  <img src="assets/screenshots/create-cluster.png" alt="MonitrixDB Create Cluster Wizard" width="900" />
</p>
<p align="center"><em>Guided cluster provisioning wizard with built-in SSH Preflight Check (sudo, Python 3, systemd, CPU/RAM/disk).</em></p>

---

## Quick start (Docker)

Run the control plane on your laptop or a VM in about five minutes.

**Requirements:** Docker Engine + Compose plugin (Docker Desktop is fine).

```bash
git clone https://github.com/solusidb/monitrixdb.git
cd monitrixdb

# Generates .env.docker with random secrets and free host ports
./scripts/setup.sh

# Run prebuilt images (amd64 / arm64)
docker compose --env-file .env.docker -f docker-compose.yml -f docker-compose.ghcr.yml up -d

# Or build from source
docker compose --env-file .env.docker up -d --build
```

`./scripts/setup.sh --start-ghcr` (or `--start`) runs setup and starts the stack in one step. Use `--domain db.example.com` for a public HTTPS deployment. Pin a release with `MONITRIXDB_VERSION=v0.2.1` in `.env.docker`.

Wait until containers are healthy, then open the UI URL printed by the setup script:

```bash
docker compose --env-file .env.docker ps
curl -s http://127.0.0.1:8000/health   # → {"status":"ok"}
```

| What | URL / value |
|------|-------------|
| UI | http://localhost:3000 |
| API health | http://localhost:8000/health |
| Login | `admin` and the `DEFAULT_PASSWORD` generated in `.env.docker`. You must set a new password on first login. |

SSH keys are **not** required just to open the UI. You can generate one from the **Create Cluster** wizard when you provision remote database hosts (see [First login & provisioning](#first-login--provisioning)).

Stop / wipe local demo data:

```bash
docker compose --env-file .env.docker down        # keep volumes
docker compose --env-file .env.docker down -v     # also delete DB volumes
```

---

## Supported engines

| Family | Topologies |
|--------|------------|
| **PostgreSQL** | Standalone, HA (Patroni + etcd), master‑master (pgedge), TimescaleDB |
| **MySQL / MariaDB / Percona** | Galera, primary‑replica, Orchestrator + ProxySQL |
| **MongoDB** | Replica set, sharded cluster (CSRS + shard RS + mongos) |
| **Redis / Valkey** | Cluster, Sentinel, replica |
| **ClickHouse** | Standalone / multi‑node |
| **Microsoft SQL Server** | Linux standalone |
| **Elasticsearch** | Single or multi‑node |

Cloud-managed import (RDS / Aurora / Cloud SQL style endpoints) is supported for monitoring-oriented workflows where applicable.

---

## Architecture

<p align="center">
  <img src="assets/architecture.png" alt="MonitrixDB architecture" width="900" />
</p>

**Provision flow**

1. UI/API creates a cluster + job (`provision_*`)
2. Celery resolves SSH and Ansible variables
3. Ansible installs/configures the engine and exporters
4. Endpoints are stored; Prometheus service discovery is refreshed
5. Cluster status becomes `ready` (or `failed` with job error)

---

## Technology stack

| Layer | Technologies |
|-------|----------------|
| UI | Next.js, React, TanStack Query, Tailwind |
| API | FastAPI (Python 3.12), SQLAlchemy, Alembic |
| Jobs | Celery + Redis |
| Metadata DB | PostgreSQL |
| Automation | Ansible |
| Secrets | HashiCorp Vault |
| Identity | JWT (+ optional Google SSO / Keycloak) |
| Metrics | Prometheus, Grafana, Alertmanager |
| Edge | Caddy (TLS reverse proxy) |
| Packaging | Docker Compose |

---

## Repository layout

```
├── control-plane/          # FastAPI + Celery + Alembic
├── frontend/               # Operator UI (Next.js)
├── config-ansible/         # Ansible roles (engines, exporters, cleanup)
├── monitoring/             # Prometheus rules + Grafana dashboards
├── docker/                 # Dockerfiles, Caddy, Postgres init
├── security/               # Vault policies, Keycloak samples
├── scripts/                # Deploy / install / setup helpers
├── docker-compose.yml      # All-in-one platform stack
└── .env.docker.example     # Env template (./scripts/setup.sh → .env.docker)
```

Included under `scripts/`:

- `deploy-docker-rsync.sh` — sync + deploy Compose stack to a VM
- `install-requirements.sh` / `install-requirements-server.sh`
- `setup-database-server.sh` — Alembic migrations
- `vault_bootstrap.sh` / `install_prometheus_vault.sh`

---

## Installation — Docker (full)

Use this when deploying to a VM with DNS/TLS, or when you need provisioning over SSH.

### Prerequisites

- Linux VM or Docker Desktop
- Docker Engine + Compose plugin
- Optional: DNS A/AAAA record for TLS via Caddy
- Optional: SMTP for login notifications
- SSH private key Celery will use to reach DB hosts (only when provisioning)

### Steps

1. Clone and create env:

```bash
git clone https://github.com/solusidb/monitrixdb.git
cd monitrixdb
./scripts/setup.sh --domain your.domain   # omit --domain for localhost
```

2. Review `.env.docker`:

- Set `BACKEND_SERVER_IP` to the IP that managed DB hosts should call back to
- Set `CADDY_ACME_EMAIL` for Let's Encrypt notices on a public host
- If you copy `.env.docker.example` by hand instead, replace every `changeme` / `change-me-*` secret and set `CADDY_SITE`, `FRONTEND_PUBLIC_URL`, and `BACKEND_PUBLIC_URL`

3. (Optional) Mount an existing SSH key for provisioning, or generate one later in the UI:

```bash
mkdir -p docker/ssh
cp ~/.ssh/id_ed25519 docker/ssh/id_ed25519
chmod 600 docker/ssh/id_ed25519
```

4. Start the stack:

```bash
docker compose --env-file .env.docker up -d --build
docker compose --env-file .env.docker ps
curl -s http://127.0.0.1:8000/health
```

5. Open the UI at http://localhost:3000 (or your public URL) and sign in.

### Services

| Service | Host port (default) | Purpose |
|---------|---------------------|---------|
| `frontend` | 3000 | MonitrixDB UI |
| `api` | 8000 | Control-plane API |
| `celery-worker` / `celery-beat` | — | Background jobs |
| `postgres` | 127.0.0.1:5432 | Metadata database |
| `redis` | 127.0.0.1:6379 | Celery broker |
| `prometheus` | 127.0.0.1:9090 | Metrics |
| `vault` | 127.0.0.1:8200 | Secrets (dev mode in Compose) |
| `caddy` | 80 / 443 | Reverse proxy (TLS when `CADDY_SITE` is a real domain) |

The setup script remaps busy ports automatically. To change them later, override `FRONTEND_HOST_PORT`, `API_HOST_PORT`, `POSTGRES_HOST_PORT`, etc. in `.env.docker`.

### Update

```bash
git pull
docker compose --env-file .env.docker up -d --build

# Prebuilt images
docker compose --env-file .env.docker -f docker-compose.yml -f docker-compose.ghcr.yml pull
docker compose --env-file .env.docker -f docker-compose.yml -f docker-compose.ghcr.yml up -d
```

Or from a laptop: `VM_HOST=… VM_USER=… ./scripts/deploy-docker-rsync.sh`

---

## Installation — local development

### Prerequisites

- Python 3.12+, Node.js 20+, Redis, PostgreSQL 14+
- Optional: Vault, Prometheus

### Control plane

```bash
cd control-plane
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env   # set DATABASE_URL, Redis, JWT_SECRET, …

createdb dbone         # or match your DATABASE_URL
alembic upgrade head

uvicorn app.main:app --host 0.0.0.0 --port 8000
# other terminal:
celery -A app.celery_app.celery_app worker -l info
```

### Frontend

```bash
cd frontend
npm ci
# .env.local → BACKEND_URL=http://127.0.0.1:8000
npm run dev            # http://127.0.0.1:3000
```

---

## First login & provisioning

1. Open http://localhost:3000 (or your public URL).
2. Sign in with `DEFAULT_USERNAME` / `DEFAULT_PASSWORD` from `.env.docker`, then choose a new password when prompted.
3. Explore the UI — no SSH key needed for this step.
4. Before provisioning remote DBs: in the SSH step, select a key from `docker/ssh/` or click **Generate key**, then add its public key to `~/.ssh/authorized_keys` on each target host. Generated keys are stored in the `ssh_keys` Docker volume.
5. Use **Create Cluster**: technology → version → SSH (use **Run Preflight Check** to verify SSH, passwordless `sudo`, `python3`, `systemd`, and host CPU/RAM/disk — or call `POST /clusters/ssh-preflight`) → nodes (each node shows its own preflight result) → review.
6. Watch the job; on success open the cluster for monitoring and day‑2 actions.

| Topology | Typical nodes |
|----------|----------------|
| PostgreSQL standalone | 1 |
| PostgreSQL Patroni HA | 2+ (+ etcd) |
| MySQL Galera | 3+ |
| MongoDB shard | 3+ |
| Elasticsearch HA | 2+ |

---

## Configuration reference

| Variable | Purpose |
|----------|---------|
| `DATABASE_URL` | Metadata Postgres URL |
| `CELERY_BROKER_URL` | Redis for Celery |
| `JWT_SECRET` / `SECRET_KEY` | Auth / sessions |
| `DEFAULT_USERNAME` / `DEFAULT_PASSWORD` | Bootstrap operator login |
| `FORCE_PASSWORD_CHANGE` | Require replacing the bootstrap password on first login (default `true`) |
| `CADDY_SITE` / `CADDY_ACME_EMAIL` | Public domain and ACME contact for Caddy |
| `OPENROUTER_API_KEY` / `OPENROUTER_MODEL` | Optional AI recommendations |
| `BACKUP_ENCRYPTION_PASSPHRASE` | Optional at-rest backup encryption |
| `MONITRIXDB_VERSION` | Prebuilt image tag used by `docker-compose.ghcr.yml` |
| `VAULT_ADDR` / `VAULT_*` | Secrets backend |
| `BACKEND_SERVER_IP` | IP DB hosts use for grants / callbacks |
| `FRONTEND_PUBLIC_URL` | Public UI URL (SSO, emails) |
| `SMTP_*`, `LOGIN_NOTIFY_ENABLED`, `LOGIN_NOTIFY_TO` | Optional login notification email |

Generate `.env.docker` with `./scripts/setup.sh` (or `control-plane/.env.example` → `.env`).  
Never commit real env files or SSH private keys.

---

## Day‑2 operations

Engine-dependent actions from the cluster UI:

- Start / stop / restart nodes
- Add replica or Galera node
- Backup & restore
- Repair (re-apply Ansible)
- Query / SQL / Mongo / Elasticsearch health panels
- Alerts, SSL, users, tuning

```bash
docker compose --env-file .env.docker logs -f api celery-worker
docker compose --env-file .env.docker restart api
```

---

## Troubleshooting

| Symptom | What to try |
|---------|-------------|
| `bind: address already in use` on 5432/6379/3000/8000 | Change `*_HOST_PORT` in `.env.docker`, or stop the conflicting local service |
| API never becomes ready / password auth failed | Wipe volumes once after changing `DB_PASSWORD`: `docker compose --env-file .env.docker down -v` then `up -d --build` |
| UI loads but login fails | Confirm you edited `.env.docker` and rebuilt/restarted; check `docker compose logs api` |
| `/health` not ok | `docker compose --env-file .env.docker logs -f api postgres redis` |
| Provision jobs fail on SSH | Select or generate a key in the SSH step and ensure its public key is on the target hosts. Mounted keys need mode `600`. |
| Want a clean reinstall | `docker compose --env-file .env.docker down -v && docker compose --env-file .env.docker up -d --build` |

---

## Security notes

- Replace every `changeme` / `change-me-*` placeholder before sharing a deployment.
- Prefer Vault for database passwords in production (`ALLOW_LABEL_DB_PASSWORDS` stays off).
- Give Celery SSH keys least privilege; keep them under `docker/ssh` (gitignored).
- Compose Vault runs in **dev mode** and must not be used as-is in production.
- Postgres, Redis, Vault, and Prometheus publish on **127.0.0.1** by default — only Caddy/UI/API need public exposure.
- Do not commit real `.env` / `.env.docker` files or private keys.
- See [`SECURITY.md`](SECURITY.md) for how to report vulnerabilities.

---

## Why this repository is public

MonitrixDB is published so operators can **evaluate** a self-hosted DBaaS/MSP control plane openly, learn from the implementation, and contribute improvements under the SolusiDB non-commercial terms. Commercial hosting or resale remains separately licensed.

## License

MonitrixDB is released under the **SolusiDB Non-Commercial License** (see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)).

| Allowed | Not allowed |
|---------|-------------|
| Learn, evaluate, modify, and share for non-commercial use | Sell MonitrixDB or offer it as a paid/hosted commercial service |
| Fork and improve the code | Remove SolusiDB attribution (`LICENSE` / `NOTICE` / visible credit) |
| Use a **different product name or logo** in a fork, with clear SolusiDB credit | Imply the fork is an official SolusiDB/MonitrixDB product |
| Credit must remain: **“MonitrixDB — a SolusiDB project”** | Production use for paying customers without a commercial agreement |

**Rebranding does not waive the license.** A new name or logo does not allow commercial use and does not allow removing SolusiDB attribution.

For **commercial** licensing, contact SolusiDB via the repository maintainer.

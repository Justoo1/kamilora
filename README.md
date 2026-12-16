# Kamilora

[![CI](https://github.com/YOUR_ORG/YOUR_REPO/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/YOUR_ORG/YOUR_REPO/actions/workflows/ci.yml)

> Everything your organisation needs, complete. An Odoo-style business platform: install the apps you need (accounting, HR, sales, inventory, projects, procedures and more) on one shared foundation.

## Tech Stack

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-16-black?logo=next.js&logoColor=white)](https://nextjs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![TailwindCSS](https://img.shields.io/badge/TailwindCSS-4-06B6D4?logo=tailwindcss&logoColor=white)](https://tailwindcss.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)](https://redis.io/)
[![RabbitMQ](https://img.shields.io/badge/RabbitMQ-FF6600?logo=rabbitmq&logoColor=white)](https://www.rabbitmq.com/)
[![Celery](https://img.shields.io/badge/Celery-37814A?logo=celery&logoColor=white)](https://docs.celeryq.dev/)
[![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)

| Layer | Technology |
|---|---|
| Frontend | Next.js 16, TypeScript, TailwindCSS, shadcn/ui |
| Backend | Python 3.11, FastAPI |
| Database | PostgreSQL 16 |
| Task Queue | Celery + RabbitMQ |
| Cache | Redis |
| Reverse Proxy | Nginx |
| Containerization | Docker + Docker Compose |

---

## Repository Structure

```
kamilora/
├── backend/          # FastAPI application + Celery workers
├── frontend/         # Next.js application
├── infra/            # Docker, Nginx, compose files
├── docs/             # Architecture notes, Jira task breakdowns
├── Makefile          # Developer shortcuts (see below)
└── .github/          # CI/CD workflows, templates, CODEOWNERS
```

---

## Prerequisites

Install these before anything else:

| Tool | Version | Download |
|---|---|---|
| Docker Desktop | Latest | https://www.docker.com/products/docker-desktop |
| Git | Latest | https://git-scm.com |
| `make` | Any | See instructions below |

### Installing `make`

`make` is required to use the developer shortcuts in this repo.

**macOS** — already installed. If not:
```bash
xcode-select --install
```

**Linux (Ubuntu/Debian)**:
```bash
sudo apt install make
```

**Windows** — choose one:

- **Option A — winget** (built into Windows 11):
  ```powershell
  winget install GnuWin32.Make
  ```
  Restart your terminal after installing.

- **Option B — Chocolatey**:
  ```powershell
  choco install make
  ```

- **Option C — Git Bash (no install needed):** Git ships with `make`. Open **Git Bash** instead of PowerShell and all `make` commands will work immediately.

> **Always run `make` commands from the repo root (`e:\kamilora\`), not from a subdirectory.**

---

## Local Development — Quick Start

### 1. Clone the repo

```bash
git clone <repo-url>
cd kamilora
```

### 2. Set up environment variables

```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
```

Fill in any required values in both `.env` files.

### 3. Start all services

```bash
make dev
```

This starts: FastAPI backend, Next.js frontend, PostgreSQL, Redis, RabbitMQ, Celery worker, and Celery beat. The backend reloads on its own; for the frontend, keep `make dev-watch` running in a second terminal, which copies each saved file into the container so the page reloads.

### 4. Apply database migrations

```bash
make migrate
```

### 5. Open in browser

| Service | URL |
|---|---|
| Frontend | http://localhost:3100 |
| Backend API | http://localhost:8100 |
| API Docs (Swagger) | http://localhost:8100/docs |
| RabbitMQ Management | http://localhost:15772 |
| PostgreSQL (from the host) | localhost:5532 |

These host ports are the dev stack's own, so it never meets another project's
stack on the usual 3000/8000/5432 (whichever holds `localhost` first would
answer the browser). Change them in `infra/.env` (`KAMILORA_FRONTEND_PORT`,
`KAMILORA_BACKEND_PORT`, `KAMILORA_POSTGRES_PORT`, `KAMILORA_REDIS_PORT`,
`KAMILORA_RABBITMQ_PORT`, `KAMILORA_RABBITMQ_UI_PORT`; see `infra/.env.example`).

---

## Makefile Reference

Run `make` or `make help` to print all available commands.

### Dev environment

```bash
make dev            # Start all services (detached)
make dev-build      # Rebuild Docker images then start
make dev-watch      # Copy frontend edits into the container (keep running)
make dev-down       # Stop and remove containers
make dev-restart    # Restart everything (down + up)
make dev-logs       # Tail logs for all services
```

### Service logs

```bash
make be-logs        # Backend (FastAPI) logs
make fe-logs        # Frontend (Next.js) logs
make worker-logs    # Celery worker logs
```

### Shells

```bash
make be-shell       # Bash shell inside the backend container
make fe-shell       # Shell inside the frontend container
make db-shell       # psql shell connected to the dev database
```

### Lint, format, typecheck

```bash
make lint           # Run ruff (backend) + ESLint (frontend) — no changes
make lint-fix       # Auto-fix all fixable lint errors
make format         # Run ruff format on the backend
make typecheck      # Pyright (backend) + tsc --noEmit (frontend)
```

### Tests

```bash
make test           # Run all tests (backend + frontend)
make test-be        # Backend pytest only
make test-fe        # Frontend Jest only
```

### Database migrations (Alembic)

```bash
make migrate                      # Apply all pending migrations
make migrate-create m="your msg"  # Generate a new migration
make migrate-history              # Show full migration history
make migrate-downgrade            # Roll back the last migration
```

### Production

```bash
make prod-build     # Build production Docker images
make prod-up        # Start the production stack
make prod-down      # Stop the production stack
```

### Cleanup

```bash
make clean          # Remove stopped containers and dangling images
make nuke           # Destroy all containers, volumes, and images (asks for confirmation)
```

---

## AI Assistant — LLM gateway connectivity

The AI Assistant's local-model provider points at a self-hosted Ollama gateway
(Windows box, RTX 5080, serving `qwen2.5:14b` only — any other model name is
403). Two network paths exist; which one an environment uses:

| Environment | Path | Base URL | Extra env |
|---|---|---|---|
| dev | B — public hostname (Path A blocked: WARP on the Windows host does not capture WSL2 traffic) | `https://ai.example.org` | `OLLAMA_API_KEY` (+ CF Access vars once the Access app is published) |
| staging | B — Cloudflare Access | `https://ai.example.org` | `OLLAMA_API_KEY`, `OLLAMA_CF_ACCESS_CLIENT_ID`, `OLLAMA_CF_ACCESS_CLIENT_SECRET` |
| production US | B — Cloudflare Access | `https://ai.example.org` | same as staging |
| production AU/UAE/Kenya | none (deliberate) | — | Trans-continental round trips to one GPU would hurt first-token latency and queue four regions on one card; these regions use cloud providers (`AI_PROVIDER=anthropic` etc.) until a regional decision says otherwise. |

Rules that keep the shared box healthy (enforced in code where possible):
- Always `stream: true` (the agent loop only streams) — non-streaming calls via
  Path B would hit Cloudflare's 100 s silence cutoff.
- One constant `options.num_ctx` per environment (`OLLAMA_NUM_CTX`) — changing
  it forces a ~6 s model reload on the box.
- `OLLAMA_KEEP_ALIVE=-1` everywhere that points at the shared box — a shorter
  value sent by ONE client unloads the model for EVERY environment (compose
  defaults are -1 as of 2026-10-09).
- After editing any `OLLAMA_*`/`AI_*` env value, celery workers need
  `up -d --force-recreate`, not `restart`.

Gateway errors are JSON `{"error", "request_id", ...}` and surface verbatim in
the chat error bubble — quote the `request_id` when reporting problems.

---

## Staging Server

### Architecture

```
┌─────────────────────────────────────────────────────┐
│  Windows 11 Pro PC (US)                             │
│  ┌───────────────────────────────────────────────┐  │
│  │  Hyper-V VM: kamilora-staging (Ubuntu 24.04)       │  │
│  │                                               │  │
│  │  ┌──────────┐  ┌──────────┐  ┌────────────┐  │  │
│  │  │ nginx:80 │  │ backend  │  │  frontend  │  │  │
│  │  │          │→ │  :8000   │  │   :3000    │  │  │
│  │  └──────────┘  └──────────┘  └────────────┘  │  │
│  │       ↑                                       │  │
│  │  cloudflared tunnel                           │  │
│  └───────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────┘
         ↕ public HTTPS
  https://<random>.trycloudflare.com
         ↕
  Testers (Ghana) / Developers
```

Auto-deploy flow:
```
feature/* → develop  →  CI passes  →  staging deploy (self-hosted runner on VM)
develop   → main     →  production deploy (SSH to prod server)
```

---

### One-Time Setup — Staging Server

> **Do this once.** After setup, every push to `develop` auto-deploys.

#### 1. Create the Hyper-V VM (Windows host)

Open **PowerShell as Administrator** on the Windows PC:

```powershell
# Create the VM
New-VM -Name "kamilora-staging" -MemoryStartupBytes 4GB -Generation 2 `
  -NewVHDPath "C:\VMs\kamilora-staging.vhdx" -NewVHDSizeBytes 80GB `
  -SwitchName "Default Switch"

# Attach Ubuntu 24.04 ISO (adjust path as needed)
Add-VMDvdDrive -VMName "kamilora-staging" `
  -Path "C:\Users\Jay\Downloads\ubuntu-24.04-live-server-amd64.iso"

# Configure boot order to DVD first
$vm = Get-VM -Name "kamilora-staging"
Set-VMFirmware -VM $vm -FirstBootDevice (Get-VMDvdDrive -VM $vm)

# Enable nested virtualisation (needed for Docker)
Set-VMProcessor -VMName "kamilora-staging" -ExposeVirtualizationExtensions $true

# Start the VM
Start-VM -Name "kamilora-staging"
vmconnect localhost "kamilora-staging"
```

Install Ubuntu 24.04 Server with:
- OpenSSH enabled
- No extra snaps needed

After install, eject the ISO:
```powershell
Set-VMDvdDrive -VMName "kamilora-staging" -Path $null
```

#### 2. Install Docker on the VM

SSH into the VM, then:

```bash
# Install Docker
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker

# Verify
docker --version
```

#### 3. Clone the repo

```bash
sudo mkdir -p /opt/kamilora
sudo chown $USER:$USER /opt/kamilora

# Use a GitHub Personal Access Token (PAT) with repo scope
git clone https://YOUR_USERNAME:YOUR_PAT@github.com/YOUR_ORG/YOUR_REPO.git /opt/kamilora
```

> **Important:** Store credentials in the remote URL so the GitHub Actions runner can fetch without prompts:
> ```bash
> cd /opt/kamilora
> git remote set-url origin https://YOUR_USERNAME:YOUR_PAT@github.com/YOUR_ORG/YOUR_REPO.git
> ```

#### 4. Create the environment file

```bash
cp /opt/kamilora/infra/.env.staging.example /opt/kamilora/infra/.env.staging
nano /opt/kamilora/infra/.env.staging
```

Fill in every `CHANGE_ME` value. Generate a secure secret key with:
```bash
openssl rand -hex 32
```

> **Rules for passwords:** Do not use `@` in passwords — it breaks URL parsing in `DATABASE_URL`.
> Example safe password: `StagingArt2026!`

#### 5. First manual deploy

```bash
cd /opt/kamilora
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging up -d --build
```

Verify all containers are healthy:
```bash
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging ps
```

#### 6. Set up the GitHub Actions self-hosted runner

```bash
sudo mkdir -p /opt/actions-runner
sudo chown $USER:$USER /opt/actions-runner
cd /opt/actions-runner

# Download runner (check https://github.com/actions/runner/releases for latest version)
curl -o actions-runner-linux-x64-2.332.0.tar.gz -L \
  https://github.com/actions/runner/releases/download/v2.332.0/actions-runner-linux-x64-2.332.0.tar.gz
tar xzf actions-runner-linux-x64-2.332.0.tar.gz
```

Get a registration token from **GitHub → repo → Settings → Actions → Runners → New self-hosted runner → Linux / x64**.

```bash
./config.sh \
  --url https://github.com/YOUR_ORG/YOUR_REPO \
  --token YOUR_REGISTRATION_TOKEN \
  --name kamilora-staging \
  --labels staging \
  --unattended

# Install and start as a system service
sudo ./svc.sh install
sudo ./svc.sh start
sudo ./svc.sh status   # should show: active (running)
```

Verify in GitHub: **Settings → Actions → Runners** — `kamilora-staging` should show **Idle** with labels `self-hosted`, `Linux`, `X64`, `staging`.

#### 7. Set up Cloudflare Tunnel (public access for testers)

```bash
# Install cloudflared
curl -L --output /tmp/cloudflared.deb \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
sudo dpkg -i /tmp/cloudflared.deb

# Start the tunnel (runs in background, survives SSH disconnect)
nohup cloudflared tunnel --url http://localhost:80 > /var/log/cloudflared.log 2>&1 &

# View the public URL assigned
cat /var/log/cloudflared.log | grep trycloudflare.com
```

Share the URL (e.g. `https://some-words.trycloudflare.com`) with testers.

> **Note:** The free quick tunnel URL changes every restart. For a permanent URL, add `example.org` to Cloudflare (free) and create a named tunnel pointing to `staging.example.org`.

---

### How Auto-Deploy Works

After the one-time setup above, this is the full automated flow:

```
1. Developer pushes to feature branch
2. PR opened → CI runs (backend lint/tests + frontend build)
3. PR merged to develop → CI runs again on develop
4. CI passes → deploy-staging.yml triggers automatically
5. Self-hosted runner on the VM:
     a. git fetch origin develop
     b. git reset --hard origin/develop   (always matches GitHub exactly)
     c. docker compose up -d --build      (rebuilds changed services only)
     d. docker compose restart nginx      (picks up any nginx.conf changes)
     e. docker image prune -f             (reclaims disk space)
6. Staging site updated — testers can verify
7. Lead dev merges develop → main → production deploys
```

---

### Daily Operations

All commands run on the staging VM at `/opt/kamilora`.

**Check status:**
```bash
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging ps
```

**Tail logs:**
```bash
# All services
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging logs -f

# Specific service
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging logs -f backend
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging logs -f frontend
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging logs -f nginx
```

**Restart a service:**
```bash
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging restart backend
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging restart nginx
```

**Open a shell inside a container:**
```bash
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging exec backend bash
```

**Run migrations manually:**
```bash
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging \
  run --rm -e PYTHONPATH=/app/app backend alembic upgrade head
```

**Full restart (nuclear):**
```bash
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging down
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging up -d --build
```

**Check GitHub Actions runner status:**
```bash
sudo systemctl status actions.runner.YOUR_ORG-YOUR_REPO.kamilora-staging.service
```

**Restart the Cloudflare tunnel:**
```bash
# Find the existing tunnel PID
pgrep cloudflared

# Kill and restart
pkill cloudflared
nohup cloudflared tunnel --url http://localhost:80 > /var/log/cloudflared.log 2>&1 &
cat /var/log/cloudflared.log | grep trycloudflare.com   # get new URL
```

---

### Staging URLs

| Endpoint | URL |
|---|---|
| Frontend | `https://<tunnel-url>/` |
| Backend API docs | `https://<tunnel-url>/docs` |
| ReDoc | `https://<tunnel-url>/redoc` |
| Health check | `https://<tunnel-url>/health` |

---

### Troubleshooting

**Container stuck in restart loop**
```bash
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging logs backend --tail=50
```
Common causes: wrong `DATABASE_URL`, missing env vars, migration failure.

**Postgres won't start / wrong credentials**
```bash
# Wipe the volume and restart with correct .env.staging
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging down -v
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging up -d
```
> This deletes all staging data. Only use in staging, never production.

**Env vars are blank on `docker compose up`**
Always pass `--env-file infra/.env.staging` explicitly. Docker Compose only auto-loads a file named `.env` — it does **not** auto-load `.env.staging`.

**`@` symbol in password breaks DATABASE_URL**
The URL parser treats `@` as the host separator. Use passwords without `@`.
Example: `StagingPass2026!` instead of `Staging@Pass2026!`.

**GitHub Actions deploy stuck in queue**
Check that the runner has the correct labels: **Settings → Actions → Runners**.
The workflow requires `[self-hosted, staging]` — both labels must be present on the runner.

**`git fetch` fails in CI with "No such device or address"**
The remote URL needs credentials. Fix on the VM:
```bash
cd /opt/kamilora
git remote set-url origin https://YOUR_USERNAME:YOUR_PAT@github.com/YOUR_ORG/YOUR_REPO.git
```

**nginx shows old config after deploy**
The deploy workflow runs `docker compose restart nginx` automatically. If doing a manual deploy, restart nginx manually:
```bash
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging restart nginx
```

---

## Production Deployment (Multi-Region)

Kamilora runs four fully-isolated regional stacks — **US**, **AU**, **UAE**, and **Kenya** — each on its **own dedicated host**. A region's host is a Hyper-V VM today and may become bare-metal later; see [docs/SERVER_SETUP_GUIDE.md](docs/SERVER_SETUP_GUIDE.md) for provisioning either kind. **Regions never share hardware with each other** — this is a deliberate isolation choice: one region's bad deploy, full disk, or crashed container can't take another region down. Each region is its own independent Docker Compose project, parametrised by `REGION`, `BACKEND_PORT`, and `FRONTEND_PORT`, fronted by a single-region nginx instance on that same host that in turn sits behind that region's own Cloudflare Tunnel — no host-level nginx shared across regions, no TLS certs to manage on the origin (Cloudflare terminates HTTPS at its edge; the tunnel-to-nginx hop is local plain HTTP).

### Port Assignments

Each region still gets its own port pair below, mostly for consistency with existing env files and tooling — since regions no longer share a host, these no longer need to avoid colliding with each other, but there's no reason to renumber what already works.

| Region | Backend port | Frontend port | Subdomain |
|--------|-------------|---------------|-----------|
| us     | 8001        | 3001          | us.kamilora.example.com |
| au     | 8002        | 3002          | au.kamilora.example.com |
| uae    | 8003        | 3003          | uae.kamilora.example.com |
| kenya  | 8004        | 3004          | kenya.kamilora.example.com |

### Branch Model

Each region has a dedicated `prod/<region>` branch representing what is live there. A push to `prod/us` deploys only the US stack; `prod/kenya` deploys only Kenya.

```
main  ──────────────────────────────────  (integration trunk, PR target)
  ↓  (cherry-pick / merge per region)
prod/us     → deploys US   stack
prod/au     → deploys AU   stack
prod/uae    → deploys UAE  stack
prod/kenya  → deploys Kenya stack
```

### One-Time Bootstrap (per region)

Run this **once**, on that region's own dedicated host, before its first deploy. Provisioning the host itself (Hyper-V VM or bare-metal) is covered in [docs/SERVER_SETUP_GUIDE.md](docs/SERVER_SETUP_GUIDE.md) — this assumes Ubuntu + Docker are already up on it.

```bash
# 1. Run the bootstrap script
./infra/scripts/bootstrap-region.sh us

# 2. Fill in all CHANGE_ME values in the generated env file
nano /opt/kamilora/us/repo/infra/.env.production
#    Set REGION=us, BACKEND_PORT=8001, FRONTEND_PORT=3001
#    NOTE: @ cannot appear in passwords — it breaks DATABASE_URL parsing

# 3. Generate and install this region's nginx config from the template
#    (no TLS certs needed — Cloudflare terminates HTTPS at its edge; this
#    nginx only ever talks to the local cloudflared tunnel process)
sudo apt install -y nginx
set -a; source /opt/kamilora/us/repo/infra/.env.production; set +a
sed -e "s/__BACKEND_PORT__/$BACKEND_PORT/g" \
    -e "s/__FRONTEND_PORT__/$FRONTEND_PORT/g" \
    -e "s/__HOSTNAME__/us.kamilora.example.com/g" \
    -e "s/__LOCAL_PORT__/8080/g" \
    /opt/kamilora/us/repo/infra/nginx/kamilora.conf.template | sudo tee /etc/nginx/sites-enabled/kamilora.conf > /dev/null
sudo mkdir -p /etc/nginx/snippets
sudo cp -r /opt/kamilora/us/repo/infra/nginx/snippets/. /etc/nginx/snippets/   # trailing /. merges into an existing dir instead of nesting
sudo nginx -t && sudo nginx -s reload

# 4. Set up this region's Cloudflare Tunnel (outbound-only, no exposed ports)
cloudflared tunnel login
cloudflared tunnel create us
cloudflared tunnel route dns us us.kamilora.example.com
#    Point the tunnel's ingress rule at http://localhost:8080 (this region's nginx),
#    then: cloudflared service install
#    Full walkthrough: docs/SERVER_SETUP_GUIDE.md, section C5

# 5. First deploy
cd /opt/kamilora/us/repo && make prod-deploy r=us
```

> **Cloudflare DNS and tunnel creation** are one-time manual steps per region — see [docs/SERVER_SETUP_GUIDE.md](docs/SERVER_SETUP_GUIDE.md) section C5 for the full walkthrough, including locking the tunnel down with Cloudflare Access if it also carries SSH.

### Auto-Deploy Flow

1. Developer pushes (or merges) to `prod/us`
2. GitHub Actions triggers the `Deploy — Production` workflow
3. Self-hosted runner (`[self-hosted, production]`) on that region's own host picks up the job
4. Syncs `/opt/kamilora/us/repo` to the exact state of `prod/us`
5. Runs `docker compose up -d --build` for the US stack only
6. Runs `alembic upgrade head` in a one-shot container
7. Health-checks `http://127.0.0.1:8001/health`
8. Reloads this region's own nginx (`sudo nginx -s reload` — not a shared host nginx, just the one instance on this region's dedicated box)
9. Prunes dangling images

Deploys to different regions run on entirely separate hosts, so they're fully independent — there's no shared resource to contend over, and concurrency only needs to be serialised within the same region's branch (already handled by the workflow's `concurrency` group).

### Daily Operations

```bash
# From /opt/kamilora/<region>/repo on the production host:
make prod-logs    r=us      # tail all service logs
make prod-ps      r=us      # list running containers
make prod-shell   r=us      # bash inside backend container
make prod-migrate r=us      # run pending Alembic migrations
make prod-down    r=us      # stop the regional stack
```

### Region-Scoping Mechanisms

Pick the narrowest mechanism that fits the need:

**1. Feature flags via env var** — cheapest; no code is skipped at startup.

```python
# backend/app/core/config.py already exposes these:
from core.config import config as settings

if settings.FEATURE_MOBILE_MONEY:
    # Kenya-specific mobile money logic
```

Enable in `.env.production` for Kenya:
```
FEATURE_MOBILE_MONEY=true
```

**2. `ENABLED_REGIONS` in a module `__init__.py`** — skips the entire FastAPI router at startup for unlisted regions.

```python
# backend/app/api/v1/mobile_money/__init__.py
ENABLED_REGIONS = {"kenya"}
```

The module loader (`core/module_loader.py`) reads this at startup and logs `⊘ Skipped mobile_money` for any region not in the set.

**3. `region_only()` in an Alembic migration** — gates DDL so schema changes only apply in specific regions.

```python
# backend/app/alembic/versions/xxxx_add_mpesa_table.py
from app.alembic.env import region_only

def upgrade() -> None:
    if not region_only("kenya"):
        return  # skip outside Kenya
    op.create_table("mpesa_transactions", ...)
```

### Follow-up TODOs

- [ ] Production database backup / restore scripts (not yet implemented)
- [ ] Celery task routing per region
- [ ] Cloudflare DNS configuration (manual — see Cloudflare dashboard)

---

## Branch Strategy

| Branch | Purpose | Protection |
|---|---|---|
| `main` | Production | Fully locked — 2 approvals + CI |
| `develop` | Staging integration | Protected — 1 approval + CI |
| `feature/*` | Developer work | Open — PR required to merge |
| `release/*` | Pre-production | Protected |
| `hotfix/*` | Emergency production fix | PR to `main` + back-merge to `develop` |

**No direct pushes to `main` or `develop`.**

---

## Contributing

1. Branch off `develop`:
   ```bash
   git checkout develop && git pull
   git checkout -b feature/your-feature-name
   ```

2. Commit using conventional commits:
   ```
   feat: add user authentication
   fix: resolve payment calculation bug
   chore: update dependencies
   ```

3. Before opening a PR, make sure lint and tests pass:
   ```bash
   make lint
   make test
   ```

4. Open a PR to `develop`. CI must pass and at least 1 approval is required.

See [CONTRIBUTING.md](.github/CONTRIBUTING.md) for full guidelines.

---

## Syncing a teammate's branch locally

If a teammate pushed changes to another branch and you need it locally:

```bash
# Fetch and update their branch without leaving yours
git fetch origin feature/their-branch:feature/their-branch

# View their latest commits
git log feature/their-branch --oneline -5
```

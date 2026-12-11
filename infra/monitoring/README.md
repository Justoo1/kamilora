# Kamilora monitoring

One monitoring server watches every region: performance, errors, the database,
background jobs, containers, VM resources and logs, with alerts to email and
Slack. Everything is self-hosted and open source; no monitoring data leaves our
machines except through the Cloudflare Tunnel that people use to open the
dashboards.

```
Region VM (us, au, uae, kenya, staging)              Monitoring server (Kansas LAN)
┌─────────────────────────────────────┐              ┌──────────────────────────────────────┐
│ app stack (kamilora-<region>)            │              │ gateway :8080  ◀── only LAN port     │
│   backend :9464 metrics (internal)  │   push over  │   ├─▶ Prometheus  metrics, alert rules│
│   postgres · redis · rabbitmq       │──── LAN ────▶│   ├─▶ Loki        logs               │
│ agent (kamilora-<region>-monitoring)     │   (password) │   └─▶ GlitchTip   error reports      │
│   Grafana Alloy: host, containers,  │              │ Alertmanager ──▶ email + Slack       │
│   postgres, redis, rabbitmq, API,   │              │ Grafana · GlitchTip · Uptime Kuma    │
│   container logs                    │              │   └─ 127.0.0.1 only, via cloudflared │
└─────────────────────────────────────┘              └──────────────────────────────────────┘
                                         people ──Cloudflare Access login──▶ grafana./errors./status.<domain>
```

| What | Tool | Where to look |
|---|---|---|
| Dashboards, alert list | Grafana | `grafana.<domain>` → Kamilora → **Kamilora Overview** |
| Error stack traces (API + Celery) | GlitchTip (Sentry-compatible) | `errors.<domain>` |
| Is each site up, SSL expiry, status page | Uptime Kuma | `status.<domain>` |
| Metrics store + alert rules | Prometheus | through Grafana |
| Logs from every container | Loki | Grafana → Explore → Loki |

Files:

| Path | Runs on |
|---|---|
| `server/` | the monitoring server: `docker-compose.yml`, `setup.sh`, configs, the Kamilora Overview dashboard, alert rules (`prometheus/alerts.yml`) |
| `region/` | each region VM and staging: `docker-compose.yml` (the agent), `config.alloy`, `enable.sh` |
| `backend/app/core/observability.py` | the app: error reports (`SENTRY_DSN`) and API metrics on internal port 9464 (`METRICS_PORT`) |

**GLP data stays out of error reports:** no request bodies, no local variables,
no cookies, headers or IP addresses. A report carries the stack trace, route,
region and user id.

---

## 1. Prepare the monitoring server

Ubuntu Server 22.04 or 24.04, recommended 4 vCPU, 16 GB RAM and a 500 GB SSD
(minimum 2 vCPU, 8 GB, 250 GB). Use a **different physical PC** from the
production region VMs, so a failed PC does not take its own monitor down.

1. Give it a **static LAN address** (`docs/SERVER_SETUP_GUIDE.md` B3), e.g. `10.0.0.50`.
2. Clone the repo:
   ```bash
   sudo mkdir -p /opt/kamilora-monitoring && sudo chown "$USER:$USER" /opt/kamilora-monitoring
   git clone https://github.com/YOUR_ORG/YOUR_REPO.git /opt/kamilora-monitoring/repo
   ```
   Set up git credentials as in `infra/scripts/bootstrap-region.sh` (PAT or credential helper).

## 2. Configure and start it

```bash
cd /opt/kamilora-monitoring/repo/infra/monitoring/server
./setup.sh
```

The first run installs Docker and asks you to log out and back in; run
`./setup.sh` again. It then creates `.env` and stops until you fill in:

| Setting | Value |
|---|---|
| `GRAFANA_URL` | `https://grafana.<your domain>` |
| `GLITCHTIP_URL` | `https://errors.<your domain>` |
| `INGEST_BIND` | this server's LAN IP (e.g. `10.0.0.50`), so port 8080 listens on the LAN only |
| `ALERT_EMAIL_TO` | comma-separated addresses for critical alerts |
| `ALERT_EMAIL_FROM` | a sender on a domain verified in Resend |
| `SMTP_PASSWORD` | a Resend API key (alerts count against the same Resend quota as the app's email) |
| `SLACK_WEBHOOK_URL` | Slack → Apps → Incoming Webhooks → add to `#kamilora-alerts` |

Passwords and keys left empty are generated. Run `./setup.sh` again: it
validates every config, starts the stack and waits until each service answers.
It ends by printing the three values each region needs (`MONITORING_URL`,
`MONITORING_USER`, `MONITORING_PASSWORD`).

`setup.sh` is safe to rerun at any time: after editing `.env`, after a
`git pull`, or after bumping an image version in `docker-compose.yml`.

## 3. Make the dashboards reachable (Cloudflare Tunnel + Access)

Nothing a person opens listens on the network: Grafana (3000), GlitchTip (8000)
and Uptime Kuma (3001) are bound to `127.0.0.1` and published through a
Cloudflare Tunnel on this server, behind a Cloudflare Access login.

```bash
# Install cloudflared: https://pkg.cloudflare.com (same as the region VMs, docs/SERVER_SETUP_GUIDE.md C5)
cloudflared tunnel login
cloudflared tunnel create kamilora-monitoring
cloudflared tunnel route dns kamilora-monitoring grafana.<domain>
cloudflared tunnel route dns kamilora-monitoring errors.<domain>
cloudflared tunnel route dns kamilora-monitoring status.<domain>
```

`/etc/cloudflared/config.yml`:

```yaml
tunnel: kamilora-monitoring
credentials-file: /home/<you>/.cloudflared/<tunnel id>.json
ingress:
  - hostname: grafana.<domain>
    service: http://localhost:3000
  - hostname: errors.<domain>
    service: http://localhost:8000
  - hostname: status.<domain>
    service: http://localhost:3001
  - service: http_status:404
```

```bash
sudo cloudflared service install
```

Then in **Cloudflare Zero Trust → Access → Applications → Add → Self-hosted**:
one application covering the three hostnames, with a policy **Allow → Emails
ending in `@example.org`** (or a list of people). The free plan covers
up to 50 users. People then sign in with a one-time code to their email before
they see any of the three tools.

## 4. First sign-in to each tool

- **Grafana** (`grafana.<domain>`): user `admin`, password `GRAFANA_ADMIN_PASSWORD`
  from `server/.env`. Change it under your profile. Invite teammates under
  Administration → Users. The **Kamilora** folder holds Kamilora Overview plus four
  community dashboards (VM detail, PostgreSQL, Redis, RabbitMQ).
- **GlitchTip** (`errors.<domain>`): the first sign-up becomes the owner;
  sign-up then closes. Self sign-up stays off for good: it accepts any email
  address (Cloudflare Access checks who opens the page, not what is typed into
  the form). Add teammates on the server instead:
  ```bash
  ./glitchtip-user.sh add nartey@example.org          # member of the main org + all its teams
  ./glitchtip-user.sh add someone@example.org admin   # or manager / owner
  ./glitchtip-user.sh list                                     # orgs, members, accounts with no org
  ./glitchtip-user.sh remove someone@gmail.com                 # also removes an org it was alone in
  ./glitchtip-user.sh delete-org <slug>                        # a stray org with no projects
  ```
  Only `GLITCHTIP_EMAIL_DOMAIN` addresses are accepted. The person then opens
  GlitchTip, clicks **Forgot password** and sets their own password.
  1. Create the organization (e.g. your company name) and **one project,
     `kamilora-backend`** (platform: Python). Every region reports into it; filter
     by the `region` tag.
  2. Project settings → Client Keys: copy the DSN, which looks like
     `https://<key>@errors.<domain>/<id>`.
  3. The regions must **not** use that address (it is behind Cloudflare
     Access). Give them the gateway on the LAN instead:
     **`SENTRY_DSN=http://<key>@<server LAN IP>:8080/<id>`**.
  4. Alerts → add an alert to email/Slack on new issues.
- **Uptime Kuma** (`status.<domain>`): the first visit creates the admin
  (choose the built-in SQLite database). Add:
  - one **HTTP(s) – Keyword** monitor per region, URL `https://<region site>/health`,
    keyword `ok`, every 60 s, with certificate expiry notification on;
  - notifications: Slack (same webhook) and SMTP (same Resend settings).

  Optionally publish a status page for the team.

## 5. Staging first

Try every change on staging before production.

1. In `infra/.env.staging` on the staging VM, fill the monitoring block
   (template in `infra/.env.staging.example`): `SENTRY_DSN`, `MONITORING_URL`,
   `MONITORING_PASSWORD` (`APP_PROJECT`, `APP_NETWORK`, `PG_MONITOR_HOST` are
   already right for staging).
2. Deploy staging as usual (`make staging-build`). This brings the backend's
   metrics port and error reporting, and caps container logs at 5 × 10 MB.
3. `make staging-monitoring`. It checks it can reach the server, creates a
   read-only `kamilora_monitor` database login and starts the agent.
4. Check within two minutes:
   - Grafana → Kamilora Overview → Region **staging** has data in every row.
   - Send one test error and see it in GlitchTip:
     ```bash
     docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging exec backend \
       python -c "import sentry_sdk, core.observability as o; o.init_error_reporting('backend'); sentry_sdk.capture_message('Monitoring test from staging'); sentry_sdk.flush(10)"
     ```

## 6. Each production region

For each of us, au, uae, kenya:

1. Add to `infra/.env.production` on the region VM (template at the end of
   `infra/.env.production.example`): `SENTRY_DSN`, `MONITORING_URL`,
   `MONITORING_PASSWORD`. Leave `PG_MONITOR_PASSWORD` empty; it is generated.
2. Deploy the region the usual way (push to `prod/<region>`). Note: the first
   deploy with this change **recreates every container once**, because each
   one gets the new log limit. This is the same short restart as any deploy.
3. On the VM: `make prod-monitoring r=<region>`. It also finds the VM's default gateway and has
   the agent ping it and 1.1.1.1 every 30 s (set `MONITORING_GATEWAY` in the env file to
   override).

**High-availability regions** (Main + Failover): run step 3 on **both** VMs,
with `MONITORING_NODE=failover` in the Failover VM's env file. Run it on the
current leader first: the database login is created there and replicates to
the standby. The app only runs on the leader, so the Failover VM reports no
API, which is expected rather than an alert.

The agent is its own compose project (`kamilora-<region>-monitoring`): deploys,
`make prod-down` and `make prod-restart` never touch it, and it reconnects to
the app's network when the app comes back.

## 7. Alerts

Defined in `server/prometheus/alerts.yml`.

| Alert | Fires when | Goes to |
|---|---|---|
| RegionStoppedReporting | a VM that sent data an hour ago has sent nothing for 10 min | email + Slack |
| BackendDown | the API has not answered for 3 min | email + Slack |
| DatabaseDown | the agent cannot reach PostgreSQL for 2 min | email + Slack |
| CeleryQueueHasNoWorker | the celery, environmental or ai queue has had no worker for 5 min | email + Slack |
| HighServerErrorRate | over 5% of API requests fail for 10 min | email + Slack |
| DiskCriticallyFull | under 5% disk free | email + Slack |
| GatewayLatencySevere | every ping to the VM's own gateway over 300 ms for 10 min (link saturated) | email + Slack |
| InternetUnreachable | no ping to 1.1.1.1 for 10 min | email + Slack |
| SlowApi | 1 in 20 requests slower than 2 s for 15 min | Slack |
| CeleryQueueBacklog | over 500 jobs waiting for 15 min | Slack |
| DatabaseConnectionsNearLimit | over 80% of max connections | Slack |
| DiskAlmostFull | under 15% disk free | Slack |
| HostMemoryLow | under 10% memory free for 15 min | Slack |
| ContainerOutOfMemory | a container hit its memory limit and was restarted | Slack |
| ContainerNearMemoryLimit | a container above 90% of its limit for 15 min | Slack |
| GatewayLatencyHigh | every ping to the VM's own gateway over 100 ms for 10 min | Slack |

Critical alerts repeat every 2 hours while they last; warnings every 12 hours.
If Slack is not configured, warnings go to email. To change a threshold, edit
`alerts.yml` and run `./setup.sh`.

## 8. Day to day

- **Something is slow:** Kamilora Overview → API → "Slowest routes". If every route is slow, check the
  **Network** row: hundreds of ms to the gateway means the VM's link is full (on 2026-11-20 a
  weekly offsite backup on the US Hyper-V host did this). Find the sender with Resource Monitor →
  Network on the host.
- **Users report an error:** GlitchTip, filtered by `region`. Or Grafana →
  Explore → Loki: `{region="us", service="backend"} |= "Traceback"`.
- **Upgrading a tool:** change its pinned version in `server/docker-compose.yml`
  (or `region/docker-compose.yml`), commit, `git pull` on the server and rerun
  `./setup.sh` (on a region: `make prod-monitoring r=<region>`). Read the
  tool's release notes for major versions; GlitchTip in particular
  (https://glitchtip.com/blog).
- **Retention:** metrics 30 days (capped at 60 GB), logs 30 days, error
  reports 90 days, all set in `server/.env`. The monitoring server holds no GLP
  records and needs no external-drive backup; its settings are in this repo.
  Grafana users, GlitchTip projects and Uptime Kuma monitors live in its Docker
  volumes. Note them down, or recreate them by hand after a rebuild.

## 9. Troubleshooting

| Symptom | Check |
|---|---|
| `enable.sh`: cannot reach `…/healthz` | from the region VM: `curl http://<server>:8080/healthz`; `INGEST_BIND` on the server; any firewall between them |
| a region is missing from the dashboard | `docker logs kamilora-<region>-alloy`; `401` in it = wrong `MONITORING_PASSWORD` |
| Database panels empty for a region | rerun `make prod-monitoring r=<region>` (recreates the `kamilora_monitor` login); on HA run it on the leader |
| API panels empty | the region is not yet deployed with this change (backend needs `METRICS_PORT`) |
| no errors in GlitchTip | `SENTRY_DSN` uses the LAN gateway address, not `errors.<domain>`; the backend and workers were redeployed after setting it |
| `path / is mounted on / but it is not a shared or slave mount` | the host is not a standard Ubuntu install (seen on WSL). Remove `,rslave` from the `/:/host/root` volume |

## Not covered yet

- **Browser errors** from the frontend (needs the GlitchTip ingest reachable
  from users' browsers through Cloudflare).
- **Per-query database statistics** (`pg_stat_statements`, needs a database
  restart with a new setting).
- **Request tracing** (`SENTRY_TRACES_SAMPLE_RATE` is wired but off).
- **An outside check** for the case where the whole Kansas site is down (a
  free external uptime service; awaiting a decision).

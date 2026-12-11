#!/usr/bin/env bash
# =============================================================================
#  setup.sh — install and start the Kamilora monitoring server.
#
#  Run on the monitoring server (Ubuntu 22.04/24.04), from this directory:
#    cd /opt/kamilora-monitoring/repo/infra/monitoring/server && ./setup.sh
#
#  Safe to run again: after editing .env, after a git pull, or to upgrade to
#  new image versions pinned in docker-compose.yml. Data volumes are kept.
#
#  What it does:
#    1. Installs Docker Engine if it is missing (needs sudo).
#    2. Creates .env from .env.example and generates every empty password/key.
#    3. Stops if the addresses or alert settings are still unset.
#    4. Writes the files that hold secrets (git-ignored): the gateway's
#       password file and Alertmanager's config.
#    5. Downloads the community dashboards (host, PostgreSQL, Redis, RabbitMQ).
#    6. Validates every config, then starts the stack and waits for it.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")"

say()  { printf '\n==> %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# ── 1. Docker ─────────────────────────────────────────────────────────────────
if ! command -v docker > /dev/null; then
  say "Installing Docker Engine (official apt repository) ..."
  sudo apt-get update -q
  sudo apt-get install -y -q ca-certificates curl openssl python3
  sudo install -m 0755 -d /etc/apt/keyrings
  sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  sudo chmod a+r /etc/apt/keyrings/docker.asc
  # shellcheck disable=SC1091  # os-release is the host's own file
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
  sudo apt-get update -q
  sudo apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  sudo usermod -aG docker "$USER"
  say "Docker installed. Log out and back in (so '$USER' can use docker without sudo), then run ./setup.sh again."
  exit 0
fi
docker info > /dev/null 2>&1 || fail "Docker is installed but '$USER' cannot use it. Run: sudo usermod -aG docker $USER, then log out and back in."
for tool in openssl python3 curl; do command -v "$tool" > /dev/null || fail "$tool is missing: sudo apt-get install -y $tool"; done

# ── 2. .env with generated secrets ───────────────────────────────────────────
if [[ ! -f .env ]]; then
  cp .env.example .env
  chmod 600 .env
  say "Created .env from .env.example"
fi

# A key missing from .env reads as empty (not a silent exit under set -e).
env_get() { { grep -E "^$1=" .env || true; } | tail -n 1 | cut -d= -f2- ; }
env_set() {
  if grep -qE "^$1=" .env; then
    python3 - "$1" "$2" <<'PY'
import sys, re
key, value = sys.argv[1], sys.argv[2]
text = open(".env").read()
text = re.sub(rf"^{re.escape(key)}=.*$", lambda _: f"{key}={value}", text, flags=re.M)
open(".env", "w").write(text)
PY
  else
    printf '%s=%s\n' "$1" "$2" >> .env
  fi
}

for key in GRAFANA_ADMIN_PASSWORD GLITCHTIP_SECRET_KEY GLITCHTIP_DB_PASSWORD INGEST_PASSWORD; do
  if [[ -z "$(env_get "$key")" ]]; then
    env_set "$key" "$(openssl rand -hex 24)"
    echo "    generated $key"
  fi
done

# ── 3. Settings that only you can fill in ────────────────────────────────────
problems=()
for key in GRAFANA_URL GLITCHTIP_URL; do
  v="$(env_get "$key")"
  [[ "$v" == https://* && "$v" != *example.com* ]] || problems+=("$key must be your real https:// address (now: '${v}')")
done
if [[ -z "$(env_get ALERT_EMAIL_TO)" && -z "$(env_get SLACK_WEBHOOK_URL)" ]]; then
  problems+=("set ALERT_EMAIL_TO and/or SLACK_WEBHOOK_URL, or alerts go nowhere")
fi
if [[ -n "$(env_get ALERT_EMAIL_TO)" && -z "$(env_get SMTP_PASSWORD)" ]]; then
  problems+=("ALERT_EMAIL_TO is set but SMTP_PASSWORD is empty")
fi
if (( ${#problems[@]} )); then
  printf '\nEdit %s/.env, then run ./setup.sh again:\n' "$(pwd)" >&2
  printf '  - %s\n' "${problems[@]}" >&2
  exit 1
fi

# GlitchTip answers only to its public name, the gateway, and local checks.
glitchtip_host="$(python3 -c 'import sys; from urllib.parse import urlparse; print(urlparse(sys.argv[1]).hostname)' "$(env_get GLITCHTIP_URL)")"
env_set GLITCHTIP_ALLOWED_HOSTS "$glitchtip_host,glitchtip,localhost,127.0.0.1"

# GlitchTip's email URL, built from the SMTP settings (password URL-encoded).
if [[ -n "$(env_get SMTP_PASSWORD)" ]]; then
  email_url="$(python3 - "$(env_get SMTP_USER)" "$(env_get SMTP_PASSWORD)" "$(env_get SMTP_HOST)" "$(env_get SMTP_PORT)" <<'PY'
import sys
from urllib.parse import quote
user, password, host, port = sys.argv[1:]
print(f"smtp+tls://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}")
PY
)"
  env_set GLITCHTIP_EMAIL_URL "$email_url"
fi

# ── 4. Files holding secrets (git-ignored) ───────────────────────────────────
say "Writing the gateway password file and Alertmanager config ..."
mkdir -p alertmanager   # holds only the generated file, so a fresh clone has no such directory
printf '%s:%s\n' "$(env_get INGEST_USER)" "$(openssl passwd -apr1 "$(env_get INGEST_PASSWORD)")" > gateway/htpasswd
chmod 644 gateway/htpasswd   # read by nginx inside its container

python3 - <<'PY'
import re

env = {}
for line in open(".env"):
    m = re.match(r"^([A-Z0-9_]+)=(.*)$", line.rstrip("\n"))
    if m:
        env[m.group(1)] = m.group(2)

def q(value):
    """YAML double-quoted string."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

emails = [e.strip() for e in env.get("ALERT_EMAIL_TO", "").split(",") if e.strip()]
slack = env.get("SLACK_WEBHOOK_URL", "").strip()

out = []
if emails:
    out += [
        "global:",
        f"  smtp_smarthost: {q(env['SMTP_HOST'] + ':' + env.get('SMTP_PORT', '587'))}",
        f"  smtp_from: {q(env['ALERT_EMAIL_FROM'])}",
        f"  smtp_auth_username: {q(env['SMTP_USER'])}",
        f"  smtp_auth_password: {q(env['SMTP_PASSWORD'])}",
        "  smtp_require_tls: true",
        "",
    ]

out += [
    "route:",
    "  receiver: warning",
    "  group_by: [alertname, region]",
    "  group_wait: 1m",
    "  group_interval: 10m",
    "  repeat_interval: 12h",
    "  routes:",
    "    - matchers: ['severity=\"critical\"']",
    "      receiver: critical",
    "      repeat_interval: 2h",
    "",
    "inhibit_rules:",
    "  # A silent VM explains everything else missing from it.",
    "  - source_matchers: ['alertname=\"RegionStoppedReporting\"']",
    "    target_matchers: ['alertname=~\"BackendDown|DatabaseDown|CeleryQueueHasNoWorker\"']",
    "    equal: [region]",
    "  - source_matchers: ['alertname=\"DiskCriticallyFull\"']",
    "    target_matchers: ['alertname=\"DiskAlmostFull\"']",
    "    equal: [region, node, mountpoint]",
    "  - source_matchers: ['alertname=\"GatewayLatencySevere\"']",
    "    target_matchers: ['alertname=\"GatewayLatencyHigh\"']",
    "    equal: [region, node]",
    "",
    "receivers:",
]

email_block = [
    "    email_configs:",
    *[f"      - to: {q(e)}\n        send_resolved: true" for e in emails],
]
slack_block = [
    "    slack_configs:",
    f"      - api_url: {q(slack)}",
    f"        channel: {q(env.get('SLACK_CHANNEL', '#kamilora-alerts'))}",
    "        send_resolved: true",
    "        title: '{{ if eq .Status \"firing\" }}:red_circle:{{ else }}:large_green_circle:{{ end }} {{ .CommonLabels.alertname }} ({{ .CommonLabels.region }})'",
    "        text: '{{ range .Alerts }}{{ .Annotations.summary }}{{ if .Annotations.description }} {{ .Annotations.description }}{{ end }}\n{{ end }}'",
]

out.append("  - name: critical")
if emails:
    out += email_block
if slack:
    out += slack_block

out.append("  - name: warning")
out += slack_block if slack else email_block

open("alertmanager/alertmanager.yml", "w").write("\n".join(out) + "\n")
PY
chmod 644 alertmanager/alertmanager.yml   # read by Alertmanager (user nobody) in its container

# ── 5. Community dashboards (grafana.com), next to our own Kamilora Overview ──────
say "Downloading community dashboards ..."
fetch_dashboard() {  # <grafana.com id> <file name>
  local tmp; tmp="$(mktemp)"
  if curl -fsSL --max-time 30 "https://grafana.com/api/dashboards/$1/revisions/latest/download" -o "$tmp"; then
    # Point every datasource input (${DS_PROMETHEUS}, ${DS_PROM}, …) at ours.
    sed -E 's/\$\{DS_[A-Za-z0-9_]+\}/prometheus/g' "$tmp" > "grafana/dashboards/$2"
    echo "    $2"
  else
    echo "    skipped $2 (no internet access to grafana.com?)"
  fi
  rm -f "$tmp"
}
fetch_dashboard 1860  host-node-exporter-full.json
fetch_dashboard 9628  postgresql.json
fetch_dashboard 763   redis.json
fetch_dashboard 10991 rabbitmq-overview.json

# ── 6. Validate, start, wait ─────────────────────────────────────────────────
say "Validating configs ..."
docker compose --env-file .env config -q
# Same paths as in the containers, so promtool also checks the alert rules file.
docker run --rm --entrypoint promtool -v "$PWD/prometheus:/etc/prometheus:ro" prom/prometheus:v3.15.1 \
  check config /etc/prometheus/prometheus.yml > /dev/null
docker run --rm --entrypoint amtool -v "$PWD/alertmanager:/etc/alertmanager:ro" prom/alertmanager:v0.34.2 \
  check-config /etc/alertmanager/alertmanager.yml > /dev/null

say "Starting the monitoring stack ..."
docker compose --env-file .env pull --quiet
docker compose --env-file .env up -d --remove-orphans

wait_for() {  # <name> <url>
  for _ in $(seq 1 60); do
    if curl -fsS --max-time 3 "$2" > /dev/null 2>&1; then echo "    $1 ready"; return 0; fi
    sleep 5
  done
  echo "    $1 NOT ready after 5 minutes: docker compose logs $3" >&2
  return 1
}
ok=0
wait_for Prometheus  http://127.0.0.1:9090/-/ready prometheus || ok=1
wait_for Grafana     http://127.0.0.1:3000/api/health grafana || ok=1
wait_for GlitchTip   http://127.0.0.1:8000/_health/ glitchtip || ok=1
wait_for Uptime-Kuma http://127.0.0.1:3001 uptime-kuma || ok=1
# The gateway listens on INGEST_BIND only: check it there (0.0.0.0 = every interface).
ingest_ip="$(env_get INGEST_BIND)"
[[ -z "$ingest_ip" || "$ingest_ip" == "0.0.0.0" ]] && ingest_ip=127.0.0.1
wait_for Gateway     "http://$ingest_ip:8080/healthz" gateway || ok=1
(( ok == 0 )) || fail "Some services did not start; see the logs named above."

lan_ip="$(env_get INGEST_BIND)"
[[ -z "$lan_ip" || "$lan_ip" == "0.0.0.0" ]] && lan_ip="$(hostname -I | awk '{print $1}')"
cat <<EOF

==> Monitoring server is running.

    Grafana       http://127.0.0.1:3000   user admin / GRAFANA_ADMIN_PASSWORD in .env
    GlitchTip     http://127.0.0.1:8000   first sign-up becomes the owner
    Uptime Kuma   http://127.0.0.1:3001   first visit creates the admin

    Regions push to:  MONITORING_URL=http://$lan_ip:8080
                      MONITORING_USER=$(env_get INGEST_USER)
                      MONITORING_PASSWORD=(INGEST_PASSWORD in .env)

    Next: README.md step 4 (Cloudflare Tunnel + Access), then step 5 (GlitchTip project).
EOF

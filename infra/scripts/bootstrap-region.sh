#!/usr/bin/env bash
# =============================================================================
#  bootstrap-region.sh — One-time setup for a new regional stack.
#
#  Usage: ./infra/scripts/bootstrap-region.sh <region>
#    region: us | au | uae | kenya
#
#  Each region runs alone on its own dedicated host (a Hyper-V VM today,
#  possibly bare-metal later — see docs/SERVER_SETUP_GUIDE.md). Regions
#  never share hardware, so run this once per region, on that region's own
#  host, before its first deploy.
#
#  After this script completes, edit .env.production, generate+install that
#  region's nginx config, set up its Cloudflare Tunnel, then start the stack
#  — see the printed next steps below.
# =============================================================================
set -euo pipefail

REGION="${1:-}"
VALID_REGIONS="us au uae kenya"

# ── Validate argument ─────────────────────────────────────────────────────────
if [[ -z "$REGION" ]]; then
    echo "Usage: $0 <region>  (${VALID_REGIONS// / | })"
    exit 1
fi

valid=0
for r in $VALID_REGIONS; do
    [[ "$REGION" == "$r" ]] && valid=1 && break
done
if [[ $valid -eq 0 ]]; then
    echo "ERROR: unknown region '$REGION'. Valid options: $VALID_REGIONS"
    exit 1
fi

REPO_URL="https://github.com/YOUR_ORG/YOUR_REPO.git"
BASE_DIR="/opt/kamilora/$REGION"
REPO_DIR="$BASE_DIR/repo"
BRANCH="prod/$REGION"

echo "==> Bootstrapping region: $REGION"
echo "    Base directory : $BASE_DIR"
echo "    Branch         : $BRANCH"
echo ""

# ── Create directory ──────────────────────────────────────────────────────────
if [[ -d "$BASE_DIR" ]]; then
    echo "==> $BASE_DIR already exists — skipping mkdir."
else
    sudo mkdir -p "$BASE_DIR"
    sudo chown "$USER:$USER" "$BASE_DIR"
    echo "==> Created $BASE_DIR"
fi

# ── Clone repository ──────────────────────────────────────────────────────────
if [[ -d "$REPO_DIR/.git" ]]; then
    echo "==> Repo already cloned at $REPO_DIR — skipping clone."
    echo "    To update: cd $REPO_DIR && git fetch origin $BRANCH && git reset --hard origin/$BRANCH"
else
    git clone --branch "$BRANCH" --single-branch "$REPO_URL" "$REPO_DIR"
    echo "==> Cloned $BRANCH into $REPO_DIR"
    echo ""
    echo "==> REQUIRED before this goes any further: set up non-interactive git credentials."
    echo "    The clone above used a plain HTTPS URL with no embedded token — the next 'git pull'"
    echo "    (and, critically, the self-hosted CI runner's own non-interactive 'git fetch'/'git reset'"
    echo "    on every future deploy) will hang or fail without one of these:"
    echo ""
    echo "    Option A — embed a PAT in the remote URL (visible in 'git remote -v' / .git/config):"
    echo "      cd $REPO_DIR"
    echo "      git remote set-url origin https://<your-username>:<your-PAT>@github.com/YOUR_ORG/YOUR_REPO.git"
    echo ""
    echo "    Option B — credential helper instead (keeps the remote URL clean, prompts once, then caches):"
    echo "      git config --global credential.helper store"
    echo "      cd $REPO_DIR && git pull   # prompts once for username + PAT, then never again"
    echo ""
fi

# ── Copy env template ─────────────────────────────────────────────────────────
ENV_DEST="$REPO_DIR/infra/.env.production"
ENV_SRC="$REPO_DIR/infra/.env.production.example"

if [[ -f "$ENV_DEST" ]]; then
    echo "==> $ENV_DEST already exists — skipping copy."
else
    cp "$ENV_SRC" "$ENV_DEST"
    echo "==> Copied .env.production.example → .env.production"
fi

# ── Summary ───────────────────────────────────────────────────────────────────
echo ""
echo "==> Bootstrap complete. Next steps (all on this region's own host):"
echo ""
echo "  1. Fill in secrets in $ENV_DEST"
echo "     - Set REGION=$REGION, BACKEND_PORT, FRONTEND_PORT for this region"
echo "     - Replace all CHANGE_ME values (SECRET_KEY, ENCRYPTION_KEY, passwords)"
echo "     - NOTE: @ cannot appear in passwords — it breaks DATABASE_URL parsing"
echo ""
echo "  2. Generate and install this region's nginx config from the template."
echo "     No TLS certs needed here — Cloudflare terminates HTTPS at its edge;"
echo "     this nginx only ever talks to the local cloudflared tunnel process."
echo "     sudo apt install -y nginx   # if not already installed on this host"
echo "     set -a; source $ENV_DEST; set +a"
echo "     sed -e \"s/__BACKEND_PORT__/\$BACKEND_PORT/g\" \\"
echo "         -e \"s/__FRONTEND_PORT__/\$FRONTEND_PORT/g\" \\"
echo "         -e \"s/__HOSTNAME__/$REGION.kamilora.example.com/g\" \\"
echo "         -e \"s/__LOCAL_PORT__/8080/g\" \\"
echo "         $REPO_DIR/infra/nginx/kamilora.conf.template | sudo tee /etc/nginx/sites-enabled/kamilora.conf > /dev/null"
echo "     sudo mkdir -p /etc/nginx/snippets"
echo "     sudo cp -r $REPO_DIR/infra/nginx/snippets/. /etc/nginx/snippets/   # /. merges into the dir nginx-common already created"
echo "     sudo nginx -t && sudo nginx -s reload"
echo ""
echo "  3. Set up this region's Cloudflare Tunnel (outbound-only, no exposed ports):"
echo "     cloudflared tunnel login"
echo "     cloudflared tunnel create $REGION"
echo "     cloudflared tunnel route dns $REGION $REGION.kamilora.example.com"
echo "     # Point the tunnel's ingress rule at http://localhost:8080 (this region's nginx)"
echo "     # then: cloudflared service install   (runs it as a systemd service)"
echo "     Full walkthrough: docs/SERVER_SETUP_GUIDE.md, section C5"
echo ""
echo "     Public websites (only if a company here will publish one from the Website app):"
echo "     set SITE_BASE_DOMAIN and APP_HOSTS in $ENV_DEST, and send the site hostnames"
echo "     through the same tunnel: docs/SERVER_SETUP_GUIDE.md, \"Public websites\""
echo ""
echo "  4. Start the stack:"
echo "     cd $REPO_DIR && make prod-deploy r=$REGION"
echo ""

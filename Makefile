# =============================================================================
#  Kamilora — Developer Makefile
#  Usage: make <target>
#  All commands run from the repo root.
# =============================================================================

DC         = docker compose -f infra/docker-compose.dev.yml
DC_STAGING = docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging

.PHONY: help \
        dev dev-build dev-watch dev-down dev-restart dev-logs dev-ps \
        be-logs fe-logs worker-logs \
        be-shell fe-shell db-shell \
        lint lint-fix format typecheck \
        test test-be test-be-module test-be-cov test-fe \
        migrate migrate-create migrate-history migrate-downgrade check-heads \
        ai-catalog ai-catalog-snapshot ai-references \
        staging-build staging-up staging-down staging-logs staging-monitoring staging-migrate staging-shell staging-ps \
        staging-reset-password staging-db-entry \
        prod-deploy prod-logs prod-ps prod-shell prod-migrate prod-monitoring prod-down prod-restart prod-nuke prod-env-check \
        clean nuke make-admin make-operator activate-user reset-password db_entry \
        prod-make-admin prod-make-operator prod-activate-user prod-reset-password prod-db-entry prod-backup \
        ha-status ha-switchover ha-pause ha-resume ha-proxy-reload ha-fingerprint \
        migrate-email-domain prod-migrate-email-domain change-user-email prod-change-user-email \
        git-fetch git-diff git-sync \
        gen-secret gen-fernet-key \
        dvt-link-studies staging-dvt-link-studies prod-dvt-link-studies \
        planner-test-training staging-planner-test-training \
        sop-delete-draft prod-sop-delete-draft \
        sop-backfill-signature-audit prod-sop-backfill-signature-audit \
        sop-wipe staging-sop-wipe prod-sop-wipe

# Default target — show help
help:
	@echo ""
	@echo "  Kamilora — available make commands"
	@echo ""
	@echo "  ── Dev environment ──────────────────────────────────────────"
	@echo "  make dev            Start all services (hot-reload)"
	@echo "  make dev-build      Rebuild images then start"
	@echo "  make dev-watch      Copy frontend edits into the container (keep running)"
	@echo "  make dev-down       Stop and remove containers"
	@echo "  make dev-restart    Down then up in one step"
	@echo "  make dev-logs       Tail logs for all services"
	@echo "  make dev-ps         List running dev containers"
	@echo ""
	@echo "  ── Service logs ─────────────────────────────────────────────"
	@echo "  make be-logs        Backend logs"
	@echo "  make fe-logs        Frontend logs"
	@echo "  make worker-logs    Celery worker logs"
	@echo ""
	@echo "  ── Shells ───────────────────────────────────────────────────"
	@echo "  make be-shell       Bash shell inside backend container"
	@echo "  make fe-shell       Bash shell inside frontend container"
	@echo "  make db-shell       psql shell inside postgres container"
	@echo "  make dev-wipe-data  Truncate all dev data except users/companies/perms"
	@echo "  make fe-fresh       Wipe .next and restart the frontend"
	@echo ""
	@echo "  ── Lint / Format ────────────────────────────────────────────"
	@echo "  make lint           Ruff + ESLint check (no changes)"
	@echo "  make lint-fix       Ruff + ESLint auto-fix"
	@echo "  make format         Ruff format (backend)"
	@echo "  make typecheck      Pyright (backend) + tsc (frontend)"
	@echo "  make typecheck-backend Pyright check only"
	@echo "  make typecheck-frontend tsc check only"
	@echo "  make lint-backend	 Ruff check only"
	@echo "  make lint-frontend  ESLint check only"
	@echo "  make lint-fix-backend Ruff auto-fix only"
	@echo "  make lint-fix-frontend ESLint auto-fix only"
	@echo ""
	@echo "  ── Tests ────────────────────────────────────────────────────"
	@echo "  make test           Run all tests (backend + frontend)"
	@echo "  make test-be        Backend pytest only (8 workers, no coverage)"
	@echo "  make test-be-module m=<module>  One module's backend tests, before a push"
	@echo "  make test-be-cov    Backend pytest with the coverage report"
	@echo "  make test-fe        Frontend jest only"
	@echo ""
	@echo "  ── Database ─────────────────────────────────────────────────"
	@echo "  make migrate                Apply pending migrations"
	@echo "  make migrate-create m=name  Create new migration"
	@echo "  make migrate-history        Show migration history"
	@echo "  make migrate-downgrade      Roll back one revision"
	@echo "  make check-heads            Fail if there's more than one alembic head"
	@echo "  make ai-catalog [m=module]  Dry-run the AI auto catalog (exposed/withheld/ignored routes)"
	@echo "  make ai-catalog-snapshot    Rewrite the checked-in AI catalog snapshot"
	@echo "  make ai-references          Reference-prefix → module map; fails on collisions"
	@echo ""
	@echo "  ── Staging ──────────────────────────────────────────────────"
	@echo "  make staging-build  Rebuild staging images then start"
	@echo "  make staging-up     Start staging stack (detached)"
	@echo "  make staging-down   Stop staging stack"
	@echo "  make staging-logs   Tail all staging logs"
	@echo "  make staging-migrate Apply pending DB migrations on staging"
	@echo "  make staging-shell  Bash shell inside staging backend"
	@echo "  make staging-ps     List running staging containers"
	@echo "  make staging-reset-password email=u@x.com  Reset a user's password (prompts, hidden input)"
	@echo "  make staging-db-entry  psql shell inside staging postgres"
	@echo ""
	@echo "  ── Production (per region: r=<any region code>) ──────"
	@echo "  make prod-deploy r=gh   Build and start a regional stack"
	@echo "  make prod-logs   r=gh   Tail logs for a region"
	@echo "  make prod-ps     r=gh   List running services for a region"
	@echo "  make prod-shell  r=gh   Bash shell inside a region's backend"
	@echo "  make prod-migrate r=gh  Run Alembic upgrade head for a region"
	@echo "  make prod-down   r=gh   Stop a regional stack"
	@echo "  make prod-restart r=gh  Re-apply a changed .env.production (no data loss)"
	@echo "  make prod-env-check r=gh  Show what value a var will actually get (catches stray shell exports)"
	@echo "  make prod-nuke   r=gh   WARNING: wipe all data (db/redis/rabbitmq) for a region"
	@echo ""
	@echo "  ── Git helpers ──────────────────────────────────────────────"
	@echo "  make git-fetch b=feature/x   Fetch a remote branch"
	@echo "  make git-diff  b=feature/x   Show commits + changed files vs remote branch"
	@echo "  make git-sync  b=feature/x   Fetch then merge remote branch into local"
	@echo ""
	@echo "  ── User management (dev) ────────────────────────────────────"
	@echo "  make make-admin email=u@x.com [company=x]  Grant admin rights (name the company when there are several)"
	@echo "  make make-operator email=u@x.com  Make a user an operator (the operator console)"
	@echo "  make reset-password email=u@x.com  Reset a user's password (prompts, hidden input)"
	@echo "  make activate-user email=u@x.com  Activate + verify a user's email"
	@echo "  make db_entry                  psql shell inside dev postgres"
	@echo ""
	@echo "  ── User management (production) ─────────────────────────────"
	@echo "  make prod-make-admin    r=gh email=u@x.com  Grant admin rights to a user"
	@echo "  make prod-make-operator r=gh email=u@x.com  Make a user an operator (the operator console)"
	@echo "  make prod-reset-password r=gh email=u@x.com  Reset a user's password (prompts, hidden input)"
	@echo "  make prod-activate-user r=gh email=u@x.com  Activate + verify a user's email"
	@echo "  make prod-db-entry      r=gh                psql shell inside a region's postgres"
	@echo "  make prod-backup        r=gh [label=x]      Verified database dump on this host (kept: newest 5)"
	@echo "  ── High-availability regions (infra/ha/README.md) ──────────"
	@echo "  make ha-status     r=gh   Leader, standby, lag; this VM's watcher and HAProxy"
	@echo "  make ha-switchover r=gh   Planned move of the leader to the other VM"
	@echo "  make ha-pause / ha-resume r=gh   Hold automatic failover during manual work"
	@echo "  make ha-fingerprint       Compare settings between a region's VMs"
	@echo "  make prod-migrate-email-domain r=gh old=old.org new=new.org [apply=true]  bulk-rename users.email domain (dry-run by default)"
	@echo "  make prod-change-user-email r=gh old=a@x.com new=b@x.com [apply=true]  change one user's login email (dry-run by default)"
	@echo ""
	@echo "  ── Environmental ─────────────────────────────────────────────"
	@echo "  make env-capture serial=<logger> [hours=1] [out=<path>]   Capture one vendor payload (read-only)"
	@echo ""
	@echo "  ── Deviation Tracker ─────────────────────────────────────────"
	@echo "  make dvt-link-studies [email=u@x.com] [apply=true]"
	@echo "                                 Link deviations to the studies they named by number (nightly too)."
	@echo "  make staging-dvt-link-studies | prod-dvt-link-studies r=gh   [apply=true]"
	@echo ""
	@echo "  ── Utilities ────────────────────────────────────────────────"
	@echo "  make gen-secret      Generate a secure random SECRET_KEY (hex)"
	@echo "  make gen-fernet-key  Generate a valid Fernet ENCRYPTION_KEY"
	@echo ""
	@echo "  ── Cleanup ──────────────────────────────────────────────────"
	@echo "  make clean          Remove stopped containers and dangling images"
	@echo "  make nuke           WARNING: remove all containers, volumes, images"
	@echo ""

# =============================================================================
#  Dev environment
# =============================================================================

dev:
	$(DC) up -d

dev-build:
	$(DC) up -d --build

# Keep this running in a terminal beside `make dev`: it copies each saved
# frontend file into the frontend container so the page reloads (the source is
# not bind-mounted; see infra/frontend.Dockerfile). A change to package.json or
# package-lock.json rebuilds the image. Ctrl+C stops the watch, not the app.
dev-watch:
	$(DC) watch --no-up frontend

dev-build-backend:
	$(DC) up -d --build backend

dev-down:
	$(DC) down

dev-clear:
	$(DC) down --volumes

dev-restart: dev-down dev

dev-logs:
	$(DC) logs -f

dev-ps:
	$(DC) ps

# =============================================================================
#  Service logs
# =============================================================================

be-logs:
	$(DC) logs -f backend

fe-logs:
	$(DC) logs -f frontend

worker-logs:
	$(DC) logs -f celery-worker

# =============================================================================
#  Shells
# =============================================================================

be-shell:
	$(DC) exec backend bash

fe-shell:
	$(DC) exec frontend sh

db-shell:
	$(DC) exec postgres psql -U kamilora_user -d kamilora_db

# Rebuild the frontend from scratch. Reach for this when an edit is in the
# source but not on the screen — a renamed label, a reordered tab, a new field.
#
# Turbopack's cache (.next) is the container's own volume, not a folder on the
# host, so it is emptied by removing the container and renewing its volumes;
# the rebuild puts the current source into the image.
fe-fresh:
	$(DC) rm -sf frontend
	$(DC) up -d --build --renew-anon-volumes frontend
	@echo "Wiped. 'make fe-logs' until you see 'Ready in', then hard-reload the browser."

dev-wipe-data:
	@echo "WARNING: this will truncate all business data in the dev database."
	@echo "Preserved: users, companies, user_profiles, refresh_tokens, user_groups, security_groups."
	@read -p "Are you sure? [y/N] " confirm && [ "$$confirm" = "y" ]
	$(DC) exec -T postgres psql -U kamilora_user -d kamilora_db < backend/scripts/dev/dev_wipe_except_users.sql

# =============================================================================
#  Lint / Format / Typecheck
# =============================================================================

lint-backend:
	$(DC) exec backend ruff check .

lint-frontend:
	$(DC) exec frontend npm run lint

lint:
	$(DC) exec backend ruff check .
	$(DC) exec frontend npm run lint

lint-fix-backend:
	$(DC) exec backend ruff check . --fix

# On the host: fixes made inside the container would not come back to the
# source (Compose Watch copies one way, into the container).
lint-fix-frontend:
	cd frontend && npm run lint -- --fix

lint-fix:
	$(DC) exec backend ruff check . --fix
	cd frontend && npm run lint -- --fix

format:
	$(DC) exec backend ruff format .

typecheck:
	$(DC) exec backend pyright
	$(DC) exec frontend npx tsc --noEmit

typecheck-backend:
	$(DC) exec backend pyright

typecheck-frontend:
	$(DC) exec frontend npx tsc --noEmit

frontend-build:
	$(DC) exec -e NODE_ENV=production frontend npm run build

# =============================================================================
#  Tests
# =============================================================================

test: test-be test-fe

# Backend tests without coverage, as CI runs them (8 workers here; CI uses 4
# on its smaller runners). Bytecode is cached in the container: the image sets
# PYTHONDONTWRITEBYTECODE, so otherwise every worker of every run recompiles
# the app from the bind mount.
PYTEST_FAST = $(DC) exec -e PYTHONDONTWRITEBYTECODE= -e PYTHONPYCACHEPREFIX=/tmp/pycache backend pytest

test-be:
	$(PYTEST_FAST) tests/ -q -n 8 --dist loadgroup --no-cov

test-be-module:
	$(PYTEST_FAST) tests/api/v1/$(m) -q -n 4 --dist loadgroup --no-cov

test-be-cov:
	$(DC) exec backend pytest tests/ -n 4 --dist loadgroup

test-fe:
	$(DC) exec frontend npm test -- --watchAll=false

# =============================================================================
#  Database migrations (Alembic)
#  Usage:
#    make migrate
#    make migrate-create m="add users table"
#    make migrate-downgrade
# =============================================================================

migrate:
	$(DC) exec backend alembic upgrade head

migrate-create:
	@test -n "$(m)" || (echo "ERROR: provide a message: make migrate-create m=\"your message\"" && exit 1)
	$(DC) exec backend alembic revision --autogenerate -m "$(m)"

migrate-history:
	$(DC) exec backend alembic history --verbose

migrate-downgrade:
	$(DC) exec backend alembic downgrade -1

check-heads:
	@n=$$($(DC) exec -T backend alembic heads 2>/dev/null | grep -c '(head)'); \
	if [ "$$n" -ne 1 ]; then \
	  echo "✗ Expected exactly 1 alembic head, found $$n:"; \
	  $(DC) exec -T backend alembic heads; \
	  echo "Resolve with 'alembic merge heads' (or re-parent your migration onto the current head)."; \
	  exit 1; \
	else echo "✓ single alembic head"; fi

ai-catalog:
	$(DC) exec backend python -m api.v1.ai_assistant.catalog_report $(if $(m),--module $(m),)

ai-catalog-snapshot:
	$(DC) exec backend python -m api.v1.ai_assistant.catalog_report --write-snapshot

ai-references:
	$(DC) exec backend python -m api.v1.ai_assistant.catalog_report --references

# =============================================================================
#  Staging  (mirrors production; requires infra/.env.staging on the server)
# =============================================================================

staging-build:
	# One image at a time — the staging host has ~3.8GB RAM, and plain
	# `--build` builds backend/celery-worker/celery-beat/frontend all
	# concurrently, easily exhausting memory (this is what caused the
	# "npm error Exit handler never called!" failures: npm getting
	# OOM-killed mid-install, not a corrupted build cache).
	$(DC_STAGING) build backend
	$(DC_STAGING) build celery-worker
	$(DC_STAGING) build celery-beat
	$(DC_STAGING) build frontend
	$(DC_STAGING) up -d

staging-up:
	$(DC_STAGING) up -d

staging-down:
	$(DC_STAGING) down

# Staging's monitoring agent: try monitoring changes here before production.
staging-monitoring:
	ENV_FILE=infra/.env.staging infra/monitoring/region/enable.sh staging

staging-logs:
	$(DC_STAGING) logs -f

staging-migrate:
	$(DC_STAGING) run --rm -e PYTHONPATH=/app/app backend alembic upgrade head

staging-shell:
	$(DC_STAGING) exec backend bash

staging-ps:
	$(DC_STAGING) ps

# Same idea as `prod-reset-password`: prompts for the new password (hidden),
# hashes it inside the staging backend, writes the hash via psql.
staging-reset-password:
	@test -n "$(email)" || (echo "ERROR: provide an email: make staging-reset-password email=user@example.com" && exit 1)
	@bash -c 'set -a; source infra/.env.staging; set +a; \
	  read -s -p "New password for $(email) (staging): " pw; echo; \
	  HASH=$$(printf "%s" "$$pw" | $(DC_STAGING) exec -T backend python -c "import sys; from core.security import hash_password; print(hash_password(sys.stdin.read()))" | tail -n 1); \
	  case "$$HASH" in \$$2?\$$*) ;; *) echo "ERROR: hashing failed, password not changed" >&2; exit 1;; esac; \
	  $(DC_STAGING) exec postgres psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "UPDATE users SET password = '"'"'$$HASH'"'"' WHERE email = '"'"'$(email)'"'"'; SELECT email, active, is_admin FROM users WHERE email = '"'"'$(email)'"'"';"'

staging-db-entry:
	@bash -c 'set -a; source infra/.env.staging; set +a; \
	  $(DC_STAGING) exec postgres psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

# =============================================================================
#  Production — per region  (r=<any region code>, e.g. gh)
#  Run from /opt/kamilora/<region>/repo on the production server.
#  REGION is injected into the shell environment so docker compose substitutes
#  ${REGION} in docker-compose.prod.yml; other vars come from .env.production.
# =============================================================================

# A region switched to the high-availability database layout (infra/ha/README.md)
# has HA_ENABLED=true in its infra/.env.production. Every prod target then layers
# infra/docker-compose.ha.yml on top, so nothing can bring the old single
# postgres container (and its stale volume) back by mistake. In that layout the
# compose service "postgres" is HAProxy and the database itself is "db".
# Only where the production env file exists, so a dev machine without grep
# (Windows) doesn't print an error on every make command.
HA_ENABLED := $(if $(wildcard infra/.env.production),$(shell grep -qsE '^HA_ENABLED=true([[:space:]]|\#|$$)' infra/.env.production && echo true))
PROD_FILES := -f infra/docker-compose.prod.yml $(if $(HA_ENABLED),-f infra/docker-compose.ha.yml)
PROD_DB_SERVICE := $(if $(HA_ENABLED),db,postgres)

prod-deploy:
ifndef r
	$(error Usage: make prod-deploy r=<region>)
endif
ifeq ($(HA_ENABLED),true)
	infra/ha/scripts/deploy-node.sh $(r)
else
	# One image at a time — plain `--build` builds backend/celery-worker/
	# celery-beat/frontend all concurrently, which has caused OOM failures
	# on memory-constrained regional hosts (seen on two small regional hosts and
	# staging hosts: npm/apt-get getting killed mid-install, not a
	# corrupted build cache).
	REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production build backend
	REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production build celery-worker
	REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production build celery-beat
	REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production build frontend
	$(if $(HA_ENABLED),REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production build db)
	REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production up -d
endif

prod-logs:
ifndef r
	$(error Usage: make prod-logs r=<region>)
endif
	REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production logs -f

prod-ps:
ifndef r
	$(error Usage: make prod-ps r=<region>)
endif
	REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production ps

prod-shell:
ifndef r
	$(error Usage: make prod-shell r=<region>)
endif
	REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production exec backend bash

prod-migrate:
ifndef r
	$(error Usage: make prod-migrate r=<region>)
endif
	REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production run --rm \
	  -e PYTHONPATH=/app/app backend alembic upgrade head

# The region's monitoring agent (infra/monitoring/README.md). Safe to rerun;
# it never restarts the app's containers.
prod-monitoring:
ifndef r
	$(error Usage: make prod-monitoring r=<region>)
endif
	infra/monitoring/region/enable.sh $(r)

prod-down:
ifndef r
	$(error Usage: make prod-down r=<region>)
endif
	REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production down

# Picks up a changed .env.production (e.g. a new value for a var like ENABLED_APPS)
# without touching data. Deliberately `up -d`, NOT `docker compose restart`: restart
# just relaunches the SAME container with whatever env it already had baked in — it
# does not re-read the env file. `up -d` compares current config against what's
# running and recreates only the containers that actually changed (e.g. just
# backend), leaving postgres/redis/rabbitmq — and their volumes — untouched.
prod-restart:
ifndef r
	$(error Usage: make prod-restart r=<region>)
endif
ifeq ($(HA_ENABLED),true)
	infra/ha/scripts/deploy-node.sh $(r) --restart
else
	REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production up -d
endif

# ── High-availability regions (infra/ha/README.md) ─────────────────────────
# Run on the region's VM, from /opt/kamilora/<region>/repo.

ha-status:
ifndef r
	$(error Usage: make ha-status r=<region>)
endif
	@docker exec kamilora-$(r)-postgres patronictl -c /tmp/patroni.yml list
	@echo "This VM's role-watcher:"; sed 's/^/  /' /run/kamilora-ha/$(r).state 2>/dev/null || echo "  (not running here)"
	@echo "HAProxy on this VM:"; docker exec kamilora-$(r)-pgproxy wget -qO- 'http://127.0.0.1:8404/;csv' | grep -E '^postgres,node-' | cut -d, -f2,18 | sed 's/,/: /; s/^/  /'

# Planned move of the leader (before patching a PC, or to move back after a
# failover): asks which node, then hands over cleanly with no data lost. The
# role-watchers move the app and the tunnel by themselves.
ha-switchover:
ifndef r
	$(error Usage: make ha-switchover r=<region>)
endif
	docker exec -it kamilora-$(r)-postgres patronictl -c /tmp/patroni.yml switchover

# Stop / restart automatic failover around risky manual work.
ha-pause:
ifndef r
	$(error Usage: make ha-pause r=<region>)
endif
	docker exec kamilora-$(r)-postgres patronictl -c /tmp/patroni.yml pause --wait
ha-resume:
ifndef r
	$(error Usage: make ha-resume r=<region>)
endif
	docker exec kamilora-$(r)-postgres patronictl -c /tmp/patroni.yml resume --wait

# Recreate this VM's HAProxy after HA_NODE_A_IP/HA_NODE_B_IP change (a ~1 s blip).
ha-proxy-reload:
ifndef r
	$(error Usage: make ha-proxy-reload r=<region>)
endif
	REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production up -d --no-deps --force-recreate postgres

# Fingerprint of the settings that must match on every VM of a region.
ha-fingerprint:
	@infra/ha/scripts/env-fingerprint.sh infra/.env.production

# Docker Compose gives a variable already exported in your shell precedence over
# --env-file for ${VAR} interpolation. If you (or an old `source infra/.env.production`)
# ever exported one of these names by hand, editing the file alone won't change what
# the container gets — `prod-restart`/`prod-deploy` will silently keep using the stale
# shell value. Run this after editing infra/.env.production, or whenever a value isn't
# taking effect, to see exactly what will be resolved.
prod-env-check:
ifndef r
	$(error Usage: make prod-env-check r=<region>)
endif
	@echo "Vars from infra/.env.production also exported in this shell (these win over the file):"
	@bash -c '\
	  comm -12 \
	    <(sed -n "s/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p" infra/.env.production | sort -u) \
	    <(env | sed -n "s/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p" | sort -u) \
	    | sed "s/^/  - /"'
	@echo ""
	@echo "Resolved values docker compose will actually use for region $(r):"
	@REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production config 2>/dev/null \
	  | grep -E "ENABLED_APPS|FEATURE_"

prod-nuke:
ifndef r
	$(error Usage: make prod-nuke r=<region>)
endif
	@echo "WARNING: this destroys ALL DATA (database, redis, rabbitmq) for the '$(r)' production stack. This cannot be undone."
	@read -p "Type the region name ($(r)) to confirm: " confirm && [ "$$confirm" = "$(r)" ]
	REGION=$(r) docker compose $(PROD_FILES) \
	  --env-file infra/.env.production down -v

# =============================================================================
#  Environmental
# =============================================================================

# Capture one real LiCOR Cloud response and check this build can read it.
# Read-only: polls nothing, writes nothing to the database. Saves the raw JSON
# as the fixture test_captured_payload.py holds the parser to, and names any
# sensor type or unit this build would silently discard.
# One logger reports one sensor set, so a second capture from a logger with
# different sensors is how the rest of the vendor vocabulary gets covered —
# pass out= to keep it alongside the first rather than overwriting it.
#   make env-capture serial=20978732 [hours=1] [out=<path under backend/>]
env-capture:
	@test -n "$(serial)" || (echo "ERROR: provide a logger serial: make env-capture serial=20978732" && exit 1)
	$(DC) exec -w /app backend python scripts/capture_vendor_payload.py 	  --serial $(serial) --hours $(or $(hours),1) $(if $(out),--out $(out),)

# =============================================================================
#  Deviation Tracker — link deviations to the studies they named by number
#
#  A deviation raised against a study not in Study Radar yet keeps the study's
#  number and links to the study once it is there: nightly (02:50 UTC), or now
#  with these (dry run unless apply=true; email= limits it to one company):
#
#    make dvt-link-studies          [email=you@x.com] [apply=true]
#    make staging-dvt-link-studies  [email=you@x.com] [apply=true]
#    make prod-dvt-link-studies r=gh [email=you@x.com] [apply=true]
# =============================================================================

define dvt_link_studies
	$(1) exec -T -w /app -e PYTHONPATH=/app/app backend python scripts/deviation_tracker/link_studies.py \
	  $(if $(email),--company-email $(email),) $(if $(apply),--apply,)
endef

dvt-link-studies:
	$(call dvt_link_studies,$(DC))

staging-dvt-link-studies:
	$(call dvt_link_studies,$(DC_STAGING))

# Study planner test data: logins + approved Hands-On Training for employees
# (default: the seeded demo employees). Testing only, never production.
define planner_test_training
	$(1) exec -T -w /app -e PYTHONPATH=/app/app backend python scripts/facility_planner_test_training.py \
	  --approver-email $(approver) --species $(species) \
	  $(if $(emails),--emails $(emails),) $(if $(all),--all-active,) $(if $(spread),--spread,) \
	  $(if $(technicians),--technicians,) $(if $(apply),--apply,)
endef

planner-test-training:
ifndef approver
	$(error Usage: make planner-test-training approver=you@x.com species=Rat [spread=true] [technicians=true] [emails=a@x,b@x | all=true] [apply=true])
endif
	$(call planner_test_training,$(DC))

staging-planner-test-training:
ifndef approver
	$(error Usage: make staging-planner-test-training approver=you@x.com species=Rat [spread=true] [technicians=true] [emails=a@x,b@x | all=true] [apply=true])
endif
	$(call planner_test_training,$(DC_STAGING))

prod-dvt-link-studies:
ifndef r
	$(error Usage: make prod-dvt-link-studies r=<region> [email=you@example.com] [apply=true])
endif
	$(call dvt_link_studies,$(DC_PROD))

# =============================================================================
#  Git helpers
#  Usage:
#    make git-fetch b=feature/my-branch
#    make git-diff  b=feature/my-branch
#    make git-sync  b=feature/my-branch
# =============================================================================

git-fetch:
ifndef b
	$(error provide a branch: make git-fetch b=feature/my-branch)
endif
	git fetch origin $(b)
	@echo Fetched origin/$(b). Run 'make git-diff b=$(b)' to inspect changes.

git-diff:
ifndef b
	$(error provide a branch: make git-diff b=feature/my-branch)
endif
	git log HEAD..origin/$(b) --oneline
	git diff HEAD origin/$(b) --name-only

git-sync:
ifndef b
	$(error provide a branch: make git-sync b=feature/my-branch)
endif
	git fetch origin $(b)
	git merge origin/$(b)

# =============================================================================
#  Cleanup
# =============================================================================

clean:
	docker container prune -f
	docker image prune -f

nuke:
	@echo "WARNING: this will destroy all containers, volumes and images for this project."
	@read -p "Are you sure? [y/N] " confirm && [ "$$confirm" = "y" ]
	$(DC) down -v --rmi all

nuke-keep-volume:
	@echo "WARNING: this will destroy all containers, volumes and images for this project."
	@read -p "Are you sure? [y/N] " confirm && [ "$$confirm" = "y" ]
	$(DC) down --rmi all

# =============================================================================
#  User management
#  Usage:
#    make make-admin email=user@example.com
#    make activate-user email=user@example.com
#    make reset-password email=user@example.com   (prompts for new password)
# =============================================================================

# The company: `company=<name or id>`, needed when the database holds more
# than one (Phase 15: many schools share one server). With one, it is that one.
make-admin:
	@test -n "$(email)" || (echo "ERROR: provide an email: make make-admin email=user@example.com [company=<name or id>]" && exit 1)
	$(DC) exec -T postgres psql -U kamilora_user -d kamilora_db -v ON_ERROR_STOP=1 -v email="$(email)" -v company="$(company)" -f - < infra/sql/make_admin.sql

# Operator: looks after every school from the operator console (Phase 15).
# The account must already belong to the company that runs the server.
make-operator:
	@test -n "$(email)" || (echo "ERROR: provide an email: make make-operator email=user@example.com" && exit 1)
	$(DC) exec postgres psql -U kamilora_user -d kamilora_db -c "UPDATE users SET is_operator = true WHERE email = '$(email)' AND company_id IS NOT NULL AND portal_kind IS NULL; SELECT email, is_operator, company_id FROM users WHERE email = '$(email)';"

activate-user:
	@test -n "$(email)" || (echo "ERROR: provide an email: make activate-user email=user@example.com" && exit 1)
	$(DC) exec postgres psql -U kamilora_user -d kamilora_db -c "UPDATE users SET active = true, email_verified = true WHERE email = '$(email)'; SELECT email, active, email_verified, is_admin FROM users WHERE email = '$(email)';"

# Prompts for the new password (hidden input) instead of taking it as a
# make argument, so it never lands in shell history or `ps` output. Hashing
# runs inside the backend container so it uses the app's own passlib/bcrypt
# config (see core/security.py) rather than reimplementing it here.
reset-password:
	@test -n "$(email)" || (echo "ERROR: provide an email: make reset-password email=user@example.com" && exit 1)
	@bash -c '\
	  read -s -p "New password for $(email): " pw; echo; \
	  HASH=$$(printf "%s" "$$pw" | $(DC) exec -T backend python -c "import sys; from core.security import hash_password; print(hash_password(sys.stdin.read()))" | tail -n 1); \
	  case "$$HASH" in \$$2?\$$*) ;; *) echo "ERROR: hashing failed, password not changed" >&2; exit 1;; esac; \
	  $(DC) exec postgres psql -U kamilora_user -d kamilora_db -c "UPDATE users SET password = '"'"'$$HASH'"'"' WHERE email = '"'"'$(email)'"'"'; SELECT email, active, is_admin FROM users WHERE email = '"'"'$(email)'"'"';"'


db_entry:
	$(DC) exec postgres psql -U kamilora_user -d kamilora_db

# =============================================================================
#  Production user management
#  Same as above, but region-scoped: reads POSTGRES_USER/POSTGRES_DB from that
#  region's own infra/.env.production (each region has its own DB credentials —
#  a region may use its own names, not the dev defaults kamilora_user/kamilora_db)
#  instead of hardcoding a username/database that only matches dev.
#  Usage:
#    make prod-make-admin     r=<region> email=user@example.com
#    make prod-activate-user  r=<region> email=user@example.com
#    make prod-reset-password r=<region> email=user@example.com   (prompts for new password)
#    make prod-db-entry       r=<region>
#    make prod-migrate-email-domain r=<region> old=<domain> new=<domain> [apply=true]
#    make prod-change-user-email    r=<region> old=<email> new=<email> [apply=true]
#    make prod-sop-delete-draft     r=<region> doc=<uuid> email=<email> reason="..." [apply=true]
#    make prod-sop-wipe             r=<region> [company="Name"] [keep_types=true] [apply=true]
# =============================================================================

prod-make-admin:
ifndef r
	$(error Usage: make prod-make-admin r=<region> email=user@example.com)
endif
	@test -n "$(email)" || (echo "ERROR: provide an email: make prod-make-admin r=$(r) email=user@example.com [company=<name or id>]" && exit 1)
	@bash -c 'set -a; source infra/.env.production; set +a; \
	  REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec -T $(PROD_DB_SERVICE) psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -v ON_ERROR_STOP=1 -v email="$(email)" -v company="$(company)" -f - < infra/sql/make_admin.sql'

# An operator of a region's stack: the operator console (Phase 15). The
# account must be a staff account of some school (the billing company's).
prod-make-operator:
ifndef r
	$(error Usage: make prod-make-operator r=<region> email=user@example.com)
endif
	@test -n "$(email)" || (echo "ERROR: provide an email: make prod-make-operator r=$(r) email=user@example.com" && exit 1)
	@bash -c 'set -a; source infra/.env.production; set +a; \
	  REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec $(PROD_DB_SERVICE) psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "UPDATE users SET is_operator = true WHERE email = '"'"'$(email)'"'"' AND company_id IS NOT NULL AND portal_kind IS NULL; SELECT email, is_operator, company_id FROM users WHERE email = '"'"'$(email)'"'"';"'

prod-activate-user:
ifndef r
	$(error Usage: make prod-activate-user r=<region> email=user@example.com)
endif
	@test -n "$(email)" || (echo "ERROR: provide an email: make prod-activate-user r=$(r) email=user@example.com" && exit 1)
	@bash -c 'set -a; source infra/.env.production; set +a; \
	  REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec $(PROD_DB_SERVICE) psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "UPDATE users SET active = true, email_verified = true WHERE email = '"'"'$(email)'"'"'; SELECT email, active, email_verified, is_admin FROM users WHERE email = '"'"'$(email)'"'"';"'

# Same idea as `reset-password`, region-scoped: prompts for the new password
# (hidden input, never a make argument) and hashes it inside that region's
# backend container so it matches the app's own passlib/bcrypt config.
prod-reset-password:
ifndef r
	$(error Usage: make prod-reset-password r=<region> email=user@example.com)
endif
	@test -n "$(email)" || (echo "ERROR: provide an email: make prod-reset-password r=$(r) email=user@example.com" && exit 1)
	@bash -c 'set -a; source infra/.env.production; set +a; \
	  read -s -p "New password for $(email) ($(r)): " pw; echo; \
	  HASH=$$(printf "%s" "$$pw" | REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	    exec -T backend python -c "import sys; from core.security import hash_password; print(hash_password(sys.stdin.read()))" | tail -n 1); \
	  case "$$HASH" in \$$2?\$$*) ;; *) echo "ERROR: hashing failed, password not changed" >&2; exit 1;; esac; \
	  REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec $(PROD_DB_SERVICE) psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "UPDATE users SET password = '"'"'$$HASH'"'"' WHERE email = '"'"'$(email)'"'"'; SELECT email, active, is_admin FROM users WHERE email = '"'"'$(email)'"'"';"'

prod-db-entry:
ifndef r
	$(error Usage: make prod-db-entry r=<region>)
endif
	@bash -c 'set -a; source infra/.env.production; set +a; \
	  REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec $(PROD_DB_SERVICE) psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

# Verified pg_dump of a region's database onto this host's own disk, under
# /opt/kamilora/<region>/backups/predeploy (newest 5 kept). The deploy workflow runs
# the same script before every migration; run it by hand before any risky
# manual change. Restore steps: infra/backup/README.md.
prod-backup:
ifndef r
	$(error Usage: make prod-backup r=<region> [label=before-fix])
endif
	bash infra/backup/vm/kamilora-predeploy-backup.sh $(r) $(or $(label),manual)

# Bulk-rename the domain half of users.email for a region (e.g. after an org
# switches email providers/domains). Dry-run by default -- shows what would
# change and rolls back; pass apply=true to commit. See
# backend/scripts/migrate_email_domain.sql for exactly what it touches
# (users.email only) and what it doesn't (HR/partner contact emails).
migrate-email-domain:
	@test -n "$(old)" || (echo "ERROR: provide old=<domain> new=<domain>, e.g. make migrate-email-domain old=olddomain.example new=newdomain.example" && exit 1)
	@test -n "$(new)" || (echo "ERROR: provide old=<domain> new=<domain>, e.g. make migrate-email-domain old=olddomain.example new=newdomain.example" && exit 1)
	$(DC) exec -T postgres psql -U kamilora_user -d kamilora_db \
	  -v old_domain=$(old) -v new_domain=$(new) -v apply=$(if $(apply),$(apply),false) \
	  -f - < backend/scripts/migrate_email_domain.sql

prod-migrate-email-domain:
ifndef r
	$(error Usage: make prod-migrate-email-domain r=<region> old=<domain> new=<domain>  [apply=true])
endif
	@test -n "$(old)" || (echo "ERROR: provide old=<domain> new=<domain>, e.g. make prod-migrate-email-domain r=$(r) old=olddomain.example new=newdomain.example" && exit 1)
	@test -n "$(new)" || (echo "ERROR: provide old=<domain> new=<domain>, e.g. make prod-migrate-email-domain r=$(r) old=olddomain.example new=newdomain.example" && exit 1)
	@bash -c 'set -a; source infra/.env.production; set +a; \
	  REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec -T $(PROD_DB_SERVICE) psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" \
	  -v old_domain=$(old) -v new_domain=$(new) -v apply=$(if $(apply),$(apply),false) \
	  -f - < backend/scripts/migrate_email_domain.sql'

# Change ONE user's login email (users.email), e.g. after a name change or a
# sign-up typo. Old address matched like sign-in (case-insensitive); refuses
# if it isn't found or the new one belongs to another account. Dry-run by
# default; pass apply=true to commit. See backend/scripts/change_user_email.sql
# (users.email only, not HR/partner contact emails).
change-user-email:
	@test -n "$(old)" || (echo "ERROR: provide old=<email> new=<email>, e.g. make change-user-email old=alice.smith@newdomain.example new=alice.jones@newdomain.example" && exit 1)
	@test -n "$(new)" || (echo "ERROR: provide old=<email> new=<email>, e.g. make change-user-email old=alice.smith@newdomain.example new=alice.jones@newdomain.example" && exit 1)
	$(DC) exec -T postgres psql -U kamilora_user -d kamilora_db \
	  -v old_email='$(old)' -v new_email='$(new)' -v apply=$(if $(apply),$(apply),false) \
	  -f - < backend/scripts/change_user_email.sql

prod-change-user-email:
ifndef r
	$(error Usage: make prod-change-user-email r=<region> old=<email> new=<email>  [apply=true])
endif
	@test -n "$(old)" || (echo "ERROR: provide old=<email> new=<email>, e.g. make prod-change-user-email r=$(r) old=alice.smith@newdomain.example new=alice.jones@newdomain.example" && exit 1)
	@test -n "$(new)" || (echo "ERROR: provide old=<email> new=<email>, e.g. make prod-change-user-email r=$(r) old=alice.smith@newdomain.example new=alice.jones@newdomain.example" && exit 1)
	@bash -c 'set -a; source infra/.env.production; set +a; \
	  REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec -T $(PROD_DB_SERVICE) psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" \
	  -v old_email="$(old)" -v new_email="$(new)" -v apply=$(if $(apply),$(apply),false) \
	  -f - < backend/scripts/change_user_email.sql'

# Delete one never-approved SOP draft that blocks "Make changes" (an old Odoo
# draft migrated as archived) and make the document revisable again; the next
# draft keeps the right revision number. Dry-run by default; apply=true commits.
# Refusals and what it touches: backend/scripts/sop_tracker/delete_stray_draft_version.py
# (version=<uuid> only when the document has more than one draft).
# The script is piped in from this checkout, so it needs no image rebuild.
SOP_DRAFT_ARGS = --document-id "$(doc)" --email "$(email)" --reason "$(reason)" \
  $(if $(version),--version-id "$(version)") $(if $(filter true,$(fix_order)),--fix-order) \
  $(if $(filter true,$(apply)),--apply)

sop-delete-draft:
	@test -n "$(doc)" -a -n "$(email)" -a -n "$(reason)" || (echo 'ERROR: make sop-delete-draft doc=<document uuid> email=you@x.com reason="..." [version=<uuid>] [fix_order=true] [apply=true]' && exit 1)
	$(DC) exec -T backend python - $(SOP_DRAFT_ARGS) < backend/scripts/sop_tracker/delete_stray_draft_version.py

prod-sop-delete-draft:
ifndef r
	$(error Usage: make prod-sop-delete-draft r=<region> doc=<document uuid> email=you@x.com reason="..." [version=<uuid>] [fix_order=true] [apply=true])
endif
	@test -n "$(doc)" -a -n "$(email)" -a -n "$(reason)" || (echo 'ERROR: make prod-sop-delete-draft r=$(r) doc=<document uuid> email=you@x.com reason="..." [version=<uuid>] [fix_order=true] [apply=true]' && exit 1)
	REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec -T backend python - $(SOP_DRAFT_ARGS) < backend/scripts/sop_tracker/delete_stray_draft_version.py

# One Audit Trail entry per SOP signature the Odoo migration imported
# (backend/scripts/sop_tracker/backfill_signature_audit.py). Dry run unless apply=true.
sop-backfill-signature-audit:
	$(DC) exec -T backend python - $(if $(filter true,$(apply)),--apply) < backend/scripts/sop_tracker/backfill_signature_audit.py

prod-sop-backfill-signature-audit:
ifndef r
	$(error Usage: make prod-sop-backfill-signature-audit r=<region> [apply=true])
endif
	REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec -T backend python - $(if $(filter true,$(apply)),--apply) < backend/scripts/sop_tracker/backfill_signature_audit.py

# Delete SOP Tracker's data and nothing else: documents, versions, readings,
# reading groups, snapshots, their chatter, attachments and stored files, and
# (unless keep_types=true) document types with their numbering. Every company,
# or company="Name or uuid". Dry run unless apply=true, which asks first.
# What it keeps and why: backend/scripts/sop_tracker/wipe_sop_data.py
SOP_WIPE_ARGS = $(if $(company),--company "$(company)") \
  $(if $(filter true,$(keep_types)),--keep-types) $(if $(filter true,$(apply)),--apply)
sop_wipe_confirm = $(if $(filter true,$(apply)),@read -p "Permanently delete SOP data ($(1), $(or $(company),every company))? Type yes: " c && [ "$$c" = "yes" ])

sop-wipe:
	$(call sop_wipe_confirm,dev)
	$(DC) exec -T backend python - $(SOP_WIPE_ARGS) < backend/scripts/sop_tracker/wipe_sop_data.py

staging-sop-wipe:
	$(call sop_wipe_confirm,staging)
	$(DC_STAGING) exec -T backend python - $(SOP_WIPE_ARGS) < backend/scripts/sop_tracker/wipe_sop_data.py

prod-sop-wipe:
ifndef r
	$(error Usage: make prod-sop-wipe r=<region> [company="Name or uuid"] [keep_types=true] [apply=true])
endif
	$(call sop_wipe_confirm,PRODUCTION $(r))
	REGION=$(r) docker compose $(PROD_FILES) --env-file infra/.env.production \
	  exec -T backend python - $(SOP_WIPE_ARGS) < backend/scripts/sop_tracker/wipe_sop_data.py

# =============================================================================
#  Utilities
# =============================================================================

gen-secret:
	@python3 -c "import secrets; print(secrets.token_hex(64))"

gen-fernet-key:
	@python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# Load CSVs into the dev database with a psql script (host paths, relative to
# the repo root). psql runs inside the postgres container, so the CSV folder
# and the SQL file are copied in first.
#   make import_data_dev csv_dir=backend/che_inventory_mig sql_file=backend/che_inventory_mig/import_chem_inventory.sql
#   (add company_id=<uuid> when the companies table has more than one row)
import_data_dev:
	@test -n "$(csv_dir)" -a -n "$(sql_file)" || { echo "usage: make import_data_dev csv_dir=<host dir> sql_file=<host .sql> [company_id=<uuid>]"; exit 1; }
	@test -d "$(csv_dir)" || { echo "csv_dir not found: $(csv_dir)"; exit 1; }
	@test -f "$(sql_file)" || { echo "sql_file not found: $(sql_file)"; exit 1; }
	@echo "Importing $(csv_dir) into the dev database using $(sql_file)..."
	$(DC) exec -T postgres rm -rf /tmp/import_csv /tmp/import.sql
	$(DC) cp "$(csv_dir)" postgres:/tmp/import_csv
	$(DC) cp "$(sql_file)" postgres:/tmp/import.sql
	$(DC) exec -T postgres psql -U kamilora_user -d kamilora_db -v ON_ERROR_STOP=1 -v csv_dir=/tmp/import_csv $(if $(company_id),-v company_id=$(company_id)) -f /tmp/import.sql


# shellcheck shell=bash
# Shared helpers for the Kamilora backup scripts. Sourced, never run directly.

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

# Region names become container and directory names, so keep them to plain
# lower-case letters (us, au, uae, kenya, ke).
check_region() {
  [[ "${1:-}" =~ ^[a-z]{2,8}$ ]] || die "region must be lower-case letters, e.g. us, au, uae, kenya (got '${1:-}')"
}

# Report a job's result to its Uptime Kuma push monitor, if one is configured.
# Never fails the job: monitoring trouble must not mask a good backup.
kuma_push() {
  local status="$1" msg="$2"
  [ -n "${KUMA_PUSH_URL:-}" ] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null -G "$KUMA_PUSH_URL" \
    --data-urlencode "status=$status" --data-urlencode "msg=$msg" \
    || log "warning: could not reach Uptime Kuma"
}

human_size() { numfmt --to=iec --suffix=B "$1" 2>/dev/null || printf '%sB' "$1"; }

#!/usr/bin/env bash
# Run a browser-QA flow inside the pinned Playwright image.
#
# Why Docker: headless Chromium needs system libraries (libnss3, libnspr4, …)
# that aren't on the host, and installing them needs sudo. The official
# Playwright image ships the browsers + all deps. We mount this dir and use the
# image's pre-installed browsers via PLAYWRIGHT_BROWSERS_PATH, and --network host
# so the container can reach the dev app on localhost.
#
# Usage:   qa/run.sh <flow>            e.g.  qa/run.sh synapse
#          WAIT=30 qa/run.sh chatter   (WAIT = seconds to idle first, to let the
#                                        per-IP auth rate-limit window clear)
#
# Prereqs: the dev stack is up (make dev) and qa/config.local.json exists.
set -euo pipefail

FLOW="${1:?usage: qa/run.sh <flow-name>   (see qa/flows/)}"
DIR="$(cd "$(dirname "$0")" && pwd)"
IMAGE="mcr.microsoft.com/playwright:v1.60.0-noble"   # MUST match playwright version in package.json

if [ ! -f "$DIR/config.local.json" ]; then
  echo "✗ qa/config.local.json missing — copy qa/config.example.json and fill in creds." >&2
  exit 1
fi
if [ ! -d "$DIR/node_modules/playwright" ]; then
  echo "• installing playwright (one-time)…"
  (cd "$DIR" && npm install --silent)
fi

exec docker run --rm --network host \
  --user "$(id -u):$(id -g)" \
  -v "$DIR":/work -w /work \
  -e "WAIT=${WAIT:-0}" \
  -e PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
  -e HOME=/work \
  "$IMAGE" node "flows/${FLOW}.mjs"

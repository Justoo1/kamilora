FROM node:20-alpine AS base

# ---------------------------------------------------------------
FROM base AS deps
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json* ./
# `npm ci` installs both deps and devDeps regardless of NODE_ENV. The
# trailing `test` fails the build here (instead of cryptically at
# `next build`) if the `next` binary is somehow missing, and changing
# this instruction also busts any stale/poisoned `npm ci` build-cache
# layer on persistent (self-hosted) runners.
#
# Built to survive a slow or congested link (us, 2026-11-20: ~550 ms to the
# gateway; npm died with "Exit handler never called!"):
# - npm's download cache lives in a BuildKit cache mount that outlives this
#   layer, so a rebuild (new lockfile, pruned build cache) fetches only what
#   changed; --prefer-offline uses it before the network.
# - each package gets 5 retries and up to 10 minutes instead of failing the
#   build on its first timeout; 6 parallel downloads instead of 15.
RUN --mount=type=cache,target=/root/.npm \
    npm ci --prefer-offline --no-audit --no-fund \
      --fetch-retries=5 --fetch-retry-mintimeout=20000 \
      --fetch-retry-maxtimeout=120000 --fetch-timeout=600000 --maxsockets=6 \
    && test -x node_modules/.bin/next

# ---------------------------------------------------------------
# Dev stage — source is mounted as a volume; this just pre-installs deps.
# Binds to 0.0.0.0 so the dev server is reachable from outside the container.
# File-watch polling is enabled via TURBOPACK_DEV_POLL_INTERVAL in compose.
FROM base AS dev
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
ENV NEXT_TELEMETRY_DISABLED=1
EXPOSE 3000
# If the node_modules anonymous volume is empty or stale (common after
# `docker compose down -v` or a first-run on a new machine), the `next`
# binary won't exist and `npm run dev` will fail with "next: not found".
# This guard re-installs deps from the mounted package-lock.json before
# starting the dev server, making the container self-healing.
CMD ["sh", "-c", "[ ! -f node_modules/.bin/next ] && npm ci; exec npx next dev -H 0.0.0.0"]

# ---------------------------------------------------------------
FROM base AS builder
WORKDIR /app
# Copy source first, THEN the deps-stage node_modules, so the clean
# install always wins even if a host node_modules leaks into the build
# context (otherwise `next` can get clobbered → "next: not found").
COPY frontend/ .
COPY --from=deps /app/node_modules ./node_modules

# Build-time arg so CI/CD can override; baked into the image layer
ARG NEXT_TELEMETRY_DISABLED=1
ENV NEXT_TELEMETRY_DISABLED=${NEXT_TELEMETRY_DISABLED}

# NEXT_PUBLIC_* vars are compiled into the client JS bundle at build time — Next.js reads
# process.env.NEXT_PUBLIC_* during `next build` itself, not at container runtime. Setting these
# only in docker-compose's `environment:` block (a runtime thing) has no effect on the already-built
# static output, which is why they must be passed as build ARGs and exported as ENV here instead.
ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_BRAND
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL}
ENV NEXT_PUBLIC_BRAND=${NEXT_PUBLIC_BRAND}

RUN npm run build

# ---------------------------------------------------------------
FROM base AS production
WORKDIR /app

ENV NODE_ENV=production

RUN addgroup --system --gid 1001 nodejs \
 && adduser  --system --uid 1001 nextjs

COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs

EXPOSE 3000

CMD ["node", "server.js"]

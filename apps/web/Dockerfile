# Alternative self-hosted deploy path. The canonical deploy is Vercel
# (.github/workflows/deploy.yml, web-deploy job) — this exists for anyone
# who wants to self-host instead. Build context is the repo root (pnpm
# workspace: package.json + pnpm-lock.yaml + pnpm-workspace.yaml all live
# there). Build with:
#   docker build -f apps/web/Dockerfile \
#     --build-arg NEXT_PUBLIC_API_URL=https://api.example.com \
#     -t aidirector-web .

# ─── Stage 1: workspace dependencies ─────────────────────────────────────────
FROM node:20-alpine AS deps
WORKDIR /app

RUN corepack enable && corepack prepare pnpm@9.12.0 --activate

# Copy only manifests first so this layer is cached as long as deps don't
# change. pnpm needs every workspace member's package.json present to
# reconcile against the lockfile, even though --filter below only installs
# @aidirector/web's own dependency subgraph.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json ./apps/web/package.json
COPY infra/package.json ./infra/package.json

# node-linker=hoisted (npm-style flat node_modules, no pnpm symlinks) only
# for this build. Next.js's standalone output tracer has a known bug where
# it copies pnpm's `.pnpm`-store symlinks verbatim into .next/standalone
# without adjusting for the extra nesting depth, producing dangling links
# and a runtime "Cannot find module 'next'" — confirmed by actually running
# the built image, not just building it. Hoisting sidesteps the bug
# entirely by never creating those symlinks in the first place. Scoped to
# this RUN only (env var, not a repo-wide .npmrc change) so it doesn't
# affect local dev or any other install in the workspace.
RUN NPM_CONFIG_NODE_LINKER=hoisted pnpm install --frozen-lockfile --filter @aidirector/web...

# ─── Stage 2: build ───────────────────────────────────────────────────────────
FROM node:20-alpine AS builder
WORKDIR /app

RUN corepack enable && corepack prepare pnpm@9.12.0 --activate

# Hoisted install puts everything at the workspace root — apps/web/node_modules
# doesn't exist. Node's module resolution walks up from apps/web/ to find it here.
COPY --from=deps /app/node_modules ./node_modules
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/ ./apps/web/

# NEXT_PUBLIC_* values are baked into the client bundle at build time (not
# read at runtime) — real values must be supplied as build args, not just
# container env vars. NEXT_OUTPUT_STANDALONE switches next.config.ts's
# output mode on only for this build (the Vercel path doesn't want it).
ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_SENTRY_DSN
ARG NEXT_PUBLIC_FIREBASE_API_KEY
ARG NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN
ARG NEXT_PUBLIC_FIREBASE_PROJECT_ID
ARG NEXT_PUBLIC_FIREBASE_APP_ID
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_PUBLIC_SENTRY_DSN=$NEXT_PUBLIC_SENTRY_DSN \
    NEXT_PUBLIC_FIREBASE_API_KEY=$NEXT_PUBLIC_FIREBASE_API_KEY \
    NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=$NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN \
    NEXT_PUBLIC_FIREBASE_PROJECT_ID=$NEXT_PUBLIC_FIREBASE_PROJECT_ID \
    NEXT_PUBLIC_FIREBASE_APP_ID=$NEXT_PUBLIC_FIREBASE_APP_ID \
    NEXT_OUTPUT_STANDALONE=true \
    NEXT_TELEMETRY_DISABLED=1

WORKDIR /app/apps/web
RUN pnpm build

# ─── Stage 3: runtime ─────────────────────────────────────────────────────────
FROM node:20-alpine AS runtime
WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

# outputFileTracingRoot (next.config.ts) is pinned to apps/web itself, so
# the standalone bundle is self-contained — server.js lands at the bundle
# root, no repo-root nesting to unwind here.
RUN addgroup -S aidirector && adduser -S aidirector -G aidirector

COPY --from=builder --chown=aidirector:aidirector /app/apps/web/public ./public
COPY --from=builder --chown=aidirector:aidirector /app/apps/web/.next/standalone ./
COPY --from=builder --chown=aidirector:aidirector /app/apps/web/.next/static ./.next/static

USER aidirector
EXPOSE 3000

CMD ["node", "server.js"]

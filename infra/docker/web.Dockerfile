# syntax=docker/dockerfile:1.7
# Next.js apps (admin / storefront). Build context: repository root.
#   docker build -f infra/docker/web.Dockerfile --build-arg APP=storefront --target prod .

ARG NODE_VERSION=22

FROM node:${NODE_VERSION}-alpine AS base
ENV PNPM_HOME=/pnpm PATH="/pnpm:$PATH" NEXT_TELEMETRY_DISABLED=1
RUN corepack enable
WORKDIR /repo/web

# --- dependencies (locked) ----------------------------------------------
FROM base AS deps
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml web/.npmrc ./
COPY web/apps/admin/package.json apps/admin/
COPY web/apps/storefront/package.json apps/storefront/
COPY web/packages/config/package.json packages/config/
COPY web/packages/ui/package.json packages/ui/
COPY web/packages/api-client/package.json packages/api-client/
RUN --mount=type=cache,id=pnpm,target=/pnpm/store pnpm install --frozen-lockfile

# --- development (source is bind-mounted) ------------------------------
FROM deps AS dev
ARG APP
ENV APP=${APP}
COPY web/ ./
CMD ["sh", "-c", "pnpm --filter @platform/${APP} dev --hostname 0.0.0.0"]

# --- production build ---------------------------------------------------
FROM deps AS build
ARG APP
COPY web/ ./
RUN pnpm --filter "@platform/${APP}" build && mkdir -p apps/${APP}/public

FROM node:${NODE_VERSION}-alpine AS prod
ARG APP
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0
WORKDIR /app
RUN addgroup -S app && adduser -S app -G app
COPY --from=build --chown=app:app /repo/web/apps/${APP}/.next/standalone ./
COPY --from=build --chown=app:app /repo/web/apps/${APP}/.next/static ./apps/${APP}/.next/static
COPY --from=build --chown=app:app /repo/web/apps/${APP}/public ./apps/${APP}/public
USER app
ENV APP_DIR=apps/${APP}
CMD ["sh", "-c", "node ${APP_DIR}/server.js"]

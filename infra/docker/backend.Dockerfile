# syntax=docker/dockerfile:1.7
# Django API / Celery image. Build context: repository root.

ARG PYTHON_VERSION=3.12

FROM python:${PYTHON_VERSION}-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
RUN groupadd --system app && useradd --system --gid app --home /app app
WORKDIR /app

# --- production dependencies (locked) ------------------------------------
FROM base AS deps
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project

# --- development image (adds test/lint tools; source is bind-mounted) ---
FROM deps AS dev
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project
COPY backend/ ./
USER app
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]

# --- production image ----------------------------------------------------
FROM deps AS prod
COPY backend/ ./
ENV DJANGO_SETTINGS_MODULE=config.settings.prod
# Placeholders exist only for this build step (not baked into the image); the real
# secrets are required at runtime and the prod settings refuse to start without them.
RUN DJANGO_SKIP_DOTENV=1 DJANGO_SECRET_KEY=build-only DATABASE_URL=postgres://u:p@localhost/db \
    MFA_ENCRYPTION_KEY=build-only-placeholder PAYMENT_ENCRYPTION_KEY=build-only-placeholder \
    python manage.py collectstatic --noinput >/dev/null \
 && chown -R app:app /app
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"
CMD ["gunicorn", "config.asgi:application", "-k", "uvicorn.workers.UvicornWorker", \
     "--bind", "0.0.0.0:8000", "--workers", "4", "--access-logfile", "-", "--forwarded-allow-ips", "*"]

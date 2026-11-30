"""Gunicorn settings for the API container (uvicorn ASGI workers). Tunable by environment.

Sizing: WEB_CONCURRENCY workers per container (default 2 x CPU + 1, capped at 8). Scale out with
more containers rather than very large worker counts; PostgreSQL connections grow with workers
(see docs/operations.md)."""

import multiprocessing
import os

bind = os.environ.get("GUNICORN_BIND", "0.0.0.0:8000")
worker_class = "uvicorn.workers.UvicornWorker"
workers = int(os.environ.get("WEB_CONCURRENCY", min(multiprocessing.cpu_count() * 2 + 1, 8)))
# Requests that run longer than this are killed (checkout and PDF generation finish in < 5 s).
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "30"))
graceful_timeout = int(os.environ.get("GUNICORN_GRACEFUL_TIMEOUT", "25"))
keepalive = 5
# Recycle workers periodically to cap memory growth from long-lived processes.
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "2000"))
max_requests_jitter = 200
accesslog = "-"
errorlog = "-"
# Nginx is the only client; it sets X-Forwarded-* (Django still validates hosts itself).
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "*")

from .base import *  # noqa: F403
from .base import env

DEBUG = env.bool("DJANGO_DEBUG", default=True)
AUTH_COOKIE_SECURE = env.bool("AUTH_COOKIE_SECURE", default=False)
PUBLIC_URL_SCHEME = env("PUBLIC_URL_SCHEME", default="http")
API_DOCS_ENABLED = True

if env.bool("USE_LOCMEM_CACHE", default=False):
    # Single-process dev without Redis. Not shared between processes.
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

if env.bool("CELERY_EAGER", default=False):
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_TASK_EAGER_PROPAGATES = True

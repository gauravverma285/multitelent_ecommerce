from .base import *  # noqa: F403
from .base import MEDIA_ROOT, MEDIA_URL, STORAGES, env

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

if env.bool("USE_LOCAL_MEDIA", default=True):
    # Local development without S3: media on disk, served by Django at /media/ (DEBUG only).
    STORAGES = {
        **STORAGES,
        "media": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": str(MEDIA_ROOT), "base_url": MEDIA_URL},
        },
        # Private files (e.g. downloadable product deliverables): on disk, never served.
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": str(MEDIA_ROOT.parent / "private")},
        },
    }

# Local development: online payments run through the simulator unless a store sets real keys.
PAYMENTS_SIMULATOR = env.bool("PAYMENTS_SIMULATOR", default=True)
# A local test receiver (http://127.0.0.1:...) may receive webhooks in development.
WEBHOOKS_ALLOW_PRIVATE_TARGETS = env.bool("WEBHOOKS_ALLOW_PRIVATE_TARGETS", default=True)

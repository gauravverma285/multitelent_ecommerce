"""Test settings.

Tests MUST run against PostgreSQL with a role that is neither superuser nor
BYPASSRLS, otherwise Row Level Security is silently skipped. A guard test in
tests/test_db_role.py fails the suite if that is not the case.
"""

import os

os.environ["DJANGO_SKIP_DOTENV"] = "1"
os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-secret-key-not-for-production")
os.environ.setdefault(
    "DATABASE_URL",
    os.environ.get("TEST_DATABASE_URL", "postgres://commerce:commerce@localhost:5432/commerce"),
)

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from .base import *  # noqa: F403

DEBUG = False
API_DOCS_ENABLED = True
AUTH_COOKIE_SECURE = False
PUBLIC_URL_SCHEME = "http"
PLATFORM_ROOT_DOMAIN = "localhost"
PLATFORM_CONSOLE_HOSTS = ["console.localhost"]

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "media": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
        "OPTIONS": {"base_url": "/media/"},
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only
LOG_JSON = False
LOGGING = {"version": 1, "disable_existing_loggers": False}

# Throwaway RSA key generated per test session (never written to disk).
_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWT_SIGNING_KEY = _key.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
).decode()
JWT_SIGNING_KEY_ID = "test-1"

PAYMENTS_SIMULATOR = True

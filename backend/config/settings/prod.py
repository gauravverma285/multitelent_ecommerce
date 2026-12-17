from .base import *  # noqa: F403
from .base import MEDIA_URL, STORAGES, env

DEBUG = False
AUTH_COOKIE_SECURE = True
PUBLIC_URL_SCHEME = "https"

SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^readyz$"]
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)
# Off by default: stores use their own custom domains, and includeSubDomains on a store's apex
# domain would force HTTPS on every other subdomain the store owner runs (mail, blog, ...).
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False)
SECURE_HSTS_PRELOAD = env.bool("SECURE_HSTS_PRELOAD", default=False)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

if TRUST_X_FORWARDED_HOST:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("TRUST_X_FORWARDED_HOST must never be enabled in production.")

PLATFORM_MFA_REQUIRED_DEFAULT = env.bool("PLATFORM_MFA_REQUIRED_DEFAULT", default=True)
if not MFA_ENCRYPTION_KEY:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("MFA_ENCRYPTION_KEY is required in production.")

if not EMAIL_ENCRYPTION_KEY:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("EMAIL_ENCRYPTION_KEY is required in production.")
if STORE_SMTP_ALLOW_PRIVATE_HOSTS:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("STORE_SMTP_ALLOW_PRIVATE_HOSTS must be off in production.")
if not PAYMENT_ENCRYPTION_KEY:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("PAYMENT_ENCRYPTION_KEY is required in production.")
if WEBHOOKS_ALLOW_PRIVATE_TARGETS:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("WEBHOOKS_ALLOW_PRIVATE_TARGETS must be off in production.")

if PAYMENTS_SIMULATOR:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("PAYMENTS_SIMULATOR must never be enabled in production.")

# `check --deploy` items that are deliberate:
# - security.W003: Django's CSRF middleware is not used; cookie-authenticated API calls are
#   protected by the double-submit X-CSRF-Token check in the auth layer (see ADR 0002).
# - security.W021: HSTS preload is opt-in (SECURE_HSTS_PRELOAD=true) once the domain owner has
#   confirmed every subdomain serves HTTPS; preloading is hard to undo.
# - security.W005: includeSubDomains is opt-in (SECURE_HSTS_INCLUDE_SUBDOMAINS=true), see above.
# - drf_spectacular.W001: operationId clashes only exist in the combined schema; the published
#   per-namespace schemas (scripts/export_openapi.sh) are generated strictly in CI.
SILENCED_SYSTEM_CHECKS = [
    *SILENCED_SYSTEM_CHECKS,  # noqa: F405
    "security.W003",
    "drf_spectacular.W001",
    *([] if SECURE_HSTS_PRELOAD else ["security.W021"]),
    *([] if SECURE_HSTS_INCLUDE_SUBDOMAINS else ["security.W005"]),
]

# Optional error reporting: set SENTRY_DSN to enable. No personal data is sent.
SENTRY_DSN = env("SENTRY_DSN", default="")
if SENTRY_DSN:
    import sentry_sdk

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=env("SENTRY_ENVIRONMENT", default="production"),
        traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.0),
        send_default_pii=False,
    )


# Single-server deployments without S3 (USE_LOCAL_MEDIA=true): public media (page-builder and
# product images) on a volume that the deployment's proxy serves read-only at /media/; private
# files (downloadable products) in a separate directory that is never served (Django streams them
# to entitled customers only). Default stays S3.
if env.bool("USE_LOCAL_MEDIA", default=False):
    STORAGES = {
        **STORAGES,
        "media": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": env("LOCAL_MEDIA_ROOT"), "base_url": MEDIA_URL},
        },
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": env("LOCAL_PRIVATE_ROOT")},
        },
    }

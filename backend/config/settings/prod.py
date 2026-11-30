from .base import *  # noqa: F403
from .base import env

DEBUG = False
AUTH_COOKIE_SECURE = True
PUBLIC_URL_SCHEME = "https"

SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^readyz$"]
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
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

if not PAYMENT_ENCRYPTION_KEY:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("PAYMENT_ENCRYPTION_KEY is required in production.")
if PAYMENTS_SIMULATOR:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("PAYMENTS_SIMULATOR must never be enabled in production.")

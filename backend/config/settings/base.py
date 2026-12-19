"""Base settings shared by every environment.

All secrets and environment-specific values come from environment variables.
Nothing tenant-specific is configured here: tenants live in the database.
"""

from datetime import timedelta
from pathlib import Path

import environ
from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
# Tests set DJANGO_SKIP_DOTENV so a developer's local .env can never change what is tested.
if not env.bool("DJANGO_SKIP_DOTENV", default=False):
    environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)

# Host validation is performed by core.middleware.tenant.TenantContextMiddleware,
# which only accepts the console host(s) and verified TenantDomain rows. Django's
# own ALLOWED_HOSTS check cannot know about tenant custom domains, so it is
# opened here and the tenant resolver acts as the allow-list.
ALLOWED_HOSTS = ["*"]

# ---------------------------------------------------------------------------
# Platform domain configuration
# ---------------------------------------------------------------------------
PLATFORM_ROOT_DOMAIN = env("PLATFORM_ROOT_DOMAIN", default="localhost")
PLATFORM_CONSOLE_HOSTS = env.list(
    "PLATFORM_CONSOLE_HOSTS", default=[f"console.{PLATFORM_ROOT_DOMAIN}"]
)
# Subdomains a tenant can never claim.
RESERVED_TENANT_SLUGS = {
    "admin",
    "api",
    "app",
    "auth",
    "cdn",
    "console",
    "dashboard",
    "docs",
    "help",
    "mail",
    "platform",
    "root",
    "seller",
    "sellers",
    "static",
    "status",
    "support",
    "www",
}
# Scheme used when building links in emails (verification, password reset).
PUBLIC_URL_SCHEME = env("PUBLIC_URL_SCHEME", default="https")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",  # AbstractBaseUser + password hashing only
    "django.contrib.staticfiles",
    "rest_framework",
    "django_filters",
    "drf_spectacular",
    "core",
    "apps.tenancy",
    "apps.accounts",
    "apps.rbac",
    "apps.modules",
    "apps.audit",
    "apps.notifications",
    "apps.subscriptions",
    "apps.platform_ops",
    "apps.support",
    "apps.builder",
    "apps.catalog",
    "apps.inventory",
    "apps.customers",
    "apps.payments",
    "apps.tax",
    "apps.policies",
    "apps.orders",
    "apps.marketplace",
    "apps.promotions",
    "apps.pos",
    "apps.integrations",
    "apps.webhooks",
    "apps.whatsapp",
    "apps.loyalty",
    "apps.gift_cards",
    "apps.referrals",
    "apps.campaigns",
    "apps.public_api",
    "apps.analytics",
    "apps.ai",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.request_id.RequestIDMiddleware",
    "django.middleware.common.CommonMiddleware",
    "core.middleware.tenant.TenantContextMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
# The application role MUST NOT be a superuser and MUST NOT have BYPASSRLS.
# Row Level Security is FORCEd on tenant tables, so even the table owner is
# subject to the tenant policies. See docs/adr/0003-row-level-security.md.
DATABASES = {"default": env.db("DATABASE_URL")}
# 0 = close each connection at the end of its request. Persistent connections leak under ASGI
# (requests run on varying threads, each keeping its own connection) and under the threaded dev
# server, until PostgreSQL runs out of slots. Pool outside Django instead (PgBouncer, transaction
# mode; the RLS tenant setting is transaction-local, so pooling is safe).
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=0)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Cache / Redis
# ---------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": "commerce",
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
    }
}

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS: list[str] = []  # Django's session auth is not used.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
# Email uniqueness is enforced per (tenant, principal_type) with partial unique
# constraints, which Django's auth check cannot see.
SILENCED_SYSTEM_CHECKS = ["auth.W004"]

JWT_ISSUER = env("JWT_ISSUER", default="commerce-platform")
JWT_ALGORITHM = "RS256"
# Active signing key: PEM text in JWT_SIGNING_KEY, or a file at JWT_SIGNING_KEY_PATH.
JWT_SIGNING_KEY = env("JWT_SIGNING_KEY", default="")
JWT_SIGNING_KEY_PATH = env("JWT_SIGNING_KEY_PATH", default=str(BASE_DIR / ".keys" / "jwt.pem"))
JWT_SIGNING_KEY_ID = env("JWT_SIGNING_KEY_ID", default="dev-1")
# Additional public keys still accepted for verification during rotation:
# JSON object {"kid": "/path/to/public.pem"}.
JWT_VERIFICATION_KEYS = env.json("JWT_VERIFICATION_KEYS", default={})
ACCESS_TOKEN_TTL = timedelta(minutes=env.int("ACCESS_TOKEN_TTL_MINUTES", default=10))
REFRESH_TOKEN_TTL = timedelta(days=env.int("REFRESH_TOKEN_TTL_DAYS", default=30))
REFRESH_FAMILY_MAX_AGE = timedelta(days=env.int("REFRESH_FAMILY_MAX_AGE_DAYS", default=90))
ONE_TIME_TOKEN_TTL = {
    "email_verify": timedelta(hours=48),
    "password_reset": timedelta(hours=1),
}
AUTH_COOKIE_SECURE = env.bool("AUTH_COOKIE_SECURE", default=True)
AUTH_COOKIE_SAMESITE = "Lax"
LOGIN_LOCKOUT_THRESHOLD = env.int("LOGIN_LOCKOUT_THRESHOLD", default=5)
# Default for the platform setting "security.platform_mfa_required" (prod overrides to True).
PLATFORM_MFA_REQUIRED_DEFAULT = env.bool("PLATFORM_MFA_REQUIRED_DEFAULT", default=False)
# Fernet key (urlsafe base64, 32 bytes) for encrypting TOTP secrets at rest.
# If unset, a key is derived from SECRET_KEY (development only; prod requires it).
MFA_ENCRYPTION_KEY = env("MFA_ENCRYPTION_KEY", default="")
# Older keys that can still decrypt during a rotation (core.crypto, rotate_encryption_keys).
MFA_ENCRYPTION_OLD_KEYS = env.list("MFA_ENCRYPTION_OLD_KEYS", default=[])
MFA_TOKEN_TTL_SECONDS = 300
# Fernet key for payment-provider secrets at rest (Razorpay key / webhook secrets).
# If unset, a key is derived from SECRET_KEY (development only; prod requires it).
PAYMENT_ENCRYPTION_KEY = env("PAYMENT_ENCRYPTION_KEY", default="")
PAYMENT_ENCRYPTION_OLD_KEYS = env.list("PAYMENT_ENCRYPTION_OLD_KEYS", default=[])
# HMAC key that finds gift cards by their code (Phase 14). Empty = SECRET_KEY. Never change it
# once cards exist: every issued card would stop being found (docs/operations.md, "Keys").
GIFT_CARD_CODE_KEY = env("GIFT_CARD_CODE_KEY", default="")
# Development / CI payment simulator (drives the real signature checks without Razorpay keys).
# Production refuses to start with it enabled.
PAYMENTS_SIMULATOR = env.bool("PAYMENTS_SIMULATOR", default=False)
# AI assistant (Phase 10, module "ai"): Anthropic API. Server-side only; never sent to browsers.
# Unset key = the assistant reports "not configured" (no calls are made).
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", default="")
AI_MODEL = env("AI_MODEL", default="claude-opus-5-5")
AI_DAILY_LIMIT = env.int("AI_DAILY_LIMIT", default=100)  # requests per store per day
LOGIN_LOCKOUT_WINDOW = timedelta(minutes=env.int("LOGIN_LOCKOUT_MINUTES", default=15))

# ---------------------------------------------------------------------------
# DRF / OpenAPI
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.JWTAuthentication"],
    # Deny by default: public endpoints must opt in with AllowAny.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],  # uploads opt in per view
    "DEFAULT_PAGINATION_CLASS": "core.api.pagination.DefaultCursorPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "core.api.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_RATES": {
        "auth_login": env("THROTTLE_AUTH_LOGIN", default="20/min"),
        "auth_register": env("THROTTLE_AUTH_REGISTER", default="10/hour"),
        "auth_refresh": env("THROTTLE_AUTH_REFRESH", default="60/min"),
        "auth_password": env("THROTTLE_AUTH_PASSWORD", default="10/hour"),
        "guest_checkout": env("THROTTLE_GUEST_CHECKOUT", default="10/hour"),
        "guest_order": env("THROTTLE_GUEST_ORDER", default="120/hour"),
        "public_api": env("THROTTLE_PUBLIC_API", default="120/min"),
        "courier_updates": env("THROTTLE_COURIER_UPDATES", default="600/min"),
        "whatsapp_webhook": env("THROTTLE_WHATSAPP_WEBHOOK", default="600/min"),
        "razorpayx_webhook": env("THROTTLE_RAZORPAYX_WEBHOOK", default="600/min"),
        "gift_card_check": env("THROTTLE_GIFT_CARD_CHECK", default="10/hour"),
    },
    "UNAUTHENTICATED_USER": "django.contrib.auth.models.AnonymousUser",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

API_DOCS_ENABLED = env.bool("API_DOCS_ENABLED", default=DEBUG)
SPECTACULAR_SETTINGS = {
    "TITLE": "Commerce Platform API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": r"/api/v1/(platform|admin|store)",
    "ENUM_NAME_OVERRIDES": {
        "PolicyKindEnum": "apps.policies.models.StorePolicy.Kind",
        "PayoutMethodEnum": "apps.marketplace.models.Payout.Method",
        "PayoutDestinationMethodEnum": [("bank", "bank"), ("upi", "upi")],
        "TenantStatusEnum": "apps.tenancy.models.Tenant.Status",
        "TenantStatusChangeEnum": [
            ("active", "Active"),
            ("suspended", "Suspended"),
            ("deactivated", "Deactivated"),
        ],
        "TicketStatusEnum": "apps.support.models.Ticket.Status",
        "GiftCardStatusEnum": "apps.gift_cards.models.GiftCard.Status",
        "ReferralStatusEnum": "apps.referrals.models.Referral.Status",
        "ReferralRewardEnum": "apps.referrals.models.Reward",
        "MarketingChannelEnum": "apps.campaigns.models.Channel",
        "ConsentSourceEnum": "apps.campaigns.models.MarketingConsent.Source",
        "SegmentRuleKindEnum": "apps.campaigns.services.RULE_CHOICES",
        "CampaignStatusEnum": "apps.campaigns.models.Campaign.Status",
        "CampaignWhatsAppParamEnum": "apps.campaigns.whatsapp_sending.PARAM_CHOICES",
        "SubscriptionStatusEnum": "apps.subscriptions.models.Subscription.Status",
        "DomainVerificationStatusEnum": "apps.tenancy.models.TenantDomain.Verification",
        "UserStatusEnum": "apps.accounts.models.User.Status",
        "ProductStatusEnum": "apps.catalog.models.Product.Status",
        "ProductTypeEnum": "apps.catalog.models.Product.Type",
        "AttributeTypeEnum": "apps.catalog.models.Attribute.Type",
        "CustomizationKindEnum": "apps.catalog.models.CustomizationField.Kind",
        "OrderStatusEnum": "apps.orders.models.Order.Status",
        "ReviewStatusEnum": "apps.orders.models.Review.Status",
        "CouponKindEnum": "apps.promotions.models.Coupon.Kind",
        "CouponAppliesToEnum": "apps.promotions.models.Coupon.AppliesTo",
        "ApiKeyStatusEnum": [("active", "Active"), ("expired", "Expired"), ("revoked", "Revoked")],
        "PublicOrderStatusEnum": [
            ("processing", "Processing"),
            ("packed", "Packed"),
            ("out_for_delivery", "Out for delivery"),
            ("delivered", "Delivered"),
        ],
        "WebhookDeliveryStatusEnum": "apps.webhooks.models.WebhookDelivery.Status",
        "ShipmentUpdateStatusEnum": [
            ("out_for_delivery", "Out for delivery"),
            ("delivered", "Delivered"),
        ],
    },
}

# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = None
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "UTC"
CELERY_BEAT_SCHEDULE = {
    "publish-scheduled-pages": {
        "task": "apps.builder.tasks.publish_scheduled_pages",
        "schedule": 60.0,
    },
    "release-expired-reservations": {
        "task": "apps.inventory.tasks.release_expired_reservations",
        "schedule": 60.0,
    },
    "cancel-unpaid-orders": {
        "task": "apps.orders.tasks.cancel_unpaid_orders",
        "schedule": 60.0,
    },
    "abandoned-cart-reminders": {
        "task": "apps.promotions.tasks.send_cart_reminders",
        "schedule": 15 * 60.0,
    },
    "low-stock-digest": {
        "task": "apps.inventory.tasks.send_low_stock_digests",
        "schedule": crontab(hour=6, minute=0),
    },
    "ops-heartbeat": {
        "task": "apps.platform_ops.tasks.ops_heartbeat",
        "schedule": 60.0,
    },
    "send-due-webhooks": {
        "task": "apps.webhooks.tasks.send_due_webhooks",
        "schedule": 60.0,
    },
    "prune-webhook-events": {
        "task": "apps.webhooks.tasks.prune_webhook_events",
        "schedule": crontab(hour=3, minute=30),
    },
    "track-courier-shipments": {
        "task": "apps.orders.tasks.track_courier_shipments",
        "schedule": crontab(minute=20, hour="*/2"),
    },
    "prune-integration-calls": {
        "task": "apps.integrations.tasks.prune_integration_calls",
        "schedule": crontab(hour=3, minute=15),
    },
    "fetch-razorpay-settlements": {
        "task": "apps.payments.tasks.fetch_razorpay_settlements",
        "schedule": crontab(hour=7, minute=30),
    },
    "poll-razorpayx-payouts": {
        "task": "apps.marketplace.tasks.poll_razorpayx_payouts",
        "schedule": crontab(minute=40),
    },
    "release-loyalty-points": {
        "task": "apps.loyalty.tasks.release_loyalty_points",
        "schedule": crontab(minute=10),
    },
    "expire-loyalty-points": {
        "task": "apps.loyalty.tasks.expire_loyalty_points",
        "schedule": crontab(hour=4, minute=10),
    },
    "send-scheduled-gift-cards": {
        "task": "apps.gift_cards.tasks.send_scheduled_gift_cards",
        "schedule": crontab(minute="*/15"),
    },
    "expire-gift-cards": {
        "task": "apps.gift_cards.tasks.expire_gift_cards",
        "schedule": crontab(hour=4, minute=20),
    },
    "send-campaigns": {
        "task": "apps.campaigns.tasks.send_campaigns",
        "schedule": crontab(minute="*"),
    },
    "release-referral-rewards": {
        "task": "apps.referrals.tasks.release_referral_rewards",
        "schedule": crontab(minute=25),
    },
}

# Operations alerts (manage.py send_ops_alert, deploy/eco/ops/ops-check.sh). Empty = the active
# platform owners. The prefix tells environments apart in the subject, e.g. "[eco.atro.in]".
OPS_ALERT_EMAILS = env.list("OPS_ALERT_EMAILS", default=[])
OPS_ALERT_PREFIX = env("OPS_ALERT_PREFIX", default="[ops]")

# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------
EMAIL_CONFIG = env.email_url("EMAIL_URL", default="consolemail://")
vars().update(EMAIL_CONFIG)
# File email backend (development): an explicit path, because URL parsing drops
# Windows drive letters (filemail://E:/... would lose "E:").
if env("EMAIL_FILE_PATH", default=None):
    EMAIL_FILE_PATH = env("EMAIL_FILE_PATH")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@platform.local")
# Fernet key for stores' own SMTP passwords at rest (apps.notifications.mail).
# If unset, a key is derived from SECRET_KEY (development only; prod requires it).
EMAIL_ENCRYPTION_KEY = env("EMAIL_ENCRYPTION_KEY", default="")
EMAIL_ENCRYPTION_OLD_KEYS = env.list("EMAIL_ENCRYPTION_OLD_KEYS", default=[])
# Push notifications: Firebase service-account JSON (one project for the platform apps).
# Empty = pushes are skipped.
FCM_CREDENTIALS_FILE = env("FCM_CREDENTIALS_FILE", default="")
# Stores may only use public mail servers. Development can allow e.g. a local Mailpit.
STORE_SMTP_ALLOW_PRIVATE_HOSTS = env.bool("STORE_SMTP_ALLOW_PRIVATE_HOSTS", default=False)
# Outgoing webhooks may only call public HTTPS addresses. Development can allow private hosts and
# plain HTTP for a local test receiver; production refuses it.
WEBHOOKS_ALLOW_PRIVATE_TARGETS = env.bool("WEBHOOKS_ALLOW_PRIVATE_TARGETS", default=False)

# ---------------------------------------------------------------------------
# Object storage (S3 compatible). Tenant files are prefixed tenants/{tenant_id}/
# ---------------------------------------------------------------------------
STORAGES = {
    "default": {
        "BACKEND": env("DEFAULT_FILE_STORAGE_BACKEND", default="storages.backends.s3.S3Storage"),
        "OPTIONS": {
            "bucket_name": env("S3_BUCKET", default="commerce-media"),
            "endpoint_url": env("S3_ENDPOINT_URL", default=None),
            "access_key": env("S3_ACCESS_KEY", default=None),
            "secret_key": env("S3_SECRET_KEY", default=None),
            "region_name": env("S3_REGION", default="us-east-1"),
            "default_acl": None,
            "querystring_auth": True,
            "querystring_expire": 300,
            "file_overwrite": False,
        },
    },
    # Public storefront media (page-builder images): no signed URLs, cacheable via CDN.
    "media": {
        "BACKEND": env("MEDIA_STORAGE_BACKEND", default="storages.backends.s3.S3Storage"),
        "OPTIONS": {
            "bucket_name": env("S3_MEDIA_BUCKET", default="commerce-public-media"),
            "endpoint_url": env("S3_ENDPOINT_URL", default=None),
            "access_key": env("S3_ACCESS_KEY", default=None),
            "secret_key": env("S3_SECRET_KEY", default=None),
            "region_name": env("S3_REGION", default="us-east-1"),
            "custom_domain": env("MEDIA_CDN_DOMAIN", default=None),
            "querystring_auth": False,
            "file_overwrite": False,
            "default_acl": None,
        },
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
STATIC_URL = "/static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
MEDIA_MAX_BYTES = 5 * 1024 * 1024
# Catalog: private deliverables of downloadable products, and public PDF documents.
CATALOG_FILE_MAX_BYTES = env.int("CATALOG_FILE_MAX_BYTES", default=50 * 1024 * 1024)
CATALOG_DOCUMENT_MAX_BYTES = env.int("CATALOG_DOCUMENT_MAX_BYTES", default=10 * 1024 * 1024)
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024
STATIC_ROOT = BASE_DIR / "staticfiles"

# ---------------------------------------------------------------------------
# I18N
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Security headers
# ---------------------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
# Only trust X-Forwarded-Proto from the reverse proxy (Nginx sets it).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = False
# Development only: trust X-Forwarded-Host for tenant resolution (Next.js dev proxy).
TRUST_X_FORWARDED_HOST = env.bool("TRUST_X_FORWARDED_HOST", default=False)
# Number of reverse proxies in front of Django whose X-Forwarded-For entries are trusted.
TRUSTED_PROXY_COUNT = env.int("TRUSTED_PROXY_COUNT", default=0)

# ---------------------------------------------------------------------------
# Logging (structured JSON via structlog)
# ---------------------------------------------------------------------------
LOG_LEVEL = env("LOG_LEVEL", default="INFO")
LOG_JSON = env.bool("LOG_JSON", default=not DEBUG)

from core.logging import build_logging_config  # noqa: E402

LOGGING = build_logging_config(level=LOG_LEVEL, json=LOG_JSON)

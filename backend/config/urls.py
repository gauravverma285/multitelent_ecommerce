from django.conf import settings
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.public_api.api import PublicDocsView, PublicSchemaView
from config.api import admin, platform, public, seller, store
from core.api.health import healthz, readyz

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("readyz", readyz, name="readyz"),
    path("", include((platform.urlpatterns, "platform"))),
    path("", include((admin.urlpatterns, "admin"))),
    path("", include((store.urlpatterns, "store"))),
    path("", include((seller.urlpatterns, "seller"))),
    path("", include((public.urlpatterns, "public"))),
    # The public API's own documentation, on each store's domain (module public_api).
    path(
        "api/public/schema",
        PublicSchemaView.as_view(
            urlconf="config.api.public",
            custom_settings={
                "TITLE": "Store API",
                "DESCRIPTION": (
                    "Your store's public API. Call it on your store's own domain with "
                    "`Authorization: Bearer <API key>`. Keys and their scopes are managed in the "
                    "store admin under Settings → API keys. Limit: 120 requests per minute per key."
                ),
                "SERVERS": [],
            },
        ),
        name="public-schema",
    ),
    path("api/public/docs", PublicDocsView.as_view(url_name="public-schema"), name="public-docs"),
]

if settings.API_DOCS_ENABLED:
    for ns in ("platform", "admin", "store", "seller"):
        urlpatterns += [
            path(
                f"api/schema/{ns}",
                SpectacularAPIView.as_view(
                    urlconf=f"config.api.{ns}",
                    custom_settings={"TITLE": f"Commerce Platform API - {ns}"},
                ),
                name=f"schema-{ns}",
            ),
            path(
                f"api/docs/{ns}",
                SpectacularSwaggerView.as_view(url_name=f"schema-{ns}"),
                name=f"docs-{ns}",
            ),
        ]

if settings.DEBUG:
    # Local development only: page-builder images stored on disk. Production serves media
    # from the public bucket / CDN (STORAGES["media"]).
    from django.conf.urls.static import static

    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

from django.conf import settings
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from config.api import admin, platform, seller, store
from core.api.health import healthz, readyz

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("readyz", readyz, name="readyz"),
    path("", include((platform.urlpatterns, "platform"))),
    path("", include((admin.urlpatterns, "admin"))),
    path("", include((store.urlpatterns, "store"))),
    path("", include((seller.urlpatterns, "seller"))),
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

from django.apps import AppConfig


class PublicApiConfig(AppConfig):
    name = "apps.public_api"
    label = "public_api"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from apps.public_api import schema  # noqa: F401  (OpenAPI auth extension)

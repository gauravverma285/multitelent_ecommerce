from django.apps import AppConfig


class IntegrationsConfig(AppConfig):
    name = "apps.integrations"
    label = "integrations"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        # Importing a driver registers it and its provider definition.
        from apps.integrations.couriers import delhivery, shiprocket  # noqa: F401

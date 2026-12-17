from django.apps import AppConfig


class WhatsAppConfig(AppConfig):
    name = "apps.whatsapp"
    label = "whatsapp"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        # Registers the WhatsApp Cloud API provider with the integrations registry.
        from apps.whatsapp import driver  # noqa: F401

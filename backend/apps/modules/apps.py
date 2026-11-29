from typing import Any

from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _sync_after_migrate(sender: AppConfig, **kwargs: Any) -> None:
    if sender.label != "modules":
        return
    from apps.modules.services import sync_modules

    sync_modules()


class ModulesConfig(AppConfig):
    name = "apps.modules"
    label = "modules"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        post_migrate.connect(_sync_after_migrate, dispatch_uid="modules.sync_modules")

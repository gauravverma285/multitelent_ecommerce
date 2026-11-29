from typing import Any

from django.apps import AppConfig
from django.db.models.signals import post_migrate
from django.utils.module_loading import autodiscover_modules


def _sync_after_migrate(sender: AppConfig, **kwargs: Any) -> None:
    if sender.label != "rbac":
        return
    from apps.rbac.services import sync_permissions

    sync_permissions()


class RbacConfig(AppConfig):
    name = "apps.rbac"
    label = "rbac"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        autodiscover_modules("rbac_permissions")
        post_migrate.connect(_sync_after_migrate, dispatch_uid="rbac.sync_permissions")

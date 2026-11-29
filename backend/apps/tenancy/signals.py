from typing import Any

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.tenancy.models import Tenant, TenantDomain
from apps.tenancy.resolver import invalidate_host, invalidate_tenant


@receiver(post_save, sender=Tenant)
def _tenant_saved(sender: type[Tenant], instance: Tenant, **kwargs: Any) -> None:
    # Status changes (suspension) must take effect on the very next request.
    invalidate_tenant(instance.pk)


@receiver([post_save, post_delete], sender=TenantDomain)
def _domain_changed(sender: type[TenantDomain], instance: TenantDomain, **kwargs: Any) -> None:
    invalidate_host(instance.domain)
    invalidate_tenant(instance.tenant_id)

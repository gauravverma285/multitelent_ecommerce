from datetime import timedelta

from celery import shared_task
from django.utils import timezone

RETENTION_DAYS = 30


@shared_task
def deliver(tenant_id: str, delivery_ids: list[str]) -> int:
    """First attempt, queued when the event's transaction commits."""
    from apps.tenancy.models import Tenant
    from apps.webhooks.services import attempt
    from core.tenant_context import rls_bypass, tenant_context

    with rls_bypass():
        tenant = Tenant.objects.filter(pk=tenant_id).first()
    if tenant is None:
        return 0
    with tenant_context(tenant):
        return sum(attempt(pk) is not None for pk in delivery_ids)


@shared_task
def send_due_webhooks() -> int:
    """Every minute (Celery beat): retries that are due, in every store."""
    from apps.tenancy.models import Tenant
    from apps.webhooks.models import WebhookDelivery
    from apps.webhooks.services import send_due
    from core.tenant_context import rls_bypass, tenant_context

    with rls_bypass():
        tenant_ids = set(
            WebhookDelivery.objects.filter(
                status=WebhookDelivery.Status.PENDING, next_attempt_at__lte=timezone.now()
            ).values_list("tenant_id", flat=True)
        )
        tenants = list(Tenant.objects.filter(pk__in=tenant_ids))
    sent = 0
    for tenant in tenants:
        with tenant_context(tenant):
            sent += send_due()
    return sent


@shared_task
def prune_webhook_events() -> int:
    """Daily (Celery beat): drop deliveries and events older than 30 days.

    Once-only events (with a key) keep an empty row, so an old order can never announce the
    same thing again."""
    from apps.webhooks.models import WebhookDelivery, WebhookEvent
    from core.tenant_context import rls_bypass

    cutoff = timezone.now() - timedelta(days=RETENTION_DAYS)
    with rls_bypass():
        WebhookDelivery.objects.filter(created_at__lt=cutoff).exclude(
            status=WebhookDelivery.Status.PENDING
        ).delete()
        old = WebhookEvent.objects.filter(created_at__lt=cutoff, deliveries__isnull=True)
        deleted, _ = old.filter(key="").delete()
        old.exclude(key="").exclude(payload={}).update(payload={})
    return deleted

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

CALL_LOG_DAYS = 30


@shared_task
def prune_integration_calls() -> int:
    """Daily (Celery beat): drop provider call logs older than 30 days, in every store."""
    from apps.integrations.models import IntegrationCall
    from core.tenant_context import rls_bypass

    cutoff = timezone.now() - timedelta(days=CALL_LOG_DAYS)
    with rls_bypass():
        deleted, _ = IntegrationCall.objects.filter(created_at__lt=cutoff).delete()
    return deleted

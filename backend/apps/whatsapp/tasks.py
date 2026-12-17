from __future__ import annotations

from celery import shared_task

from core.tasks import TenantTask


@shared_task(base=TenantTask, bind=True, max_retries=4, default_retry_delay=60)
def send_whatsapp(self, *, tenant_id: str, message_id: str) -> str:  # type: ignore[no-untyped-def]
    """Send one queued WhatsApp message. Rate limits and provider errors are retried with a
    growing delay (1, 2, 4, 8 minutes); the last attempt marks the message failed."""
    from apps.whatsapp import services

    final = self.request.retries >= self.max_retries
    try:
        return services.send(message_id, final=final)
    except services.RetryLater as exc:
        raise self.retry(exc=exc, countdown=60 * 2**self.request.retries) from exc

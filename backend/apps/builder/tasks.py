from celery import shared_task

from apps.builder.services import publish_due


@shared_task
def publish_scheduled_pages() -> int:
    """Runs every minute (Celery beat): publishes scheduled page versions that are due."""
    return publish_due()

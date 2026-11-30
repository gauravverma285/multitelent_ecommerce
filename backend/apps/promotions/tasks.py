from celery import shared_task

from apps.promotions.services import send_cart_reminders as _send


@shared_task
def send_cart_reminders() -> int:
    """Every 15 minutes (Celery beat): abandoned cart reminders for stores that enabled them."""
    return _send()

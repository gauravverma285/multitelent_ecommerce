from celery import shared_task

from apps.orders.services import cancel_unpaid_orders as _cancel


@shared_task
def cancel_unpaid_orders() -> int:
    """Every minute (Celery beat): cancel online orders whose stock hold expired unpaid."""
    return _cancel()

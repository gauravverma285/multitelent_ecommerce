from celery import shared_task

from apps.inventory.services import expire_reservations


@shared_task
def release_expired_reservations() -> int:
    """Runs every minute (Celery beat): frees stock held by abandoned checkouts."""
    return expire_reservations()


@shared_task
def send_low_stock_digests() -> int:
    """Daily (Celery beat): emails each store's low-stock list to staff who can see stock."""
    from apps.inventory.digest import send_all

    return send_all()

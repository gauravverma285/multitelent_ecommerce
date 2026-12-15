from celery import shared_task


@shared_task
def ops_heartbeat() -> None:
    """Every minute (Celery beat): lets ops_check see that beat and a worker are alive."""
    from apps.platform_ops.ops import beat

    beat()

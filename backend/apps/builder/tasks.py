from celery import shared_task

from apps.builder.services import publish_due
from core.tasks import TenantTask


@shared_task
def publish_scheduled_pages() -> int:
    """Runs every minute (Celery beat): publishes scheduled page versions that are due."""
    return publish_due()


@shared_task(base=TenantTask, bind=True, max_retries=2, default_retry_delay=30)
def build_image_variants(self, *, tenant_id: str, asset_id: str) -> list[int]:  # type: ignore[no-untyped-def]
    """Smaller WebP copies of an uploaded image (queued after the upload commits)."""
    from apps.builder.images import build_variants
    from apps.builder.models import MediaAsset

    asset = MediaAsset.objects.filter(pk=asset_id).first()
    return build_variants(asset) if asset else []

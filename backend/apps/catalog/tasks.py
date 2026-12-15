"""Catalog background jobs."""

from celery import shared_task

from core.tasks import TenantTask


@shared_task(base=TenantTask, bind=True, time_limit=60 * 30)
def check_import(self, *, tenant_id: str, job_id: str, actor_id: str) -> None:  # type: ignore[no-untyped-def]
    """Phase 11: dry run of a product CSV upload (nothing is written)."""
    from apps.catalog.imports import run

    run(job_id, actor_id, apply=False)


@shared_task(base=TenantTask, bind=True, time_limit=60 * 60)
def apply_import(self, *, tenant_id: str, job_id: str, actor_id: str) -> None:  # type: ignore[no-untyped-def]
    """Phase 11: apply a checked product CSV upload."""
    from apps.catalog.imports import run

    run(job_id, actor_id, apply=True)

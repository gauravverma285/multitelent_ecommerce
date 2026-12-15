"""Product CSV import jobs (Phase 11): upload, background check (dry run), background apply."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.catalog import csv_io
from apps.catalog.models import ImportJob
from apps.catalog.services import CatalogError

STALE_AFTER = timedelta(hours=2)
MAX_RESULTS = 2000  # products listed in a job's results (the counts cover every product)


def create_job(actor: User, filename: str, raw: bytes) -> ImportJob:
    if len(raw) > csv_io.MAX_BYTES:
        raise CatalogError(
            "too_large", "The file is larger than 5 MB. Split it into smaller files.", 400
        )
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CatalogError(
            "bad_encoding", "Save the file as CSV UTF-8 and upload it again.", 400
        ) from exc
    running = ImportJob.objects.filter(
        status__in=[ImportJob.Status.CHECKING, ImportJob.Status.APPLYING],
        updated_at__gte=timezone.now() - STALE_AFTER,  # a crashed job does not block forever
    )
    if running.exists():
        raise CatalogError(
            "busy", "Another import is still running. Try again when it has finished.", 409
        )
    job = ImportJob.objects.create(
        filename=filename[:255] or "products.csv", content=content, created_by_id=actor.pk
    )
    audit.record("catalog.import_uploaded", actor=actor, target=job, changes={"file": job.filename})
    _queue("check_import", job, actor)
    return job


def apply_job(actor: User, job: ImportJob) -> ImportJob:
    with transaction.atomic():
        job = ImportJob.objects.select_for_update().get(pk=job.pk)
        if job.status != ImportJob.Status.READY:
            raise CatalogError("not_ready", "This import has not been checked yet.", 409)
        if not (job.summary.get("create") or job.summary.get("update")):
            raise CatalogError("nothing_to_do", "There is nothing to import in this file.", 409)
        job.status = ImportJob.Status.APPLYING
        job.applied_at = timezone.now()
        job.save(update_fields=["status", "applied_at", "updated_at"])
    audit.record("catalog.import_applied", actor=actor, target=job, changes={"file": job.filename})
    _queue("apply_import", job, actor)
    return job


def _queue(task: str, job: ImportJob, actor: User) -> None:
    from apps.catalog import tasks

    fn = getattr(tasks, task)
    tenant_id, job_id, actor_id = str(job.tenant_id), str(job.pk), str(actor.pk)
    transaction.on_commit(lambda: fn.delay(tenant_id=tenant_id, job_id=job_id, actor_id=actor_id))


def run(job_id: str, actor_id: str, *, apply: bool) -> None:
    """Task body: check or apply. Each product is saved (or rolled back) on its own."""
    job = ImportJob.objects.filter(pk=job_id).first()
    actor = User.objects.filter(pk=actor_id).first()
    if job is None or actor is None:
        return
    expected = ImportJob.Status.APPLYING if apply else ImportJob.Status.CHECKING
    if job.status != expected:
        return
    try:
        head, rows = csv_io.parse(job.content)
    except csv_io.ImportFileError as exc:
        _finish(job, ImportJob.Status.FAILED, problem=str(exc))
        return
    outcomes = csv_io.Importer(actor, head, rows).run(apply=apply)
    job.row_count = len(rows)
    job.summary = csv_io.summarise(outcomes)
    job.results = [o.as_dict() for o in outcomes][:MAX_RESULTS]
    _finish(job, ImportJob.Status.DONE if apply else ImportJob.Status.READY)
    if apply:
        audit.record("catalog.import_finished", actor=actor, target=job, changes=job.summary)


def _finish(job: ImportJob, status: str, problem: str = "") -> None:
    job.status, job.problem = status, problem[:500]
    if status in (ImportJob.Status.DONE, ImportJob.Status.FAILED):
        job.finished_at = timezone.now()
    job.save()


def public(job: ImportJob, *, with_results: bool = True) -> dict[str, Any]:
    return {
        "id": job.pk,
        "status": job.status,
        "filename": job.filename,
        "row_count": job.row_count,
        "summary": job.summary,
        "results": job.results if with_results else [],
        "problem": job.problem,
        "created_at": job.created_at,
        "applied_at": job.applied_at,
        "finished_at": job.finished_at,
    }

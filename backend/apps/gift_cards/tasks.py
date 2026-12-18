"""Gift card tasks: send a card's email, send scheduled cards, expire old cards."""

from __future__ import annotations

from typing import Any

from celery import shared_task
from django.db.models import Q
from django.utils import timezone

from core.tasks import TenantTask


def _domain(tenant: Any) -> str | None:
    from apps.tenancy.models import TenantDomain

    return (
        TenantDomain.objects.filter(
            tenant_id=tenant.pk,
            is_primary=True,
            verification_status=TenantDomain.Verification.VERIFIED,
        )
        .values_list("domain", flat=True)
        .first()
    )


def _tenants(filter_q: Q) -> list[Any]:
    from apps.gift_cards.models import GiftCard
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass

    with rls_bypass():
        ids = set(GiftCard.objects.filter(filter_q).values_list("tenant_id", flat=True))
        return list(Tenant.objects.filter(pk__in=ids, status=Tenant.Status.ACTIVE))


@shared_task(base=TenantTask, bind=True, max_retries=3, default_retry_delay=60)
def send_gift_card_email(self, *, tenant_id: str, card_id: str) -> None:  # type: ignore[no-untyped-def]
    """Email one card to its recipient. The code is decrypted here, so it never travels
    through the message broker."""
    from apps.gift_cards import services
    from apps.gift_cards.models import GiftCard
    from core.tenant_context import current_tenant

    tenant = current_tenant()
    assert tenant is not None
    card = GiftCard.objects.filter(pk=card_id).first()
    if card is None:
        return
    try:
        services.send_email(tenant, card, _domain(tenant))
    except Exception as exc:  # pragma: no cover - retried by Celery
        raise self.retry(exc=exc) from exc


@shared_task
def send_scheduled_gift_cards() -> int:
    """Every 15 minutes: email cards whose send date has come."""
    from apps.gift_cards import services
    from core.tenant_context import tenant_context

    now = timezone.now()
    sent = 0
    for tenant in _tenants(Q(status="active", send_at__lte=now, sent_at__isnull=True)):
        with tenant_context(tenant):
            domain = _domain(tenant)
            for card in services.send_due(now):
                try:
                    sent += int(services.send_email(tenant, card, domain))
                except Exception:  # one bad mailbox must not stop the others; retried next run
                    services.log.exception("gift card email failed card=%s", card.pk)
    return sent


@shared_task
def expire_gift_cards() -> int:
    """Daily: expire cards past their date, recording the value left."""
    from apps.gift_cards import services
    from core.tenant_context import tenant_context

    today = timezone.localdate()
    done = 0
    for tenant in _tenants(Q(status__in=["active", "disabled"], expires_on__lt=today)):
        with tenant_context(tenant):
            done += services.expire_due(today)
    return done

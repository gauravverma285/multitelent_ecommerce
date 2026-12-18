"""Re-encrypt every stored secret with the current encryption keys.

Rotation procedure (docs/operations.md, "Keys"):

1. set the new key as ``<NAME>_ENCRYPTION_KEY`` and move the old one to
   ``<NAME>_ENCRYPTION_OLD_KEYS``; restart the API and workers;
2. run ``manage.py rotate_encryption_keys`` (``--dry-run`` first);
3. remove the old key from ``<NAME>_ENCRYPTION_OLD_KEYS``; restart.

Values are decrypted with any configured key and encrypted again with the current one. Only
counts are printed, never values.
"""

from __future__ import annotations

from dataclasses import dataclass

from cryptography.fernet import InvalidToken
from django.core.management.base import BaseCommand, CommandError
from django.db import models, transaction

from core import crypto
from core.tenant_context import rls_bypass

BATCH = 200


@dataclass(frozen=True)
class Target:
    purpose: crypto.Purpose
    model: str  # "app_label.Model"
    fields: tuple[str, ...]


TARGETS: tuple[Target, ...] = (
    Target(
        "payment",
        "payments.PaymentSettings",
        ("razorpay_key_secret_enc", "razorpay_webhook_secret_enc"),
    ),
    Target("payment", "marketplace.Seller", ("bank_account_number_enc",)),
    Target("payment", "integrations.IntegrationAccount", ("credentials_enc",)),
    Target("payment", "webhooks.WebhookEndpoint", ("secret_enc",)),
    Target("payment", "gift_cards.GiftCard", ("code_enc",)),
    Target("mfa", "accounts.User", ("mfa_secret", "mfa_pending_secret")),
    Target("email", "notifications.StoreEmailSettings", ("password_enc",)),
)


@dataclass
class Counts:
    rotated: int = 0
    unreadable: int = 0


def _manager(model: type[models.Model]) -> models.Manager:
    # accounts.User keeps an unscoped manager; tenant-owned models are unfiltered in BYPASS mode.
    return getattr(model, "unscoped", None) or model._default_manager


def rotate(*, dry_run: bool = False) -> dict[str, Counts]:
    """Rotate every target. Returns counts per ``model.field``."""
    from django.apps import apps

    result: dict[str, Counts] = {}
    for target in TARGETS:
        model = apps.get_model(target.model)
        ring = crypto.fernet(target.purpose)
        manager = _manager(model)
        for field in target.fields:
            counts = result.setdefault(f"{target.model}.{field}", Counts())
            last_pk = None
            while True:
                with rls_bypass(), transaction.atomic():
                    qs = manager.exclude(**{field: ""}).order_by("pk")
                    if last_pk is not None:
                        qs = qs.filter(pk__gt=last_pk)
                    rows = list(qs.select_for_update().values_list("pk", field)[:BATCH])
                    for pk, token in rows:
                        try:
                            rotated = ring.rotate(token.encode()).decode()
                        except InvalidToken:
                            counts.unreadable += 1
                            continue
                        counts.rotated += 1
                        if not dry_run:
                            manager.filter(pk=pk).update(**{field: rotated})
                if len(rows) < BATCH:
                    break
                last_pk = rows[-1][0]
    return result


class Command(BaseCommand):
    help = "Re-encrypt stored secrets (payment, MFA, store SMTP) with the current keys."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--dry-run", action="store_true", help="Count only; change nothing.")

    def handle(self, *args, **options):  # type: ignore[no-untyped-def]
        dry_run = options["dry_run"]
        result = rotate(dry_run=dry_run)
        unreadable = 0
        for name, counts in result.items():
            unreadable += counts.unreadable
            verb = "would rotate" if dry_run else "rotated"
            self.stdout.write(f"{name}: {verb} {counts.rotated}, unreadable {counts.unreadable}")
        if unreadable:
            raise CommandError(
                f"{unreadable} value(s) cannot be decrypted with any configured key. "
                "Add the key they were encrypted with to <NAME>_ENCRYPTION_OLD_KEYS and run again."
            )
        self.stdout.write(self.style.SUCCESS("Dry run: nothing changed." if dry_run else "Done."))

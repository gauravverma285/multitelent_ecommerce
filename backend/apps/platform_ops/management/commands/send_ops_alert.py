"""Email an operations alert to the platform's operators.

    python manage.py send_ops_alert --subject "..." < body.txt

Recipients: ``OPS_ALERT_EMAILS`` (comma separated) or, when unset, the active platform staff who
hold the Platform Owner role.
"""

from __future__ import annotations

import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.notifications.mail import send_platform_mail


def recipients() -> list[str]:
    if settings.OPS_ALERT_EMAILS:
        return list(settings.OPS_ALERT_EMAILS)
    from apps.accounts.models import PrincipalType, User
    from core.tenant_context import platform_context

    with platform_context():
        owners = User.objects.filter(
            principal_type=PrincipalType.PLATFORM_STAFF,
            status=User.Status.ACTIVE,
            role_links__role__name="Platform Owner",
        ).values_list("email", flat=True)
        return sorted(set(owners))


class Command(BaseCommand):
    help = "Email an operations alert (body from --body or standard input)."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--subject", required=True)
        parser.add_argument("--body", help="Default: read from standard input.")

    def handle(self, *args, **options):  # type: ignore[no-untyped-def]
        to = recipients()
        if not to:
            raise CommandError("No recipients: set OPS_ALERT_EMAILS or add a platform owner.")
        body = options["body"] if options["body"] is not None else sys.stdin.read()
        name = getattr(settings, "OPS_ALERT_PREFIX", "") or "[ops]"
        send_platform_mail(f"{name} {options['subject']}"[:200], body[:20000], to)
        self.stdout.write(f"Alert sent to {len(to)} recipient(s).")

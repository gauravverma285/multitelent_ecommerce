"""Application health for the host's alerting script. Exit status 1 when any check fails.

python manage.py ops_check [--json]
"""

from __future__ import annotations

import json
import sys

from django.core.management.base import BaseCommand

from apps.platform_ops.ops import run_checks


class Command(BaseCommand):
    help = "Check database, cache, Celery workers and queue. Exit 1 on any failure."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--json", action="store_true", help="One JSON object per line.")

    def handle(self, *args, **options):  # type: ignore[no-untyped-def]
        checks = run_checks()
        for c in checks:
            if options["json"]:
                self.stdout.write(json.dumps({"check": c.name, "ok": c.ok, "detail": c.detail}))
            else:
                self.stdout.write(f"{'OK  ' if c.ok else 'FAIL'} {c.name}: {c.detail}")
        if not all(c.ok for c in checks):
            sys.exit(1)

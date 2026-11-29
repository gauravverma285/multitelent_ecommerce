import getpass
import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import PrincipalType, User
from apps.rbac.services import assign_role, bootstrap_platform_owner_role
from core.tenant_context import platform_context


class Command(BaseCommand):
    help = "Create a platform (super admin) user holding the Platform Owner role."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--email", required=True)
        parser.add_argument("--password-env", default="PLATFORM_ADMIN_PASSWORD")

    def handle(self, *args, **opts):  # type: ignore[no-untyped-def]
        password = os.environ.get(opts["password_env"]) or getpass.getpass("Password: ")
        with platform_context():
            if User.objects.filter(email=opts["email"].lower()).exists():
                raise CommandError("A platform user with this email already exists.")
            user = User(principal_type=PrincipalType.PLATFORM_STAFF, email=opts["email"])
            try:
                validate_password(password, user)
            except ValidationError as exc:
                raise CommandError(exc.messages) from exc
            user.set_password(password)
            user.save()
            assign_role(user, bootstrap_platform_owner_role())
        self.stdout.write(self.style.SUCCESS(f"Platform admin {user.email} created."))

import contextlib
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Generate an RSA key pair for signing access tokens (development / bootstrap)."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--path", default=settings.JWT_SIGNING_KEY_PATH)
        parser.add_argument("--force", action="store_true")

    def handle(self, *args, **opts):  # type: ignore[no-untyped-def]
        path = Path(opts["path"])
        if path.exists() and not opts["force"]:
            raise CommandError(f"{path} exists. Use --force to overwrite (invalidates sessions).")
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        path.with_suffix(".pub.pem").write_bytes(
            key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        with contextlib.suppress(OSError):
            path.chmod(0o600)
        self.stdout.write(self.style.SUCCESS(f"Wrote {path} and {path.with_suffix('.pub.pem')}"))

"""Encryption keys for secrets stored in the database, with rotation.

Each purpose has a current key, ``<NAME>_ENCRYPTION_KEY``, which encrypts. It may also have older
keys, ``<NAME>_ENCRYPTION_OLD_KEYS`` (comma separated), which can still decrypt. After a key
change, ``manage.py rotate_encryption_keys`` re-encrypts the stored values with the current key;
the old keys can then be removed.

Without a current key (development and tests only; production settings require one), a key is
derived from ``SECRET_KEY``.
"""

from __future__ import annotations

import base64
import hashlib
from typing import Literal

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings

Purpose = Literal["payment", "mfa", "email"]

# Salt for the development fallback key. These values are what each module used before rotation
# support, so data encrypted in development stays readable.
_DEV_SALT: dict[str, str] = {"payment": "payments", "mfa": "mfa", "email": "store-email"}


def _setting(purpose: Purpose, suffix: str):  # type: ignore[no-untyped-def]
    return getattr(settings, f"{purpose.upper()}_ENCRYPTION_{suffix}")


def fernet(purpose: Purpose) -> MultiFernet:
    """The key ring for ``purpose``: encrypts with the current key, decrypts with any."""
    current = _setting(purpose, "KEY")
    if not current:
        digest = hashlib.sha256(f"{_DEV_SALT[purpose]}:{settings.SECRET_KEY}".encode()).digest()
        current = base64.urlsafe_b64encode(digest).decode()
    old = [k for k in (_setting(purpose, "OLD_KEYS") or []) if k and k != current]
    return MultiFernet([Fernet(current), *(Fernet(k) for k in old)])

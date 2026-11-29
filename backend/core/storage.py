"""Tenant-prefixed object storage paths.

All tenant files live under ``tenants/{tenant_id}/`` in the bucket and are
served through short-lived presigned URLs (``querystring_auth``), never public.
"""

from __future__ import annotations

import posixpath
import uuid

from core.ids import uuid7
from core.tenant_context import require_tenant_id


def tenant_upload_path(category: str, filename: str, *, tenant_id: uuid.UUID | None = None) -> str:
    tid = tenant_id or require_tenant_id()
    safe_category = "".join(c for c in category if c.isalnum() or c in "-_") or "misc"
    ext = posixpath.splitext(filename)[1].lower()[:10]
    if not all(c.isalnum() or c == "." for c in ext):
        ext = ""
    return f"tenants/{tid}/{safe_category}/{uuid7()}{ext}"

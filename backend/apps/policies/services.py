"""Store policies: drafts from templates, editing and publishing (Phase 16)."""

from __future__ import annotations

import re
from typing import Any

from django.utils import timezone

from apps.audit import services as audit
from apps.policies.models import StorePolicy
from apps.policies.templates_text import TEMPLATES
from core.tenant_context import current_tenant

KINDS: tuple[str, ...] = tuple(StorePolicy.Kind.values)
MAX_BODY = 50_000
PLACEHOLDER = re.compile(r"\[\[([^\]]{1,80})\]\]")


class PolicyError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise PolicyError("not_found", "No such policy.", 404)


def placeholders(body: str) -> list[str]:
    """Markers still to fill in, in order, without duplicates."""
    return list(dict.fromkeys(m.group(1).strip() for m in PLACEHOLDER.finditer(body)))


def template(kind: str) -> dict[str, str]:
    _check_kind(kind)
    title, body = TEMPLATES[kind]
    tenant = current_tenant()
    return {"title": title, "body": body.replace("{store}", tenant.name if tenant else "")}


def admin_list() -> list[dict[str, Any]]:
    existing = {p.kind: p for p in StorePolicy.objects.all()}
    out = []
    for kind in KINDS:
        p = existing.get(kind)
        out.append(
            {
                "kind": kind,
                "label": StorePolicy.Kind(kind).label,
                "exists": p is not None,
                "title": p.title if p else "",
                "published": bool(p and p.published),
                "updated_at": p.updated_at if p else None,
                "published_at": p.published_at if p else None,
                "placeholders": placeholders(p.body) if p else [],
            }
        )
    return out


def get(kind: str) -> StorePolicy | None:
    _check_kind(kind)
    return StorePolicy.objects.filter(kind=kind).first()


def _validate(title: str, body: str) -> None:
    errors = {}
    if not title.strip():
        errors["title"] = "Enter a title."
    elif len(title) > 120:
        errors["title"] = "Keep the title under 120 characters."
    if not body.strip():
        errors["body"] = "Enter the policy text."
    elif len(body) > MAX_BODY:
        errors["body"] = f"Keep the text under {MAX_BODY:,} characters."
    if errors:
        raise PolicyError("invalid", "Please fix the highlighted fields.", 400, errors)


def _unfilled(body: str) -> PolicyError:
    left = placeholders(body)
    return PolicyError(
        "placeholders_left",
        "Fill in every [[...]] detail before publishing: " + ", ".join(left[:5]),
        400,
        {"body": "Still to fill in: " + ", ".join(left)},
    )


def save(actor: Any, kind: str, *, title: str, body: str) -> StorePolicy:
    """Create or update the text. A published policy stays published, so it must stay complete."""
    _check_kind(kind)
    _validate(title, body)
    policy = StorePolicy.objects.filter(kind=kind).select_for_update().first()
    if policy is None:
        policy = StorePolicy(kind=kind)
    if policy.published and placeholders(body):
        raise _unfilled(body)
    policy.title, policy.body = title.strip(), body
    policy.updated_by_id = getattr(actor, "pk", None)
    policy.save()
    audit.record("policies.policy_saved", actor=actor, target=policy, changes={"kind": kind})
    return policy


def set_published(actor: Any, kind: str, published: bool) -> StorePolicy:
    _check_kind(kind)
    policy = StorePolicy.objects.filter(kind=kind).select_for_update().first()
    if policy is None:
        raise PolicyError("not_found", "Save the policy before publishing it.", 404)
    if published and placeholders(policy.body):
        raise _unfilled(policy.body)
    if policy.published != published:
        policy.published = published
        policy.published_at = timezone.now() if published else policy.published_at
        policy.save(update_fields=["published", "published_at", "updated_at"])
        audit.record(
            "policies.policy_published" if published else "policies.policy_unpublished",
            actor=actor,
            target=policy,
            changes={"kind": kind},
        )
    return policy


def public_list() -> list[dict[str, str]]:
    """Published policies, for footer and checkout links."""
    return [
        {"kind": p.kind, "title": p.title}
        for p in StorePolicy.objects.filter(published=True).only("kind", "title")
    ]


def public_get(kind: str) -> StorePolicy:
    _check_kind(kind)
    policy = StorePolicy.objects.filter(kind=kind, published=True).first()
    if policy is None:
        raise PolicyError("not_found", "No such policy.", 404)
    return policy

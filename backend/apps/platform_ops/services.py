from __future__ import annotations

from typing import Any

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import Case, IntegerField, Q, QuerySet, Value, When
from django.utils import timezone

from apps.audit import services as audit
from apps.platform_ops.models import Announcement, PlatformSetting
from apps.platform_ops.settings_registry import SETTINGS
from apps.tenancy.models import Tenant
from core.cache import platform_key

_CACHE_KEY = platform_key("platform_ops", "settings")


def all_settings() -> dict[str, Any]:
    cached = cache.get(_CACHE_KEY)
    if cached is not None:
        return dict(cached)
    stored = dict(PlatformSetting.objects.values_list("key", "value"))
    values = {key: stored.get(key, d.default()) for key, d in SETTINGS.items()}
    cache.set(_CACHE_KEY, values, 300)
    return values


def get_setting(key: str) -> Any:
    if key not in SETTINGS:
        raise KeyError(key)
    return all_settings()[key]


def update_settings(changes: dict[str, Any], *, actor: Any = None) -> dict[str, Any]:
    errors: dict[str, list[str]] = {}
    cleaned: dict[str, Any] = {}
    for key, value in changes.items():
        definition = SETTINGS.get(key)
        if definition is None:
            errors[key] = ["Unknown setting."]
            continue
        try:
            cleaned[key] = definition.validate(value)
        except ValidationError as exc:
            errors[key] = list(exc.messages)
    if errors:
        raise ValidationError(errors)
    before = all_settings()
    for key, value in cleaned.items():
        PlatformSetting.objects.update_or_create(
            key=key, defaults={"value": value, "updated_by_id": getattr(actor, "pk", None)}
        )
    cache.delete(_CACHE_KEY)
    audit.record(
        "platform.settings_updated",
        actor=actor,
        target_type="platform.setting",
        changes={k: {"from": before.get(k), "to": v} for k, v in cleaned.items()},
    )
    return all_settings()


def active_announcements_for(tenant: Tenant) -> QuerySet[Announcement]:
    """Published announcements whose window includes now and whose audience includes tenant."""
    from apps.subscriptions.services import current_subscription

    now = timezone.now()
    qs = Announcement.objects.filter(is_published=True, starts_at__lte=now).filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=now)
    )
    sub = current_subscription(tenant)
    audience = Q(audience=Announcement.Audience.ALL)
    if sub is not None:
        audience |= Q(audience=Announcement.Audience.PLANS, plans=sub.plan)
    rank = Case(
        When(severity=Announcement.Severity.CRITICAL, then=Value(0)),
        When(severity=Announcement.Severity.WARNING, then=Value(1)),
        default=Value(2),
        output_field=IntegerField(),
    )
    return qs.filter(audience).distinct().annotate(rank=rank).order_by("rank", "-starts_at")

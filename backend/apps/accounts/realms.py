"""Authentication realms.

A realm binds together: the principal type allowed, the host kind it is
served on, the JWT audience and the cookie names. A token minted for one
realm is never accepted by another.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass

from apps.accounts.models import PrincipalType
from apps.tenancy.resolver import HostKind


class Realm(enum.StrEnum):
    PLATFORM = "platform"
    TENANT_STAFF = "tenant_staff"
    CUSTOMER = "customer"
    SELLER = "seller"  # reserved for Phase 9


@dataclass(frozen=True, slots=True)
class RealmSpec:
    realm: Realm
    principal_type: str
    host_kind: HostKind
    api_prefix: str

    @property
    def access_cookie(self) -> str:
        return f"at_{self.realm.value}"

    @property
    def refresh_cookie(self) -> str:
        return f"rt_{self.realm.value}"

    @property
    def refresh_cookie_path(self) -> str:
        return f"{self.api_prefix}/auth/"


REALMS: dict[Realm, RealmSpec] = {
    Realm.PLATFORM: RealmSpec(
        Realm.PLATFORM, PrincipalType.PLATFORM_STAFF, HostKind.PLATFORM, "/api/v1/platform"
    ),
    Realm.TENANT_STAFF: RealmSpec(
        Realm.TENANT_STAFF, PrincipalType.TENANT_STAFF, HostKind.TENANT, "/api/v1/admin"
    ),
    Realm.CUSTOMER: RealmSpec(
        Realm.CUSTOMER, PrincipalType.CUSTOMER, HostKind.TENANT, "/api/v1/store"
    ),
    Realm.SELLER: RealmSpec(Realm.SELLER, PrincipalType.SELLER, HostKind.TENANT, "/api/v1/seller"),
}

CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "HTTP_X_CSRF_TOKEN"

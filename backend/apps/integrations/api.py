"""Integration accounts: store admin (/api/v1/admin/integrations) and marketplace sellers
(/api/v1/seller/integrations, own accounts of providers that allow sellers)."""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import SellerAPIView, TenantAdminAPIView
from apps.integrations import services
from apps.integrations.models import IntegrationAccount
from apps.integrations.registry import FieldDef, ProviderDef
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError

PERMISSION = "integrations.account.manage_settings"


def _raise(exc: services.IntegrationError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
    return dict(request.data)


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
class IntegrationFieldSerializer(serializers.Serializer):
    name = serializers.CharField()
    label = serializers.CharField()
    secret = serializers.BooleanField()
    required = serializers.BooleanField()
    help = serializers.CharField()
    kind = serializers.ChoiceField(choices=["text", "choice", "number", "boolean"])
    choices = serializers.ListField(child=serializers.ListField(child=serializers.CharField()))
    max_length = serializers.IntegerField()


class IntegrationProviderSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    kind = serializers.ChoiceField(choices=["courier", "messaging", "payouts"])
    description = serializers.CharField()
    docs_url = serializers.CharField()
    modes = serializers.ListField(child=serializers.CharField())
    sellers = serializers.BooleanField()
    credentials = IntegrationFieldSerializer(many=True)
    settings = IntegrationFieldSerializer(many=True)
    setup_notes = serializers.ListField(child=serializers.CharField())


def _field(f: FieldDef) -> dict[str, Any]:
    return {
        "name": f.name,
        "label": f.label,
        "secret": f.secret,
        "required": f.required,
        "help": f.help,
        "kind": f.kind,
        "choices": [list(c) for c in f.choices],
        "max_length": f.max_length,
    }


def _provider(p: ProviderDef) -> dict[str, Any]:
    return {
        "code": p.code,
        "name": p.name,
        "kind": p.kind,
        "description": p.description,
        "docs_url": p.docs_url,
        "modes": list(p.modes),
        "sellers": p.sellers,
        "credentials": [_field(f) for f in p.credentials],
        "settings": [_field(f) for f in p.settings],
        "setup_notes": list(p.setup_notes),
    }


class IntegrationCredentialSerializer(serializers.Serializer):
    name = serializers.CharField()
    label = serializers.CharField()
    secret = serializers.BooleanField()
    set = serializers.BooleanField()
    value = serializers.CharField(help_text="Empty for secret fields.")
    hint = serializers.CharField(help_text="Last four characters of a saved secret.")


class IntegrationAccountSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    provider = serializers.CharField()
    provider_name = serializers.CharField()
    kind = serializers.CharField()
    seller = serializers.UUIDField(allow_null=True)
    seller_name = serializers.CharField()
    mode = serializers.ChoiceField(choices=IntegrationAccount.Mode.choices)
    label = serializers.CharField()
    status = serializers.ChoiceField(choices=IntegrationAccount.Status.choices)
    credentials = IntegrationCredentialSerializer(many=True)
    credentials_unreadable = serializers.BooleanField()
    settings = serializers.DictField()
    last_checked_at = serializers.DateTimeField(allow_null=True)
    last_check_ok = serializers.BooleanField(allow_null=True)
    last_check_message = serializers.CharField()
    callback_token = serializers.CharField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class IntegrationAccountWriteSerializer(serializers.Serializer):
    provider = serializers.CharField(required=False, help_text="Create only.")
    mode = serializers.ChoiceField(choices=IntegrationAccount.Mode.choices, required=False)
    label = serializers.CharField(required=False, max_length=80)
    credentials = serializers.DictField(
        required=False, help_text="Field values; an empty secret keeps the saved one."
    )
    settings = serializers.DictField(required=False)
    enabled = serializers.BooleanField(required=False, help_text="Update only.")


class IntegrationCallSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    direction = serializers.CharField()
    method = serializers.CharField()
    path = serializers.CharField()
    status_code = serializers.IntegerField(allow_null=True)
    ok = serializers.BooleanField()
    duration_ms = serializers.IntegerField()
    error = serializers.CharField()
    created_at = serializers.DateTimeField()


class CourierRatesRequestSerializer(serializers.Serializer):
    delivery_postcode = serializers.CharField()
    weight_g = serializers.IntegerField(required=False, allow_null=True)
    length_cm = serializers.IntegerField(required=False, allow_null=True)
    width_cm = serializers.IntegerField(required=False, allow_null=True)
    height_cm = serializers.IntegerField(required=False, allow_null=True)
    cod = serializers.BooleanField(required=False)
    value = serializers.CharField(required=False, allow_blank=True)


class CourierRateSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    charge = serializers.DecimalField(max_digits=12, decimal_places=2)
    cod_charge = serializers.DecimalField(max_digits=12, decimal_places=2)
    estimated_days = serializers.IntegerField(allow_null=True)
    etd = serializers.CharField()


def _out(account: IntegrationAccount) -> dict[str, Any]:
    return IntegrationAccountSerializer(services.public(account)).data


# ---------------------------------------------------------------------------
# Shared behaviour: the admin and seller views differ only in who owns the accounts.
# ---------------------------------------------------------------------------
class _Owner:
    """Mixed into the admin and seller bases below, which say who owns the accounts."""

    for_seller: bool

    def owner(self, request: Request) -> Any:
        raise NotImplementedError

    def scope(self, request: Request) -> dict[str, Any]:
        return {"seller": self.owner(request)} if self.for_seller else {}


class _Providers(_Owner):
    @extend_schema(responses={200: IntegrationProviderSerializer(many=True)})
    def get(self, request: Request) -> Response:
        self.owner(request)
        return Response(
            [_provider(p) for p in services.available_providers(for_seller=self.for_seller)]
        )


class _Accounts(_Owner):
    @extend_schema(
        parameters=[
            OpenApiParameter(
                "owner",
                str,
                enum=["all", "store", "sellers"],
                required=False,
                description="Store admin only: whose accounts to list (default all).",
            )
        ],
        responses={200: IntegrationAccountSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        seller = self.owner(request)
        if self.for_seller:
            qs = services.accounts(seller=seller)
        else:
            owner = request.query_params.get("owner", "all")
            qs = services.accounts(store_only=owner == "store")
            if owner == "sellers":
                qs = qs.filter(seller__isnull=False)
        return Response([_out(a) for a in qs])

    @extend_schema(
        request=IntegrationAccountWriteSerializer, responses={201: IntegrationAccountSerializer}
    )
    def post(self, request: Request) -> Response:
        seller = self.owner(request)
        body = _body(request)
        IntegrationAccountWriteSerializer(data=body).is_valid(raise_exception=True)
        try:
            account = services.create_account(request.user, body, seller=seller)
        except services.IntegrationError as exc:
            _raise(exc)
        return Response(_out(account), status=201)


class _Lookup(_Owner):
    def account(self, request: Request, account_id: Any) -> IntegrationAccount:
        try:
            return services.get_account(account_id, **self.scope(request))
        except services.IntegrationError as exc:
            _raise(exc)
        raise AssertionError  # unreachable


class _Account(_Lookup):
    @extend_schema(responses={200: IntegrationAccountSerializer})
    def get(self, request: Request, account_id: Any) -> Response:
        return Response(_out(self.account(request, account_id)))

    @extend_schema(
        request=IntegrationAccountWriteSerializer, responses={200: IntegrationAccountSerializer}
    )
    def patch(self, request: Request, account_id: Any) -> Response:
        account = self.account(request, account_id)
        body = _body(request)
        body.pop("provider", None)
        IntegrationAccountWriteSerializer(data=body, partial=True).is_valid(raise_exception=True)
        try:
            account = services.update_account(request.user, account, body)
        except services.IntegrationError as exc:
            _raise(exc)
        return Response(_out(account))

    @extend_schema(responses={204: None})
    def delete(self, request: Request, account_id: Any) -> Response:
        account = self.account(request, account_id)
        try:
            services.delete_account(request.user, account)
        except services.IntegrationError as exc:
            _raise(exc)
        return Response(status=204)


class _Test(_Lookup):
    @extend_schema(request=None, responses={200: IntegrationAccountSerializer})
    def post(self, request: Request, account_id: Any) -> Response:
        account = self.account(request, account_id)
        try:
            account = services.test_account(request.user, account)
        except services.IntegrationError as exc:
            _raise(exc)
        return Response(_out(account))


class _Rates(_Lookup):
    @extend_schema(
        request=CourierRatesRequestSerializer, responses={200: CourierRateSerializer(many=True)}
    )
    def post(self, request: Request, account_id: Any) -> Response:
        from apps.integrations.couriers import services as couriers

        account = self.account(request, account_id)
        try:
            rates = couriers.check_rates(account, _body(request))
        except services.IntegrationError as exc:
            _raise(exc)
        return Response(CourierRateSerializer(rates, many=True).data)


class _Calls(_Lookup):
    @extend_schema(responses={200: IntegrationCallSerializer(many=True)})
    def get(self, request: Request, account_id: Any) -> Response:
        account = self.account(request, account_id)
        calls = account.calls.order_by("-created_at")[:100]
        return Response(IntegrationCallSerializer(calls, many=True).data)


# ---------------------------------------------------------------------------
# Store admin
# ---------------------------------------------------------------------------
class _Admin(_Owner, TenantAdminAPIView):
    for_seller = False

    def owner(self, request: Request) -> Any:
        return None  # the store's own accounts (and, in lists, sellers' ones)

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission(PERMISSION)()]


class IntegrationProvidersView(_Admin, _Providers):
    pass


class IntegrationAccountsView(_Admin, _Accounts):
    pass


class IntegrationAccountView(_Admin, _Account):
    pass


class IntegrationAccountTestView(_Admin, _Test):
    pass


class IntegrationAccountCallsView(_Admin, _Calls):
    pass


class IntegrationAccountRatesView(_Admin, _Rates):
    pass


# ---------------------------------------------------------------------------
# Marketplace sellers
# ---------------------------------------------------------------------------
class _SellerOwned(_Owner, SellerAPIView):
    for_seller = True

    def owner(self, request: Request) -> Any:
        from apps.marketplace import services as marketplace

        try:
            return marketplace.seller_for_user(request.user)
        except marketplace.MarketplaceError as exc:
            raise ApiError(exc.detail, exc.code, exc.status) from exc


class SellerIntegrationProvidersView(_SellerOwned, _Providers):
    pass


class SellerIntegrationAccountsView(_SellerOwned, _Accounts):
    pass


class SellerIntegrationAccountView(_SellerOwned, _Account):
    pass


class SellerIntegrationAccountTestView(_SellerOwned, _Test):
    pass


class SellerIntegrationAccountCallsView(_SellerOwned, _Calls):
    pass


class SellerIntegrationAccountRatesView(_SellerOwned, _Rates):
    pass

"""Referrals API: store admin (settings, list, approve/refuse) and the storefront."""

from __future__ import annotations

from typing import Any, ClassVar

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView
from apps.accounts.models import PrincipalType
from apps.modules.permissions import RequiresModule
from apps.rbac.permissions import HasPermission
from apps.referrals import services
from apps.referrals.models import Referral, Reward
from core.api.exceptions import ApiError

R = Referral.Status


def _raise(exc: services.ReferralError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    return request.data if isinstance(request.data, dict) else {}


_MONEY: dict[str, Any] = {"max_digits": 12, "decimal_places": 2}


class ReferralSettingsSerializer(serializers.Serializer):
    friend_reward = serializers.ChoiceField(choices=Reward.choices)
    friend_reward_value = serializers.DecimalField(**_MONEY)
    friend_min_order = serializers.DecimalField(**_MONEY)
    referrer_reward = serializers.ChoiceField(choices=Reward.choices)
    referrer_reward_value = serializers.DecimalField(**_MONEY)
    min_order_value = serializers.DecimalField(**_MONEY)
    monthly_cap = serializers.IntegerField()
    review_required = serializers.BooleanField()
    coupon_days = serializers.IntegerField()


class ReferralSettingsWriteSerializer(serializers.Serializer):
    friend_reward = serializers.ChoiceField(choices=Reward.choices, required=False)
    friend_reward_value = serializers.DecimalField(**_MONEY, required=False)
    friend_min_order = serializers.DecimalField(**_MONEY, required=False)
    referrer_reward = serializers.ChoiceField(choices=Reward.choices, required=False)
    referrer_reward_value = serializers.DecimalField(**_MONEY, required=False)
    min_order_value = serializers.DecimalField(**_MONEY, required=False)
    monthly_cap = serializers.IntegerField(required=False)
    review_required = serializers.BooleanField(required=False)
    coupon_days = serializers.IntegerField(required=False)


class ReferralRowSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display")
    referrer_email = serializers.EmailField(source="referrer.email")
    friend_email = serializers.EmailField(source="friend.email")
    order_number = serializers.SerializerMethodField()
    friend_coupon_code = serializers.SerializerMethodField()
    referrer_coupon_code = serializers.SerializerMethodField()

    class Meta:
        model = Referral
        fields = (
            "id",
            "referrer_id",
            "referrer_email",
            "friend_id",
            "friend_email",
            "code",
            "status",
            "status_label",
            "reason",
            "order_number",
            "available_at",
            "friend_coupon_code",
            "friend_points",
            "friend_rewarded_at",
            "referrer_coupon_code",
            "referrer_points",
            "rewarded_at",
            "created_at",
        )

    def get_order_number(self, obj: Referral) -> str:
        return obj.order.number if obj.order_id and obj.order else ""

    def get_friend_coupon_code(self, obj: Referral) -> str:
        return obj.friend_coupon.code if obj.friend_coupon_id and obj.friend_coupon else ""

    def get_referrer_coupon_code(self, obj: Referral) -> str:
        return obj.referrer_coupon.code if obj.referrer_coupon_id and obj.referrer_coupon else ""


class ReferralCountsSerializer(serializers.Serializer):
    pending = serializers.IntegerField()
    qualifying = serializers.IntegerField()
    review = serializers.IntegerField()
    rewarded = serializers.IntegerField()
    refused = serializers.IntegerField()


class TopReferrerSerializer(serializers.Serializer):
    customer_id = serializers.UUIDField()
    email = serializers.EmailField()
    name = serializers.CharField()
    rewarded = serializers.IntegerField()
    waiting = serializers.IntegerField()
    refused = serializers.IntegerField()


class ReferralListSerializer(serializers.Serializer):
    counts = ReferralCountsSerializer()
    top_referrers = TopReferrerSerializer(many=True)
    results = ReferralRowSerializer(many=True)


class ReferralRefuseSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class _Admin(TenantAdminAPIView):
    permission: ClassVar[str] = ""

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [
            *super().get_permissions(),
            RequiresModule("referrals")(),
            HasPermission(self.permission)(),
        ]


def _referral(pk: Any) -> Referral:
    try:
        return Referral.objects.select_related(
            "referrer", "friend", "order", "friend_coupon", "referrer_coupon"
        ).get(pk=pk)
    except (Referral.DoesNotExist, ValueError, TypeError) as exc:
        raise ApiError("Referral not found.", "not_found", 404) from exc


class ReferralSettingsView(_Admin):
    permission = "referrals.settings.manage_settings"

    @extend_schema(responses={200: ReferralSettingsSerializer})
    def get(self, request: Request) -> Response:
        s = services.get_settings()
        return Response(ReferralSettingsSerializer(services.public_settings(s)).data)

    @extend_schema(
        request=ReferralSettingsWriteSerializer, responses={200: ReferralSettingsSerializer}
    )
    def patch(self, request: Request) -> Response:
        try:
            s = services.update_settings(request.user, dict(_body(request)))
        except services.ReferralError as exc:
            _raise(exc)
        return Response(ReferralSettingsSerializer(services.public_settings(s)).data)


class ReferralsView(_Admin):
    permission = "referrals.referral.view"

    @extend_schema(
        parameters=[OpenApiParameter("status", str, required=False)],
        responses={200: ReferralListSerializer},
        operation_id="referrals_list",
    )
    def get(self, request: Request) -> Response:
        rows = services.referrals(request.query_params.get("status", "")).select_related(
            "friend_coupon", "referrer_coupon"
        )[:200]
        return Response(
            ReferralListSerializer(
                {
                    "counts": services.counts(),
                    "top_referrers": services.top_referrers(),
                    "results": rows,
                }
            ).data
        )


class ReferralApproveView(_Admin):
    permission = "referrals.referral.approve"

    @extend_schema(request=None, responses={200: ReferralRowSerializer})
    def post(self, request: Request, referral_id: str) -> Response:
        try:
            ref = services.approve(request.user, _referral(referral_id))
        except services.ReferralError as exc:
            _raise(exc)
        return Response(ReferralRowSerializer(_referral(ref.pk)).data)


class ReferralRefuseView(_Admin):
    permission = "referrals.referral.approve"

    @extend_schema(request=ReferralRefuseSerializer, responses={200: ReferralRowSerializer})
    def post(self, request: Request, referral_id: str) -> Response:
        try:
            ref = services.refuse(
                request.user, _referral(referral_id), _body(request).get("reason")
            )
        except services.ReferralError as exc:
            _raise(exc)
        return Response(ReferralRowSerializer(_referral(ref.pk)).data)


# --- storefront ------------------------------------------------------------------------------

_CUSTOMER_LABELS = {
    R.PENDING: "Signed up, waiting for their first order",
    R.QUALIFYING: "Ordered: your reward comes after the return window",
    R.REVIEW: "Ordered: being checked by the store",
    R.REWARDED: "Rewarded",
    R.REFUSED: "Not eligible",
}


class StoreReferralRowSerializer(serializers.Serializer):
    friend = serializers.CharField(help_text="The friend's first name, or 'A friend'.")
    status = serializers.ChoiceField(choices=R.choices)
    status_label = serializers.CharField()
    reward = serializers.CharField(help_text="What you got, once rewarded.")
    created_at = serializers.DateTimeField()


class StoreReferralAccountSerializer(serializers.Serializer):
    code = serializers.CharField()
    link_path = serializers.CharField(help_text="Add the store's address in front: /r/<code>.")
    rewarded = serializers.IntegerField()
    referrals = StoreReferralRowSerializer(many=True)


class StoreReferralsSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    friend_offer = serializers.CharField(help_text="What an invited friend gets.")
    referrer_offer = serializers.CharField(help_text="What the customer gets per friend.")
    min_order_value = serializers.DecimalField(**_MONEY)
    account = StoreReferralAccountSerializer(allow_null=True)


class StoreReferralCodeSerializer(serializers.Serializer):
    valid = serializers.BooleanField()
    code = serializers.CharField()
    referrer_name = serializers.CharField(help_text="The referrer's first name, if known.")
    friend_offer = serializers.CharField()


def _customer(request: Request) -> Any:
    user = request.user
    if (
        user
        and user.is_authenticated
        and getattr(user, "principal_type", None) == PrincipalType.CUSTOMER
    ):
        return user
    return None


def _row(ref: Referral) -> dict[str, Any]:
    reward = ""
    if ref.status == R.REWARDED:
        if ref.referrer_coupon_id and ref.referrer_coupon:
            reward = f"Coupon {ref.referrer_coupon.code}"
        elif ref.referrer_points:
            reward = f"{ref.referrer_points} points"
    return {
        "friend": ref.friend.first_name or "A friend",
        "status": ref.status,
        "status_label": _CUSTOMER_LABELS.get(ref.status, ""),
        "reward": reward,
        "created_at": ref.created_at,
    }


class StoreReferralsView(StoreAPIView):
    """The store's referral offer and, when signed in, the customer's code and referrals."""

    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(responses={200: StoreReferralsSerializer})
    def get(self, request: Request) -> Response:
        empty = {
            "enabled": False,
            "friend_offer": "",
            "referrer_offer": "",
            "min_order_value": 0,
            "account": None,
        }
        if not services.enabled():
            return Response(StoreReferralsSerializer(empty).data)
        s = services.get_settings()
        customer = _customer(request)
        account = None
        if customer is not None:
            rc = services.code_for(customer)
            refs = list(
                Referral.objects.filter(referrer=customer)
                .select_related("friend", "referrer_coupon")
                .order_by("-created_at")[:100]
            )
            account = {
                "code": rc.code,
                "link_path": f"/r/{rc.code}",
                "rewarded": sum(1 for r in refs if r.status == R.REWARDED),
                "referrals": [_row(r) for r in refs],
            }
        return Response(
            StoreReferralsSerializer(
                {
                    "enabled": True,
                    "friend_offer": services.friend_offer(s),
                    "referrer_offer": services.reward_text(
                        s.referrer_reward, s.referrer_reward_value
                    ),
                    "min_order_value": s.min_order_value,
                    "account": account,
                }
            ).data
        )


class StoreReferralCodeView(StoreAPIView):
    """Check a referral code (for the /r/<code> landing and the sign-up form)."""

    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(responses={200: StoreReferralCodeSerializer})
    def get(self, request: Request, code: str) -> Response:
        if not services.enabled():
            raise ApiError("This store has no referral programme.", "not_available", 404)
        rc = services.find_code(code)
        return Response(
            StoreReferralCodeSerializer(
                {
                    "valid": rc is not None,
                    "code": rc.code if rc else services.normalize_code(code),
                    "referrer_name": (rc.customer.first_name if rc else "") or "",
                    "friend_offer": services.friend_offer(services.get_settings()),
                }
            ).data
        )

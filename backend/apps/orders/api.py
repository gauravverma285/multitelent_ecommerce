"""Orders API: storefront (/api/v1/store/...) and store admin (/api/v1/admin/...)."""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from django.conf import settings
from django.db.models import Q
from django.http import FileResponse, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, permissions, serializers
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView, TenantAdminModelViewSet
from apps.catalog.models import Product
from apps.customers.api import StoreViewSet
from apps.orders import exchanges, manual, services
from apps.orders.documents import invoice_pdf, packing_slip_pdf
from apps.orders.models import Order, ReturnRequest, Review, Shipment
from apps.payments import services as payments
from apps.payments.gateway import signature, simulator_enabled
from apps.payments.models import Payment
from apps.rbac.permissions import HasPermission
from apps.tax import services as tax
from apps.whatsapp.services import offered_at_checkout
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination
from core.tenant_context import current_tenant

CART_COOKIE = "cart_token"


def _raise(exc: services.OrderError | payments.PaymentError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
    return dict(request.data)


def _customer(request: Request):  # type: ignore[no-untyped-def]
    user = request.user
    return user if user and user.is_authenticated and user.principal_type == "customer" else None


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
class CartCustomizationSerializer(serializers.Serializer):
    label = serializers.CharField()
    value = serializers.CharField()


class CartLineSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    variant = serializers.UUIDField()
    product_slug = serializers.CharField()
    product_name = serializers.CharField()
    variant_label = serializers.CharField()
    sku = serializers.CharField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    quantity = serializers.IntegerField()
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    discount = serializers.DecimalField(max_digits=12, decimal_places=2)
    points_discount = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="The part of ``discount`` paid with points."
    )
    status = serializers.ChoiceField(choices=["ok", "unavailable", "out_of_stock"])
    customization = CartCustomizationSerializer(many=True)
    image_url = serializers.CharField(allow_null=True)


class CartProblemSerializer(serializers.Serializer):
    line = serializers.CharField()
    problem = serializers.CharField()


class AppliedCouponSerializer(serializers.Serializer):
    code = serializers.CharField(help_text="Empty for an automatic promotion.")
    name = serializers.CharField()
    description = serializers.CharField()
    automatic = serializers.BooleanField()


class CartPointsSerializer(serializers.Serializer):
    available = serializers.IntegerField(help_text="The customer's points balance.")
    usable = serializers.IntegerField(help_text="Points this cart can use now (0 if none).")
    value = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="What the usable points take off."
    )
    min_points = serializers.IntegerField()
    problem = serializers.CharField(help_text="Why points cannot be used, if they cannot.")
    using = serializers.BooleanField(help_text="Points are applied to this cart.")


class CartGiftCardSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    last4 = serializers.CharField()
    balance = serializers.DecimalField(max_digits=12, decimal_places=2)
    applied = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="What this card pays on the order."
    )
    expires_on = serializers.DateField()
    problem = serializers.CharField(help_text="Why the card cannot pay, if it cannot.")


class CartSerializer(serializers.Serializer):
    lines = CartLineSerializer(many=True)
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2)
    discount_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    shipping_discount = serializers.DecimalField(max_digits=12, decimal_places=2)
    shipping_total = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="After any free-shipping offer."
    )
    coupon = AppliedCouponSerializer(allow_null=True)
    coupon_code = serializers.CharField(help_text="The code the shopper entered, if any.")
    coupon_problem = serializers.CharField(help_text="Why the entered code does not apply.")
    points = CartPointsSerializer(
        allow_null=True,
        default=None,
        help_text="Loyalty points (signed-in customers of stores with the Loyalty module).",
    )
    points_discount = serializers.DecimalField(
        max_digits=12, decimal_places=2, default=0, help_text="Included in discount_total."
    )
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    gift_cards = CartGiftCardSerializer(
        many=True, default=list, help_text="Gift cards entered at checkout (Phase 14)."
    )
    gift_card_total = serializers.DecimalField(max_digits=12, decimal_places=2, default=0)
    amount_due = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        help_text="What is left to pay after gift cards (online or cash on delivery).",
    )
    deposit_now = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        allow_null=True,
        help_text="Paid now when items take a deposit (online only); the rest is due later.",
    )
    problems = CartProblemSerializer(many=True)
    item_count = serializers.IntegerField()
    cart_token = serializers.CharField(
        required=False, help_text="Mobile clients only (X-Cart-Client: mobile)."
    )


class GiftCardCodeSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=40)


class UsePointsSerializer(serializers.Serializer):
    use = serializers.BooleanField()


class CouponCodeSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=60)


class AddToCartSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.IntegerField(default=1)
    customization = serializers.DictField(
        child=serializers.CharField(allow_blank=True), required=False
    )


class QuantitySerializer(serializers.Serializer):
    quantity = serializers.IntegerField()


class CheckoutOptionsSerializer(serializers.Serializer):
    cod_available = serializers.BooleanField()
    cod_max_amount = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    online_available = serializers.BooleanField()
    simulator = serializers.BooleanField()
    shipping_fee = serializers.DecimalField(max_digits=10, decimal_places=2)
    free_shipping_threshold = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True
    )
    return_window_days = serializers.IntegerField()
    gst_enabled = serializers.BooleanField(help_text="Ask business buyers for their GSTIN.")
    guest_checkout = serializers.BooleanField(help_text="Shoppers may order without an account.")
    guest_cod_limit = serializers.DecimalField(max_digits=12, decimal_places=2)
    exchanges_available = serializers.BooleanField(
        help_text="Customers may ask for an exchange instead of a refund."
    )
    whatsapp_updates = serializers.BooleanField(
        help_text="Offer order updates on WhatsApp (an unticked box at checkout)."
    )
    gift_cards = serializers.BooleanField(
        default=False, help_text="Gift cards can pay for orders (Phase 14)."
    )
    marketing_email = serializers.BooleanField(
        default=False, help_text="Ask 'Email me offers' (an unticked box)."
    )
    marketing_whatsapp = serializers.BooleanField(
        default=False, help_text="Ask 'WhatsApp me offers' (an unticked box)."
    )


class CheckoutAddressSerializer(serializers.Serializer):
    full_name = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True)
    line1 = serializers.CharField(required=False, allow_blank=True)
    line2 = serializers.CharField(required=False, allow_blank=True)
    landmark = serializers.CharField(required=False, allow_blank=True)
    city = serializers.CharField(required=False, allow_blank=True)
    state = serializers.CharField(required=False, allow_blank=True)
    postal_code = serializers.CharField(required=False, allow_blank=True)
    country = serializers.CharField(required=False, allow_blank=True)


class CheckoutSerializer(serializers.Serializer):
    payment_method = serializers.ChoiceField(choices=Order.PaymentMethod.choices)
    address_id = serializers.UUIDField(required=False, allow_null=True)
    address = CheckoutAddressSerializer(required=False)
    save_address = serializers.BooleanField(required=False)
    note = serializers.CharField(required=False, allow_blank=True)
    buyer_gstin = serializers.CharField(required=False, allow_blank=True, max_length=20)
    whatsapp_opt_in = serializers.BooleanField(
        required=False, help_text="The shopper ticked 'order updates on WhatsApp'."
    )
    marketing_email = serializers.BooleanField(
        required=False, help_text="The shopper ticked 'Email me offers' (Phase 14)."
    )
    marketing_whatsapp = serializers.BooleanField(
        required=False, help_text="The shopper ticked 'WhatsApp me offers' (Phase 14)."
    )


class PaymentParamsSerializer(serializers.Serializer):
    key_id = serializers.CharField()
    order_id = serializers.CharField()
    amount = serializers.IntegerField(help_text="Minor units (paise)")
    currency = serializers.CharField()
    simulated = serializers.BooleanField()
    expires_at = serializers.DateTimeField(allow_null=True)


class InstallmentSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=["deposit", "balance"])
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    status = serializers.ChoiceField(choices=["due", "paid", "cancelled"])
    paid_at = serializers.DateTimeField(allow_null=True)


class OrderLineSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    product_name = serializers.CharField()
    variant_label = serializers.CharField()
    sku = serializers.CharField()
    product_slug = serializers.CharField(source="product.slug", default=None)
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    quantity = serializers.IntegerField()
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    discount_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    shipped_quantity = serializers.IntegerField()
    returned_quantity = serializers.IntegerField()
    cancelled_quantity = serializers.IntegerField()
    customization = CartCustomizationSerializer(many=True)
    is_downloadable = serializers.BooleanField()
    requires_shipping = serializers.BooleanField()
    hsn_code = serializers.CharField()
    gst_rate = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True)
    taxable_value = serializers.DecimalField(max_digits=12, decimal_places=2)
    cgst = serializers.DecimalField(max_digits=12, decimal_places=2)
    sgst = serializers.DecimalField(max_digits=12, decimal_places=2)
    igst = serializers.DecimalField(max_digits=12, decimal_places=2)


class OrderEventSerializer(serializers.Serializer):
    created_at = serializers.DateTimeField()
    kind = serializers.CharField()
    message = serializers.CharField()
    is_internal = serializers.BooleanField()
    to_status = serializers.CharField()


class ShipmentLineSerializer(serializers.Serializer):
    order_line = serializers.UUIDField(source="order_line_id")
    quantity = serializers.IntegerField()


class ShipmentTrackingSerializer(serializers.Serializer):
    at = serializers.DateTimeField(allow_null=True)
    location = serializers.CharField()
    text = serializers.CharField()


class ShipmentSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    carrier = serializers.CharField()
    tracking_number = serializers.CharField()
    tracking_url = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField(source="get_status_display")
    created_at = serializers.DateTimeField()
    delivered_at = serializers.DateTimeField(allow_null=True)
    lines = ShipmentLineSerializer(many=True)
    is_courier = serializers.SerializerMethodField()
    tracking = serializers.SerializerMethodField(
        help_text="The courier's scans, newest first (courier shipments only)."
    )

    def get_is_courier(self, obj: Shipment) -> bool:
        return obj.courier_account_id is not None

    @extend_schema_field(ShipmentTrackingSerializer(many=True))
    def get_tracking(self, obj: Shipment) -> list[dict[str, Any]]:
        scans = [e for e in obj.tracking.all() if e.source != "staff"]
        scans.sort(key=lambda e: e.at or e.created_at, reverse=True)
        return ShipmentTrackingSerializer(scans[:50], many=True).data


class AdminShipmentSerializer(ShipmentSerializer):
    courier_account = serializers.UUIDField(source="courier_account_id", allow_null=True)
    courier_account_label = serializers.SerializerMethodField()
    provider = serializers.CharField()
    courier_code = serializers.CharField()
    courier_charge = serializers.DecimalField(max_digits=10, decimal_places=2, allow_null=True)
    cod_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    has_courier_label = serializers.SerializerMethodField()
    pickup_scheduled_for = serializers.DateTimeField(allow_null=True)
    pickup_location = serializers.CharField()
    provider_status = serializers.CharField()
    last_tracked_at = serializers.DateTimeField(allow_null=True)
    cancelled_at = serializers.DateTimeField(allow_null=True)
    rto_received_at = serializers.DateTimeField(allow_null=True)
    staff_notes = serializers.SerializerMethodField(help_text="Actions staff asked of the courier.")

    def get_courier_account_label(self, obj: Shipment) -> str:
        return obj.courier_account.label if obj.courier_account_id else ""

    def get_has_courier_label(self, obj: Shipment) -> bool:
        return bool(obj.label_url) or obj.courier_account_id is not None

    @extend_schema_field(ShipmentTrackingSerializer(many=True))
    def get_staff_notes(self, obj: Shipment) -> list[dict[str, Any]]:
        notes = [e for e in obj.tracking.all() if e.source == "staff"]
        return ShipmentTrackingSerializer(notes, many=True).data


class ReturnLineSerializer(serializers.Serializer):
    order_line = serializers.UUIDField(source="order_line_id")
    product_name = serializers.CharField(source="order_line.product_name")
    quantity = serializers.IntegerField()


class ExchangeItemSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.IntegerField()
    product = serializers.CharField()
    label = serializers.CharField()
    sku = serializers.CharField()


class ExchangeOptionSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    product_id = serializers.UUIDField()
    product = serializers.CharField()
    label = serializers.CharField()
    sku = serializers.CharField()
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    available = serializers.IntegerField(
        allow_null=True, help_text="Sellable online; null when stock is not tracked."
    )


class ReturnSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    status = serializers.CharField()
    reason = serializers.CharField()
    resolution = serializers.CharField(help_text="refund or exchange")
    exchange_items = serializers.SerializerMethodField()
    exchange_credit = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    replacement_order = serializers.CharField(
        source="replacement_order.number", allow_null=True, default=None
    )
    customer_note = serializers.CharField()
    staff_note = serializers.CharField()
    refund_amount = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    created_at = serializers.DateTimeField()
    lines = ReturnLineSerializer(many=True)
    order_number = serializers.CharField(source="order.number")

    @extend_schema_field(ExchangeItemSerializer(many=True))
    def get_exchange_items(self, obj: ReturnRequest) -> list[dict[str, Any]]:
        from apps.catalog.models import ProductVariant

        items = obj.exchange_items or []
        if not items:
            return []
        variants = {
            str(v.pk): v
            for v in ProductVariant.objects.select_related("product").filter(
                pk__in=[i["variant"] for i in items]
            )
        }
        out = []
        for i in items:
            v = variants.get(str(i["variant"]))
            out.append(
                {
                    "variant": i["variant"],
                    "quantity": i["quantity"],
                    "product": v.product.name if v else "",
                    "label": services._variant_label(v) if v else "",
                    "sku": v.sku if v else "",
                }
            )
        return out


class DownloadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    size = serializers.IntegerField()


class CustomerSellerOrderSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    seller_name = serializers.CharField()
    seller_slug = serializers.CharField()
    status = serializers.CharField()
    can_review = serializers.BooleanField()


class OrderSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    channel = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField(source="get_status_display")
    payment_method = serializers.CharField()
    payment_status = serializers.CharField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    created_at = serializers.DateTimeField()
    item_count = serializers.SerializerMethodField()
    email = serializers.CharField()
    customer_name = serializers.SerializerMethodField()
    is_guest = serializers.SerializerMethodField()

    def get_is_guest(self, obj: Order) -> bool:
        # A walk-in at the till has a receipt link key but is not a guest checkout.
        return (
            bool(obj.guest_token_hash)
            and obj.customer_id is None
            and obj.channel != Order.Channel.POS
        )

    def get_item_count(self, obj: Order) -> int:
        return sum(ln.quantity for ln in obj.lines.all())

    def get_customer_name(self, obj: Order) -> str:
        return str((obj.shipping_address or {}).get("full_name", ""))


class OrderGiftCardSerializer(serializers.Serializer):
    last4 = serializers.CharField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    refunded = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="Put back on the card by refunds."
    )


class OrderDetailSerializer(OrderSummarySerializer):
    payment_status_label = serializers.CharField(source="get_payment_status_display")
    exchange_for = serializers.CharField(
        source="exchange_for.number",
        allow_null=True,
        default=None,
        help_text="For a replacement order: the order whose items it replaces.",
    )
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2)
    discount_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    shipping_discount = serializers.DecimalField(max_digits=12, decimal_places=2)
    coupon_code = serializers.CharField()
    points_redeemed = serializers.IntegerField(help_text="Loyalty points spent on the order.")
    points_discount = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="Part of discount_total paid with points."
    )
    gift_cards = serializers.SerializerMethodField()
    shipping_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    refunded_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    cancelled_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    amount_due = serializers.DecimalField(max_digits=12, decimal_places=2)
    installments = serializers.SerializerMethodField()
    amount_to_pay = serializers.SerializerMethodField(
        help_text="What the customer can pay now online (awaiting payment, or a balance due)."
    )
    phone = serializers.CharField()
    shipping_address = serializers.DictField()
    billing_address = serializers.DictField()
    customer_note = serializers.CharField()
    reservation_expires_at = serializers.DateTimeField(allow_null=True)
    paid_at = serializers.DateTimeField(allow_null=True)
    delivered_at = serializers.DateTimeField(allow_null=True)
    tax_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    shipping_gst_rate = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True)
    shipping_tax = serializers.DecimalField(max_digits=12, decimal_places=2)
    place_of_supply = serializers.CharField()
    seller_gstin = serializers.CharField()
    buyer_gstin = serializers.CharField()
    invoice_number = serializers.CharField()
    invoice_date = serializers.DateField(allow_null=True)
    lines = OrderLineSerializer(many=True)
    events = serializers.SerializerMethodField()
    shipments = ShipmentSerializer(many=True)
    returns = ReturnSerializer(many=True)
    downloads = serializers.SerializerMethodField()
    can_cancel = serializers.SerializerMethodField()
    can_return = serializers.SerializerMethodField()
    seller_orders = serializers.SerializerMethodField()

    @extend_schema_field(OrderEventSerializer(many=True))
    def get_events(self, obj: Order) -> list[dict[str, Any]]:
        staff = self.context.get("staff", False)
        events = [e for e in obj.events.all() if staff or not e.is_internal]
        return OrderEventSerializer(events, many=True).data

    @extend_schema_field(InstallmentSerializer(many=True))
    def get_installments(self, obj: Order) -> list[dict[str, Any]]:
        return InstallmentSerializer(obj.installments.all(), many=True).data

    @extend_schema_field(OrderGiftCardSerializer(many=True))
    def get_gift_cards(self, obj: Order) -> list[dict[str, Any]]:
        from apps.payments.models import Payment

        rows = [
            {"last4": p.provider_payment_id, "amount": p.amount, "refunded": p.refunded_amount}
            for p in obj.payments.all()
            if p.method == Payment.Method.GIFT_CARD
        ]
        return OrderGiftCardSerializer(rows, many=True).data

    @extend_schema_field(serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True))
    def get_amount_to_pay(self, obj: Order) -> str | None:
        due = services.next_installment(obj)
        if obj.status == Order.Status.PENDING_PAYMENT:
            return str(due.amount if due else obj.total - services.paid_total(obj))
        if due is not None and obj.payment_status == Order.PaymentStatus.PARTIALLY_PAID:
            return str(due.amount)
        return None

    @extend_schema_field(DownloadSerializer(many=True))
    def get_downloads(self, obj: Order) -> list[dict[str, Any]]:
        if obj.payment_status != Order.PaymentStatus.PAID or obj.status == Order.Status.CANCELLED:
            return []
        from apps.catalog.models import ProductFile

        products = [ln.product_id for ln in obj.lines.all() if ln.is_downloadable and ln.product_id]
        return [
            {"id": f.pk, "name": f.name, "size": f.size}
            for f in ProductFile.objects.filter(product_id__in=products)
        ]

    @extend_schema_field(CustomerSellerOrderSerializer(many=True))
    def get_seller_orders(self, obj: Order) -> list[dict[str, Any]]:
        from apps.marketplace.models import SellerReview

        reviewed = set(
            SellerReview.objects.filter(seller_order__order=obj).values_list(
                "seller_order_id", flat=True
            )
        )
        return [
            {
                "id": so.pk,
                "number": so.number,
                "seller_name": so.seller.display_name,
                "seller_slug": so.seller.slug,
                "status": so.status,
                "can_review": so.status == "delivered" and so.pk not in reviewed,
            }
            for so in obj.seller_orders.select_related("seller")
        ]

    def get_can_cancel(self, obj: Order) -> bool:
        return obj.channel != Order.Channel.EXCHANGE and obj.status in (
            Order.Status.PENDING_PAYMENT,
            Order.Status.CONFIRMED,
        )

    def get_can_return(self, obj: Order) -> bool:
        if obj.status != Order.Status.DELIVERED or obj.delivered_at is None:
            return False
        from datetime import timedelta

        from django.utils import timezone

        window = services.checkout_settings().return_window_days
        return timezone.now() <= obj.delivered_at + timedelta(days=window) and any(
            q > 0 for q in services._returnable(obj).values()
        )


def _order_qs():  # type: ignore[no-untyped-def]
    return Order.objects.prefetch_related(
        "lines__product",
        "events",
        "shipments__lines",
        "shipments__tracking",
        "shipments__courier_account",
        "returns__lines__order_line",
        "payments",
        "installments",
    )


class CheckoutResultSerializer(serializers.Serializer):
    order = OrderDetailSerializer()
    payment = PaymentParamsSerializer(allow_null=True)


class GuestCheckoutSerializer(CheckoutSerializer):
    email = serializers.EmailField(max_length=254)


class GuestCheckoutResultSerializer(CheckoutResultSerializer):
    guest_key = serializers.CharField(
        help_text="Secret that opens the order at /guest-orders/{number}?key=... Show it once."
    )


class VerifyPaymentSerializer(serializers.Serializer):
    razorpay_order_id = serializers.CharField()
    razorpay_payment_id = serializers.CharField()
    razorpay_signature = serializers.CharField()


class SimulatedPaymentSerializer(serializers.Serializer):
    razorpay_order_id = serializers.CharField()
    razorpay_payment_id = serializers.CharField()
    razorpay_signature = serializers.CharField()


class ExchangeItemWriteSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1)


class ReturnRequestWriteSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=sorted(services.RETURN_REASONS))
    lines = serializers.DictField(
        child=serializers.IntegerField(), help_text="{order line id: quantity}"
    )
    note = serializers.CharField(required=False, allow_blank=True)
    resolution = serializers.ChoiceField(
        choices=ReturnRequest.Resolution.choices, required=False, default="refund"
    )
    exchange_items = ExchangeItemWriteSerializer(
        many=True, required=False, help_text="For an exchange: the replacement items."
    )


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True)


class ReviewSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    rating = serializers.IntegerField()
    title = serializers.CharField()
    body = serializers.CharField()
    author_name = serializers.CharField()
    created_at = serializers.DateTimeField()


class ReviewPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    average = serializers.FloatField(allow_null=True)
    can_review = serializers.BooleanField()
    reviews = ReviewSerializer(many=True)


class ReviewWriteSerializer(serializers.Serializer):
    rating = serializers.IntegerField()
    title = serializers.CharField(required=False, allow_blank=True)
    body = serializers.CharField(required=False, allow_blank=True)


# ---------------------------------------------------------------------------
# Storefront: cart and checkout
# ---------------------------------------------------------------------------
class _PublicOrCustomer(StoreAPIView):
    """Open to guests; a signed-in customer is recognised when a session is present."""

    permission_classes: ClassVar[list] = [permissions.AllowAny]


def _cart_response(request: Request, cart, new_token: str | None, code: int = 200) -> Response:  # type: ignore[no-untyped-def]
    body = services.price_cart(cart, _default_address(request))
    mobile = request.headers.get("X-Cart-Client") == "mobile"
    if new_token and mobile:
        body["cart_token"] = new_token
    resp = Response(CartSerializer(body).data, status=code)
    if new_token and not mobile:
        resp.set_cookie(
            CART_COOKIE,
            new_token,
            max_age=60 * 60 * 24 * 30,
            httponly=True,
            samesite="Lax",
            secure=getattr(settings, "AUTH_COOKIE_SECURE", True),
            path="/",
        )
    return resp


def _default_address(request: Request) -> dict[str, Any] | None:
    """Shipping estimate from the default address (checkout recomputes it)."""
    customer = _customer(request)
    if customer is None:
        return None
    from apps.customers.models import Address

    a = Address.objects.filter(customer=customer, is_default_shipping=True).first()
    return {"postal_code": a.postal_code, "state": a.state} if a else None


def _token(request: Request) -> str | None:
    return request.headers.get("X-Cart-Token") or request.COOKIES.get(CART_COOKIE)


class CartView(_PublicOrCustomer):
    @extend_schema(responses={200: CartSerializer})
    def get(self, request: Request) -> Response:
        customer = _customer(request)
        if customer is not None and _token(request):
            services.merge_guest_cart(customer, _token(request))  # guest cart joins after sign-in
        cart = services.find_cart(customer, _token(request))
        if cart is None:
            return Response(
                CartSerializer(
                    {
                        "lines": [],
                        "subtotal": 0,
                        "discount_total": 0,
                        "shipping_discount": 0,
                        "shipping_total": 0,
                        "coupon": None,
                        "coupon_code": "",
                        "coupon_problem": "",
                        "total": 0,
                        "problems": [],
                        "item_count": 0,
                    }
                ).data
            )
        resp = _cart_response(request, cart, None)
        if customer is not None and request.COOKIES.get(CART_COOKIE):
            resp.delete_cookie(CART_COOKIE, path="/")
        return resp


class CartLinesView(_PublicOrCustomer):
    @extend_schema(request=AddToCartSerializer, responses={201: CartSerializer})
    def post(self, request: Request) -> Response:
        data = AddToCartSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cart, token = services.get_or_create_cart(_customer(request), _token(request))
        try:
            services.add_to_cart(
                cart,
                data.validated_data["variant"],
                data.validated_data["quantity"],
                data.validated_data.get("customization") or {},
            )
        except services.OrderError as exc:
            _raise(exc)
        return _cart_response(request, cart, token, 201)


class CartLineView(_PublicOrCustomer):
    def _cart(self, request: Request):  # type: ignore[no-untyped-def]
        cart = services.find_cart(_customer(request), _token(request))
        if cart is None:
            raise ApiError("Your cart is empty.", "not_found", 404)
        return cart

    @extend_schema(request=QuantitySerializer, responses={200: CartSerializer})
    def patch(self, request: Request, line_id: uuid.UUID) -> Response:
        data = QuantitySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cart = self._cart(request)
        try:
            services.set_quantity(cart, line_id, data.validated_data["quantity"])
        except services.OrderError as exc:
            _raise(exc)
        return _cart_response(request, cart, None)

    @extend_schema(responses={200: CartSerializer})
    def delete(self, request: Request, line_id: uuid.UUID) -> Response:
        cart = self._cart(request)
        try:
            services.set_quantity(cart, line_id, 0)
        except services.OrderError as exc:
            _raise(exc)
        return _cart_response(request, cart, None)


class CartCouponView(_PublicOrCustomer):
    """Apply or remove a coupon code. The discount itself is always computed by the server."""

    @extend_schema(request=CouponCodeSerializer, responses={200: CartSerializer})
    def post(self, request: Request) -> Response:
        data = CouponCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cart, token = services.get_or_create_cart(_customer(request), _token(request))
        try:
            services.set_coupon(cart, data.validated_data["code"])
        except services.OrderError as exc:
            _raise(exc)
        return _cart_response(request, cart, token)

    @extend_schema(responses={200: CartSerializer})
    def delete(self, request: Request) -> Response:
        cart = services.find_cart(_customer(request), _token(request))
        if cart is None:
            raise ApiError("Your cart is empty.", "not_found", 404)
        services.set_coupon(cart, "")
        return _cart_response(request, cart, None)


class CartPointsView(_PublicOrCustomer):
    """Spend (or stop spending) loyalty points on the cart. The amount is decided by the
    server: the whole balance up to the store's limit."""

    @extend_schema(request=UsePointsSerializer, responses={200: CartSerializer})
    def put(self, request: Request) -> Response:
        data = UsePointsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cart = services.find_cart(_customer(request), _token(request))
        if cart is None:
            raise ApiError("Your cart is empty.", "not_found", 404)
        try:
            services.set_points(cart, data.validated_data["use"])
        except services.OrderError as exc:
            _raise(exc)
        return _cart_response(request, cart, None)


class CartGiftCardsView(_PublicOrCustomer):
    """Pay with a gift card: enter its code. Limited to 10 attempts an hour per IP address and
    5 wrong codes an hour per cart."""

    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "gift_card_check"

    @extend_schema(request=GiftCardCodeSerializer, responses={200: CartSerializer})
    def post(self, request: Request) -> Response:
        from apps.gift_cards import services as gift_cards

        data = GiftCardCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not gift_cards.enabled():
            raise ApiError("This store does not take gift cards.", "not_available", 404)
        cart = services.find_cart(_customer(request), _token(request))
        if cart is None:
            raise ApiError("Your cart is empty.", "not_found", 404)
        try:
            gift_cards.add_to_cart(
                cart, data.validated_data["code"], request.META.get("REMOTE_ADDR", "")
            )
        except gift_cards.GiftCardError as exc:
            if exc.fields and exc.status == 400:
                raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
            raise ApiError(exc.detail, exc.code, exc.status) from exc
        return _cart_response(request, cart, None)


class CartGiftCardView(_PublicOrCustomer):
    @extend_schema(responses={200: CartSerializer})
    def delete(self, request: Request, card_id: uuid.UUID) -> Response:
        from apps.gift_cards import services as gift_cards

        cart = services.find_cart(_customer(request), _token(request))
        if cart is None:
            raise ApiError("Your cart is empty.", "not_found", 404)
        gift_cards.remove_from_cart(cart, card_id)
        return _cart_response(request, cart, None)


def gift_cards_enabled() -> bool:
    from apps.gift_cards.services import enabled

    return enabled()


class CheckoutOptionsView(_PublicOrCustomer):
    authentication_classes: ClassVar[list] = []

    @extend_schema(responses={200: CheckoutOptionsSerializer})
    def get(self, request: Request) -> Response:
        pay = payments.settings_for_tenant()
        s = services.checkout_settings()
        return Response(
            CheckoutOptionsSerializer(
                {
                    "cod_available": pay.cod_enabled,
                    "cod_max_amount": pay.cod_max_amount,
                    "online_available": payments.online_payments_available(pay),
                    "simulator": simulator_enabled(),
                    "shipping_fee": s.shipping_fee,
                    "free_shipping_threshold": s.free_shipping_threshold,
                    "return_window_days": s.return_window_days,
                    "gst_enabled": tax.settings_for_tenant().gst_enabled,
                    "guest_checkout": s.allow_guest_checkout,
                    "guest_cod_limit": s.guest_cod_limit,
                    "exchanges_available": s.allow_exchanges,
                    "whatsapp_updates": offered_at_checkout(),
                    "gift_cards": gift_cards_enabled(),
                    **_marketing_options(),
                }
            ).data
        )


def _marketing_options() -> dict[str, bool]:
    from apps.campaigns import services as campaigns

    on = campaigns.enabled()
    return {"marketing_email": on, "marketing_whatsapp": on and campaigns.whatsapp_offered()}


def _record_marketing(order: Order, body: dict[str, Any], request: Request) -> None:
    """Phase 14: consent to offers ticked at checkout (recorded with the IP and browser)."""
    from apps.campaigns import services as campaigns

    campaigns.from_checkout(order, body, request._request)
    from apps.campaigns.sending import attribute

    attribute(order)  # placed within 7 days of a campaign click (Phase 14)


class CheckoutView(StoreAPIView):
    """Signed-in customers. Guests use ``GuestCheckoutView`` when the store allows it."""

    @extend_schema(request=CheckoutSerializer, responses={201: CheckoutResultSerializer})
    def post(self, request: Request) -> Response:
        CheckoutSerializer(data=request.data).is_valid(raise_exception=True)
        cart = services.find_cart(request.user, None)
        if cart is None:
            raise ApiError("Your cart is empty.", "empty_cart", 400)
        try:
            order, params = services.checkout(request.user, cart, _body(request))
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        _record_marketing(order, _body(request), request)
        return Response(
            {
                "order": OrderDetailSerializer(_order_qs().get(pk=order.pk)).data,
                "payment": PaymentParamsSerializer(params).data if params else None,
            },
            status=201,
        )


class GuestCheckoutView(_PublicOrCustomer):
    """Phase 11: order without an account (store setting). The cart comes from its token."""

    authentication_classes: ClassVar[list] = []
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "guest_checkout"

    @extend_schema(request=GuestCheckoutSerializer, responses={201: GuestCheckoutResultSerializer})
    def post(self, request: Request) -> Response:
        GuestCheckoutSerializer(data=request.data).is_valid(raise_exception=True)
        body = _body(request)
        body.pop("address_id", None)
        body.pop("save_address", None)
        cart = services.find_cart(None, _token(request))
        if cart is None or cart.customer_id is not None:
            raise ApiError("Your cart is empty.", "empty_cart", 400)
        try:
            order, params = services.checkout(None, cart, body)
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        _record_marketing(order, body, request)
        return Response(
            {
                "order": OrderDetailSerializer(_order_qs().get(pk=order.pk)).data,
                "payment": PaymentParamsSerializer(params).data if params else None,
                "guest_key": order.guest_key,  # type: ignore[attr-defined]
            },
            status=201,
        )


class GuestOrderViewSet(mixins.RetrieveModelMixin, StoreViewSet):
    """Phase 11: a guest's order, opened only with the secret key from its link (``?key=``).

    Guests can see the order, pay for it and download the invoice. Cancelling, returns and
    reviews need an account.
    """

    lookup_field = "number"
    lookup_value_regex = "[A-Z]+-[0-9]{4,}"
    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "guest_order"
    serializer_class = OrderDetailSerializer

    def get_object(self) -> Order:
        number = str(self.kwargs.get("number") or "")
        key = str(self.request.query_params.get("key") or "")
        order = services.guest_order(number, key)
        if order is None:
            raise ApiError("Order not found. Check the link in your email.", "not_found", 404)
        return _order_qs().get(pk=order.pk)

    @extend_schema(
        parameters=[OpenApiParameter("key", OpenApiTypes.STR, required=True)],
        responses={200: OrderDetailSerializer},
    )
    def retrieve(self, request: Request, number: str | None = None) -> Response:
        return Response(OrderDetailSerializer(self.get_object()).data)

    @extend_schema(
        parameters=[OpenApiParameter("key", OpenApiTypes.STR, required=True)],
        request=None,
        responses={200: PaymentParamsSerializer},
    )
    @action(detail=True, methods=["post"])
    def pay(self, request: Request, number: str | None = None) -> Response:
        try:
            params = services.start_online_payment(self.get_object())
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        return Response(PaymentParamsSerializer(params).data)

    @extend_schema(
        parameters=[OpenApiParameter("key", OpenApiTypes.STR, required=True)],
        request=VerifyPaymentSerializer,
        responses={200: OrderDetailSerializer},
    )
    @action(detail=True, methods=["post"], url_path="verify-payment")
    def verify_payment(self, request: Request, number: str | None = None) -> Response:
        VerifyPaymentSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            order = services.verify_payment(self.get_object(), _body(request))
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        return Response(OrderDetailSerializer(_order_qs().get(pk=order.pk)).data)

    @extend_schema(
        parameters=[OpenApiParameter("key", OpenApiTypes.STR, required=True)],
        request=None,
        responses={200: SimulatedPaymentSerializer},
    )
    @action(detail=True, methods=["post"], url_path="simulate-payment")
    def simulate_payment(self, request: Request, number: str | None = None) -> Response:
        """Development / CI only, as for signed-in customers."""
        if not simulator_enabled():
            raise ApiError("Not found.", "not_found", 404)
        return Response(_simulated_params(self.get_object()))

    @extend_schema(
        parameters=[OpenApiParameter("key", OpenApiTypes.STR, required=True)],
        responses={(200, "application/octet-stream"): OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get"], url_path=r"downloads/(?P<file_id>[0-9a-f-]{36})")
    def download(
        self, request: Request, number: str | None = None, file_id: str = ""
    ) -> FileResponse:
        try:
            f = services.download_for(None, self.get_object(), file_id)
        except services.OrderError as exc:
            _raise(exc)
        return FileResponse(
            f.file.open("rb"), as_attachment=True, filename=f.name, content_type=f.content_type
        )

    @extend_schema(
        parameters=[OpenApiParameter("key", OpenApiTypes.STR, required=True)],
        responses={(200, "application/pdf"): OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get"])
    def invoice(self, request: Request, number: str | None = None) -> HttpResponse:
        order = self.get_object()
        if order.status == Order.Status.PENDING_PAYMENT:
            raise ApiError(
                "The invoice is available once the order is confirmed.", "not_ready", 409
            )
        store = current_tenant()
        return _pdf(invoice_pdf(order, store.name if store else ""), f"invoice-{order.number}.pdf")


def _simulated_params(order: Order) -> dict[str, str]:
    payment = order.payments.filter(
        method=Payment.Method.RAZORPAY, simulated=True, status=Payment.Status.CREATED
    ).first()
    if payment is None:
        raise ApiError("No simulated payment is waiting for this order.", "not_found", 404)
    payment_id = f"pay_sim_{uuid.uuid4().hex[:14]}"
    sig = signature(payments.simulator_secret(), f"{payment.provider_order_id}|{payment_id}")
    return {
        "razorpay_order_id": payment.provider_order_id,
        "razorpay_payment_id": payment_id,
        "razorpay_signature": sig,
    }


# ---------------------------------------------------------------------------
# Storefront: customer orders, payments, returns, downloads
# ---------------------------------------------------------------------------
class CustomerOrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, StoreViewSet):
    lookup_field = "number"
    lookup_value_regex = "[A-Z]+-[0-9]{4,}"
    pagination_class = SmallPagePagination

    def get_queryset(self):  # type: ignore[no-untyped-def]
        if getattr(self, "swagger_fake_view", False):
            return Order.objects.none()
        return services.customer_orders(self.request.user).prefetch_related(
            "lines__product",
            "events",
            "shipments__lines",
            "shipments__tracking",
            "returns__lines__order_line",
            "payments",
            "installments",
        )

    def get_serializer_class(self):  # type: ignore[no-untyped-def]
        return OrderSummarySerializer if self.action == "list" else OrderDetailSerializer

    def _detail(self, order: Order, code: int = 200) -> Response:
        return Response(
            OrderDetailSerializer(self.get_queryset().get(pk=order.pk)).data, status=code
        )

    @extend_schema(request=None, responses={200: PaymentParamsSerializer})
    @action(detail=True, methods=["post"])
    def pay(self, request: Request, number: str | None = None) -> Response:
        """Checkout parameters to (re)open online payment for an order awaiting payment."""
        try:
            params = services.start_online_payment(self.get_object())
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        return Response(PaymentParamsSerializer(params).data)

    @extend_schema(request=VerifyPaymentSerializer, responses={200: OrderDetailSerializer})
    @action(detail=True, methods=["post"], url_path="verify-payment")
    def verify_payment(self, request: Request, number: str | None = None) -> Response:
        VerifyPaymentSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            order = services.verify_payment(self.get_object(), _body(request))
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        return self._detail(order)

    @extend_schema(request=None, responses={200: SimulatedPaymentSerializer})
    @action(detail=True, methods=["post"], url_path="simulate-payment")
    def simulate_payment(self, request: Request, number: str | None = None) -> Response:
        """Development / CI only: what Razorpay Checkout returns after a successful payment."""
        if not simulator_enabled():
            raise ApiError("Not found.", "not_found", 404)
        return Response(_simulated_params(self.get_object()))

    @extend_schema(request=CancelSerializer, responses={200: OrderDetailSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, number: str | None = None) -> Response:
        try:
            order = services.cancel_order(
                request.user,
                self.get_object(),
                str(request.data.get("reason") or "Cancelled by the customer")[:200],
                by_customer=True,
            )
        except services.OrderError as exc:
            _raise(exc)
        return self._detail(order)

    @extend_schema(request=ReturnRequestWriteSerializer, responses={201: OrderDetailSerializer})
    @action(detail=True, methods=["post"])
    def returns(self, request: Request, number: str | None = None) -> Response:
        ReturnRequestWriteSerializer(data=request.data).is_valid(raise_exception=True)
        order = self.get_object()
        try:
            services.request_return(request.user, order, _body(request))
        except services.OrderError as exc:
            _raise(exc)
        return self._detail(order, 201)

    @extend_schema(responses={200: ExchangeOptionSerializer(many=True)})
    @action(detail=True, methods=["get"], url_path="exchange-options", pagination_class=None)
    def exchange_options(self, request: Request, number: str | None = None) -> Response:
        rows = exchanges.exchange_options(self.get_object())
        return Response(ExchangeOptionSerializer(rows, many=True).data)

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path=r"downloads/(?P<file_id>[0-9a-f-]{36})")
    def download(
        self, request: Request, number: str | None = None, file_id: str = ""
    ) -> FileResponse:
        try:
            f = services.download_for(request.user, self.get_object(), file_id)
        except services.OrderError as exc:
            _raise(exc)
        return FileResponse(
            f.file.open("rb"), as_attachment=True, filename=f.name, content_type=f.content_type
        )

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def invoice(self, request: Request, number: str | None = None) -> HttpResponse:
        order = self.get_object()
        if order.status == Order.Status.PENDING_PAYMENT:
            raise ApiError(
                "The invoice is available once the order is confirmed.", "not_ready", 409
            )
        return _pdf(invoice_pdf(order, request.user.tenant.name), f"invoice-{order.number}.pdf")


def _pdf(data: bytes, filename: str) -> HttpResponse:
    resp = HttpResponse(data, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


class RazorpayWebhookView(StoreAPIView):
    """Razorpay → us. Authenticated by the webhook signature over the raw body (no session)."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(request=None, responses={200: None})
    def post(self, request: Request) -> Response:
        raw = request._request.body  # raw bytes, exactly as signed
        try:
            result = services.handle_webhook(
                raw,
                request.headers.get("X-Razorpay-Signature", ""),
                request.headers.get("X-Razorpay-Event-Id", ""),
            )
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        return Response({"result": result})


class ProductReviewsView(_PublicOrCustomer):
    def _product(self, slug: str) -> Product:
        from apps.catalog.api import visible_categories, visible_products

        product = visible_products(visible_categories()).filter(slug=slug).first()
        if product is None:
            raise ApiError("Product not found.", "not_found", 404)
        return product

    @extend_schema(responses={200: ReviewPageSerializer})
    def get(self, request: Request, slug: str) -> Response:
        product = self._product(slug)
        customer = _customer(request)
        summary = services.review_summary(product)
        reviews = Review.objects.filter(product=product, status=Review.Status.PUBLISHED)[:50]
        already = (
            customer is not None
            and Review.objects.filter(product=product, customer=customer).exists()
        )
        return Response(
            ReviewPageSerializer(
                {
                    **summary,
                    "reviews": reviews,
                    "can_review": bool(customer)
                    and not already
                    and services.can_review(customer, product),
                }
            ).data
        )

    @extend_schema(request=ReviewWriteSerializer, responses={201: ReviewSerializer})
    def post(self, request: Request, slug: str) -> Response:
        customer = _customer(request)
        if customer is None:
            raise ApiError("Sign in to write a review.", "not_authenticated", 401)
        ReviewWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            review = services.submit_review(customer, self._product(slug), _body(request))
        except services.OrderError as exc:
            _raise(exc)
        return Response(ReviewSerializer(review).data, status=201)


# ---------------------------------------------------------------------------
# Store admin
# ---------------------------------------------------------------------------
class PaymentRecordSerializer(serializers.Serializer):
    method = serializers.CharField()
    status = serializers.CharField()
    amount = serializers.CharField()
    refunded_amount = serializers.CharField()
    provider_payment_id = serializers.CharField()
    simulated = serializers.BooleanField()
    created_at = serializers.DateTimeField()


class AdminOrderDetailSerializer(OrderDetailSerializer):
    payments = serializers.SerializerMethodField()
    shipments = AdminShipmentSerializer(many=True)

    @extend_schema_field(PaymentRecordSerializer(many=True))
    def get_payments(self, obj: Order) -> list[dict[str, Any]]:
        return [
            {
                "method": p.method,
                "status": p.status,
                "amount": str(p.amount),
                "refunded_amount": str(p.refunded_amount),
                "provider_payment_id": p.provider_payment_id,
                "simulated": p.simulated,
                "created_at": p.created_at,
            }
            for p in obj.payments.all()
        ]


class StatusWriteSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Order.Status.choices)
    note = serializers.CharField(required=False, allow_blank=True)


class ShipmentWriteSerializer(serializers.Serializer):
    lines = serializers.DictField(
        child=serializers.IntegerField(),
        required=False,
        help_text="{order line id: quantity}; omit to ship everything left",
    )
    carrier = serializers.CharField(required=False, allow_blank=True)
    tracking_number = serializers.CharField(required=False, allow_blank=True)
    tracking_url = serializers.CharField(required=False, allow_blank=True)


class ShipmentStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[("out_for_delivery", "Out for delivery"), ("delivered", "Delivered")]
    )


class NoteWriteSerializer(serializers.Serializer):
    message = serializers.CharField()
    internal = serializers.BooleanField(default=True)


class RefundWriteSerializer(serializers.Serializer):
    amount = serializers.CharField()
    reason = serializers.CharField(required=False, allow_blank=True)


class BulkStatusSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=100)
    status = serializers.ChoiceField(choices=Order.Status.choices)


class BulkStatusResultSerializer(serializers.Serializer):
    updated = serializers.ListField(child=serializers.CharField())
    skipped = serializers.ListField(child=serializers.DictField())


class BalanceOfflineSerializer(serializers.Serializer):
    method = serializers.CharField(max_length=40, help_text="For example UPI, bank transfer, cash.")
    reference = serializers.CharField(required=False, allow_blank=True, max_length=64)


class ManualOrderLineSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1)
    customization = serializers.DictField(child=serializers.CharField(), required=False)


class ManualItemSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    product = serializers.CharField()
    label = serializers.CharField()
    sku = serializers.CharField()
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    available = serializers.IntegerField(
        allow_null=True, help_text="Sellable online; null when stock is not tracked."
    )


class ManualQuoteSerializer(serializers.Serializer):
    lines = ManualOrderLineSerializer(many=True)
    coupon_code = serializers.CharField(required=False, allow_blank=True)
    address = CheckoutAddressSerializer(required=False)


class ManualOrderSerializer(ManualQuoteSerializer):
    email = serializers.EmailField(
        help_text="The customer's email. Their account is used if they have one in this store."
    )
    payment_method = serializers.ChoiceField(
        choices=[
            ("cod", "Cash on delivery"),
            ("razorpay", "Payment link (online)"),
            ("offline", "Paid offline"),
        ]
    )
    offline_method = serializers.CharField(required=False, allow_blank=True, max_length=40)
    offline_reference = serializers.CharField(required=False, allow_blank=True, max_length=64)
    note = serializers.CharField(required=False, allow_blank=True)
    buyer_gstin = serializers.CharField(required=False, allow_blank=True, max_length=20)


class AdminOrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "orders.order.view",
        "retrieve": "orders.order.view",
        "invoice": "orders.order.view",
        "packing_slip": "orders.order.view",
        "set_status": "orders.order.edit",
        "cancel": "orders.order.edit",
        "ship": "orders.order.edit",
        "shipment_status": "orders.order.edit",
        "note": "orders.order.edit",
        "bulk_status": "orders.order.edit",
        "refund": "orders.order.refund",
        "create_manual": "orders.order.create",
        "quote_manual": "orders.order.create",
        "manual_items": "orders.order.create",
        "balance_paid_offline": "orders.order.edit",
        "balance_reminder": "orders.order.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = _order_qs()
        p = self.request.query_params
        if p.get("status") in Order.Status.values:
            qs = qs.filter(status=p["status"])
        if p.get("payment_status") in Order.PaymentStatus.values:
            qs = qs.filter(payment_status=p["payment_status"])
        if p.get("channel") in Order.Channel.values:
            qs = qs.filter(channel=p["channel"])
        q = (p.get("q") or "").strip()[:100]
        if q:
            qs = qs.filter(
                Q(number__iexact=q)
                | Q(email__icontains=q)
                | Q(shipping_address__full_name__icontains=q)
                | Q(lines__sku__iexact=q)
            ).distinct()
        return qs.order_by("-created_at")

    def get_serializer_class(self):  # type: ignore[no-untyped-def]
        return OrderSummarySerializer if self.action == "list" else AdminOrderDetailSerializer

    def get_serializer_context(self) -> dict[str, Any]:
        return {**super().get_serializer_context(), "staff": True}

    def _detail(self, order: Order) -> Response:
        return Response(
            AdminOrderDetailSerializer(_order_qs().get(pk=order.pk), context={"staff": True}).data
        )

    @extend_schema(
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR),
            OpenApiParameter("payment_status", OpenApiTypes.STR),
            OpenApiParameter("channel", OpenApiTypes.STR, description="online, pos or manual"),
            OpenApiParameter("q", OpenApiTypes.STR),
            OpenApiParameter("page", OpenApiTypes.INT),
        ],
        responses={200: OrderSummarySerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        return super().list(request)

    @extend_schema(request=StatusWriteSerializer, responses={200: AdminOrderDetailSerializer})
    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request: Request, pk: str | None = None) -> Response:
        data = StatusWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            order = services.set_status(
                request.user,
                self.get_object(),
                data.validated_data["status"],
                data.validated_data.get("note", ""),
            )
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        return self._detail(order)

    @extend_schema(request=CancelSerializer, responses={200: AdminOrderDetailSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        try:
            order = services.cancel_order(
                request.user,
                self.get_object(),
                str(request.data.get("reason") or "Cancelled by the store")[:200],
            )
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        return self._detail(order)

    @extend_schema(request=ShipmentWriteSerializer, responses={201: AdminOrderDetailSerializer})
    @action(detail=True, methods=["post"], url_path="shipments")
    def ship(self, request: Request, pk: str | None = None) -> Response:
        ShipmentWriteSerializer(data=request.data).is_valid(raise_exception=True)
        order = self.get_object()
        try:
            services.create_shipment(request.user, order, _body(request))
        except services.OrderError as exc:
            _raise(exc)
        resp = self._detail(order)
        resp.status_code = 201
        return resp

    @extend_schema(request=ShipmentStatusSerializer, responses={200: AdminOrderDetailSerializer})
    @action(detail=True, methods=["patch"], url_path=r"shipments/(?P<shipment_id>[0-9a-f-]{36})")
    def shipment_status(
        self, request: Request, pk: str | None = None, shipment_id: str = ""
    ) -> Response:
        data = ShipmentStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        order = self.get_object()
        shipment = Shipment.objects.filter(order=order, pk=shipment_id).first()
        if shipment is None:
            raise ApiError("Shipment not found.", "not_found", 404)
        try:
            services.update_shipment(request.user, shipment, data.validated_data["status"])
        except services.OrderError as exc:
            _raise(exc)
        return self._detail(order)

    @extend_schema(request=NoteWriteSerializer, responses={201: AdminOrderDetailSerializer})
    @action(detail=True, methods=["post"], url_path="notes")
    def note(self, request: Request, pk: str | None = None) -> Response:
        data = NoteWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        order = self.get_object()
        try:
            services.add_note(
                request.user, order, data.validated_data["message"], data.validated_data["internal"]
            )
        except services.OrderError as exc:
            _raise(exc)
        resp = self._detail(order)
        resp.status_code = 201
        return resp

    @extend_schema(request=ManualOrderSerializer, responses={201: AdminOrderDetailSerializer})
    @action(detail=False, methods=["post"], url_path="manual")
    def create_manual(self, request: Request) -> Response:
        """Phase 12: create an order for a customer (COD, payment link or paid offline)."""
        ManualOrderSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            order = manual.create(request.user, _body(request))
        except (services.OrderError, payments.PaymentError) as exc:
            _raise(exc)
        resp = self._detail(order)
        resp.status_code = 201
        return resp

    @extend_schema(
        parameters=[OpenApiParameter("q", OpenApiTypes.STR, description="Name, SKU or barcode")],
        responses={200: ManualItemSerializer(many=True)},
    )
    @action(detail=False, methods=["get"], url_path="manual/items", pagination_class=None)
    def manual_items(self, request: Request) -> Response:
        rows = manual.search_items(str(request.query_params.get("q") or ""))
        return Response(ManualItemSerializer(rows, many=True).data)

    @extend_schema(request=ManualQuoteSerializer, responses={200: CartSerializer})
    @action(detail=False, methods=["post"], url_path="manual/quote")
    def quote_manual(self, request: Request) -> Response:
        """Live prices, discounts, shipping and stock problems for the new-order form."""
        ManualQuoteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            body = manual.quote(_body(request))
        except services.OrderError as exc:
            _raise(exc)
        return Response(CartSerializer(body).data)

    @extend_schema(request=BalanceOfflineSerializer, responses={200: AdminOrderDetailSerializer})
    @action(detail=True, methods=["post"], url_path="balance/paid-offline")
    def balance_paid_offline(self, request: Request, pk: str | None = None) -> Response:
        """Record that the customer paid the balance of a deposit order outside the store."""
        BalanceOfflineSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            order = services.pay_balance_offline(
                request.user,
                self.get_object(),
                request.data.get("method"),
                request.data.get("reference"),
            )
        except services.OrderError as exc:
            _raise(exc)
        return self._detail(order)

    @extend_schema(request=None, responses={200: AdminOrderDetailSerializer})
    @action(detail=True, methods=["post"], url_path="balance/remind")
    def balance_reminder(self, request: Request, pk: str | None = None) -> Response:
        """Email the customer a reminder with the link to pay their balance."""
        order = self.get_object()
        try:
            services.send_balance_reminder(request.user, order)
        except services.OrderError as exc:
            _raise(exc)
        return self._detail(order)

    @extend_schema(request=RefundWriteSerializer, responses={200: AdminOrderDetailSerializer})
    @action(detail=True, methods=["post"])
    def refund(self, request: Request, pk: str | None = None) -> Response:
        data = RefundWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            order = services.manual_refund(
                request.user,
                self.get_object(),
                data.validated_data["amount"],
                data.validated_data.get("reason", ""),
            )
        except services.OrderError as exc:
            _raise(exc)
        return self._detail(order)

    @extend_schema(request=BulkStatusSerializer, responses={200: BulkStatusResultSerializer})
    @action(detail=False, methods=["post"], url_path="bulk-status")
    def bulk_status(self, request: Request) -> Response:
        data = BulkStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        orders = list(Order.objects.filter(pk__in=data.validated_data["ids"]))
        return Response(services.bulk_status(request.user, orders, data.validated_data["status"]))

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def invoice(self, request: Request, pk: str | None = None) -> HttpResponse:
        order = self.get_object()
        return _pdf(invoice_pdf(order, request.user.tenant.name), f"invoice-{order.number}.pdf")

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path="packing-slip")
    def packing_slip(self, request: Request, pk: str | None = None) -> HttpResponse:
        order = self.get_object()
        return _pdf(
            packing_slip_pdf(order, request.user.tenant.name), f"packing-slip-{order.number}.pdf"
        )


class ReturnDecisionSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True)


class ReturnApproveSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True)
    resolution = serializers.ChoiceField(
        choices=ReturnRequest.Resolution.choices,
        required=False,
        help_text="Settle as a refund or an exchange (default: what the customer asked for).",
    )
    exchange_items = ExchangeItemWriteSerializer(
        many=True, required=False, help_text="Change the replacement items."
    )


class CancelExchangeSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True)


class ReceiveReturnSerializer(serializers.Serializer):
    restock = serializers.BooleanField(default=True)


class ReturnRefundSerializer(serializers.Serializer):
    amount = serializers.CharField(required=False, allow_blank=True)


class AdminReturnViewSet(mixins.ListModelMixin, TenantAdminModelViewSet):
    serializer_class = ReturnSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "orders.return.view",
        "approve": "orders.return.approve",
        "reject": "orders.return.approve",
        "receive": "orders.return.approve",
        "refund": "orders.order.refund",
        "exchange_options": "orders.return.approve",
        "cancel_exchange": "orders.return.approve",
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR),
            OpenApiParameter("page", OpenApiTypes.INT),
        ],
        responses={200: ReturnSerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        return super().list(request)

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = ReturnRequest.objects.select_related("order", "replacement_order").prefetch_related(
            "lines__order_line"
        )
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st in ReturnRequest.Status.values else qs

    def _do(self, fn: Any, *args: Any) -> Response:
        try:
            rr = fn(self.request.user, self.get_object(), *args)
        except services.OrderError as exc:
            _raise(exc)
        return Response(ReturnSerializer(self.get_queryset().get(pk=rr.pk)).data)

    @extend_schema(request=ReturnApproveSerializer, responses={200: ReturnSerializer})
    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: str | None = None) -> Response:
        data = ReturnApproveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        items = request.data.get("exchange_items")
        if isinstance(items, list):
            items = [
                {"variant": str(i.get("variant") or ""), "quantity": i.get("quantity")}
                if isinstance(i, dict)
                else {}
                for i in items
            ]
        else:
            items = None

        def approve(actor: Any, rr: ReturnRequest) -> ReturnRequest:
            return services.decide_return(
                actor,
                rr,
                True,
                str(request.data.get("note") or ""),
                resolution=data.validated_data.get("resolution"),
                exchange_items=items,
            )

        return self._do(approve)

    @extend_schema(responses={200: ExchangeOptionSerializer(many=True)})
    @action(detail=True, methods=["get"], url_path="exchange-options", pagination_class=None)
    def exchange_options(self, request: Request, pk: str | None = None) -> Response:
        rows = exchanges.exchange_options(self.get_object().order)
        return Response(ExchangeOptionSerializer(rows, many=True).data)

    @extend_schema(request=CancelExchangeSerializer, responses={200: ReturnSerializer})
    @action(detail=True, methods=["post"], url_path="cancel-exchange")
    def cancel_exchange(self, request: Request, pk: str | None = None) -> Response:
        return self._do(exchanges.cancel_exchange, str(request.data.get("reason") or ""))

    @extend_schema(request=ReturnDecisionSerializer, responses={200: ReturnSerializer})
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.decide_return, False, str(request.data.get("note") or ""))

    @extend_schema(request=ReceiveReturnSerializer, responses={200: ReturnSerializer})
    @action(detail=True, methods=["post"])
    def receive(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.receive_return, request.data.get("restock", True) is not False)

    @extend_schema(request=ReturnRefundSerializer, responses={200: ReturnSerializer})
    @action(detail=True, methods=["post"])
    def refund(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.refund_return, request.data.get("amount"))


class AdminReviewSerializer(ReviewSerializer):
    status = serializers.CharField()
    product_name = serializers.CharField(source="product.name")


class ReviewStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Review.Status.choices)


class AdminReviewViewSet(mixins.ListModelMixin, TenantAdminModelViewSet):
    serializer_class = AdminReviewSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "orders.review.view",
        "partial_update": "orders.review.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Review.objects.select_related("product")

    @extend_schema(request=ReviewStatusSerializer, responses={200: AdminReviewSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        data = ReviewStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        review = self.get_object()
        review.status = data.validated_data["status"]
        review.save(update_fields=["status", "updated_at"])
        return Response(AdminReviewSerializer(review).data)


class GoLiveStepSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()
    done = serializers.BooleanField()
    detail = serializers.CharField()


class PaymentSettingsSerializer(serializers.Serializer):
    razorpay_enabled = serializers.BooleanField()
    razorpay_key_id = serializers.CharField(allow_blank=True)
    razorpay_key_secret_set = serializers.BooleanField()
    razorpay_webhook_secret_set = serializers.BooleanField()
    cod_enabled = serializers.BooleanField()
    cod_max_amount = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    simulator = serializers.BooleanField()
    key_mode = serializers.CharField(help_text="live, test or empty (from the key id prefix).")
    webhook_path = serializers.CharField()
    last_webhook_at = serializers.DateTimeField(allow_null=True)
    last_webhook_event = serializers.CharField()
    live_payment_at = serializers.DateTimeField(allow_null=True)
    checklist = GoLiveStepSerializer(many=True)


class PaymentSettingsWriteSerializer(serializers.Serializer):
    razorpay_enabled = serializers.BooleanField(required=False)
    razorpay_key_id = serializers.CharField(required=False, allow_blank=True)
    razorpay_key_secret = serializers.CharField(required=False, allow_blank=True, write_only=True)
    razorpay_webhook_secret = serializers.CharField(
        required=False, allow_blank=True, write_only=True
    )
    cod_enabled = serializers.BooleanField(required=False)
    cod_max_amount = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class PaymentSettingsView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("payments.settings.manage_settings")()]

    @extend_schema(responses={200: PaymentSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(
            PaymentSettingsSerializer(payments.public_settings(payments.settings_for_tenant())).data
        )

    @extend_schema(
        request=PaymentSettingsWriteSerializer, responses={200: PaymentSettingsSerializer}
    )
    def patch(self, request: Request) -> Response:
        PaymentSettingsWriteSerializer(data=request.data, partial=True).is_valid(
            raise_exception=True
        )
        try:
            s = payments.update_settings(request.user, _body(request))
        except payments.PaymentError as exc:
            _raise(exc)
        return Response(PaymentSettingsSerializer(payments.public_settings(s)).data)


class CheckoutSettingsSerializer(serializers.Serializer):
    shipping_fee = serializers.DecimalField(max_digits=10, decimal_places=2)
    free_shipping_threshold = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True
    )
    return_window_days = serializers.IntegerField()
    allow_guest_checkout = serializers.BooleanField()
    allow_exchanges = serializers.BooleanField()
    guest_cod_limit = serializers.DecimalField(max_digits=12, decimal_places=2)
    payment_link_hours = serializers.IntegerField()
    balance_due = serializers.ChoiceField(choices=["before_dispatch", "on_delivery"])


class CheckoutSettingsWriteSerializer(serializers.Serializer):
    shipping_fee = serializers.CharField(required=False)
    free_shipping_threshold = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    return_window_days = serializers.IntegerField(required=False)
    allow_guest_checkout = serializers.BooleanField(required=False)
    allow_exchanges = serializers.BooleanField(required=False)
    guest_cod_limit = serializers.CharField(required=False)
    payment_link_hours = serializers.IntegerField(required=False)
    balance_due = serializers.ChoiceField(
        choices=["before_dispatch", "on_delivery"], required=False
    )


class CheckoutSettingsView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("orders.settings.manage_settings")()]

    @extend_schema(responses={200: CheckoutSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(CheckoutSettingsSerializer(services.checkout_settings()).data)

    @extend_schema(
        request=CheckoutSettingsWriteSerializer, responses={200: CheckoutSettingsSerializer}
    )
    def patch(self, request: Request) -> Response:
        CheckoutSettingsWriteSerializer(data=request.data, partial=True).is_valid(
            raise_exception=True
        )
        try:
            s = services.update_checkout_settings(request.user, _body(request))
        except services.OrderError as exc:
            _raise(exc)
        return Response(CheckoutSettingsSerializer(s).data)

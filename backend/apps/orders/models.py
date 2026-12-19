"""Cart, orders, fulfilment, returns and reviews. Tenant-owned with RLS (migration 0002).

Orders snapshot everything a later catalog change could alter (names, SKUs, prices, addresses):
an order always shows what the customer bought, at the price they paid.
"""

from __future__ import annotations

from django.db import models
from django.db.models import F, Q

from core.models import TenantOwnedModel


class CheckoutSettings(TenantOwnedModel):
    shipping_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    free_shipping_threshold = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    return_window_days = models.PositiveSmallIntegerField(default=7)
    # Guest checkout (Phase 11): off until the store allows it.
    allow_guest_checkout = models.BooleanField(default=False)
    # Largest cash-on-delivery total for guests; 0 means guests must pay online.
    guest_cod_limit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Manual orders sent with a payment link (Phase 12): how long the stock is held unpaid.
    payment_link_hours = models.PositiveSmallIntegerField(default=48)
    # Exchanges (Phase 12): customers may ask for an exchange instead of a refund. Staff can
    # always turn an approved return into an exchange.
    allow_exchanges = models.BooleanField(default=False)

    class BalanceDue(models.TextChoices):
        BEFORE_DISPATCH = "before_dispatch", "Before dispatch"
        ON_DELIVERY = "on_delivery", "On delivery (collected by the courier)"

    # Partial payments (Phase 12): when the balance of a deposit order must be paid.
    balance_due = models.CharField(
        max_length=20, choices=BalanceDue.choices, default=BalanceDue.BEFORE_DISPATCH
    )

    class Meta:
        db_table = "orders_checkout_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_checkout_settings")]


class Cart(TenantOwnedModel):
    customer = models.OneToOneField(
        "accounts.User", null=True, blank=True, on_delete=models.CASCADE, related_name="cart"
    )
    # SHA-256 of the guest cart token (the token itself lives only in the shopper's cookie).
    # NULL for customer carts (NULLs never collide in the unique constraint below).
    token_hash = models.CharField(max_length=64, null=True, blank=True)  # noqa: DJ001
    coupon_code = models.CharField(max_length=40, blank=True)  # entered by the shopper (Phase 10)
    use_points = models.BooleanField(default=False)  # Phase 14: spend loyalty points

    class Meta:
        db_table = "orders_cart"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "token_hash"], name="uniq_guest_cart_token"),
            models.CheckConstraint(
                condition=Q(customer__isnull=False) | Q(token_hash__isnull=False),
                name="cart_has_owner",
            ),
        ]


class CartLine(TenantOwnedModel):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.CASCADE, related_name="+"
    )
    quantity = models.PositiveSmallIntegerField(default=1)
    customization = models.JSONField(default=dict, blank=True)  # {field id: value}

    class Meta:
        db_table = "orders_cart_line"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1) & Q(quantity__lte=99), name="cart_quantity_range"
            ),
        ]


class Order(TenantOwnedModel):
    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "Awaiting payment"
        CONFIRMED = "confirmed", "Confirmed"
        PROCESSING = "processing", "Processing"
        PACKED = "packed", "Packed"
        PARTIALLY_FULFILLED = "partially_fulfilled", "Partially shipped"
        SHIPPED = "shipped", "Shipped"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for delivery"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"
        RETURNED = "returned", "Returned"
        REFUNDED = "refunded", "Refunded"

    class PaymentMethod(models.TextChoices):
        RAZORPAY = "razorpay", "Online (Razorpay)"
        COD = "cod", "Cash on delivery"
        # Point of sale (Phase 10): recorded tender; the card terminal is outside the system.
        CASH = "cash", "Cash (in store)"
        UPI = "upi", "UPI (in store)"
        CARD = "card", "Card (in store)"
        # Manual orders (Phase 12): bank transfer, UPI to the shop, cash at the counter...
        OFFLINE = "offline", "Paid offline"
        CREDIT = "credit", "Exchange credit"
        GIFT_CARD = "gift_card", "Gift card"  # paid in full by gift cards (Phase 14)

    class Channel(models.TextChoices):
        ONLINE = "online", "Online store"
        POS = "pos", "Point of sale"
        MANUAL = "manual", "Created by staff"
        EXCHANGE = "exchange", "Exchange replacement"
        GIFT_CARD = "gift_card", "Gift card sale"  # a customer buying a gift card (Phase 14)

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PAID = "paid", "Paid"
        COD_PENDING = "cod_pending", "To collect on delivery"
        PARTIALLY_PAID = "partially_paid", "Deposit paid, balance due"
        PARTIALLY_REFUNDED = "partially_refunded", "Partially refunded"
        REFUNDED = "refunded", "Refunded"
        VOID = "void", "Not charged"

    number = models.CharField(max_length=20)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.ONLINE)
    # POS: the shop location the sale was rung up at, and by whom.
    location = models.ForeignKey(
        "inventory.Location", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by_id = models.UUIDField(null=True, blank=True)
    customer = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders"
    )
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices)
    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices)
    payment_status = models.CharField(max_length=20, choices=PaymentStatus.choices)
    currency = models.CharField(max_length=3, default="INR")
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    shipping_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Phase 10 promotions: discount on items (allocated to lines) and on shipping, and the offer.
    discount_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    shipping_discount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    coupon_code = models.CharField(max_length=40, blank=True)
    # Phase 14: loyalty points spent on the order. ``points_discount`` is part of
    # ``discount_total`` (allocated to the lines like a coupon, so GST follows what is paid).
    points_redeemed = models.PositiveIntegerField(default=0)
    points_discount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    refunded_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Value of lines cancelled after the order was placed (Phase 12: a marketplace seller
    # rejected their items). ``total`` stays as placed; ``amount_due`` is what is still owed.
    cancelled_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    shipping_address = models.JSONField()
    billing_address = models.JSONField()
    customer_note = models.CharField(max_length=500, blank=True)
    # Exchanges (Phase 12): a replacement order points at the order whose items it replaces.
    # Point of sale (Phase 12): the till shift the sale was rung up on.
    pos_shift = models.ForeignKey(
        "pos.Shift", null=True, blank=True, on_delete=models.PROTECT, related_name="orders"
    )
    exchange_for = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="replacements"
    )
    # Guest orders (Phase 11): SHA-256 hashes of the secret keys that open the order: one for
    # the browser that placed it, one for the emailed link (created inside the email task, so
    # no raw key travels through the message broker).
    guest_token_hash = models.CharField(max_length=64, blank=True)
    guest_email_token_hash = models.CharField(max_length=64, blank=True)
    reservation_expires_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    # GST snapshot (Phase 11). Empty while the store has GST off. Prices are tax-inclusive, so
    # these split what was charged; they never change ``total``.
    tax_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    shipping_gst_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    shipping_taxable = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    shipping_tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    place_of_supply = models.CharField(max_length=2, blank=True)  # GST state code
    seller_gstin = models.CharField(max_length=15, blank=True)
    buyer_gstin = models.CharField(max_length=15, blank=True)
    invoice_number = models.CharField(max_length=30, blank=True)
    invoice_date = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "orders_order"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_order_number"),
            models.CheckConstraint(
                condition=Q(total=F("subtotal") - F("discount_total") + F("shipping_total")),
                name="order_total_adds_up",
            ),
            models.CheckConstraint(
                condition=Q(discount_total__gte=0) & Q(discount_total__lte=F("subtotal")),
                name="order_discount_within_subtotal",
            ),
            models.CheckConstraint(
                condition=Q(refunded_total__gte=0) & Q(refunded_total__lte=F("total")),
                name="order_refund_within_total",
            ),
            models.CheckConstraint(
                condition=Q(points_discount__gte=0) & Q(points_discount__lte=F("discount_total")),
                name="order_points_within_discount",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_total__gte=0) & Q(cancelled_total__lte=F("total")),
                name="order_cancelled_within_total",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "-created_at"]),
            models.Index(fields=["tenant", "customer"]),
            models.Index(fields=["tenant", "-created_at"]),  # analytics date ranges
        ]

    def __str__(self) -> str:
        return self.number

    @property
    def amount_due(self):  # type: ignore[no-untyped-def]
        """The order's value after cancelled lines (what is charged or collected)."""
        return self.total - self.cancelled_total


class OrderInstallment(TenantOwnedModel):
    """Payment schedule of a deposit order (Phase 12): a deposit now, the balance later."""

    class Kind(models.TextChoices):
        DEPOSIT = "deposit", "Deposit"
        BALANCE = "balance", "Balance"

    class Status(models.TextChoices):
        DUE = "due", "Due"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="installments")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DUE)
    payment = models.ForeignKey(
        "payments.Payment", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "orders_installment"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["order", "kind"], name="one_installment_per_kind"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="installment_positive"),
        ]


class OrderLine(TenantOwnedModel):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    variant = models.ForeignKey(
        "catalog.ProductVariant", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    product_name = models.CharField(max_length=200)
    variant_label = models.CharField(max_length=200, blank=True)
    sku = models.CharField(max_length=64)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    quantity = models.PositiveSmallIntegerField()
    line_total = models.DecimalField(max_digits=12, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)  # Phase 10
    # Phase 14: the part of ``discount_amount`` paid with loyalty points (borne by the store).
    points_discount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    shipped_quantity = models.PositiveSmallIntegerField(default=0)
    returned_quantity = models.PositiveSmallIntegerField(default=0)
    # Units cancelled after placing (Phase 12: the seller rejected them); never shipped.
    cancelled_quantity = models.PositiveSmallIntegerField(default=0)
    customization = models.JSONField(default=list, blank=True)  # [{"label":..., "value":...}]
    is_downloadable = models.BooleanField(default=False)
    requires_shipping = models.BooleanField(default=True)  # physical goods only
    # Marketplace (Phase 9): which seller fulfils the line and the commission taken.
    seller = models.ForeignKey(
        "marketplace.Seller", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    commission_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    commission_rule = models.CharField(max_length=60, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    # GST snapshot (Phase 11): split of ``line_total - discount_amount``.
    hsn_code = models.CharField(max_length=8, blank=True)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    taxable_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cgst = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    igst = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    @property
    def net_total(self):  # type: ignore[no-untyped-def]
        """What the customer paid for this line (after its share of the discount)."""
        return self.line_total - self.discount_amount

    @property
    def seller_total(self):  # type: ignore[no-untyped-def]
        """What a marketplace seller is paid on: points are the store's cost, not the seller's."""
        return self.line_total - self.discount_amount + self.points_discount

    @property
    def to_ship(self) -> int:
        return self.quantity - self.cancelled_quantity - self.shipped_quantity

    class Meta:
        db_table = "orders_order_line"
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1), name="order_line_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(shipped_quantity__lte=F("quantity") - F("cancelled_quantity")),
                name="order_line_not_over_shipped",
            ),
            models.CheckConstraint(
                condition=Q(returned_quantity__lte=F("quantity")),
                name="order_line_not_over_returned",
            ),
            models.CheckConstraint(
                condition=Q(line_total=F("unit_price") * F("quantity")), name="order_line_total"
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0) & Q(discount_amount__lte=F("line_total")),
                name="order_line_discount_within_total",
            ),
            models.CheckConstraint(
                condition=Q(points_discount__gte=0) & Q(points_discount__lte=F("discount_amount")),
                name="order_line_points_within_discount",
            ),
        ]


class OrderEvent(TenantOwnedModel):
    """Order timeline. ``is_internal`` events are visible to staff only."""

    class Kind(models.TextChoices):
        STATUS = "status", "Status"
        PAYMENT = "payment", "Payment"
        SHIPMENT = "shipment", "Shipment"
        RETURN = "return", "Return"
        NOTE = "note", "Note"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    message = models.CharField(max_length=500)
    is_internal = models.BooleanField(default=False)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "orders_order_event"
        ordering = ["created_at"]


class Shipment(TenantOwnedModel):
    """A parcel. Manual shipments start ``shipped``; courier bookings (Phase 13) start
    ``pending_pickup`` and follow the courier's tracking updates."""

    class Status(models.TextChoices):
        PENDING_PICKUP = "pending_pickup", "Awaiting pickup"
        SHIPPED = "shipped", "Shipped"
        IN_TRANSIT = "in_transit", "In transit"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for delivery"
        DELIVERED = "delivered", "Delivered"
        DELIVERY_FAILED = "delivery_failed", "Delivery attempt failed"
        RTO_IN_TRANSIT = "rto_in_transit", "Returning to the store"
        RTO_DELIVERED = "rto_delivered", "Returned to the store"
        CANCELLED = "cancelled", "Cancelled"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="shipments")
    number = models.CharField(max_length=24)
    carrier = models.CharField(max_length=80, blank=True)
    tracking_number = models.CharField(max_length=80, blank=True)  # the courier's AWB
    tracking_url = models.URLField(max_length=300, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SHIPPED)
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)
    # Courier booking (Phase 13); empty for manual shipments.
    courier_account = models.ForeignKey(
        "integrations.IntegrationAccount",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="shipments",
    )
    provider = models.CharField(max_length=40, blank=True)
    provider_shipment_id = models.CharField(max_length=80, blank=True)
    provider_order_id = models.CharField(max_length=80, blank=True)
    courier_code = models.CharField(max_length=40, blank=True)
    courier_charge = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Cash the courier collects for this parcel (cash-on-delivery orders), else 0.
    cod_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    label_url = models.URLField(max_length=500, blank=True)
    pickup_scheduled_for = models.DateTimeField(null=True, blank=True)
    # The courier account's pickup location the parcel was booked from.
    pickup_location = models.CharField(max_length=100, blank=True)
    provider_status = models.CharField(max_length=120, blank=True)
    last_tracked_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # A parcel returned by the courier was received back (and restocked if chosen).
    rto_received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "orders_shipment"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["tenant", "courier_account", "tracking_number"], name="ship_awb"),
            models.Index(fields=["tenant", "status"], name="ship_status"),
        ]


class ShipmentEvent(TenantOwnedModel):
    """One courier tracking scan (Phase 13), from a push update, polling or staff."""

    class Source(models.TextChoices):
        WEBHOOK = "webhook", "Courier update"
        POLL = "poll", "Tracking check"
        STAFF = "staff", "Staff"

    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="tracking")
    at = models.DateTimeField(null=True, blank=True)
    location = models.CharField(max_length=200, blank=True)
    code = models.CharField(max_length=40, blank=True)
    text = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=20, blank=True)  # ours, when the code maps to one
    source = models.CharField(max_length=10, choices=Source.choices)
    # The same scan from polling and a push update is stored once.
    key = models.CharField(max_length=64)

    class Meta:
        db_table = "orders_shipment_event"
        ordering = ["at", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["shipment", "key"], name="uniq_shipment_event")
        ]


class ShipmentLine(TenantOwnedModel):
    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(
        OrderLine, on_delete=models.CASCADE, related_name="shipment_lines"
    )
    quantity = models.PositiveSmallIntegerField()

    class Meta:
        db_table = "orders_shipment_line"
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="shipment_line_positive")
        ]


class ReturnRequest(TenantOwnedModel):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        RECEIVED = "received", "Received"
        REFUNDED = "refunded", "Refunded"
        EXCHANGED = "exchanged", "Exchanged"
        CANCELLED = "cancelled", "Cancelled"

    class Resolution(models.TextChoices):
        REFUND = "refund", "Refund"
        EXCHANGE = "exchange", "Exchange"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="returns")
    resolution = models.CharField(
        max_length=10, choices=Resolution.choices, default=Resolution.REFUND
    )
    # The replacement items asked for: [{"variant": id, "quantity": n}] (exchanges only).
    exchange_items = models.JSONField(default=list, blank=True)
    replacement_order = models.OneToOneField(
        Order, null=True, blank=True, on_delete=models.PROTECT, related_name="exchange_return"
    )
    # Value of the returned items credited to the replacement (net of discounts, tax included).
    exchange_credit = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    number = models.CharField(max_length=24)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REQUESTED)
    reason = models.CharField(max_length=60)
    customer_note = models.CharField(max_length=500, blank=True)
    staff_note = models.CharField(max_length=500, blank=True)
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = "orders_return_request"
        ordering = ["-created_at"]


class ReturnLine(TenantOwnedModel):
    return_request = models.ForeignKey(
        ReturnRequest, on_delete=models.CASCADE, related_name="lines"
    )
    order_line = models.ForeignKey(OrderLine, on_delete=models.CASCADE, related_name="return_lines")
    quantity = models.PositiveSmallIntegerField()

    class Meta:
        db_table = "orders_return_line"
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="return_line_positive")
        ]


class Review(TenantOwnedModel):
    class Status(models.TextChoices):
        PUBLISHED = "published", "Published"
        HIDDEN = "hidden", "Hidden"

    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="reviews")
    customer = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="reviews")
    rating = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=120, blank=True)
    body = models.TextField(blank=True, max_length=3000)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PUBLISHED)
    author_name = models.CharField(max_length=60)

    class Meta:
        db_table = "orders_review"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["product", "customer"], name="one_review_per_product"),
            models.CheckConstraint(
                condition=Q(rating__gte=1) & Q(rating__lte=5), name="review_rating_range"
            ),
        ]

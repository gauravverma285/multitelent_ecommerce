"""Inventory API (store admin): /api/v1/admin/inventory/..."""

from __future__ import annotations

import csv
import uuid
from typing import Any, ClassVar

from django.db.models import Count, Q, QuerySet, Sum
from django.db.models.functions import Coalesce
from django.http import StreamingHttpResponse
from django.utils.dateparse import parse_date
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView, TenantAdminModelViewSet
from apps.catalog.models import ProductVariant
from apps.inventory import count_sheets, services
from apps.inventory.models import (
    Batch,
    CountSheet,
    GoodsReceipt,
    Location,
    PurchaseOrder,
    ReorderRule,
    StockCount,
    StockLevel,
    StockMovement,
    StockSettings,
    Supplier,
    Transfer,
)
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination
from core.tenant_context import current_tenant, tenant_context


def _raise(exc: services.InventoryError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
    return dict(request.data)


def _variant_label(v: ProductVariant) -> str:
    opts = " / ".join(str(x) for x in (v.options or {}).values())
    return f"{v.product.name}{' - ' + opts if opts else ''}"


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
class LocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Location
        fields = [
            "id",
            "code",
            "name",
            "type",
            "address_line1",
            "address_line2",
            "city",
            "state",
            "postal_code",
            "country",
            "phone",
            "is_active",
            "is_default",
            "fulfils_online",
        ]


class LocationWriteSerializer(serializers.Serializer):
    code = serializers.CharField(required=False, allow_blank=True)
    name = serializers.CharField(required=False, allow_blank=True)
    type = serializers.ChoiceField(choices=["warehouse", "store"], required=False)
    address_line1 = serializers.CharField(required=False, allow_blank=True)
    address_line2 = serializers.CharField(required=False, allow_blank=True)
    city = serializers.CharField(required=False, allow_blank=True)
    state = serializers.CharField(required=False, allow_blank=True)
    postal_code = serializers.CharField(required=False, allow_blank=True)
    country = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    is_default = serializers.BooleanField(required=False)
    fulfils_online = serializers.BooleanField(required=False)


class StockSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = StockSettings
        fields = ["show_quantities", "low_stock_threshold", "reservation_minutes"]


class StockSettingsWriteSerializer(serializers.Serializer):
    show_quantities = serializers.BooleanField(required=False)
    low_stock_threshold = serializers.IntegerField(required=False)
    reservation_minutes = serializers.IntegerField(required=False)


class VariantRefSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    sku = serializers.CharField()
    barcode = serializers.CharField()
    label = serializers.CharField()
    product_id = serializers.UUIDField()
    track_inventory = serializers.BooleanField()


def _vref(v: ProductVariant) -> dict[str, Any]:
    return {
        "id": v.pk,
        "sku": v.sku,
        "barcode": v.barcode,
        "label": _variant_label(v),
        "product_id": v.product_id,
        "track_inventory": v.track_inventory,
    }


class StockRowSerializer(serializers.Serializer):
    variant = VariantRefSerializer()
    on_hand = serializers.IntegerField()
    reserved = serializers.IntegerField()
    available = serializers.IntegerField()
    damaged = serializers.IntegerField()
    average_cost = serializers.DecimalField(max_digits=14, decimal_places=4)
    value = serializers.DecimalField(max_digits=16, decimal_places=2)
    low = serializers.BooleanField()


class BatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Batch
        fields = ["id", "number", "manufactured_on", "expires_on"]


class LevelSerializer(serializers.Serializer):
    location = serializers.UUIDField(source="location_id")
    location_name = serializers.CharField(source="location.name")
    batch = BatchSerializer(allow_null=True)
    on_hand = serializers.IntegerField()
    reserved = serializers.IntegerField()
    available = serializers.IntegerField()
    damaged = serializers.IntegerField()


class ReorderRuleSerializer(serializers.Serializer):
    location = serializers.UUIDField()
    reorder_point = serializers.IntegerField()
    reorder_quantity = serializers.IntegerField()


class MovementSerializer(serializers.ModelSerializer):
    variant = serializers.SerializerMethodField()
    location_name = serializers.CharField(source="location.name")
    batch_number = serializers.CharField(source="batch.number", default=None)

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "created_at",
            "kind",
            "variant",
            "location",
            "location_name",
            "batch",
            "batch_number",
            "on_hand_change",
            "reserved_change",
            "damaged_change",
            "on_hand_after",
            "unit_cost",
            "reason",
            "note",
            "reference",
            "created_by_id",
        ]

    @extend_schema_field(VariantRefSerializer)
    def get_variant(self, obj: StockMovement) -> dict[str, Any]:
        return VariantRefSerializer(_vref(obj.variant)).data


class StockDetailSerializer(serializers.Serializer):
    variant = VariantRefSerializer()
    track_batches = serializers.BooleanField()
    average_cost = serializers.DecimalField(max_digits=14, decimal_places=4)
    levels = LevelSerializer(many=True)
    reorder_rules = ReorderRuleSerializer(many=True)
    batches = BatchSerializer(many=True)
    movements = MovementSerializer(many=True)


class VariantConfigSerializer(serializers.Serializer):
    track_batches = serializers.BooleanField(required=False)
    reorder_rules = ReorderRuleSerializer(many=True, required=False)


class StockOperationSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    location = serializers.UUIDField()
    quantity = serializers.IntegerField(required=False)
    quantity_change = serializers.IntegerField(required=False)
    reason = serializers.CharField(required=False, allow_blank=True)
    note = serializers.CharField(required=False, allow_blank=True)
    batch = serializers.UUIDField(required=False, allow_null=True)
    batch_number = serializers.CharField(required=False, allow_blank=True)
    expires_on = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    manufactured_on = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class CountLineWriteSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    counted = serializers.IntegerField()
    batch = serializers.UUIDField(required=False, allow_null=True)
    batch_number = serializers.CharField(required=False, allow_blank=True)
    expires_on = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class CountWriteSerializer(serializers.Serializer):
    location = serializers.UUIDField()
    note = serializers.CharField(required=False, allow_blank=True)
    lines = CountLineWriteSerializer(many=True)


class CountLineSerializer(serializers.Serializer):
    variant = serializers.SerializerMethodField()
    batch_number = serializers.CharField(source="batch.number", default=None)
    expected = serializers.IntegerField()
    counted = serializers.IntegerField()

    @extend_schema_field(VariantRefSerializer)
    def get_variant(self, obj: Any) -> dict[str, Any]:
        return VariantRefSerializer(_vref(obj.variant)).data


class CountSerializer(serializers.ModelSerializer):
    location_name = serializers.CharField(source="location.name")
    lines = CountLineSerializer(many=True)

    class Meta:
        model = StockCount
        fields = ["id", "number", "location", "location_name", "note", "created_at", "lines"]


class TransferLineSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    variant = serializers.SerializerMethodField()
    batch_number = serializers.CharField(source="batch.number", default=None)
    quantity = serializers.IntegerField()
    received_quantity = serializers.IntegerField()

    @extend_schema_field(VariantRefSerializer)
    def get_variant(self, obj: Any) -> dict[str, Any]:
        return VariantRefSerializer(_vref(obj.variant)).data


class TransferSerializer(serializers.ModelSerializer):
    from_location_name = serializers.CharField(source="from_location.name")
    to_location_name = serializers.CharField(source="to_location.name")
    lines = TransferLineSerializer(many=True)

    class Meta:
        model = Transfer
        fields = [
            "id",
            "number",
            "status",
            "from_location",
            "from_location_name",
            "to_location",
            "to_location_name",
            "note",
            "dispatched_at",
            "created_at",
            "lines",
        ]


class TransferLineWriteSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.IntegerField()
    batch = serializers.UUIDField(required=False, allow_null=True)


class TransferWriteSerializer(serializers.Serializer):
    from_location = serializers.UUIDField()
    to_location = serializers.UUIDField()
    note = serializers.CharField(required=False, allow_blank=True)
    lines = TransferLineWriteSerializer(many=True)


class ReceiveTransferSerializer(serializers.Serializer):
    quantities = serializers.DictField(
        child=serializers.IntegerField(),
        required=False,
        allow_null=True,
        help_text="{line id: quantity}; omit to receive everything",
    )


class SupplierItemSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    supplier_sku = serializers.CharField(required=False, allow_blank=True)
    unit_cost = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    min_order_quantity = serializers.IntegerField(required=False)


class SupplierSerializer(serializers.ModelSerializer):
    items = serializers.SerializerMethodField()
    open_orders = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Supplier
        fields = [
            "id",
            "code",
            "name",
            "contact_name",
            "email",
            "phone",
            "tax_id",
            "address",
            "lead_time_days",
            "payment_terms",
            "currency",
            "notes",
            "is_active",
            "items",
            "open_orders",
        ]

    def get_items(self, obj: Supplier) -> list[dict[str, Any]]:
        return [
            {
                "variant": i.variant_id,
                "label": _variant_label(i.variant),
                "sku": i.variant.sku,
                "supplier_sku": i.supplier_sku,
                "unit_cost": str(i.unit_cost) if i.unit_cost is not None else None,
                "min_order_quantity": i.min_order_quantity,
            }
            for i in obj.items.select_related("variant__product")
        ]


class SupplierWriteSerializer(serializers.Serializer):
    code = serializers.CharField(required=False, allow_blank=True)
    name = serializers.CharField(required=False, allow_blank=True)
    contact_name = serializers.CharField(required=False, allow_blank=True)
    email = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True)
    tax_id = serializers.CharField(required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    lead_time_days = serializers.IntegerField(required=False, allow_null=True)
    payment_terms = serializers.CharField(required=False, allow_blank=True)
    currency = serializers.CharField(required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    items = SupplierItemSerializer(many=True, required=False)


class POLineSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    variant = serializers.SerializerMethodField()
    quantity = serializers.IntegerField()
    received_quantity = serializers.IntegerField()
    unit_cost = serializers.DecimalField(max_digits=12, decimal_places=2)
    track_batches = serializers.SerializerMethodField()

    @extend_schema_field(VariantRefSerializer)
    def get_variant(self, obj: Any) -> dict[str, Any]:
        return VariantRefSerializer(_vref(obj.variant)).data

    def get_track_batches(self, obj: Any) -> bool:
        item = (
            getattr(obj.variant, "inventory", None) if hasattr(obj.variant, "inventory") else None
        )
        return bool(item and item.track_batches)


class ReceiptLineSerializer(serializers.Serializer):
    sku = serializers.CharField(source="po_line.variant.sku")
    quantity = serializers.IntegerField()
    batch_number = serializers.CharField(source="batch.number", default=None)


class ReceiptSerializer(serializers.ModelSerializer):
    lines = ReceiptLineSerializer(many=True)

    class Meta:
        model = GoodsReceipt
        fields = ["id", "number", "note", "created_at", "lines"]


class PurchaseOrderSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name")
    location_name = serializers.CharField(source="location.name")
    lines = POLineSerializer(many=True)
    receipts = ReceiptSerializer(many=True)
    total = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrder
        fields = [
            "id",
            "number",
            "status",
            "supplier",
            "supplier_name",
            "location",
            "location_name",
            "expected_on",
            "notes",
            "currency",
            "ordered_at",
            "created_at",
            "lines",
            "receipts",
            "total",
        ]

    def get_total(self, obj: PurchaseOrder) -> str:
        return str(sum((ln.unit_cost * ln.quantity for ln in obj.lines.all()), start=0))


class POLineWriteSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.IntegerField()
    unit_cost = serializers.CharField()


class PurchaseOrderWriteSerializer(serializers.Serializer):
    supplier = serializers.UUIDField()
    location = serializers.UUIDField()
    expected_on = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = POLineWriteSerializer(many=True)


class ReceiveLineWriteSerializer(serializers.Serializer):
    line = serializers.UUIDField()
    quantity = serializers.IntegerField()
    batch = serializers.UUIDField(required=False, allow_null=True)
    batch_number = serializers.CharField(required=False, allow_blank=True)
    expires_on = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    manufactured_on = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class ReceiveSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True)
    lines = ReceiveLineWriteSerializer(many=True)


class LowStockRowSerializer(serializers.Serializer):
    variant = VariantRefSerializer()
    location = serializers.UUIDField(allow_null=True)
    location_name = serializers.CharField(allow_null=True)
    available = serializers.IntegerField()
    reorder_point = serializers.IntegerField()
    suggested_quantity = serializers.IntegerField()


class ValuationLocationSerializer(serializers.Serializer):
    location = serializers.UUIDField()
    name = serializers.CharField()
    value = serializers.DecimalField(max_digits=16, decimal_places=2)


class ValuationSerializer(serializers.Serializer):
    total_value = serializers.DecimalField(max_digits=16, decimal_places=2)
    locations = ValuationLocationSerializer(many=True)


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------
class LocationViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    serializer_class = LocationSerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "inventory.stock.view",
        "retrieve": "inventory.stock.view",
        "create": "inventory.location.create",
        "partial_update": "inventory.location.edit",
        "destroy": "inventory.location.delete",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Location.objects.all()

    @extend_schema(request=LocationWriteSerializer, responses={201: LocationSerializer})
    def create(self, request: Request) -> Response:
        LocationWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            loc = services.save_location(request.user, None, _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return Response(LocationSerializer(loc).data, status=201)

    @extend_schema(request=LocationWriteSerializer, responses={200: LocationSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        LocationWriteSerializer(data=request.data, partial=True).is_valid(raise_exception=True)
        try:
            loc = services.save_location(request.user, self.get_object(), _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return Response(LocationSerializer(loc).data)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        try:
            services.delete_location(request.user, self.get_object())
        except services.InventoryError as exc:
            _raise(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class StockSettingsView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        code = (
            "inventory.stock.view"
            if self.request.method == "GET"
            else ("inventory.stock.manage_settings")
        )
        return [*super().get_permissions(), HasPermission(code)()]

    @extend_schema(responses={200: StockSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(StockSettingsSerializer(services.settings_for_tenant()).data)

    @extend_schema(request=StockSettingsWriteSerializer, responses={200: StockSettingsSerializer})
    def patch(self, request: Request) -> Response:
        StockSettingsWriteSerializer(data=request.data, partial=True).is_valid(raise_exception=True)
        try:
            s = services.update_settings(request.user, _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return Response(StockSettingsSerializer(s).data)


def _tracked_variants() -> QuerySet[ProductVariant]:
    return (
        ProductVariant.objects.select_related("product", "inventory")
        .filter(track_inventory=True)
        .exclude(product__status="archived")
    )


class StockViewSet(TenantAdminModelViewSet):
    """Stock per product variant: list, card, operations, lookup."""

    pagination_class = SmallPagePagination
    lookup_value_regex = "[0-9a-f-]{36}"
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "inventory.stock.view",
        "retrieve": "inventory.stock.view",
        "lookup": "inventory.stock.view",
        "configure": "inventory.stock.manage_settings",
        "adjust": "inventory.adjustment.create",
        "damage": "inventory.adjustment.create",
        "write_off": "inventory.adjustment.create",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return _tracked_variants()

    @extend_schema(
        parameters=[
            OpenApiParameter("q", OpenApiTypes.STR),
            OpenApiParameter("location", OpenApiTypes.UUID),
            OpenApiParameter("low", OpenApiTypes.BOOL),
            OpenApiParameter("page", OpenApiTypes.INT),
            OpenApiParameter("page_size", OpenApiTypes.INT),
        ],
        responses={200: StockRowSerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        p = request.query_params
        qs = self.get_queryset()
        q = (p.get("q") or "").strip()[:100]
        if q:
            qs = qs.filter(Q(product__name__icontains=q) | Q(sku__icontains=q) | Q(barcode=q))
        flt = Q()
        if p.get("location"):
            try:
                flt = Q(stock_levels__location_id=uuid.UUID(p["location"]))
            except ValueError as exc:
                raise serializers.ValidationError({"location": ["Invalid id."]}) from exc
        lows = {r["variant"].pk for r in services.low_stock()}
        if p.get("low") in ("1", "true"):
            qs = qs.filter(pk__in=lows)
        qs = qs.annotate(
            on_hand=Coalesce(Sum("stock_levels__on_hand", filter=flt), 0),
            reserved=Coalesce(Sum("stock_levels__reserved", filter=flt), 0),
            damaged=Coalesce(Sum("stock_levels__damaged", filter=flt), 0),
        ).order_by("product__name", "position")
        page = self.paginate_queryset(qs)
        rows = []
        for v in page or []:
            cost = v.inventory.average_cost if hasattr(v, "inventory") else 0
            rows.append(
                {
                    "variant": _vref(v),
                    "on_hand": v.on_hand,
                    "reserved": v.reserved,
                    "available": v.on_hand - v.reserved,
                    "damaged": v.damaged,
                    "average_cost": cost,
                    "value": round(cost * v.on_hand, 2),
                    "low": v.pk in lows,
                }
            )
        return self.get_paginated_response(StockRowSerializer(rows, many=True).data)

    @extend_schema(responses={200: StockDetailSerializer})
    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        v = self.get_object()
        item = services.item_for(v)
        levels = (
            StockLevel.objects.filter(variant=v)
            .select_related("location", "batch")
            .order_by("location__name", "batch__expires_on")
        )
        body = {
            "variant": _vref(v),
            "track_batches": item.track_batches,
            "average_cost": item.average_cost,
            "levels": [lv for lv in levels if lv.on_hand or lv.reserved or lv.damaged],
            "reorder_rules": [
                {
                    "location": r.location_id,
                    "reorder_point": r.reorder_point,
                    "reorder_quantity": r.reorder_quantity,
                }
                for r in ReorderRule.objects.filter(variant=v)
            ],
            "batches": Batch.objects.filter(variant=v),
            "movements": StockMovement.objects.filter(variant=v).select_related(
                "location", "batch", "variant__product"
            )[:25],
        }
        return Response(StockDetailSerializer(body).data)

    @extend_schema(request=VariantConfigSerializer, responses={200: StockDetailSerializer})
    @action(detail=True, methods=["patch"], url_path="settings")
    def configure(self, request: Request, pk: str | None = None) -> Response:
        VariantConfigSerializer(data=request.data, partial=True).is_valid(raise_exception=True)
        try:
            services.configure_variant(request.user, self.get_object(), _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return self.retrieve(request, pk)

    def _operation(self, request: Request, fn: Any) -> Response:
        StockOperationSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            mv = fn(request.user, _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        mv = StockMovement.objects.select_related("location", "batch", "variant__product").get(
            pk=mv.pk
        )
        return Response(MovementSerializer(mv).data, status=201)

    @extend_schema(request=StockOperationSerializer, responses={201: MovementSerializer})
    @action(detail=False, methods=["post"])
    def adjust(self, request: Request) -> Response:
        return self._operation(request, services.adjust)

    @extend_schema(request=StockOperationSerializer, responses={201: MovementSerializer})
    @action(detail=False, methods=["post"])
    def damage(self, request: Request) -> Response:
        return self._operation(request, services.mark_damaged)

    @extend_schema(request=StockOperationSerializer, responses={201: MovementSerializer})
    @action(detail=False, methods=["post"], url_path="write-off")
    def write_off(self, request: Request) -> Response:
        return self._operation(request, services.write_off)

    @extend_schema(
        parameters=[OpenApiParameter("code", OpenApiTypes.STR, required=True)],
        responses={200: VariantRefSerializer},
    )
    @action(detail=False, methods=["get"], pagination_class=None)
    def lookup(self, request: Request) -> Response:
        """Find a variant by barcode or SKU (scanner input)."""
        v = services.lookup(request.query_params.get("code", ""))
        if v is None:
            raise ApiError("No product with this barcode or SKU.", "not_found", 404)
        return Response(VariantRefSerializer(_vref(v)).data)


class CountViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    serializer_class = CountSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "inventory.stock.view",
        "retrieve": "inventory.stock.view",
        "create": "inventory.count.create",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return StockCount.objects.select_related("location").prefetch_related(
            "lines__variant__product", "lines__batch"
        )

    @extend_schema(request=CountWriteSerializer, responses={201: CountSerializer})
    def create(self, request: Request) -> Response:
        CountWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            c = services.record_count(request.user, _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return Response(CountSerializer(self.get_queryset().get(pk=c.pk)).data, status=201)


class TransferViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    serializer_class = TransferSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "inventory.stock.view",
        "retrieve": "inventory.stock.view",
        "create": "inventory.transfer.create",
        "dispatch_transfer": "inventory.transfer.edit",
        "receive": "inventory.transfer.edit",
        "cancel": "inventory.transfer.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = Transfer.objects.select_related("from_location", "to_location").prefetch_related(
            "lines__variant__product", "lines__batch"
        )
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st in Transfer.Status.values else qs

    def _out(self, t: Transfer, code: int = 200) -> Response:
        return Response(TransferSerializer(self.get_queryset().get(pk=t.pk)).data, status=code)

    @extend_schema(request=TransferWriteSerializer, responses={201: TransferSerializer})
    def create(self, request: Request) -> Response:
        TransferWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            t = services.create_transfer(request.user, _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(t, 201)

    @extend_schema(request=None, responses={200: TransferSerializer})
    @action(detail=True, methods=["post"], url_path="dispatch")
    def dispatch_transfer(self, request: Request, pk: str | None = None) -> Response:
        try:
            t = services.dispatch_transfer(request.user, self.get_object())
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(t)

    @extend_schema(request=ReceiveTransferSerializer, responses={200: TransferSerializer})
    @action(detail=True, methods=["post"])
    def receive(self, request: Request, pk: str | None = None) -> Response:
        data = ReceiveTransferSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        q = data.validated_data.get("quantities")
        try:
            t = services.receive_transfer(
                request.user, self.get_object(), {str(k): v for k, v in q.items()} if q else None
            )
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(t)

    @extend_schema(request=None, responses={200: TransferSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        try:
            t = services.cancel_transfer(request.user, self.get_object())
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(t)


class SupplierViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    serializer_class = SupplierSerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "inventory.supplier.view",
        "retrieve": "inventory.supplier.view",
        "create": "inventory.supplier.create",
        "partial_update": "inventory.supplier.edit",
        "destroy": "inventory.supplier.delete",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Supplier.objects.annotate(
            open_orders=Count(
                "purchase_orders",
                filter=Q(purchase_orders__status__in=["ordered", "partially_received"]),
            )
        )

    @extend_schema(request=SupplierWriteSerializer, responses={201: SupplierSerializer})
    def create(self, request: Request) -> Response:
        SupplierWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            s = services.save_supplier(request.user, None, _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return Response(SupplierSerializer(self.get_queryset().get(pk=s.pk)).data, status=201)

    @extend_schema(request=SupplierWriteSerializer, responses={200: SupplierSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        SupplierWriteSerializer(data=request.data, partial=True).is_valid(raise_exception=True)
        try:
            s = services.save_supplier(request.user, self.get_object(), _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return Response(SupplierSerializer(self.get_queryset().get(pk=s.pk)).data)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        s = self.get_object()
        if PurchaseOrder.objects.filter(supplier=s).exists():
            raise ApiError(
                "This supplier has purchase orders. Deactivate it instead.", "in_use", 409
            )
        s.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PurchaseOrderViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet
):
    serializer_class = PurchaseOrderSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "inventory.purchase_order.view",
        "retrieve": "inventory.purchase_order.view",
        "create": "inventory.purchase_order.create",
        "update": "inventory.purchase_order.edit",
        "place": "inventory.purchase_order.approve",
        "cancel": "inventory.purchase_order.approve",
        "receive": "inventory.receipt.create",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = PurchaseOrder.objects.select_related("supplier", "location").prefetch_related(
            "lines__variant__product",
            "lines__variant__inventory",
            "receipts__lines__po_line__variant",
            "receipts__lines__batch",
        )
        p = self.request.query_params
        if p.get("status") in PurchaseOrder.Status.values:
            qs = qs.filter(status=p["status"])
        if p.get("supplier"):
            try:
                qs = qs.filter(supplier_id=uuid.UUID(p["supplier"]))
            except ValueError:
                return qs.none()
        return qs

    def _out(self, po: PurchaseOrder, code: int = 200) -> Response:
        return Response(
            PurchaseOrderSerializer(self.get_queryset().get(pk=po.pk)).data, status=code
        )

    @extend_schema(
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR),
            OpenApiParameter("supplier", OpenApiTypes.UUID),
            OpenApiParameter("page", OpenApiTypes.INT),
        ],
        responses={200: PurchaseOrderSerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        return super().list(request)

    @extend_schema(request=PurchaseOrderWriteSerializer, responses={201: PurchaseOrderSerializer})
    def create(self, request: Request) -> Response:
        PurchaseOrderWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            po = services.save_purchase_order(request.user, None, _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(po, 201)

    @extend_schema(request=PurchaseOrderWriteSerializer, responses={200: PurchaseOrderSerializer})
    def update(self, request: Request, pk: str | None = None) -> Response:
        PurchaseOrderWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            po = services.save_purchase_order(request.user, self.get_object(), _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(po)

    @extend_schema(request=None, responses={200: PurchaseOrderSerializer})
    @action(detail=True, methods=["post"])
    def place(self, request: Request, pk: str | None = None) -> Response:
        try:
            po = services.place_purchase_order(request.user, self.get_object())
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(po)

    @extend_schema(request=None, responses={200: PurchaseOrderSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        try:
            po = services.cancel_purchase_order(request.user, self.get_object())
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(po)

    @extend_schema(request=ReceiveSerializer, responses={201: PurchaseOrderSerializer})
    @action(detail=True, methods=["post"])
    def receive(self, request: Request, pk: str | None = None) -> Response:
        ReceiveSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            services.receive_purchase_order(request.user, self.get_object(), _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return self._out(self.get_object(), 201)


_MOVEMENT_PARAMS = [
    OpenApiParameter("variant", OpenApiTypes.UUID),
    OpenApiParameter("location", OpenApiTypes.UUID),
    OpenApiParameter("kind", OpenApiTypes.STR),
    OpenApiParameter("date_from", OpenApiTypes.DATE),
    OpenApiParameter("date_to", OpenApiTypes.DATE),
    OpenApiParameter("page", OpenApiTypes.INT),
]


class MovementViewSet(mixins.ListModelMixin, TenantAdminModelViewSet):
    serializer_class = MovementSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "inventory.stock.view",
        "export": "inventory.stock.export",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = StockMovement.objects.select_related("location", "batch", "variant__product")
        p = self.request.query_params
        try:
            if p.get("variant"):
                qs = qs.filter(variant_id=uuid.UUID(p["variant"]))
            if p.get("location"):
                qs = qs.filter(location_id=uuid.UUID(p["location"]))
        except ValueError as exc:
            raise serializers.ValidationError({"filter": ["Invalid id."]}) from exc
        if p.get("kind") in StockMovement.Kind.values:
            qs = qs.filter(kind=p["kind"])
        if d := parse_date(p.get("date_from") or ""):
            qs = qs.filter(created_at__date__gte=d)
        if d := parse_date(p.get("date_to") or ""):
            qs = qs.filter(created_at__date__lte=d)
        return qs.order_by("-created_at")

    @extend_schema(parameters=_MOVEMENT_PARAMS, responses={200: MovementSerializer(many=True)})
    def list(self, request: Request) -> Response:
        return super().list(request)

    @extend_schema(
        parameters=_MOVEMENT_PARAMS[:-1], responses={(200, "text/csv"): OpenApiTypes.STR}
    )
    @action(detail=False, methods=["get"], pagination_class=None)
    def export(self, request: Request) -> StreamingHttpResponse:
        """CSV of the filtered movements (streamed; spreadsheet formula injection neutralised)."""

        class Echo:
            def write(self, value: str) -> str:
                return value

        def safe(v: Any) -> str:
            s = "" if v is None else str(v)
            return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not _is_number(s) else s

        tenant = current_tenant()
        queryset = self.get_queryset()

        def rows():  # type: ignore[no-untyped-def]
            # The body streams after the view returns, outside the request's tenant context.
            with tenant_context(tenant):  # type: ignore[arg-type]
                yield from _csv_rows(queryset)

        def _csv_rows(qs):  # type: ignore[no-untyped-def]
            w = csv.writer(Echo())
            yield w.writerow(
                [
                    "date",
                    "kind",
                    "sku",
                    "product",
                    "location",
                    "batch",
                    "on_hand_change",
                    "reserved_change",
                    "damaged_change",
                    "on_hand_after",
                    "unit_cost",
                    "reason",
                    "reference",
                    "note",
                ]
            )
            for m in qs.iterator(chunk_size=500):
                yield w.writerow(
                    [
                        safe(x)
                        for x in (
                            m.created_at.isoformat(),
                            m.kind,
                            m.variant.sku,
                            _variant_label(m.variant),
                            m.location.name,
                            m.batch.number if m.batch_id else "",
                            m.on_hand_change,
                            m.reserved_change,
                            m.damaged_change,
                            m.on_hand_after,
                            m.unit_cost,
                            m.reason,
                            m.reference,
                            m.note,
                        )
                    ]
                )

        resp = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="stock-movements.csv"'
        return resp


def _is_number(s: str) -> bool:
    try:
        float(s)
    except ValueError:
        return False
    return True


class LowStockView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("inventory.report.view")()]

    @extend_schema(responses={200: LowStockRowSerializer(many=True)})
    def get(self, request: Request) -> Response:
        rows = [
            {
                "variant": _vref(r["variant"]),
                "location": r["location"].pk if r["location"] else None,
                "location_name": r["location"].name if r["location"] else None,
                "available": r["available"],
                "reorder_point": r["reorder_point"],
                "suggested_quantity": r["suggested_quantity"],
            }
            for r in services.low_stock()
        ]
        return Response(LowStockRowSerializer(rows, many=True).data)


class ValuationView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("inventory.report.view")()]

    @extend_schema(responses={200: ValuationSerializer})
    def get(self, request: Request) -> Response:
        v = services.valuation()
        body = {
            "total_value": v["total_value"],
            "locations": [
                {"location": r["location"].pk, "name": r["location"].name, "value": r["value"]}
                for r in v["locations"]
            ],
        }
        return Response(ValuationSerializer(body).data)


# ---------------------------------------------------------------------------
# Count sheets (Phase 12)
# ---------------------------------------------------------------------------
class CountSheetWriteSerializer(serializers.Serializer):
    location = serializers.UUIDField()
    category = serializers.UUIDField(required=False, allow_null=True)
    variants = serializers.ListField(
        child=serializers.UUIDField(), required=False, help_text="Count only these items."
    )
    freeze = serializers.BooleanField(required=False)
    blind = serializers.BooleanField(required=False)
    note = serializers.CharField(required=False, allow_blank=True)


class CountSheetLineSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    variant = serializers.SerializerMethodField()
    batch_number = serializers.CharField(source="batch.number", default=None)
    start_on_hand = serializers.SerializerMethodField(help_text="Hidden in a blind count.")
    expected = serializers.SerializerMethodField(
        help_text="On hand when the line was counted. Hidden in a blind count until review."
    )
    counted = serializers.IntegerField(allow_null=True)
    difference = serializers.SerializerMethodField()
    value = serializers.SerializerMethodField(help_text="Difference times unit cost.")
    recount = serializers.BooleanField()
    counted_at = serializers.DateTimeField(allow_null=True)

    def _hidden(self) -> bool:
        return bool(self.context.get("hide_expected"))

    @extend_schema_field(VariantRefSerializer)
    def get_variant(self, obj: Any) -> dict[str, Any]:
        return VariantRefSerializer(_vref(obj.variant)).data

    def get_start_on_hand(self, obj: Any) -> int | None:
        return None if self._hidden() else obj.start_on_hand

    def get_expected(self, obj: Any) -> int | None:
        return None if self._hidden() else obj.expected

    def get_difference(self, obj: Any) -> int | None:
        if self._hidden() or obj.counted is None or obj.expected is None:
            return None
        return obj.counted - obj.expected

    @extend_schema_field(serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True))
    def get_value(self, obj: Any) -> str | None:
        diff = self.get_difference(obj)
        if diff is None:
            return None
        cost = self.context.get("costs", {}).get(obj.variant_id) or 0
        return f"{(cost * diff):.2f}"


class CountSheetSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    location = serializers.UUIDField(source="location_id")
    location_name = serializers.CharField(source="location.name")
    category_name = serializers.CharField(source="category.name", default=None)
    status = serializers.CharField()
    status_label = serializers.CharField(source="get_status_display")
    freeze = serializers.BooleanField()
    blind = serializers.BooleanField()
    note = serializers.CharField()
    created_at = serializers.DateTimeField()
    started_at = serializers.DateTimeField(allow_null=True)
    applied_at = serializers.DateTimeField(allow_null=True)
    line_count = serializers.IntegerField()
    counted_count = serializers.IntegerField()


class CountSheetSerializer(CountSheetSummarySerializer):
    applied_count = serializers.CharField(source="applied_count.number", default=None)
    lines = serializers.SerializerMethodField()

    @extend_schema_field(CountSheetLineSerializer(many=True))
    def get_lines(self, obj: CountSheet) -> list[dict[str, Any]]:
        lines = list(obj.lines.select_related("variant__product", "batch"))
        hide = obj.blind and obj.status in (CountSheet.Status.DRAFT, CountSheet.Status.IN_PROGRESS)
        costs = count_sheets.unit_costs([ln.variant_id for ln in lines])
        return CountSheetLineSerializer(
            lines, many=True, context={"hide_expected": hide, "costs": costs}
        ).data


class CountEntrySerializer(serializers.Serializer):
    line = serializers.UUIDField()
    counted = serializers.IntegerField(min_value=0)


class CountEntriesSerializer(serializers.Serializer):
    lines = CountEntrySerializer(many=True)


class CountScanSerializer(serializers.Serializer):
    code = serializers.CharField(help_text="Barcode or SKU")
    quantity = serializers.IntegerField(required=False, default=1, min_value=1)


class RecountSerializer(serializers.Serializer):
    lines = serializers.ListField(child=serializers.UUIDField())


class CountSheetViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    """Planned stock counts: create (draft), start, enter counts or scan, submit for review,
    recount lines, apply or cancel."""

    serializer_class = CountSheetSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "inventory.stock.view",
        "retrieve": "inventory.stock.view",
        "create": "inventory.count.create",
        "start": "inventory.count.create",
        "counts": "inventory.count.create",
        "scan": "inventory.count.create",
        "submit": "inventory.count.create",
        "recount": "inventory.count.create",
        "apply": "inventory.count.create",
        "cancel": "inventory.count.create",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        from django.db.models import Count, Q

        qs = (
            CountSheet.objects.select_related("location", "category", "applied_count")
            .annotate(
                line_count=Count("lines"),
                counted_count=Count("lines", filter=Q(lines__counted__isnull=False)),
            )
            .order_by("-created_at")
        )
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st in CountSheet.Status.values else qs

    def get_serializer_class(self):  # type: ignore[no-untyped-def]
        return CountSheetSummarySerializer if self.action == "list" else CountSheetSerializer

    @extend_schema(
        parameters=[OpenApiParameter("status", OpenApiTypes.STR)],
        responses={200: CountSheetSummarySerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        return super().list(request)

    def _detail(self, sheet: CountSheet, status: int = 200) -> Response:
        return Response(
            CountSheetSerializer(self.get_queryset().get(pk=sheet.pk)).data, status=status
        )

    def _do(self, fn: Any, *args: Any) -> Response:
        try:
            sheet = fn(self.request.user, self.get_object(), *args)
        except services.InventoryError as exc:
            _raise(exc)
        return self._detail(sheet)

    @extend_schema(request=CountSheetWriteSerializer, responses={201: CountSheetSerializer})
    def create(self, request: Request) -> Response:
        CountSheetWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            sheet = count_sheets.create_sheet(request.user, _body(request))
        except services.InventoryError as exc:
            _raise(exc)
        return self._detail(sheet, 201)

    @extend_schema(request=None, responses={200: CountSheetSerializer})
    @action(detail=True, methods=["post"])
    def start(self, request: Request, pk: str | None = None) -> Response:
        return self._do(count_sheets.start)

    @extend_schema(request=CountEntriesSerializer, responses={200: CountSheetSerializer})
    @action(detail=True, methods=["post"])
    def counts(self, request: Request, pk: str | None = None) -> Response:
        return self._do(count_sheets.save_counts, request.data.get("lines"))

    @extend_schema(request=CountScanSerializer, responses={200: CountSheetSerializer})
    @action(detail=True, methods=["post"])
    def scan(self, request: Request, pk: str | None = None) -> Response:
        sheet = self.get_object()
        try:
            count_sheets.scan(
                request.user, sheet, request.data.get("code"), request.data.get("quantity", 1)
            )
        except services.InventoryError as exc:
            _raise(exc)
        return self._detail(sheet)

    @extend_schema(request=None, responses={200: CountSheetSerializer})
    @action(detail=True, methods=["post"])
    def submit(self, request: Request, pk: str | None = None) -> Response:
        return self._do(count_sheets.submit)

    @extend_schema(request=RecountSerializer, responses={200: CountSheetSerializer})
    @action(detail=True, methods=["post"])
    def recount(self, request: Request, pk: str | None = None) -> Response:
        return self._do(count_sheets.recount, request.data.get("lines"))

    @extend_schema(request=None, responses={200: CountSheetSerializer})
    @action(detail=True, methods=["post"])
    def apply(self, request: Request, pk: str | None = None) -> Response:
        return self._do(count_sheets.apply)

    @extend_schema(request=None, responses={200: CountSheetSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        return self._do(count_sheets.cancel)

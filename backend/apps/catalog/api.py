"""Catalog API: store admin (/api/v1/admin/catalog) and storefront (/api/v1/store/catalog)."""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar

from django.contrib.postgres.search import SearchQuery, SearchRank
from django.db.models import Case, Count, F, IntegerField, Prefetch, Q, QuerySet, When
from django.http import FileResponse, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, parsers, permissions, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import StoreAPIView, TenantAdminModelViewSet
from apps.builder import images
from apps.catalog import csv_io, imports, services
from apps.catalog.attributes import display_value
from apps.catalog.models import (
    Attribute,
    Category,
    CustomizationField,
    Document,
    ImportJob,
    Product,
    ProductFile,
    ProductMedia,
    ProductVariant,
)
from apps.rbac.selectors import has_permission, scope_queryset
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination


def _raise(exc: services.CatalogError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _url(f: Any) -> str | None:
    try:
        return f.url if f else None
    except ValueError:
        return None


def _body(request: Request) -> dict[str, Any]:
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
    return dict(request.data)


# ---------------------------------------------------------------------------
# Serializers (responses; writes are validated by the service layer)
# ---------------------------------------------------------------------------
class OptionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()
    swatch = serializers.CharField(allow_blank=True)


class OptionWriteSerializer(serializers.Serializer):
    value = serializers.CharField(required=False, allow_blank=True)
    label = serializers.CharField()
    swatch = serializers.CharField(required=False, allow_blank=True)


class CustomizationFieldWriteSerializer(serializers.Serializer):
    label = serializers.CharField()
    kind = serializers.ChoiceField(choices=CustomizationField.Kind.choices, required=False)
    is_required = serializers.BooleanField(required=False)
    max_length = serializers.IntegerField(required=False)


class AttributeSerializer(serializers.ModelSerializer):
    options = OptionSerializer(many=True, read_only=True)

    class Meta:
        model = Attribute
        fields = [
            "id",
            "code",
            "name",
            "type",
            "is_required",
            "is_searchable",
            "is_filterable",
            "is_variant",
            "is_specification",
            "is_global",
            "default_value",
            "units",
            "help_text",
            "position",
            "options",
        ]


class AttributeWriteSerializer(serializers.Serializer):
    code = serializers.CharField(required=False, allow_blank=True)
    name = serializers.CharField(required=False)
    type = serializers.ChoiceField(choices=Attribute.Type.choices, required=False)
    is_required = serializers.BooleanField(required=False)
    is_searchable = serializers.BooleanField(required=False)
    is_filterable = serializers.BooleanField(required=False)
    is_variant = serializers.BooleanField(required=False)
    is_specification = serializers.BooleanField(required=False)
    is_global = serializers.BooleanField(required=False)
    default_value = serializers.JSONField(required=False, allow_null=True)
    units = serializers.ListField(child=serializers.CharField(), required=False)
    help_text = serializers.CharField(required=False, allow_blank=True)
    options = OptionWriteSerializer(many=True, required=False)


class CategorySerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()
    attributes = serializers.SerializerMethodField()
    product_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Category
        fields = [
            "id",
            "parent",
            "name",
            "slug",
            "description",
            "image",
            "image_url",
            "seo_title",
            "seo_description",
            "is_active",
            "position",
            "depth",
            "attributes",
            "product_count",
            "hsn_code",
            "gst_rate",
        ]

    def get_image_url(self, obj: Category) -> str | None:
        return _url(obj.image.file) if obj.image_id else None

    def get_attributes(self, obj: Category) -> list[str]:
        return [str(link.attribute_id) for link in obj.attribute_links.all()]


class CategoryWriteSerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    slug = serializers.CharField(required=False, allow_blank=True)
    parent = serializers.UUIDField(required=False, allow_null=True)
    description = serializers.CharField(required=False, allow_blank=True)
    image = serializers.UUIDField(required=False, allow_null=True)
    seo_title = serializers.CharField(required=False, allow_blank=True)
    seo_description = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    hsn_code = serializers.CharField(required=False, allow_blank=True, max_length=20)
    gst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )


class MoveSerializer(serializers.Serializer):
    direction = serializers.ChoiceField(choices=["up", "down"])


class CategoryAttributesSerializer(serializers.Serializer):
    attributes = serializers.ListField(child=serializers.UUIDField(), max_length=100)


class DocumentSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = ["id", "name", "size", "url", "created_at"]

    def get_url(self, obj: Document) -> str | None:
        return _url(obj.file)


class FileUploadSerializer(serializers.Serializer):
    file = serializers.FileField()


class VariantSerializer(serializers.ModelSerializer):
    media = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = [
            "id",
            "sku",
            "barcode",
            "price",
            "compare_at_price",
            "cost",
            "weight_grams",
            "length_cm",
            "width_cm",
            "height_cm",
            "options",
            "position",
            "is_default",
            "is_active",
            "track_inventory",
            "media",
        ]

    def get_media(self, obj: ProductVariant) -> list[str]:
        return [str(m.asset_id) for m in obj.media.all()]


class ProductMediaSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = ProductMedia
        fields = ["asset", "alt", "url"]

    def get_url(self, obj: ProductMedia) -> str | None:
        return _url(obj.asset.file)


class BundleItemOutSerializer(serializers.Serializer):
    variant = serializers.UUIDField(source="variant_id")
    quantity = serializers.IntegerField()
    sku = serializers.CharField(source="variant.sku")
    product_name = serializers.CharField(source="variant.product.name")


class CustomizationFieldSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    label = serializers.CharField()
    kind = serializers.ChoiceField(choices=CustomizationField.Kind.choices)
    is_required = serializers.BooleanField()
    max_length = serializers.IntegerField()


class ProductFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductFile
        fields = ["id", "name", "content_type", "size", "created_at"]


class ProductListSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()
    primary_category_name = serializers.CharField(source="primary_category.name", default=None)
    variant_count = serializers.IntegerField(read_only=True, default=0)
    sku = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "slug",
            "type",
            "fulfilment",
            "status",
            "brand",
            "price_min",
            "price_max",
            "primary_category",
            "primary_category_name",
            "image_url",
            "variant_count",
            "sku",
            "updated_at",
        ]

    def get_image_url(self, obj: Product) -> str | None:
        first = next((m for m in obj.media.all() if m.variant_id is None), None)
        return _url(first.asset.file) if first else None

    def get_sku(self, obj: Product) -> str | None:
        default = next((v for v in obj.variants.all() if v.is_default), None)
        return default.sku if default else None


class ProductDetailSerializer(serializers.ModelSerializer):
    categories = serializers.SerializerMethodField()
    variants = VariantSerializer(many=True, read_only=True)
    media = serializers.SerializerMethodField()
    bundle_items = BundleItemOutSerializer(many=True, read_only=True)
    customization_fields = CustomizationFieldSerializer(many=True, read_only=True)
    files = ProductFileSerializer(many=True, read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "slug",
            "type",
            "fulfilment",
            "status",
            "brand",
            "description",
            "primary_category",
            "categories",
            "attributes",
            "variant_attributes",
            "is_downloadable",
            "is_subscription",
            "subscription_interval",
            "subscription_interval_count",
            "subscription_cycles",
            "is_customizable",
            "is_made_to_order",
            "lead_time_days",
            "deposit_percent",
            "seo_title",
            "seo_description",
            "hsn_code",
            "gst_rate",
            "price_min",
            "price_max",
            "published_at",
            "created_at",
            "updated_at",
            "variants",
            "media",
            "bundle_items",
            "customization_fields",
            "files",
        ]

    def get_categories(self, obj: Product) -> list[str]:
        return [str(link.category_id) for link in obj.category_links.all()]

    @extend_schema_field(ProductMediaSerializer(many=True))
    def get_media(self, obj: Product) -> list[dict[str, Any]]:
        return ProductMediaSerializer(
            [m for m in obj.media.all() if m.variant_id is None], many=True
        ).data


class VariantWriteSerializer(serializers.Serializer):
    id = serializers.UUIDField(required=False, allow_null=True)
    sku = serializers.CharField(allow_blank=True)
    barcode = serializers.CharField(required=False, allow_blank=True)
    price = serializers.CharField(allow_blank=True)
    compare_at_price = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    cost = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    weight_grams = serializers.IntegerField(required=False, allow_null=True)
    length_cm = serializers.IntegerField(required=False, allow_null=True)
    width_cm = serializers.IntegerField(required=False, allow_null=True)
    height_cm = serializers.IntegerField(required=False, allow_null=True)
    options = serializers.DictField(child=serializers.CharField(), required=False)
    is_default = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)
    track_inventory = serializers.BooleanField(required=False)
    media = serializers.ListField(child=serializers.UUIDField(), required=False)


class MediaWriteSerializer(serializers.Serializer):
    asset = serializers.UUIDField()
    alt = serializers.CharField(required=False, allow_blank=True)


class BundleItemWriteSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.IntegerField()


class ProductWriteSerializer(serializers.Serializer):
    """Full product document. Validation happens in ``services.save_product``."""

    name = serializers.CharField(allow_blank=True)
    slug = serializers.CharField(required=False, allow_blank=True)
    type = serializers.ChoiceField(choices=Product.Type.choices)
    fulfilment = serializers.ChoiceField(choices=Product.Fulfilment.choices)
    status = serializers.ChoiceField(choices=Product.Status.choices, required=False)
    brand = serializers.CharField(required=False, allow_blank=True)
    description = serializers.CharField(required=False, allow_blank=True)
    primary_category = serializers.UUIDField(required=False, allow_null=True)
    categories = serializers.ListField(child=serializers.UUIDField(), required=False)
    attributes = serializers.DictField(required=False)
    variant_attributes = serializers.ListField(child=serializers.CharField(), required=False)
    is_downloadable = serializers.BooleanField(required=False)
    is_subscription = serializers.BooleanField(required=False)
    subscription_interval = serializers.CharField(required=False, allow_blank=True)
    subscription_interval_count = serializers.IntegerField(required=False, allow_null=True)
    subscription_cycles = serializers.IntegerField(required=False, allow_null=True)
    is_customizable = serializers.BooleanField(required=False)
    is_made_to_order = serializers.BooleanField(required=False)
    lead_time_days = serializers.IntegerField(required=False, allow_null=True)
    deposit_percent = serializers.IntegerField(
        required=False, help_text="0 = pay in full; up to 90% paid upfront online."
    )
    seo_title = serializers.CharField(required=False, allow_blank=True)
    seo_description = serializers.CharField(required=False, allow_blank=True)
    hsn_code = serializers.CharField(required=False, allow_blank=True, max_length=20)
    gst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    variants = VariantWriteSerializer(many=True)
    media = MediaWriteSerializer(many=True, required=False)
    bundle_items = BundleItemWriteSerializer(many=True, required=False)
    customization_fields = CustomizationFieldWriteSerializer(many=True, required=False)


class BulkSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=200)
    action = serializers.ChoiceField(choices=sorted(services.BULK_ACTIONS))


class BulkResultSerializer(serializers.Serializer):
    count = serializers.IntegerField()


class MatrixSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True)
    base_sku = serializers.CharField(required=False, allow_blank=True)
    price = serializers.CharField(required=False, allow_blank=True)
    categories = serializers.ListField(child=serializers.UUIDField(), required=False)
    options = serializers.DictField(child=serializers.ListField(child=serializers.CharField()))


# ---------------------------------------------------------------------------
# Store admin
# ---------------------------------------------------------------------------
def _tree_key(by_hex: dict[str, Category]):  # type: ignore[no-untyped-def]
    # Siblings in position order, children right after their parent.
    def key(c: Category) -> list[tuple[int, str]]:
        return [
            (by_hex[h].position, by_hex[h].name)
            for h in services._ancestor_ids(c.path)
            if h in by_hex
        ]

    return key


class CategoryViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    serializer_class = CategorySerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "catalog.category.view",
        "retrieve": "catalog.category.view",
        "create": "catalog.category.create",
        "partial_update": "catalog.category.edit",
        "move": "catalog.category.edit",
        "attributes": "catalog.category.edit",
        "destroy": "catalog.category.delete",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return (
            Category.objects.select_related("image")
            .prefetch_related("attribute_links")
            .annotate(product_count=Count("product_links", distinct=True))
            .order_by("path")
        )

    def list(self, request: Request) -> Response:
        cats = list(self.get_queryset())
        by_hex = {c.id.hex: c for c in cats}
        return Response(CategorySerializer(sorted(cats, key=_tree_key(by_hex)), many=True).data)

    def _detail(self, cat: Category, code: int = 200) -> Response:
        return Response(CategorySerializer(self.get_queryset().get(pk=cat.pk)).data, status=code)

    @extend_schema(request=CategoryWriteSerializer, responses={201: CategorySerializer})
    def create(self, request: Request) -> Response:
        CategoryWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            cat = services.create_category(request.user, _body(request))
        except services.CatalogError as exc:
            _raise(exc)
        return self._detail(cat, 201)

    @extend_schema(request=CategoryWriteSerializer, responses={200: CategorySerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        CategoryWriteSerializer(data=request.data, partial=True).is_valid(raise_exception=True)
        try:
            cat = services.update_category(request.user, self.get_object(), _body(request))
        except services.CatalogError as exc:
            _raise(exc)
        return self._detail(cat)

    @extend_schema(request=MoveSerializer, responses={200: CategorySerializer})
    @action(detail=True, methods=["post"])
    def move(self, request: Request, pk: str | None = None) -> Response:
        data = MoveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cat = services.reorder_category(
            request.user, self.get_object(), data.validated_data["direction"]
        )
        return self._detail(cat)

    @extend_schema(request=CategoryAttributesSerializer, responses={200: CategorySerializer})
    @action(detail=True, methods=["put"])
    def attributes(self, request: Request, pk: str | None = None) -> Response:
        data = CategoryAttributesSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cat = self.get_object()
        try:
            services.set_category_attributes(
                request.user, cat, [str(a) for a in data.validated_data["attributes"]]
            )
        except services.CatalogError as exc:
            _raise(exc)
        return self._detail(cat)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        try:
            services.delete_category(request.user, self.get_object())
        except services.CatalogError as exc:
            _raise(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AttributeViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    serializer_class = AttributeSerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "catalog.attribute.view",
        "retrieve": "catalog.attribute.view",
        "applicable": "catalog.product.view",
        "create": "catalog.attribute.create",
        "partial_update": "catalog.attribute.edit",
        "destroy": "catalog.attribute.delete",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Attribute.objects.prefetch_related("options").order_by("position", "name")

    @extend_schema(request=AttributeWriteSerializer, responses={201: AttributeSerializer})
    def create(self, request: Request) -> Response:
        AttributeWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            attr = services.save_attribute(request.user, None, _body(request))
        except services.CatalogError as exc:
            _raise(exc)
        return Response(AttributeSerializer(attr).data, status=201)

    @extend_schema(request=AttributeWriteSerializer, responses={200: AttributeSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        AttributeWriteSerializer(data=request.data, partial=True).is_valid(raise_exception=True)
        try:
            attr = services.save_attribute(request.user, self.get_object(), _body(request))
        except services.CatalogError as exc:
            _raise(exc)
        return Response(AttributeSerializer(attr).data)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        try:
            services.delete_attribute(request.user, self.get_object())
        except services.CatalogError as exc:
            _raise(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        parameters=[
            OpenApiParameter("categories", OpenApiTypes.STR, description="Comma-separated ids")
        ],
        responses={200: AttributeSerializer(many=True)},
    )
    @action(detail=False, methods=["get"])
    def applicable(self, request: Request) -> Response:
        """Attributes that apply to a product in these categories (product editor form)."""
        raw = [i for i in (request.query_params.get("categories") or "").split(",") if i]
        try:
            ids = [str(uuid.UUID(i)) for i in raw[:50]]
        except ValueError as exc:
            raise serializers.ValidationError({"categories": ["Invalid id."]}) from exc
        return Response(
            [
                {
                    **AttributeSerializer(a).data,
                    "options": OptionSerializer(a._opts, many=True).data,  # type: ignore[attr-defined]
                }
                for a in services.applicable_attributes(ids)
            ]
        )


def _document_in_use(doc: Document) -> bool:
    codes = list(Attribute.objects.filter(type=Attribute.Type.FILE).values_list("code", flat=True))
    if not codes:
        return False
    q = Q()
    for code in codes:
        q |= Q(**{f"attributes__{code}": str(doc.pk)})
    return Product.objects.filter(q).exists()


class DocumentViewSet(mixins.ListModelMixin, mixins.DestroyModelMixin, TenantAdminModelViewSet):
    serializer_class = DocumentSerializer
    pagination_class = SmallPagePagination
    parser_classes: ClassVar[list] = [parsers.MultiPartParser, parsers.JSONParser]
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "catalog.product.view",
        "create": "catalog.product.edit",
        "destroy": "catalog.product.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Document.objects.all()

    @extend_schema(
        request={"multipart/form-data": FileUploadSerializer}, responses={201: DocumentSerializer}
    )
    def create(self, request: Request) -> Response:
        data = FileUploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            doc = services.upload_document(request.user, data.validated_data["file"])
        except services.CatalogError as exc:
            _raise(exc)
        return Response(DocumentSerializer(doc).data, status=201)

    def perform_destroy(self, instance: Document) -> None:
        if _document_in_use(instance):
            raise ApiError("Products use this document. Remove it there first.", "in_use", 409)
        instance.file.delete(save=False)
        instance.delete()


_PRODUCT_LIST_PARAMS = [
    OpenApiParameter("q", OpenApiTypes.STR),
    OpenApiParameter("status", OpenApiTypes.STR),
    OpenApiParameter("type", OpenApiTypes.STR),
    OpenApiParameter("category", OpenApiTypes.UUID),
    OpenApiParameter("page", OpenApiTypes.INT),
    OpenApiParameter("page_size", OpenApiTypes.INT),
]


class ProductViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    pagination_class = SmallPagePagination
    parser_classes: ClassVar[list] = [parsers.JSONParser, parsers.MultiPartParser]
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "catalog.product.view",
        "retrieve": "catalog.product.view",
        "files": "catalog.product.view",
        "download_file": "catalog.product.view",
        "variant_matrix": "catalog.product.edit",
        "create": "catalog.product.create",
        "duplicate": "catalog.product.create",
        "update": "catalog.product.edit",
        "upload_file": "catalog.product.edit",
        "delete_file": "catalog.product.edit",
        "bulk": "catalog.product.edit",
        "destroy": "catalog.product.delete",
    }

    def _scoped(self, code: str) -> QuerySet[Product]:
        return scope_queryset(
            Product.objects.all(), self.request.user, code, owner_field="created_by_id"
        )

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = self._scoped(self.action_permissions.get(self.action or "", "catalog.product.view"))
        media = Prefetch("media", queryset=ProductMedia.objects.select_related("asset"))
        if self.action == "list":
            return (
                qs.select_related("primary_category")
                .prefetch_related(media, "variants")
                .annotate(variant_count=Count("variants", distinct=True))
            )
        return qs.select_related("primary_category").prefetch_related(
            Prefetch("variants", queryset=ProductVariant.objects.prefetch_related("media")),
            media,
            "category_links",
            "bundle_items__variant__product",
            "customization_fields",
            "files",
        )

    def get_serializer_class(self):  # type: ignore[no-untyped-def]
        return ProductListSerializer if self.action == "list" else ProductDetailSerializer

    def filter_queryset(self, queryset: QuerySet[Product]) -> QuerySet[Product]:
        if self.action != "list":
            return queryset
        qs, p = queryset, self.request.query_params
        if p.get("status") in Product.Status.values:
            qs = qs.filter(status=p["status"])
        if p.get("type") in Product.Type.values:
            qs = qs.filter(type=p["type"])
        if p.get("category"):
            try:
                cat = Category.objects.filter(pk=uuid.UUID(p["category"])).first()
            except ValueError:
                cat = None
            if cat is None:
                return qs.none()
            qs = qs.filter(
                pk__in=Product.objects.filter(category_links__category__path__startswith=cat.path)
            )
        q = (p.get("q") or "").strip()[:100]
        if q:
            qs = qs.filter(
                pk__in=Product.objects.filter(
                    Q(search_vector=SearchQuery(q, search_type="websearch", config="simple"))
                    | Q(name__icontains=q)
                    | Q(variants__sku__iexact=q)
                )
            )
        return qs.order_by("-updated_at")

    @extend_schema(
        parameters=_PRODUCT_LIST_PARAMS, responses={200: ProductListSerializer(many=True)}
    )
    def list(self, request: Request) -> Response:
        return super().list(request)

    def _detail(self, product: Product, code: int = 200) -> Response:
        self.action = "retrieve"  # full prefetch, view scope
        obj = self.get_queryset().get(pk=product.pk)
        return Response(ProductDetailSerializer(obj).data, status=code)

    @extend_schema(request=ProductWriteSerializer, responses={201: ProductDetailSerializer})
    def create(self, request: Request) -> Response:
        ProductWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            product = services.save_product(request.user, None, _body(request))
        except services.CatalogError as exc:
            _raise(exc)
        return self._detail(product, 201)

    @extend_schema(request=ProductWriteSerializer, responses={200: ProductDetailSerializer})
    def update(self, request: Request, pk: str | None = None) -> Response:
        ProductWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            product = services.save_product(request.user, self.get_object(), _body(request))
        except services.CatalogError as exc:
            _raise(exc)
        return self._detail(product)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        try:
            services.bulk_update(request.user, [self.get_object()], "delete")
        except services.CatalogError as exc:
            _raise(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={201: ProductDetailSerializer})
    @action(detail=True, methods=["post"])
    def duplicate(self, request: Request, pk: str | None = None) -> Response:
        try:
            copy = services.duplicate_product(request.user, self.get_object())
        except services.CatalogError as exc:
            _raise(exc)
        return self._detail(copy, 201)

    @extend_schema(request=BulkSerializer, responses={200: BulkResultSerializer})
    @action(detail=False, methods=["post"])
    def bulk(self, request: Request) -> Response:
        data = BulkSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        code = "catalog.product.delete" if v["action"] == "delete" else "catalog.product.edit"
        if not has_permission(request.user, code):
            raise ApiError(
                "You do not have permission to perform this action.", "permission_denied", 403
            )
        products = list(self._scoped(code).filter(pk__in=v["ids"]))
        if len(products) != len(set(v["ids"])):
            raise ApiError("Some products were not found.", "not_found", 404)
        try:
            count = services.bulk_update(request.user, products, v["action"])
        except services.CatalogError as exc:
            _raise(exc)
        return Response({"count": count})

    @extend_schema(request=MatrixSerializer, responses={200: VariantWriteSerializer(many=True)})
    @action(detail=False, methods=["post"], url_path="variant-matrix", pagination_class=None)
    def variant_matrix(self, request: Request) -> Response:
        """Variant rows for every combination of the chosen options. Nothing is saved."""
        data = MatrixSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        attrs = services.applicable_attributes([str(c) for c in v.get("categories", [])])
        specs = {
            a.code: services.spec_of(a, a._opts)  # type: ignore[attr-defined]
            for a in attrs
            if a.is_variant
        }
        try:
            rows = services.variant_matrix(
                v.get("name", ""),
                v.get("base_sku", ""),
                v["options"],
                specs,
                v.get("price") or None,
            )
        except services.CatalogError as exc:
            _raise(exc)
        return Response(rows)

    @extend_schema(responses={200: ProductFileSerializer(many=True)})
    @action(detail=True, methods=["get"], pagination_class=None)
    def files(self, request: Request, pk: str | None = None) -> Response:
        return Response(ProductFileSerializer(self.get_object().files.all(), many=True).data)

    @extend_schema(
        request={"multipart/form-data": FileUploadSerializer},
        responses={201: ProductFileSerializer},
    )
    @files.mapping.post
    def upload_file(self, request: Request, pk: str | None = None) -> Response:
        data = FileUploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            f = services.upload_product_file(
                request.user, self.get_object(), data.validated_data["file"]
            )
        except services.CatalogError as exc:
            _raise(exc)
        return Response(ProductFileSerializer(f).data, status=201)

    @extend_schema(responses={204: None})
    @action(detail=True, methods=["delete"], url_path=r"files/(?P<file_id>[0-9a-f-]{36})")
    def delete_file(self, request: Request, pk: str | None = None, file_id: str = "") -> Response:
        product = self.get_object()
        f = product.files.filter(pk=file_id).first()
        if f is None:
            raise ApiError("File not found.", "not_found", 404)
        f.file.delete(save=False)
        f.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path=r"files/(?P<file_id>[0-9a-f-]{36})/download")
    def download_file(
        self, request: Request, pk: str | None = None, file_id: str = ""
    ) -> FileResponse:
        """Staff download of a private deliverable, streamed through the API (no public URL)."""
        f = self.get_object().files.filter(pk=file_id).first()
        if f is None:
            raise ApiError("File not found.", "not_found", 404)
        return FileResponse(
            f.file.open("rb"), as_attachment=True, filename=f.name, content_type=f.content_type
        )


# ---------------------------------------------------------------------------
# Storefront (public, read-only, active content only)
# ---------------------------------------------------------------------------
def visible_categories() -> list[Category]:
    """Active categories whose ancestors are all active; siblings in position order."""
    cats = list(Category.objects.select_related("image").order_by("path"))
    inactive = {c.id.hex for c in cats if not c.is_active}
    by_hex = {c.id.hex: c for c in cats}
    visible = [c for c in cats if not inactive.intersection(services._ancestor_ids(c.path))]
    return sorted(visible, key=_tree_key(by_hex))


def visible_products(categories: list[Category]) -> QuerySet[Product]:
    from apps.marketplace.services import marketplace_active

    qs = Product.objects.filter(status=Product.Status.ACTIVE).filter(
        Q(primary_category__isnull=True) | Q(primary_category_id__in=[c.pk for c in categories])
    )
    # Marketplace (Phase 9): seller products only while the marketplace is on, after approval,
    # and while the seller is approved (suspension hides their products).
    if marketplace_active():
        return qs.filter(
            Q(seller__isnull=True) | Q(approval_status="approved", seller__status="approved")
        )
    return qs.filter(seller__isnull=True)


class PublicCategorySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    parent = serializers.UUIDField(source="parent_id", allow_null=True)
    name = serializers.CharField()
    slug = serializers.CharField()
    description = serializers.CharField()
    image_url = serializers.SerializerMethodField()
    depth = serializers.IntegerField()

    def get_image_url(self, obj: Category) -> str | None:
        return _url(obj.image.file) if obj.image_id else None


class CrumbSerializer(serializers.Serializer):
    name = serializers.CharField()
    slug = serializers.CharField()


class FilterSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    type = serializers.CharField()
    options = OptionSerializer(many=True)


class PublicCategoryDetailSerializer(PublicCategorySerializer):
    seo_title = serializers.CharField()
    seo_description = serializers.CharField()
    breadcrumb = CrumbSerializer(many=True)
    filters = FilterSerializer(many=True)


RANK = {"out_of_stock": 0, "low_stock": 1, "in_stock": 2}


def product_availability(products: list[Product]) -> dict[Any, dict[str, Any]]:
    """Per product: overall status plus per-variant status (Phase 6 inventory).

    A bundle is available as many times as its scarcest component allows.
    """
    from apps.inventory.services import availability, settings_for_tenant

    variants: dict[Any, ProductVariant] = {}
    for p in products:
        for v in p.variants.all():
            if v.is_active:
                variants[v.pk] = v
        if p.type == Product.Type.BUNDLE:
            for item in p.bundle_items.all():
                variants[item.variant_id] = item.variant
    avail = availability(list(variants.values()))
    threshold = settings_for_tenant().low_stock_threshold
    show = settings_for_tenant().show_quantities
    out: dict[Any, dict[str, Any]] = {}
    for p in products:
        per_variant = {v.pk: avail[v.pk] for v in p.variants.all() if v.is_active}
        if p.type == Product.Type.BUNDLE and p.bundle_items.all():
            counts = []
            for item in p.bundle_items.all():
                a = avail[item.variant_id]
                if not item.variant.track_inventory:
                    continue
                # Exact component counts are needed even when the store hides quantities.
                n = a.quantity if a.quantity is not None else _raw_available(item.variant)
                counts.append(n // item.quantity)
            if counts:
                n = min(counts)
                status = "out_of_stock" if n <= 0 else "low_stock" if n <= threshold else "in_stock"
                out[p.pk] = {
                    "status": status,
                    "quantity": n if show else None,
                    "variants": per_variant,
                }
                continue
        best = max(
            (a.status for a in per_variant.values()), key=RANK.__getitem__, default="out_of_stock"
        )
        out[p.pk] = {"status": best, "quantity": None, "variants": per_variant}
    return out


def _raw_available(variant: ProductVariant) -> int:
    from django.db.models import Sum

    from apps.inventory.models import StockLevel
    from apps.inventory.services import _sellable_batch

    agg = (
        StockLevel.objects.filter(
            variant=variant, location__is_active=True, location__fulfils_online=True
        )
        .filter(_sellable_batch())
        .aggregate(o=Sum("on_hand"), r=Sum("reserved"))
    )
    return max(0, (agg["o"] or 0) - (agg["r"] or 0))


class PromotionBadgeSerializer(serializers.Serializer):
    label = serializers.CharField()
    ends_at = serializers.DateTimeField(allow_null=True)


class PublicProductCardSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.CharField()
    brand = serializers.CharField()
    type = serializers.CharField()
    price_min = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    price_max = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    compare_at_price = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()
    # Smaller WebP copies for <img srcset> (empty until they are built).
    image_srcset = serializers.SerializerMethodField()
    availability = serializers.SerializerMethodField()
    promotion = serializers.SerializerMethodField()

    def get_availability(self, obj: Product) -> str:
        return self.context["availability"][obj.pk]["status"]

    @extend_schema_field(PromotionBadgeSerializer(allow_null=True))
    def get_promotion(self, obj: Product) -> dict[str, Any] | None:
        """Live automatic promotion shown as a sale badge (Phase 10 flash sales)."""
        return self.context.get("badges", {}).get(obj.pk)

    def get_compare_at_price(self, obj: Product) -> str | None:
        active = [v for v in obj.variants.all() if v.is_active]
        d = next((v for v in active if v.is_default), active[0] if active else None)
        return str(d.compare_at_price) if d and d.compare_at_price is not None else None

    def get_image_url(self, obj: Product) -> str | None:
        first = next((m for m in obj.media.all() if m.variant_id is None), None)
        return _url(first.asset.file) if first else None

    def get_image_srcset(self, obj: Product) -> str:
        first = next((m for m in obj.media.all() if m.variant_id is None), None)
        return images.srcset(first.asset) if first else ""


class PublicProductPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = PublicProductCardSerializer(many=True)


class PublicMediaSerializer(serializers.Serializer):
    url = serializers.CharField()
    alt = serializers.CharField()
    srcset = serializers.CharField()


class SpecSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    value = serializers.CharField()


class PublicVariantSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    sku = serializers.CharField()
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    compare_at_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    options = serializers.DictField(child=serializers.CharField())
    is_default = serializers.BooleanField()
    image_urls = serializers.ListField(child=serializers.CharField())
    availability = serializers.ChoiceField(choices=["in_stock", "low_stock", "out_of_stock"])
    available_quantity = serializers.IntegerField(allow_null=True)


class PublicBundleItemSerializer(serializers.Serializer):
    name = serializers.CharField()
    slug = serializers.CharField()
    sku = serializers.CharField()
    quantity = serializers.IntegerField()


class SoldBySerializer(serializers.Serializer):
    name = serializers.CharField()
    slug = serializers.CharField()


class PublicProductDetailSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.CharField()
    brand = serializers.CharField()
    type = serializers.CharField()
    fulfilment = serializers.CharField()
    description = serializers.CharField()
    seo_title = serializers.CharField()
    seo_description = serializers.CharField()
    price_min = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    price_max = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    is_downloadable = serializers.BooleanField()
    is_subscription = serializers.BooleanField()
    subscription_interval = serializers.CharField()
    subscription_interval_count = serializers.IntegerField(allow_null=True)
    subscription_cycles = serializers.IntegerField(allow_null=True)
    is_made_to_order = serializers.BooleanField()
    lead_time_days = serializers.IntegerField(allow_null=True)
    is_customizable = serializers.BooleanField()
    breadcrumb = CrumbSerializer(many=True)
    media = PublicMediaSerializer(many=True)
    specifications = SpecSerializer(many=True)
    variant_attributes = FilterSerializer(many=True)
    variants = PublicVariantSerializer(many=True)
    bundle_items = PublicBundleItemSerializer(many=True)
    customization_fields = CustomizationFieldSerializer(many=True)
    availability = serializers.ChoiceField(choices=["in_stock", "low_stock", "out_of_stock"])
    available_quantity = serializers.IntegerField(allow_null=True)
    sold_by = SoldBySerializer(allow_null=True)
    promotion = PromotionBadgeSerializer(allow_null=True)


class _Public(StoreAPIView):
    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]


def _breadcrumb(cat: Category | None, visible: dict[str, Category]) -> list[dict[str, str]]:
    if cat is None or cat.id.hex not in visible:
        return []
    return [
        {"name": visible[h].name, "slug": visible[h].slug}
        for h in services._ancestor_ids(cat.path)
        if h in visible
    ]


class PublicCategoriesView(_Public):
    @extend_schema(responses={200: PublicCategorySerializer(many=True)})
    def get(self, request: Request) -> Response:
        return Response(PublicCategorySerializer(visible_categories(), many=True).data)


class PublicCategoryView(_Public):
    @extend_schema(responses={200: PublicCategoryDetailSerializer})
    def get(self, request: Request, slug: str) -> Response:
        cats = visible_categories()
        cat = next((c for c in cats if c.slug == slug), None)
        if cat is None:
            raise ApiError("Category not found.", "not_found", 404)
        filters = [
            {"code": a.code, "name": a.name, "type": a.type, "options": a._opts}  # type: ignore[attr-defined]
            for a in services.applicable_attributes([cat.pk])
            if a.is_filterable
        ]
        body = {
            **PublicCategorySerializer(cat).data,
            "seo_title": cat.seo_title or cat.name,
            "seo_description": cat.seo_description,
            "breadcrumb": _breadcrumb(cat, {c.id.hex: c for c in cats}),
            "filters": FilterSerializer(filters, many=True).data,
        }
        return Response(body)


SORTS: dict[str, tuple[Any, ...]] = {
    "newest": ("-published_at", "-created_at"),
    "price_asc": ("price_min", "name"),
    "price_desc": (F("price_max").desc(nulls_last=True), "name"),
    "name": ("name",),
}


BEST_SELLER_DAYS = 90


def _units_sold() -> Any:
    """Units of the product in orders of the last BEST_SELLER_DAYS that went ahead (confirmed or
    further, not cancelled, returned or refunded), net of cancelled items."""
    from datetime import timedelta

    from django.db.models import OuterRef, Subquery, Sum
    from django.db.models.functions import Coalesce
    from django.utils import timezone

    from apps.orders.models import Order, OrderLine

    sold = [
        Order.Status.CONFIRMED,
        Order.Status.PROCESSING,
        Order.Status.PACKED,
        Order.Status.PARTIALLY_FULFILLED,
        Order.Status.SHIPPED,
        Order.Status.OUT_FOR_DELIVERY,
        Order.Status.DELIVERED,
    ]
    units = (
        OrderLine.objects.filter(
            product_id=OuterRef("pk"),
            order__status__in=sold,
            order__created_at__gte=timezone.now() - timedelta(days=BEST_SELLER_DAYS),
        )
        .values("product_id")
        .annotate(n=Sum(F("quantity") - F("cancelled_quantity")))
        .values("n")
    )
    return Coalesce(Subquery(units, output_field=IntegerField()), 0)


def _decimal(value: str | None) -> Decimal | None:
    if not value:
        return None
    try:
        d = Decimal(value)
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _attribute_filters(
    qs: QuerySet[Product], attrs: list[Attribute], params: Any
) -> QuerySet[Product]:
    """Apply ``f.<code>`` filters. Only filterable attributes of this listing are honoured."""
    by_code = {a.code: a for a in attrs}
    for key, raw in params.items():
        if not key.startswith("f.") or not raw:
            continue
        code, _, bound = key[2:].partition(".")
        a = by_code.get(code)
        if a is None:
            continue
        values = [v for v in raw.split(",") if v][:50]
        if a.type == Attribute.Type.DROPDOWN:
            # Product-level value, or any active variant with that option (variant attributes).
            qs = qs.filter(
                Q(**{f"attributes__{code}__in": values})
                | Q(
                    pk__in=ProductVariant.objects.filter(
                        is_active=True, **{f"options__{code}__in": values}
                    ).values("product_id")
                )
            )
        elif a.type == Attribute.Type.MULTI_SELECT:
            cond = Q()
            for v in values:
                cond |= Q(**{f"attributes__{code}__contains": [v]})
            qs = qs.filter(cond)
        elif a.type == Attribute.Type.BOOLEAN and raw in ("true", "false"):
            qs = qs.filter(**{f"attributes__{code}": raw == "true"})
        elif a.type == Attribute.Type.NUMBER and bound in ("min", "max"):
            n = _decimal(raw)
            if n is not None:
                op = "gte" if bound == "min" else "lte"
                qs = qs.filter(**{f"attributes__{code}__{op}": float(n)})
    return qs


def _in_stock_ids(qs: QuerySet[Product]) -> list[Any]:
    """Products with sellable stock (or not tracking inventory), for the "in stock" filter."""
    products = list(qs.prefetch_related("variants", "bundle_items__variant"))
    stock = product_availability(products)
    return [p.pk for p in products if stock[p.pk]["status"] != "out_of_stock"]


class PublicProductsView(_Public):
    @extend_schema(
        parameters=[
            OpenApiParameter(
                "category", OpenApiTypes.STR, description="Category slug (includes sub-categories)"
            ),
            OpenApiParameter("q", OpenApiTypes.STR),
            OpenApiParameter(
                "sort",
                OpenApiTypes.STR,
                enum=["newest", "price_asc", "price_desc", "name", "relevance", "best_selling"],
                description="best_selling: most units sold in the last 90 days; unsold products "
                "are left out",
            ),
            OpenApiParameter("min_price", OpenApiTypes.NUMBER),
            OpenApiParameter("max_price", OpenApiTypes.NUMBER),
            OpenApiParameter(
                "ids", OpenApiTypes.STR, description="Comma-separated product ids (max 50)"
            ),
            OpenApiParameter(
                "slugs",
                OpenApiTypes.STR,
                description="Comma-separated product addresses (max 50), kept in this order",
            ),
            OpenApiParameter("in_stock", OpenApiTypes.BOOL, description="Only available products"),
            OpenApiParameter("seller", OpenApiTypes.STR, description="Marketplace seller address"),
            OpenApiParameter("page", OpenApiTypes.INT),
            OpenApiParameter("page_size", OpenApiTypes.INT),
        ],
        description=(
            "Attribute filters: f.<code>=a,b (dropdown / multi-select), f.<code>=true|false, "
            "f.<code>.min / f.<code>.max (number)."
        ),
        responses={200: PublicProductPageSerializer},
        operation_id="catalog_products_list",
    )
    def get(self, request: Request) -> Response:
        p = request.query_params
        cats = visible_categories()
        qs = visible_products(cats)
        if p.get("category"):
            cat = next((c for c in cats if c.slug == p["category"]), None)
            if cat is None:
                raise ApiError("Category not found.", "not_found", 404)
            qs = qs.filter(
                pk__in=Product.objects.filter(category_links__category__path__startswith=cat.path)
            )
            filter_attrs = [a for a in services.applicable_attributes([cat.pk]) if a.is_filterable]
        else:
            filter_attrs = list(Attribute.objects.filter(is_filterable=True))
        if p.get("ids"):
            try:
                ids = [uuid.UUID(i) for i in p["ids"].split(",")[:50] if i]
            except ValueError as exc:
                raise serializers.ValidationError({"ids": ["Invalid id."]}) from exc
            qs = qs.filter(pk__in=ids)
        if p.get("seller"):
            qs = qs.filter(seller__slug=p["seller"][:80])
        picked: list[str] = []
        if p.get("slugs"):
            picked = [x.strip() for x in p["slugs"].split(",") if x.strip()][:50]
            qs = qs.filter(slug__in=picked)
        if p.get("in_stock") in ("1", "true"):
            qs = qs.filter(pk__in=_in_stock_ids(qs))
        lo, hi = _decimal(p.get("min_price")), _decimal(p.get("max_price"))

        if lo is not None:
            qs = qs.filter(price_min__gte=lo)
        if hi is not None:
            qs = qs.filter(price_min__lte=hi)
        qs = _attribute_filters(qs, filter_attrs, p)
        q = (p.get("q") or "").strip()[:100]
        sort = p.get("sort") or ("relevance" if q else "newest")
        if q:
            query = SearchQuery(q, search_type="websearch", config="simple")
            qs = qs.filter(
                Q(search_vector=query)
                | Q(pk__in=ProductVariant.objects.filter(sku__iexact=q).values("product_id"))
            )
        if picked and not p.get("sort"):
            # Hand-picked products keep the merchant's order.
            order = Case(
                *[When(slug=sl, then=i) for i, sl in enumerate(picked)], output_field=IntegerField()
            )
            qs = qs.order_by(order)
        elif sort == "best_selling":
            qs = (
                qs.annotate(units_sold=_units_sold())
                .filter(units_sold__gt=0)
                .order_by("-units_sold", "name")
            )
        elif q and sort == "relevance":
            qs = qs.annotate(rank=SearchRank(F("search_vector"), query)).order_by("-rank", "name")
        else:
            qs = qs.order_by(*SORTS.get(sort, SORTS["newest"]))
        qs = qs.prefetch_related(
            Prefetch("media", queryset=ProductMedia.objects.select_related("asset")),
            "variants",
            "bundle_items__variant",
            "category_links",
        )
        paginator = SmallPagePagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        from apps.promotions.services import badges_for

        items = list(page or [])
        context = {"availability": product_availability(items), "badges": badges_for(items)}
        return paginator.get_paginated_response(
            PublicProductCardSerializer(page, many=True, context=context).data
        )


class PublicProductView(_Public):
    @extend_schema(responses={200: PublicProductDetailSerializer})
    def get(self, request: Request, slug: str) -> Response:
        from apps.promotions.services import badges_for

        cats = visible_categories()
        media = Prefetch("media", queryset=ProductMedia.objects.select_related("asset"))
        product = (
            visible_products(cats)
            .filter(slug=slug)
            .select_related("primary_category", "seller")
            .prefetch_related(
                Prefetch(
                    "variants",
                    queryset=ProductVariant.objects.filter(is_active=True).prefetch_related(media),
                ),
                media,
                "bundle_items__variant__product",
                "customization_fields",
                "category_links",
            )
            .first()
        )
        if product is None:
            raise ApiError("Product not found.", "not_found", 404)
        attrs = services.applicable_attributes(
            [link.category_id for link in product.category_links.all()]
        )
        specs = {a.code: (a, services.spec_of(a, a._opts)) for a in attrs}  # type: ignore[attr-defined]
        hidden_types = (Attribute.Type.IMAGE, Attribute.Type.FILE)
        specifications = [
            {"code": code, "name": a.name, "value": display_value(spec, product.attributes[code])}
            for code, (a, spec) in specs.items()
            if a.is_specification and code in product.attributes and a.type not in hidden_types
        ]
        visible_ids = set(visible_products(cats).values_list("pk", flat=True))
        stock = product_availability([product])[product.pk]
        by_hex = {c.id.hex: c for c in cats}
        fields = (
            "id",
            "name",
            "slug",
            "brand",
            "type",
            "fulfilment",
            "description",
            "price_min",
            "price_max",
            "is_downloadable",
            "is_subscription",
            "subscription_interval",
            "subscription_interval_count",
            "subscription_cycles",
            "is_made_to_order",
            "lead_time_days",
            "is_customizable",
        )
        body = {
            **{f: getattr(product, f) for f in fields},
            "seo_title": product.seo_title or product.name,
            "seo_description": product.seo_description,
            "breadcrumb": _breadcrumb(product.primary_category, by_hex),
            "media": [
                {
                    "url": _url(m.asset.file),
                    "alt": m.alt or product.name,
                    "srcset": images.srcset(m.asset),
                }
                for m in product.media.all()
                if m.variant_id is None
            ],
            "specifications": specifications,
            "variant_attributes": [
                {
                    "code": c,
                    "name": specs[c][0].name,
                    "type": "dropdown",
                    "options": specs[c][0]._opts,  # type: ignore[attr-defined]
                }
                for c in product.variant_attributes
                if c in specs
            ],
            "variants": [
                {
                    "id": v.id,
                    "sku": v.sku,
                    "price": v.price,
                    "compare_at_price": v.compare_at_price,
                    "options": v.options,
                    "is_default": v.is_default,
                    "image_urls": [_url(m.asset.file) for m in v.media.all()],
                    "availability": stock["variants"][v.pk].status,
                    "available_quantity": stock["variants"][v.pk].quantity,
                }
                for v in product.variants.all()
            ],
            "bundle_items": [
                {
                    "name": i.variant.product.name,
                    "slug": i.variant.product.slug,
                    "sku": i.variant.sku,
                    "quantity": i.quantity,
                }
                for i in product.bundle_items.all()
                if i.variant.product_id in visible_ids
            ],
            "customization_fields": list(product.customization_fields.all()),
            "availability": stock["status"],
            "available_quantity": stock["quantity"],
            "sold_by": {"name": product.seller.display_name, "slug": product.seller.slug}
            if product.seller_id
            else None,
            "promotion": badges_for([product]).get(product.pk),
        }
        return Response(PublicProductDetailSerializer(body).data)


# ---------------------------------------------------------------------------
# CSV export / import (Phase 11)
# ---------------------------------------------------------------------------
class ImportErrorSerializer(serializers.Serializer):
    row = serializers.IntegerField()
    column = serializers.CharField(allow_blank=True)
    message = serializers.CharField()


class ImportResultSerializer(serializers.Serializer):
    handle = serializers.CharField()
    rows = serializers.ListField(child=serializers.IntegerField())
    name = serializers.CharField(allow_blank=True)
    action = serializers.ChoiceField(choices=["create", "update", "unchanged", "error"])
    errors = ImportErrorSerializer(many=True)


class ImportSummarySerializer(serializers.Serializer):
    create = serializers.IntegerField(default=0)
    update = serializers.IntegerField(default=0)
    unchanged = serializers.IntegerField(default=0)
    error = serializers.IntegerField(default=0)


class ImportJobSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=ImportJob.Status.choices)
    filename = serializers.CharField()
    row_count = serializers.IntegerField()
    summary = ImportSummarySerializer()
    results = ImportResultSerializer(many=True)
    problem = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField()
    applied_at = serializers.DateTimeField(allow_null=True)
    finished_at = serializers.DateTimeField(allow_null=True)


def _csv_response(rows: Any, filename: str) -> HttpResponse:
    resp = HttpResponse("".join(csv_io.write_csv(rows)), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


class ProductImportViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet
):
    """Upload a CSV (checked in the background), review the dry run, then apply it."""

    pagination_class = SmallPagePagination
    serializer_class = ImportJobSerializer
    parser_classes: ClassVar[list] = [parsers.MultiPartParser, parsers.JSONParser]
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "catalog.product.import",
        "retrieve": "catalog.product.import",
        "create": "catalog.product.import",
        "apply": "catalog.product.import",
        "errors": "catalog.product.import",
        "template": "catalog.product.import",
        "export": "catalog.product.export",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return ImportJob.objects.defer("content")

    def list(self, request: Request) -> Response:
        page = self.paginate_queryset(self.get_queryset())
        data = [imports.public(j, with_results=False) for j in page or []]
        return self.get_paginated_response(ImportJobSerializer(data, many=True).data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(ImportJobSerializer(imports.public(self.get_object())).data)

    @extend_schema(
        request={"multipart/form-data": FileUploadSerializer}, responses={201: ImportJobSerializer}
    )
    def create(self, request: Request) -> Response:
        data = FileUploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        f = data.validated_data["file"]
        if f.size > csv_io.MAX_BYTES:
            raise ApiError(
                "The file is larger than 5 MB. Split it into smaller files.", "too_large", 400
            )
        try:
            job = imports.create_job(request.user, f.name, f.read())
        except services.CatalogError as exc:
            _raise(exc)
        job.refresh_from_db()  # the check may already have run (eager tasks in development)
        return Response(ImportJobSerializer(imports.public(job)).data, status=201)

    @extend_schema(request=None, responses={200: ImportJobSerializer})
    @action(detail=True, methods=["post"])
    def apply(self, request: Request, pk: str | None = None) -> Response:
        try:
            job = imports.apply_job(request.user, self.get_object())
        except services.CatalogError as exc:
            _raise(exc)
        job.refresh_from_db()
        return Response(ImportJobSerializer(imports.public(job)).data)

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.STR})
    @action(detail=True, methods=["get"])
    def errors(self, request: Request, pk: str | None = None) -> HttpResponse:
        job = self.get_object()
        return _csv_response(csv_io.error_rows(job.results), f"import-errors-{str(job.pk)[:8]}.csv")

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.STR})
    @action(detail=False, methods=["get"])
    def template(self, request: Request) -> HttpResponse:
        """An empty file with every column this store's attributes allow."""
        return _csv_response([csv_io.header()], "products-template.csv")

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.STR})
    @action(detail=False, methods=["get"])
    def export(self, request: Request) -> HttpResponse:
        """Every product, one row per variant. Re-importing an unchanged file changes nothing."""
        from apps.audit import services as audit

        rows = list(csv_io.export_rows())
        audit.record(
            "catalog.products_exported", actor=request.user, changes={"rows": len(rows) - 1}
        )
        return _csv_response(rows, "products.csv")


# ---------------------------------------------------------------------------
# Product comparison (Phase 14, module ``comparison``)
# ---------------------------------------------------------------------------
class CompareAttributeSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()


class CompareProductSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.CharField()
    brand = serializers.CharField()
    image_url = serializers.CharField(allow_null=True)
    price_min = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    price_max = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    compare_at_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    availability = serializers.ChoiceField(choices=["in_stock", "low_stock", "out_of_stock"])
    rating = serializers.FloatField(allow_null=True, help_text="Average of published reviews.")
    review_count = serializers.IntegerField()
    variant_id = serializers.UUIDField(
        allow_null=True,
        help_text="Set when the product can be added without choosing options.",
    )
    values = serializers.DictField(
        child=serializers.CharField(), help_text="Attribute code to its shown value."
    )


class CompareSerializer(serializers.Serializer):
    products = CompareProductSerializer(many=True)
    attributes = CompareAttributeSerializer(
        many=True, help_text="Every specification any of the products has, in the store's order."
    )


class CompareView(_Public):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        from apps.modules.permissions import RequiresModule

        return [*super().get_permissions(), RequiresModule("comparison")()]

    @extend_schema(
        parameters=[
            OpenApiParameter("ids", str, description="Up to 4 product ids, comma-separated.")
        ],
        responses={200: CompareSerializer},
        operation_id="compare_products",
    )
    def get(self, request: Request) -> Response:
        from apps.catalog import compare

        try:
            ids = compare.parse_ids(request.query_params.get("ids", "")[:2000])
        except compare.CompareError as exc:
            raise ApiError(exc.detail, "too_many", 400) from exc
        return Response(CompareSerializer(compare.compare(ids)).data)

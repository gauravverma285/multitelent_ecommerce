"""Customer account API (/api/v1/store/account/...) and the public sitemap feed."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db.models import Prefetch
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import RealmViewMixin, StoreAPIView
from apps.accounts.realms import Realm
from apps.builder.models import Page
from apps.catalog.api import (
    PublicProductCardSerializer,
    product_availability,
    visible_categories,
    visible_products,
)
from apps.catalog.models import ProductMedia
from apps.customers import services
from apps.customers.models import Address, RecentlyViewed, WishlistItem
from core.api.exceptions import ApiError


def _raise(exc: services.CustomerDataError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


class StoreViewSet(RealmViewMixin, viewsets.GenericViewSet):
    """Signed-in customer of the current store; every queryset is scoped to that customer."""

    auth_realm = Realm.CUSTOMER


class AddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = Address
        fields = [
            "id",
            "label",
            "full_name",
            "phone",
            "line1",
            "line2",
            "landmark",
            "city",
            "state",
            "postal_code",
            "country",
            "is_default_shipping",
            "is_default_billing",
        ]


class AddressWriteSerializer(serializers.Serializer):
    label = serializers.CharField(required=False, allow_blank=True)
    full_name = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True)
    line1 = serializers.CharField(required=False, allow_blank=True)
    line2 = serializers.CharField(required=False, allow_blank=True)
    landmark = serializers.CharField(required=False, allow_blank=True)
    city = serializers.CharField(required=False, allow_blank=True)
    state = serializers.CharField(required=False, allow_blank=True)
    postal_code = serializers.CharField(required=False, allow_blank=True)
    country = serializers.CharField(required=False, allow_blank=True)
    is_default_shipping = serializers.BooleanField(required=False)
    is_default_billing = serializers.BooleanField(required=False)


class StatesSerializer(serializers.Serializer):
    states = serializers.ListField(child=serializers.CharField())


class AddressViewSet(mixins.ListModelMixin, StoreViewSet):
    serializer_class = AddressSerializer
    pagination_class = None

    def get_queryset(self):  # type: ignore[no-untyped-def]
        if getattr(self, "swagger_fake_view", False):  # schema generation: no user
            return Address.objects.none()
        return Address.objects.filter(customer=self.request.user)

    @extend_schema(request=AddressWriteSerializer, responses={201: AddressSerializer})
    def create(self, request: Request) -> Response:
        AddressWriteSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            a = services.create_address(request.user, dict(request.data))
        except services.CustomerDataError as exc:
            _raise(exc)
        return Response(AddressSerializer(a).data, status=201)

    @extend_schema(request=AddressWriteSerializer, responses={200: AddressSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        AddressWriteSerializer(data=request.data, partial=True).is_valid(raise_exception=True)
        try:
            a = services.update_address(request.user, self.get_object(), dict(request.data))
        except services.CustomerDataError as exc:
            _raise(exc)
        return Response(AddressSerializer(a).data)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        services.delete_address(request.user, self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)


class IndianStatesView(StoreAPIView):
    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(responses={200: StatesSerializer})
    def get(self, request: Request) -> Response:
        return Response({"states": sorted(services.INDIAN_STATES)})


class WishlistAddSerializer(serializers.Serializer):
    product = serializers.CharField(help_text="Product id or address (slug)")


class WishlistItemSerializer(serializers.Serializer):
    added_at = serializers.DateTimeField()
    product = PublicProductCardSerializer()


class WishlistViewSet(StoreViewSet):
    pagination_class = None
    lookup_value_regex = "[0-9a-f-]{36}"

    def get_queryset(self):  # type: ignore[no-untyped-def]
        if getattr(self, "swagger_fake_view", False):  # schema generation: no user
            return WishlistItem.objects.none()
        return WishlistItem.objects.filter(customer=self.request.user)

    def _list(self) -> list[dict[str, Any]]:
        visible = {
            p.pk: p
            for p in visible_products(visible_categories())
            .filter(pk__in=self.get_queryset().values("product_id"))
            .prefetch_related(
                Prefetch("media", queryset=ProductMedia.objects.select_related("asset")),
                "variants",
                "bundle_items__variant",
            )
        }
        items = [i for i in self.get_queryset() if i.product_id in visible]
        stock = product_availability(list(visible.values()))
        ctx = {"availability": stock}
        return [
            {
                "added_at": i.created_at,
                "product": PublicProductCardSerializer(visible[i.product_id], context=ctx).data,
            }
            for i in items
        ]

    @extend_schema(responses={200: WishlistItemSerializer(many=True)})
    def list(self, request: Request) -> Response:
        return Response(self._list())

    @extend_schema(
        request=WishlistAddSerializer, responses={201: WishlistItemSerializer(many=True)}
    )
    def create(self, request: Request) -> Response:
        data = WishlistAddSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        ref = data.validated_data["product"].strip()[:200]
        qs = visible_products(visible_categories())
        product = qs.filter(slug=ref).first()
        if product is None and len(ref) == 36:
            product = qs.filter(pk=ref).first()
        if product is None:
            raise ApiError("Product not found.", "not_found", 404)
        try:
            services.add_to_wishlist(request.user, product)
        except services.CustomerDataError as exc:
            _raise(exc)
        return Response(self._list(), status=201)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        """Remove by product id (idempotent)."""
        self.get_queryset().filter(product_id=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RecentlyViewedAddSerializer(serializers.Serializer):
    products = serializers.ListField(
        child=serializers.UUIDField(), max_length=services.MAX_RECENT_BATCH, allow_empty=False
    )


class RecentlyViewedItemSerializer(serializers.Serializer):
    viewed_at = serializers.DateTimeField()
    product = PublicProductCardSerializer()


class RecentlyViewedView(StoreAPIView):
    """Products the signed-in customer looked at, newest first (live products of this store
    only). Guests keep the list in their browser or app and send it here after signing in."""

    def _list(self, request: Request) -> list[dict[str, Any]]:
        items = list(RecentlyViewed.objects.filter(customer=request.user))
        visible = {
            p.pk: p
            for p in visible_products(visible_categories())
            .filter(pk__in=[i.product_id for i in items])
            .prefetch_related(
                Prefetch("media", queryset=ProductMedia.objects.select_related("asset")),
                "variants",
                "bundle_items__variant",
            )
        }
        ctx = {"availability": product_availability(list(visible.values()))}
        return [
            {
                "viewed_at": i.viewed_at,
                "product": PublicProductCardSerializer(visible[i.product_id], context=ctx).data,
            }
            for i in items
            if i.product_id in visible
        ]

    @extend_schema(
        operation_id="account_recently_viewed_list",
        responses={200: RecentlyViewedItemSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        return Response(self._list(request))

    @extend_schema(
        operation_id="account_recently_viewed_create",
        request=RecentlyViewedAddSerializer,
        responses={200: RecentlyViewedItemSerializer(many=True)},
    )
    def post(self, request: Request) -> Response:
        data = RecentlyViewedAddSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        ids = data.validated_data["products"]
        # Unknown, hidden or other stores' products are skipped, not errors.
        found = {p.pk: p for p in visible_products(visible_categories()).filter(pk__in=ids)}
        services.record_views(request.user, [found[i] for i in ids if i in found])
        return Response(self._list(request))

    @extend_schema(operation_id="account_recently_viewed_clear", responses={204: None})
    def delete(self, request: Request) -> Response:
        services.clear_recently_viewed(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SitemapEntrySerializer(serializers.Serializer):
    path = serializers.CharField()
    updated_at = serializers.DateTimeField()


class SitemapSerializer(serializers.Serializer):
    entries = SitemapEntrySerializer(many=True)


class SitemapView(StoreAPIView):
    """Public URLs of the store for sitemap.xml (published pages, visible categories/products)."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    LIMIT = 45_000  # below the sitemap protocol's 50,000 URLs per file

    @extend_schema(responses={200: SitemapSerializer})
    def get(self, request: Request) -> Response:
        cats = visible_categories()
        entries: list[dict[str, Any]] = []
        for page in Page.objects.filter(published_version__isnull=False).select_related(
            "published_version"
        ):
            entries.append(
                {
                    "path": "/" if page.is_home else f"/pages/{page.slug}",
                    "updated_at": page.published_version.published_at or page.updated_at,  # type: ignore[union-attr]
                }
            )
        entries += [{"path": f"/c/{c.slug}", "updated_at": c.updated_at} for c in cats]
        for slug, updated in visible_products(cats).values_list("slug", "updated_at")[: self.LIMIT]:
            entries.append({"path": f"/p/{slug}", "updated_at": updated})
        return Response({"entries": entries[: self.LIMIT]})

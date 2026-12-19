"""Page-builder API: store admin (/api/v1/admin/builder), storefront (/api/v1/store), console."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, parsers, permissions, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.api.base import (
    IsRealmPrincipal,
    PlatformAPIView,
    PlatformViewSet,
    StoreAPIView,
    TenantAdminAPIView,
    TenantAdminModelViewSet,
)
from apps.audit import services as audit
from apps.builder import services
from apps.builder.content import THEME_FIELDS
from apps.builder.images import delete_variants
from apps.builder.models import (
    MediaAsset,
    NewsletterSubscription,
    Page,
    PageVersion,
    SectionTypeState,
    Template,
)
from apps.builder.sections import RESPONSIVE_FIELDS, SECTION_TYPES, STYLE_FIELDS
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination


def _raise(exc: services.BuilderError) -> None:
    # Field-level content errors are returned in the standard "fields" envelope.
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


JSONObject = serializers.JSONField


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
class SectionSchemaSerializer(serializers.Serializer):
    types = serializers.ListField(child=serializers.DictField())
    style_fields = serializers.ListField(child=serializers.DictField())
    responsive_fields = serializers.ListField(child=serializers.DictField())
    theme_fields = serializers.ListField(child=serializers.DictField())


class PageListSerializer(serializers.ModelSerializer):
    published_version_number = serializers.SerializerMethodField()
    published_at = serializers.SerializerMethodField()
    scheduled_for = serializers.SerializerMethodField()

    class Meta:
        model = Page
        fields = [
            "id",
            "slug",
            "title",
            "is_home",
            "seo_title",
            "seo_description",
            "draft_revision",
            "updated_at",
            "published_version_number",
            "published_at",
            "scheduled_for",
            "source_template",
        ]
        read_only_fields = fields

    def get_published_version_number(self, obj: Page) -> int | None:
        return obj.published_version.number if obj.published_version else None

    def get_published_at(self, obj: Page) -> str | None:
        v = obj.published_version
        return v.published_at.isoformat() if v and v.published_at else None

    def get_scheduled_for(self, obj: Page) -> str | None:
        nxt = next((v for v in obj.versions.all() if v.kind == PageVersion.Kind.SCHEDULED), None)
        return nxt.scheduled_for.isoformat() if nxt and nxt.scheduled_for else None


class PageDetailSerializer(PageListSerializer):
    draft_content = JSONObject(read_only=True)

    class Meta(PageListSerializer.Meta):
        fields = [*PageListSerializer.Meta.fields, "draft_content"]
        read_only_fields = fields


class PageCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=150)
    slug = serializers.SlugField(max_length=80, required=False, allow_blank=True)
    is_home = serializers.BooleanField(default=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs.get("is_home") and not attrs.get("slug"):
            raise serializers.ValidationError({"slug": ["Choose an address for the page."]})
        return attrs


class PageMetaSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=150, required=False)
    slug = serializers.SlugField(max_length=80, required=False)
    seo_title = serializers.CharField(max_length=70, required=False, allow_blank=True)
    seo_description = serializers.CharField(max_length=160, required=False, allow_blank=True)


class DraftSerializer(serializers.Serializer):
    content = JSONObject()
    revision = serializers.IntegerField(min_value=1)


class DraftSavedSerializer(serializers.Serializer):
    revision = serializers.IntegerField()
    draft_content = JSONObject()


class PublishSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class ScheduleSerializer(PublishSerializer):
    publish_at = serializers.DateTimeField()


class VersionSerializer(serializers.ModelSerializer):
    is_live = serializers.SerializerMethodField()

    class Meta:
        model = PageVersion
        fields = [
            "id",
            "number",
            "kind",
            "note",
            "created_at",
            "scheduled_for",
            "published_at",
            "is_live",
        ]
        read_only_fields = fields

    def get_is_live(self, obj: PageVersion) -> bool:
        return obj.page.published_version_id == obj.pk


class ThemeSerializer(serializers.Serializer):
    draft = JSONObject()
    published = JSONObject()
    published_at = serializers.DateTimeField(allow_null=True)


class MediaSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = MediaAsset
        fields = [
            "id",
            "url",
            "original_name",
            "content_type",
            "size",
            "width",
            "height",
            "created_at",
        ]
        read_only_fields = fields

    def get_url(self, obj: MediaAsset) -> str:
        return obj.file.url


class UploadSerializer(serializers.Serializer):
    file = serializers.FileField()


class TemplateSummarySerializer(serializers.ModelSerializer):
    page_count = serializers.SerializerMethodField()

    class Meta:
        model = Template
        fields = ["code", "name", "description", "preview_image", "version", "page_count"]
        read_only_fields = fields

    def get_page_count(self, obj: Template) -> int:
        return len(obj.content.get("pages", []))


class TemplateDetailSerializer(TemplateSummarySerializer):
    """Full template (theme + pages) for the live preview before applying."""

    content = serializers.JSONField()

    class Meta(TemplateSummarySerializer.Meta):
        fields = [*TemplateSummarySerializer.Meta.fields, "content"]
        read_only_fields = fields


class ApplyTemplateSerializer(serializers.Serializer):
    code = serializers.SlugField(max_length=60)


class SubscriberSerializer(serializers.ModelSerializer):
    class Meta:
        model = NewsletterSubscription
        fields = ["id", "email", "created_at"]
        read_only_fields = fields


def schema_payload() -> dict[str, Any]:
    disabled = services.disabled_section_types()
    return {
        "types": [t.describe() for t in SECTION_TYPES.values() if t.type not in disabled],
        "style_fields": [f.describe() for f in STYLE_FIELDS],
        "responsive_fields": [f.describe() for f in RESPONSIVE_FIELDS],
        "theme_fields": [f.describe() for f in THEME_FIELDS],
    }


# ---------------------------------------------------------------------------
# Store admin
# ---------------------------------------------------------------------------
class SectionSchemaView(TenantAdminAPIView):
    permission_classes: ClassVar[list] = [IsRealmPrincipal, HasPermission("builder.page.view")]

    @extend_schema(responses={200: SectionSchemaSerializer})
    def get(self, request: Request) -> Response:
        return Response(schema_payload())


class PageViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet):
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "builder.page.view",
        "retrieve": "builder.page.view",
        "versions": "builder.page.view",
        "create": "builder.page.create",
        "duplicate": "builder.page.create",
        "partial_update": "builder.page.edit",
        "save_draft": "builder.page.edit",
        "restore": "builder.page.edit",
        "publish": "builder.page.publish",
        "schedule": "builder.page.publish",
        "unpublish": "builder.page.publish",
        "cancel_schedule": "builder.page.publish",
        "destroy": "builder.page.delete",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return (
            Page.objects.select_related("published_version")
            .prefetch_related("versions")
            .order_by("-is_home", "title")
        )

    def get_serializer_class(self):  # type: ignore[no-untyped-def]
        return PageDetailSerializer if self.action == "retrieve" else PageListSerializer

    def _detail(self, page: Page, code: int = 200) -> Response:
        return Response(PageDetailSerializer(self.get_queryset().get(pk=page.pk)).data, status=code)

    @extend_schema(request=PageCreateSerializer, responses={201: PageDetailSerializer})
    def create(self, request: Request) -> Response:
        data = PageCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            page = services.create_page(
                request.user, title=v["title"], slug=v.get("slug") or "", is_home=v["is_home"]
            )
        except services.BuilderError as exc:
            _raise(exc)
        return self._detail(page, 201)

    @extend_schema(request=PageMetaSerializer, responses={200: PageDetailSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        data = PageMetaSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        try:
            page = services.update_page_meta(request.user, self.get_object(), data.validated_data)
        except services.BuilderError as exc:
            _raise(exc)
        return self._detail(page)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        page = self.get_object()
        if page.is_home:
            raise ApiError("The home page cannot be deleted.", "home_page", 409)
        audit.record(
            "builder.page_deleted", actor=request.user, target=page, changes={"slug": page.slug}
        )
        page.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=DraftSerializer, responses={200: DraftSavedSerializer})
    @action(detail=True, methods=["put"], url_path="draft")
    def save_draft(self, request: Request, pk: str | None = None) -> Response:
        data = DraftSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            page = services.save_draft(
                request.user,
                self.get_object(),
                data.validated_data["content"],
                revision=data.validated_data["revision"],
            )
        except services.BuilderError as exc:
            _raise(exc)
        return Response({"revision": page.draft_revision, "draft_content": page.draft_content})

    @extend_schema(request=PublishSerializer, responses={200: PageDetailSerializer})
    @action(detail=True, methods=["post"])
    def publish(self, request: Request, pk: str | None = None) -> Response:
        data = PublishSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        page = self.get_object()
        try:
            services.publish(request.user, page, note=data.validated_data["note"])
        except services.BuilderError as exc:
            _raise(exc)
        return self._detail(page)

    @extend_schema(request=ScheduleSerializer, responses={201: VersionSerializer})
    @action(detail=True, methods=["post"])
    def schedule(self, request: Request, pk: str | None = None) -> Response:
        data = ScheduleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            version = services.schedule(
                request.user,
                self.get_object(),
                at=data.validated_data["publish_at"],
                note=data.validated_data["note"],
            )
        except services.BuilderError as exc:
            _raise(exc)
        return Response(VersionSerializer(version).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses={200: PageDetailSerializer})
    @action(detail=True, methods=["post"])
    def unpublish(self, request: Request, pk: str | None = None) -> Response:
        page = self.get_object()
        if page.is_home:
            raise ApiError(
                "The home page cannot be unpublished; publish a new version instead.",
                "home_page",
                409,
            )
        services.unpublish(request.user, page)
        return self._detail(page)

    @extend_schema(request=None, responses={201: PageDetailSerializer})
    @action(detail=True, methods=["post"])
    def duplicate(self, request: Request, pk: str | None = None) -> Response:
        return self._detail(services.duplicate(request.user, self.get_object()), 201)

    @extend_schema(responses={200: VersionSerializer(many=True)})
    @action(detail=True, methods=["get"], pagination_class=None)
    def versions(self, request: Request, pk: str | None = None) -> Response:
        page = self.get_object()
        return Response(
            VersionSerializer(page.versions.select_related("page").all(), many=True).data
        )

    def _version(self, page: Page, version_id: str) -> PageVersion:
        return get_object_or_404(PageVersion, pk=version_id, page=page)

    @extend_schema(request=None, responses={200: PageDetailSerializer})
    @action(
        detail=True, methods=["post"], url_path=r"versions/(?P<version_id>[0-9a-f-]{36})/restore"
    )
    def restore(self, request: Request, pk: str | None = None, version_id: str = "") -> Response:
        page = self.get_object()
        try:
            services.restore(request.user, page, self._version(page, version_id))
        except services.BuilderError as exc:
            _raise(exc)
        return self._detail(page)

    @extend_schema(request=None, responses={200: VersionSerializer})
    @action(
        detail=True, methods=["post"], url_path=r"versions/(?P<version_id>[0-9a-f-]{36})/cancel"
    )
    def cancel_schedule(
        self, request: Request, pk: str | None = None, version_id: str = ""
    ) -> Response:
        page = self.get_object()
        try:
            version = services.cancel_schedule(request.user, self._version(page, version_id))
        except services.BuilderError as exc:
            _raise(exc)
        return Response(VersionSerializer(version).data)


class ThemeView(TenantAdminAPIView):
    def get_permissions(self) -> list[permissions.BasePermission]:
        code = "builder.page.view" if self.request.method == "GET" else "builder.theme.edit"
        return [IsRealmPrincipal(), HasPermission(code)()]

    def _payload(self) -> dict[str, Any]:
        theme = services.get_theme()
        return {
            "draft": theme.draft,
            "published": theme.published,
            "published_at": theme.published_at,
        }

    @extend_schema(responses={200: ThemeSerializer})
    def get(self, request: Request) -> Response:
        return Response(self._payload())

    @extend_schema(
        request={"application/json": {"type": "object"}}, responses={200: ThemeSerializer}
    )
    def put(self, request: Request) -> Response:
        try:
            services.save_theme_draft(request.user, request.data)
        except services.BuilderError as exc:
            _raise(exc)
        return Response(self._payload())


class ThemePublishView(TenantAdminAPIView):
    permission_classes: ClassVar[list] = [IsRealmPrincipal, HasPermission("builder.theme.edit")]

    @extend_schema(request=None, responses={200: ThemeSerializer})
    def post(self, request: Request) -> Response:
        theme = services.publish_theme(request.user)
        return Response(
            {"draft": theme.draft, "published": theme.published, "published_at": theme.published_at}
        )


class MediaViewSet(mixins.ListModelMixin, mixins.DestroyModelMixin, TenantAdminModelViewSet):
    serializer_class = MediaSerializer
    pagination_class = SmallPagePagination
    parser_classes = [parsers.MultiPartParser, parsers.JSONParser]
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "builder.media.view",
        "create": "builder.media.create",
        "destroy": "builder.media.delete",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return MediaAsset.objects.all()

    @extend_schema(
        request={"multipart/form-data": UploadSerializer}, responses={201: MediaSerializer}
    )
    def create(self, request: Request) -> Response:
        data = UploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            asset = services.upload_image(request.user, data.validated_data["file"])
        except services.BuilderError as exc:
            _raise(exc)
        return Response(MediaSerializer(asset).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance: MediaAsset) -> None:
        from django.db.models import ProtectedError

        try:
            with transaction.atomic():
                instance.delete()
        except ProtectedError as exc:
            raise ApiError(
                "Products use this image. Remove it from them first.", "in_use", 409
            ) from exc
        audit.record("builder.media_deleted", actor=self.request.user, target=instance)
        delete_variants(instance)
        instance.file.delete(save=False)


class StoreTemplateViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet
):
    serializer_class = TemplateSummarySerializer
    pagination_class = None
    lookup_field = "code"
    lookup_value_regex = "[-a-zA-Z0-9_]+"
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "builder.page.view",
        "retrieve": "builder.page.view",
        "apply": "builder.page.edit",
    }

    def get_serializer_class(self):  # type: ignore[no-untyped-def]
        return TemplateDetailSerializer if self.action == "retrieve" else TemplateSummarySerializer

    def get_queryset(self):  # type: ignore[no-untyped-def]
        """Published templates; the built-in library first (in its order), then the rest by name."""
        from django.db.models import Case, IntegerField, Value, When

        from apps.builder.library import SPECS

        order = Case(
            *[When(code=spec["code"], then=Value(i)) for i, spec in enumerate(SPECS)],
            default=Value(len(SPECS)),
            output_field=IntegerField(),
        )
        return Template.objects.filter(is_published=True).order_by(order, "name")

    @extend_schema(request=ApplyTemplateSerializer, responses={200: PageListSerializer(many=True)})
    @action(detail=False, methods=["post"])
    def apply(self, request: Request) -> Response:
        if not HasPermission("builder.theme.edit")().has_permission(request, self):
            raise ApiError("Applying a template also changes the theme.", "permission_denied", 403)
        data = ApplyTemplateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        template = get_object_or_404(self.get_queryset(), code=data.validated_data["code"])
        try:
            pages = services.apply_template(request.user, request._request.tenant, template)  # type: ignore[attr-defined]
        except services.BuilderError as exc:
            _raise(exc)
        return Response(PageListSerializer(pages, many=True).data)


class SubscriberViewSet(mixins.ListModelMixin, TenantAdminModelViewSet):
    serializer_class = SubscriberSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {"list": "marketing.subscriber.view"}

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return NewsletterSubscription.objects.order_by("-created_at")


# ---------------------------------------------------------------------------
# Storefront (public)
# ---------------------------------------------------------------------------
class PublicPageSerializer(serializers.Serializer):
    slug = serializers.CharField()
    title = serializers.CharField()
    seo_title = serializers.CharField()
    seo_description = serializers.CharField()
    content = JSONObject()
    theme = JSONObject()
    version = serializers.IntegerField()


class PublicPageView(StoreAPIView):
    """Published page content + published theme. Drafts are never exposed."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(responses={200: PublicPageSerializer})
    def get(self, request: Request, slug: str) -> Response:
        qs = Page.objects.select_related("published_version").filter(
            published_version__isnull=False
        )
        page = (
            qs.filter(is_home=True).first()
            if slug == "home"
            else qs.filter(slug=slug, is_home=False).first()
        )
        if page is None:
            raise ApiError("Page not found.", "not_found", 404)
        theme = services.get_theme()
        response = Response(
            {
                "slug": page.slug,
                "title": page.title,
                "seo_title": page.seo_title or page.title,
                "seo_description": page.seo_description,
                "content": page.published_version.content,  # type: ignore[union-attr]
                "theme": theme.published,
                "version": page.published_version.number,  # type: ignore[union-attr]
            }
        )
        response["Cache-Control"] = "public, max-age=30"
        response["Vary"] = "Host"
        return response


class NewsletterSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class NewsletterView(StoreAPIView):
    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "auth_register"

    @extend_schema(request=NewsletterSerializer, responses={202: None})
    def post(self, request: Request) -> Response:
        data = NewsletterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.subscribe(data.validated_data["email"])
        from apps.campaigns.services import on_newsletter

        on_newsletter(data.validated_data["email"], request._request)  # Phase 14 consent ledger
        return Response(status=status.HTTP_202_ACCEPTED)


# ---------------------------------------------------------------------------
# Console (platform)
# ---------------------------------------------------------------------------
class TemplateSerializer(serializers.ModelSerializer):
    content = JSONObject()

    class Meta:
        model = Template
        fields = [
            "id",
            "code",
            "name",
            "description",
            "preview_image",
            "version",
            "is_published",
            "published_at",
            "content",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "version",
            "is_published",
            "published_at",
            "created_at",
            "updated_at",
        ]

    def validate_content(self, value: Any) -> dict[str, Any]:
        try:
            return services.validate_template_content(value)
        except services.BuilderError as exc:
            raise serializers.ValidationError(
                [f"{k}: {v}" for k, v in exc.fields.items()] or [exc.detail]
            ) from exc

    def validate_preview_image(self, value: str) -> str:
        from apps.builder.schema import FieldError, clean_url

        try:
            url = clean_url(value, "preview_image")
        except FieldError as exc:
            raise serializers.ValidationError(exc.message) from exc
        if url.startswith("http://"):
            raise serializers.ValidationError("Use https or a path starting with /.")
        return url


class PlatformTemplateViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    PlatformViewSet,
):
    serializer_class = TemplateSerializer
    pagination_class = None
    queryset = Template.objects.all()
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "platform.template.view",
        "retrieve": "platform.template.view",
        "create": "platform.template.create",
        "update": "platform.template.edit",
        "partial_update": "platform.template.edit",
        "destroy": "platform.template.delete",
        "publish": "platform.template.publish",
        "unpublish": "platform.template.publish",
        "starter": "platform.template.create",
    }

    def perform_create(self, serializer: Any) -> None:
        obj = serializer.save()
        audit.record("platform.template_created", actor=self.request.user, target=obj)

    def perform_update(self, serializer: Any) -> None:
        changed = "content" in serializer.validated_data
        obj = serializer.save()
        if changed:
            # Bump the version; stores that applied an older version are never changed.
            obj.version += 1
            obj.save(update_fields=["version", "updated_at"])
        audit.record(
            "platform.template_updated",
            actor=self.request.user,
            target=obj,
            changes={"version": obj.version},
        )

    def perform_destroy(self, instance: Template) -> None:
        audit.record("platform.template_deleted", actor=self.request.user, target=instance)
        instance.delete()

    @extend_schema(request=None, responses={200: TemplateSerializer})
    @action(detail=True, methods=["post"])
    def publish(self, request: Request, pk: str | None = None) -> Response:
        from django.utils import timezone

        obj = self.get_object()
        obj.is_published, obj.published_at = True, obj.published_at or timezone.now()
        obj.save(update_fields=["is_published", "published_at", "updated_at"])
        audit.record("platform.template_published", actor=request.user, target=obj)
        return Response(TemplateSerializer(obj).data)

    @extend_schema(request=None, responses={200: TemplateSerializer})
    @action(detail=True, methods=["post"])
    def unpublish(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        obj.is_published = False
        obj.save(update_fields=["is_published", "updated_at"])
        audit.record("platform.template_unpublished", actor=request.user, target=obj)
        return Response(TemplateSerializer(obj).data)

    @extend_schema(responses={200: {"type": "object", "additionalProperties": True}})
    @action(detail=False, methods=["get"])
    def starter(self, request: Request) -> Response:
        """A complete example template content to start from."""
        from apps.builder.starter import starter_template_content

        return Response(starter_template_content())


class SectionTypeStateSerializer(serializers.Serializer):
    type = serializers.CharField()
    label = serializers.CharField()
    category = serializers.CharField()
    version = serializers.IntegerField()
    is_enabled = serializers.BooleanField()


class SectionTypeToggleSerializer(serializers.Serializer):
    is_enabled = serializers.BooleanField()


class PlatformSectionTypesView(PlatformAPIView):
    permission_classes: ClassVar[list] = [
        IsRealmPrincipal,
        HasPermission("platform.section.manage_settings"),
    ]

    @extend_schema(responses={200: SectionTypeStateSerializer(many=True)})
    def get(self, request: Request) -> Response:
        disabled = services.disabled_section_types()
        return Response(
            [
                {
                    "type": t.type,
                    "label": t.label,
                    "category": t.category,
                    "version": t.version,
                    "is_enabled": t.type not in disabled,
                }
                for t in SECTION_TYPES.values()
            ]
        )


class PlatformSectionTypeToggleView(PlatformAPIView):
    permission_classes: ClassVar[list] = [
        IsRealmPrincipal,
        HasPermission("platform.section.manage_settings"),
    ]

    @extend_schema(request=SectionTypeToggleSerializer, responses={200: SectionTypeStateSerializer})
    def patch(self, request: Request, type_: str) -> Response:
        stype = SECTION_TYPES.get(type_)
        if stype is None:
            raise ApiError("Unknown section type.", "not_found", 404)
        data = SectionTypeToggleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        SectionTypeState.objects.update_or_create(
            type=type_, defaults={"is_enabled": data.validated_data["is_enabled"]}
        )
        audit.record(
            "platform.section_type_toggled",
            actor=request.user,
            target_type="builder.section_type",
            target_id=type_,
            changes=data.validated_data,
        )
        return Response(
            {
                "type": stype.type,
                "label": stype.label,
                "category": stype.category,
                "version": stype.version,
                "is_enabled": data.validated_data["is_enabled"],
            }
        )

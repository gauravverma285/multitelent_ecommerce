"""Phase 16: smaller WebP copies of uploaded images, served with srcset."""

from __future__ import annotations

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from PIL import Image

from apps.builder.images import variant_name
from apps.builder.models import MediaAsset
from core.tenant_context import tenant_context

from .conftest import host
from .test_phase4_builder import owner
from .test_phase5_catalog import call, make_product

pytestmark = pytest.mark.django_db


def _jpeg(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (30, 120, 200)).save(buf, "JPEG")
    return buf.getvalue()


def _upload(client, token, data: bytes, captured, slug="alpha", name="photo.jpg"):
    with captured(execute=True):
        r = call(
            client,
            "post",
            "/media",
            token,
            {"file": SimpleUploadedFile(name, data, content_type="image/jpeg")},
            slug=slug,
            fmt="multipart",
        )
    assert r.status_code == 201, r.json()
    return r.json()


def test_upload_builds_smaller_webp_copies(client, tenant_a, django_capture_on_commit_callbacks):
    token = owner(client)
    body = _upload(client, token, _jpeg(1600, 1000), django_capture_on_commit_callbacks)
    with tenant_context(tenant_a.tenant):
        asset = MediaAsset.objects.get(pk=body["id"])
        assert asset.variant_widths == [320, 640, 1280]
        storage = asset.file.storage
        for w in asset.variant_widths:
            with storage.open(variant_name(asset.file.name, w)) as fh, Image.open(fh) as img:
                assert img.format == "WEBP"
                assert img.size == (w, round(1000 * w / 1600))
            # Stored next to the original, inside this store's folder.
            assert variant_name(asset.file.name, w).startswith(f"tenants/{tenant_a.tenant.pk}/")


def test_small_images_are_never_upscaled(client, tenant_a, django_capture_on_commit_callbacks):
    token = owner(client)
    body = _upload(client, token, _jpeg(500, 400), django_capture_on_commit_callbacks)
    with tenant_context(tenant_a.tenant):
        assert MediaAsset.objects.get(pk=body["id"]).variant_widths == [320]
    tiny = _upload(client, token, _jpeg(200, 100), django_capture_on_commit_callbacks)
    with tenant_context(tenant_a.tenant):
        assert MediaAsset.objects.get(pk=tiny["id"]).variant_widths == []
    # "Built, nothing needed" is remembered: the backfill does not redo it.
    out = io.StringIO()
    call_command("build_image_variants", "--store", "alpha", stdout=out)
    assert "Built 0, already done 2" in out.getvalue()


def test_public_product_api_offers_srcset(client, tenant_a, django_capture_on_commit_callbacks):
    token = owner(client)
    img = _upload(client, token, _jpeg(1000, 1000), django_capture_on_commit_callbacks)
    make_product(client, token, name="Lamp", status="active", media=[{"asset": img["id"]}])
    card = client.get("/api/v1/store/catalog/products", HTTP_HOST=host("alpha")).json()
    srcset = card["results"][0]["image_srcset"]
    assert "320w" in srcset and "640w" in srcset and "1000w" in srcset and "1280w" not in srcset
    assert card["results"][0]["image_url"] in srcset
    detail = client.get("/api/v1/store/catalog/products/lamp", HTTP_HOST=host("alpha")).json()
    assert detail["media"][0]["srcset"] == srcset


def test_deleting_an_image_removes_its_copies(client, tenant_a, django_capture_on_commit_callbacks):
    token = owner(client)
    body = _upload(client, token, _jpeg(800, 600), django_capture_on_commit_callbacks)
    with tenant_context(tenant_a.tenant):
        asset = MediaAsset.objects.get(pk=body["id"])
        names = [variant_name(asset.file.name, w) for w in asset.variant_widths]
        storage = asset.file.storage
    assert names and all(storage.exists(n) for n in names)
    assert call(client, "delete", f"/media/{body['id']}", token).status_code == 204
    assert not any(storage.exists(n) for n in names)


def test_backfill_command_is_idempotent(
    client, tenant_a, tenant_b, django_capture_on_commit_callbacks
):
    token = owner(client)
    body = _upload(client, token, _jpeg(900, 900), django_capture_on_commit_callbacks)
    with tenant_context(tenant_a.tenant):
        MediaAsset.objects.filter(pk=body["id"]).update(variant_widths=None)  # an old upload
    out = io.StringIO()
    call_command("build_image_variants", stdout=out)
    assert "Built 1, already done 0" in out.getvalue()
    with tenant_context(tenant_a.tenant):
        assert MediaAsset.objects.get(pk=body["id"]).variant_widths == [320, 640]
    out = io.StringIO()
    call_command("build_image_variants", "--store", "alpha", stdout=out)
    assert "Built 0, already done 1" in out.getvalue()

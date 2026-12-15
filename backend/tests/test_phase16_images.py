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


def _png_claiming(w: int, h: int) -> bytes:
    """A tiny PNG whose header claims ``w`` x ``h`` pixels (a decompression bomb's signature)."""
    import struct
    import zlib

    buf = io.BytesIO()
    Image.new("L", (1, 1)).save(buf, "PNG")
    data = bytearray(buf.getvalue())
    ihdr = 8  # after the signature: length(4) type(4) data(13) crc(4)
    data[ihdr + 8 : ihdr + 16] = struct.pack(">II", w, h)
    crc = zlib.crc32(bytes(data[ihdr + 4 : ihdr + 21]))
    data[ihdr + 21 : ihdr + 25] = struct.pack(">I", crc)
    return bytes(data)


@pytest.mark.parametrize("size", [(7000, 10), (20000, 20000)])
def test_oversized_and_bomb_images_are_refused(client, tenant_a, size) -> None:
    token = owner(client)
    r = call(
        client,
        "post",
        "/media",
        token,
        {"file": SimpleUploadedFile("bomb.png", _png_claiming(*size), content_type="image/png")},
        fmt="multipart",
    )
    # Refused cleanly (DRF's ImageField or the upload service), never a server error.
    assert r.status_code == 400, r.content
    assert "file" in r.json()["fields"]
    with tenant_context(tenant_a.tenant):
        assert not MediaAsset.objects.exists()


def test_upload_service_refuses_a_bomb_on_its_own(tenant_a) -> None:
    from apps.builder.services import BuilderError, upload_image

    with tenant_context(tenant_a.tenant):
        bomb = SimpleUploadedFile("bomb.png", _png_claiming(20000, 20000), content_type="image/png")
        with pytest.raises(BuilderError) as exc:
            upload_image(tenant_a.owner, bomb)
        assert exc.value.code == "too_large"

"""Smaller copies of uploaded images (Phase 16).

For each uploaded image, WebP copies are made at the widths in ``VARIANT_WIDTHS`` that are smaller
than the original (images are never upscaled). They are stored next to the original as
``<name>_w<width>.webp`` and the asset records which widths exist, so clients can choose a size
with ``srcset``. Animated GIFs keep only the original, since resizing would drop the animation.
"""

from __future__ import annotations

import io
import posixpath
from typing import TYPE_CHECKING

from django.core.files.base import ContentFile
from PIL import Image

if TYPE_CHECKING:
    from apps.builder.models import MediaAsset

VARIANT_WIDTHS: tuple[int, ...] = (320, 640, 1280)
WEBP_QUALITY = 80


def variant_name(original: str, width: int) -> str:
    base, _ext = posixpath.splitext(original)
    return f"{base}_w{width}.webp"


def build_variants(asset: MediaAsset, *, force: bool = False) -> list[int]:
    """Create the missing variants of ``asset`` and record them. Returns the widths it has."""
    if asset.variant_widths is not None and not force:
        return list(asset.variant_widths)
    storage = asset.file.storage
    with asset.file.open("rb") as fh, Image.open(fh) as img:
        if getattr(img, "is_animated", False):
            widths: list[int] = []
        else:
            img.load()
            source = img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB")
            widths = []
            for width in VARIANT_WIDTHS:
                if width >= source.width:
                    break
                height = max(1, round(source.height * width / source.width))
                out = io.BytesIO()
                source.resize((width, height), Image.LANCZOS).save(
                    out, "WEBP", quality=WEBP_QUALITY, method=4
                )
                name = variant_name(asset.file.name, width)
                if storage.exists(name):
                    storage.delete(name)
                storage.save(name, ContentFile(out.getvalue()))
                widths.append(width)
    asset.variant_widths = widths
    type(asset).objects.filter(pk=asset.pk).update(variant_widths=widths)
    return widths


def delete_variants(asset: MediaAsset) -> None:
    storage = asset.file.storage
    for width in asset.variant_widths or []:
        name = variant_name(asset.file.name, width)
        if storage.exists(name):
            storage.delete(name)


def srcset(asset: MediaAsset | None) -> str:
    """``url 320w, url 640w, original <width>w``; empty when there are no variants yet."""
    if asset is None or not asset.variant_widths or not asset.file:
        return ""
    storage = asset.file.storage
    parts = [f"{storage.url(variant_name(asset.file.name, w))} {w}w" for w in asset.variant_widths]
    parts.append(f"{asset.file.url} {asset.width}w")
    return ", ".join(parts)

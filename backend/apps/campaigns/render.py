"""Campaign email blocks: validation and rendering to email-safe HTML plus a plain-text part.

The same ``render`` drives the editor's preview, the test send and the real send, so what staff
see is what is sent. Every piece of text is HTML-escaped first; the text block's only markup
(``**bold**``, ``*italic*`` and ``[label](https://link)``) is applied to the escaped text, so no
markup from staff can reach the email except those three.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

MAX_BLOCKS = 30
MAX_PRODUCTS = 8
BLOCK_TYPES = ("heading", "text", "image", "button", "products", "coupon")

_LINK = re.compile(r"\[([^\]\n]{1,200})\]\(([^)\s]{1,2000})\)")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_ITALIC = re.compile(r"(?<!\*)\*(?=\S)([^*\n]+?)(?<=\S)\*(?!\*)")


class BlockError(Exception):
    def __init__(self, fields: dict[str, str]) -> None:
        super().__init__("Check the highlighted blocks.")
        self.fields = fields


def clean_url(raw: Any) -> str | None:
    """An http(s) address, or a path on the store ("/p/mug"). Anything else is refused."""
    text = str(raw or "").strip()
    if not text or len(text) > 2000 or any(c in text for c in "\"'<> \t\r\n"):
        return None
    if text.startswith("/") and not text.startswith("//"):
        return text
    parts = urlsplit(text)
    if parts.scheme in ("http", "https") and parts.netloc:
        return text
    return None


def _text(raw: Any, field_: str, errors: dict[str, str], low: int, high: int) -> str:
    text = str(raw or "").strip() if isinstance(raw, str | int | float) else ""
    if not low <= len(text) <= high:
        errors[field_] = (
            f"Use {low} to {high} characters." if low else f"At most {high} characters."
        )
    return text


def clean_blocks(raw: Any) -> list[dict[str, Any]]:
    """Validate blocks; raises BlockError with fields keyed ``blocks.N.field``."""
    from apps.builder.models import MediaAsset
    from apps.catalog.models import Product
    from apps.promotions.models import Coupon

    if not isinstance(raw, list):
        raise BlockError({"blocks": "Blocks must be a list."})
    if len(raw) > MAX_BLOCKS:
        raise BlockError({"blocks": f"At most {MAX_BLOCKS} blocks."})
    out: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    for i, block in enumerate(raw):
        key = f"blocks.{i}"
        kind = block.get("type") if isinstance(block, dict) else None
        if kind not in BLOCK_TYPES:
            errors[key] = "Choose a block type."
            continue
        e: dict[str, str] = {}
        b: dict[str, Any] = {"type": kind}
        if kind == "heading":
            b["text"] = _text(block.get("text"), "text", e, 1, 200)
        elif kind == "text":
            b["text"] = _text(block.get("text"), "text", e, 1, 5000)
            for _label, url in _LINK.findall(b["text"]):
                if clean_url(html.unescape(url)) is None:
                    e["text"] = "Links must start with https:// or / (a page of the store)."
        elif kind == "image":
            media = str(block.get("media_id") or "")
            try:
                ok = MediaAsset.objects.filter(pk=media, content_type__startswith="image/").exists()
            except Exception:
                ok = False
            if not ok:
                e["media_id"] = "Choose an image from the media library."
            b["media_id"] = media
            b["alt"] = _text(block.get("alt"), "alt", e, 0, 200)
            link = block.get("link") or ""
            b["link"] = clean_url(link) or ""
            if link and not b["link"]:
                e["link"] = "Use an address starting with https:// or /."
        elif kind == "button":
            b["label"] = _text(block.get("label"), "label", e, 1, 60)
            b["url"] = clean_url(block.get("url")) or ""
            if not b["url"]:
                e["url"] = "Use an address starting with https:// or /."
        elif kind == "products":
            ids = [str(x) for x in (block.get("product_ids") or []) if isinstance(x, str)]
            if not 1 <= len(ids) <= MAX_PRODUCTS:
                e["product_ids"] = f"Choose 1 to {MAX_PRODUCTS} products."
            else:
                try:
                    found = Product.objects.filter(pk__in=ids, status=Product.Status.ACTIVE).count()
                except Exception:
                    found = -1
                if found != len(set(ids)):
                    e["product_ids"] = "Choose products that are on sale."
            b["product_ids"] = list(dict.fromkeys(ids))
        elif kind == "coupon":
            code = str(block.get("code") or "").strip().upper()
            if not code or not Coupon.objects.filter(code=code, is_active=True).exists():
                e["code"] = "Enter the code of an active coupon."
            b["code"] = code
            b["text"] = _text(block.get("text"), "text", e, 0, 200)
        for k, v in e.items():
            errors[f"{key}.{k}"] = v
        out.append(b)
    if errors:
        raise BlockError(errors)
    return out


# --- rendering -------------------------------------------------------------------------------


@dataclass
class Context:
    store: str
    base: str  # "https://shop.example" (empty when the store has no verified domain)
    address: str  # the registered postal address
    #: Turns a destination into the link put in the email (the signed click redirect when sending).
    link: Callable[[str], str] = lambda url: url
    unsubscribe_url: str = ""
    open_pixel_url: str = ""
    preview: bool = False
    _cache: dict[str, Any] = field(default_factory=dict)

    def absolute(self, url: str) -> str:
        return f"{self.base}{url}" if url.startswith("/") else url

    def href(self, url: str) -> str:
        return self.link(self.absolute(url))


def _attr(value: str) -> str:
    return html.escape(value, quote=True)


def _inline(text: str, ctx: Context) -> tuple[str, str]:
    """Text block markup to (html, plain text)."""
    plain = text
    escaped = html.escape(text, quote=True)

    def link_html(m: re.Match[str]) -> str:
        url = clean_url(html.unescape(m.group(2)))
        label = m.group(1)
        if url is None:
            return label
        return f'<a href="{_attr(ctx.href(url))}" style="color:#1d4ed8">{label}</a>'

    def link_text(m: re.Match[str]) -> str:
        url = clean_url(m.group(2))
        return f"{m.group(1)} ({ctx.href(url)})" if url else m.group(1)

    out = _LINK.sub(link_html, escaped)
    out = _BOLD.sub(r"<strong>\1</strong>", out)
    out = _ITALIC.sub(r"<em>\1</em>", out)
    plain = _LINK.sub(link_text, plain)
    plain = _BOLD.sub(r"\1", plain)
    plain = _ITALIC.sub(r"\1", plain)
    return out, plain


def _media_url(media_id: str, ctx: Context) -> str:
    from apps.builder.models import MediaAsset

    key = f"m:{media_id}"
    if key not in ctx._cache:
        asset = MediaAsset.objects.filter(pk=media_id).first()
        try:
            ctx._cache[key] = asset.file.url if asset is not None else ""
        except ValueError:
            ctx._cache[key] = ""
    url = ctx._cache[key]
    return ctx.absolute(url) if url else ""


def _products(ids: list[str], ctx: Context) -> list[dict[str, Any]]:
    key = "p:" + ",".join(ids)
    if key not in ctx._cache:
        ctx._cache[key] = _load_products(ids)
    return [{**p, "image": ctx.absolute(p["image"]) if p["image"] else ""} for p in ctx._cache[key]]


def _load_products(ids: list[str]) -> list[dict[str, Any]]:
    from apps.catalog.models import Product

    rows = {
        str(p.pk): p
        for p in Product.objects.filter(pk__in=ids, status=Product.Status.ACTIVE).prefetch_related(
            "media__asset"
        )
    }
    out = []
    for pid in ids:
        p = rows.get(pid)
        if p is None:
            continue  # taken off sale since: left out
        first = next((m for m in p.media.all() if m.variant_id is None), None)
        image = ""
        if first is not None:
            try:
                image = first.asset.file.url
            except ValueError:
                image = ""
        price = p.price_min if p.price_min is not None else Decimal("0")
        out.append(
            {
                "name": p.name,
                "url": f"/p/{p.slug}",
                "image": image,
                "price": f"₹{price:,.2f}",
            }
        )
    return out


BUTTON = (
    "display:inline-block;background:#111827;color:#ffffff;text-decoration:none;"
    "padding:12px 22px;border-radius:6px;font-weight:600"
)


def render(
    subject: str, preheader: str, blocks: list[dict[str, Any]], ctx: Context
) -> tuple[str, str]:
    """Return (html, text) for one email."""
    parts: list[str] = []
    text: list[str] = []
    for b in blocks:
        kind = b.get("type")
        if kind == "heading":
            parts.append(
                f'<h2 style="margin:24px 0 8px;font-size:22px;line-height:1.3;color:#111827">'
                f"{html.escape(b['text'])}</h2>"
            )
            text.append(b["text"].upper())
        elif kind == "text":
            paras_html, paras_text = [], []
            for para in re.split(r"\n\s*\n", b["text"]):
                h, t = _inline(para.strip(), ctx)
                paras_html.append(
                    '<p style="margin:0 0 14px;font-size:16px;line-height:1.6;color:#374151">'
                    + h.replace("\n", "<br>")
                    + "</p>"
                )
                paras_text.append(t)
            parts.append("".join(paras_html))
            text.append("\n\n".join(paras_text))
        elif kind == "image":
            src = _media_url(b["media_id"], ctx)
            if not src:
                continue
            img = (
                f'<img src="{_attr(src)}" alt="{_attr(b.get("alt", ""))}" width="560" '
                'style="display:block;width:100%;max-width:560px;height:auto;border:0;'
                'margin:12px 0">'
            )
            if b.get("link"):
                img = f'<a href="{_attr(ctx.href(b["link"]))}">{img}</a>'
                text.append(f"{b.get('alt') or 'Image'}: {ctx.href(b['link'])}")
            parts.append(img)
        elif kind == "button":
            href = ctx.href(b["url"])
            parts.append(
                f'<p style="margin:20px 0"><a href="{_attr(href)}" style="{BUTTON}">'
                f"{html.escape(b['label'])}</a></p>"
            )
            text.append(f"{b['label']}: {href}")
        elif kind == "products":
            cells, lines = [], []
            for p in _products(b["product_ids"], ctx):
                href = ctx.href(p["url"])
                img = (
                    f'<img src="{_attr(p["image"])}" alt="" width="260" style="display:block;'
                    'width:100%;max-width:260px;height:auto;border:0;border-radius:6px">'
                    if p["image"]
                    else ""
                )
                cells.append(
                    '<td width="50%" valign="top" style="padding:8px">'
                    f'<a href="{_attr(href)}" style="text-decoration:none;color:#111827">{img}'
                    f'<span style="display:block;margin-top:8px;font-size:15px;font-weight:600">'
                    f"{html.escape(p['name'])}</span>"
                    f'<span style="display:block;font-size:14px;color:#374151">'
                    f"{html.escape(p['price'])}</span></a></td>"
                )
                lines.append(f"{p['name']} - {p['price']}: {href}")
            rows = "".join(
                "<tr>" + "".join(cells[i : i + 2]) + "</tr>" for i in range(0, len(cells), 2)
            )
            if rows:
                parts.append(
                    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                    f'style="margin:12px 0">{rows}</table>'
                )
                text.append("\n".join(lines))
        elif kind == "coupon":
            note = html.escape(b.get("text") or "Use this code at checkout:")
            parts.append(
                '<div style="margin:20px 0;padding:16px;border:2px dashed #9ca3af;'
                'border-radius:8px;text-align:center">'
                f'<p style="margin:0 0 6px;font-size:14px;color:#374151">{note}</p>'
                '<p style="margin:0;font-size:22px;font-weight:700;letter-spacing:2px;'
                f'color:#111827;font-family:monospace">{html.escape(b["code"])}</p></div>'
            )
            text.append(f"{b.get('text') or 'Use this code at checkout:'} {b['code']}")

    store = html.escape(ctx.store)
    address_html = html.escape(ctx.address).replace("\n", "<br>")
    unsub = ctx.unsubscribe_url
    footer_html = (
        f'<p style="margin:0 0 6px">{store}<br>{address_html}</p>'
        '<p style="margin:0">You are getting this email because you agreed to receive offers '
        f"from {store}. "
        + (
            f'<a href="{_attr(unsub)}" style="color:#6b7280">Unsubscribe</a>'
            if unsub
            else "Unsubscribe (the link is added when the email is sent)"
        )
        + "</p>"
    )
    pixel = (
        f'<img src="{_attr(ctx.open_pixel_url)}" width="1" height="1" alt="" '
        'style="display:block;border:0;width:1px;height:1px">'
        if ctx.open_pixel_url
        else ""
    )
    pre = (
        '<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent">'
        f"{html.escape(preheader)}</div>"
        if preheader
        else ""
    )
    home = ctx.href("/") if ctx.base else ""
    title = (
        f'<a href="{_attr(home)}" style="color:#111827;text-decoration:none">{store}</a>'
        if home
        else store
    )
    body_html = (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(subject)}</title></head>"
        '<body style="margin:0;padding:0;background:#f3f4f6">'
        f"{pre}"
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="background:#f3f4f6"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" width="600" cellpadding="0" cellspacing="0" '
        'style="width:100%;max-width:600px;background:#ffffff;border-radius:8px">'
        '<tr><td style="padding:24px 24px 0;font-family:Arial,Helvetica,sans-serif;'
        f'font-size:18px;font-weight:700">{title}</td></tr>'
        '<tr><td style="padding:0 24px 24px;font-family:Arial,Helvetica,sans-serif">'
        + "".join(parts)
        + "</td></tr>"
        '<tr><td style="padding:16px 24px 24px;font-family:Arial,Helvetica,sans-serif;'
        f'font-size:12px;line-height:1.5;color:#6b7280;border-top:1px solid #e5e7eb">{footer_html}'
        f"{pixel}</td></tr></table></td></tr></table></body></html>"
    )
    footer_text = (
        f"{ctx.store}\n{ctx.address}\n\nYou are getting this email because you agreed to receive "
        f"offers from {ctx.store}. Unsubscribe: {unsub or '(added when sent)'}"
    )
    body_text = "\n\n".join([*(t for t in text if t), "--", footer_text])
    return body_html, body_text

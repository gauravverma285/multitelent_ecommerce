"""Phase 4: page builder — validation, pages, publishing, versions, theme, media, templates."""

from __future__ import annotations

import io
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from apps.builder import schema as S
from apps.builder.content import ContentError, clean_page_content, new_section
from apps.builder.models import MediaAsset, Page, PageVersion
from apps.builder.sections import SECTION_TYPES, SectionType
from apps.builder.services import publish_due
from apps.builder.starter import starter_template_content
from core.tenant_context import tenant_context

from .conftest import CONSOLE, PASSWORD, bearer, host, login
from .test_phase3_rbac import make_staff, token_for

pytestmark = pytest.mark.django_db
A = "/api/v1/admin/builder"
P = "/api/v1/platform"


def owner(client, slug="alpha") -> str:
    return login(
        client, prefix="/api/v1/admin", host_name=host(slug), email=f"owner@{slug}.test"
    ).json()["access_token"]


def call(client, method, path, token, data=None, slug="alpha", fmt="json"):
    kwargs = {"format": fmt} if method != "get" and fmt else {}
    return getattr(client, method)(
        f"{A}{path}",
        data if data is not None else {},
        HTTP_HOST=host(slug),
        **kwargs,
        **bearer(token),
    )


def public(client, slug_page, slug="alpha"):
    return client.get(f"/api/v1/store/pages/{slug_page}", HTTP_HOST=host(slug))


# ---------------------------------------------------------------------------
# Field validation (security-relevant)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value",
    [
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>",
        "//evil.com/x",
        "vbscript:x",
        "ftp://x.com/a",
        "http://",
        "/path with space",
    ],
)
def test_urls_reject_unsafe_schemes(value) -> None:
    with pytest.raises(S.FieldError):
        S.clean_url(value, "u")


@pytest.mark.parametrize(
    "value", ["/", "/collections/new?sort=price", "https://example.com/a", "http://example.com"]
)
def test_urls_accept_safe_values(value) -> None:
    assert S.clean_url(value, "u") == value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube:dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ", "youtube:dQw4w9WgXcQ"),
        ("https://www.youtube.com/embed/dQw4w9WgXcQ", "youtube:dQw4w9WgXcQ"),
        ("https://vimeo.com/123456789", "vimeo:123456789"),
        ("https://cdn.example.com/clip.mp4", "mp4:https://cdn.example.com/clip.mp4"),
    ],
)
def test_video_links_are_normalised(value, expected) -> None:
    assert S.Video("v", "V").clean(value, "v") == expected


@pytest.mark.parametrize(
    "value",
    [
        "https://evil.com/watch?v=dQw4w9WgXcQ",
        "http://x.com/a.mp4",
        "https://youtube.com/watch?v=bad",
    ],
)
def test_video_rejects_other_sources(value) -> None:
    with pytest.raises(S.FieldError):
        S.Video("v", "V").clean(value, "v")


@pytest.mark.parametrize(
    "value",
    [
        "https://youtu.be/dQw4w9WgXcQ",
        "https://vimeo.com/123456789",
        "https://cdn.example.com/clip.mp4",
    ],
)
def test_video_clean_is_idempotent(value) -> None:
    """Saved content is re-validated on publish, so the stored form must validate."""
    field = S.Video("v", "V")
    once = field.clean(value, "v")
    assert field.clean(once, "v") == once


@pytest.mark.parametrize(
    "value",
    [
        "youtube:bad",
        "vimeo:abc",
        "mp4:http://x.com/a.mp4",
        "mp4:javascript:x",
        "mp4:https://x.com/a.mov",
    ],
)
def test_video_rejects_malformed_stored_values(value) -> None:
    with pytest.raises(S.FieldError):
        S.Video("v", "V").clean(value, "v")


def test_every_section_type_cleans_idempotently() -> None:
    content = {"sections": [new_section(t) for t in SECTION_TYPES]}
    once = clean_page_content(content)
    assert clean_page_content(once) == once


def test_text_and_color_and_images() -> None:
    assert S.Text("t", "T").clean("  a\nb ", "t") == "a b"
    assert S.Text("t", "T", multiline=True).clean("a\r\nb", "t") == "a\nb"
    with pytest.raises(S.FieldError):
        S.Text("t", "T").clean("bad\x00char", "t")
    with pytest.raises(S.FieldError):
        S.Text("t", "T", max_length=3).clean("abcd", "t")
    assert S.Color("c", "C").clean("#ABCDEF", "c") == "#abcdef"
    with pytest.raises(S.FieldError):
        S.Color("c", "C").clean("red;background:url(x)", "c")
    with pytest.raises(S.FieldError):
        S.Image("i", "I").clean("http://insecure.com/a.png", "i")


# ---------------------------------------------------------------------------
# Content rules
# ---------------------------------------------------------------------------
def test_new_sections_are_valid_for_every_type() -> None:
    content = {"sections": [new_section(t) for t in SECTION_TYPES]}
    cleaned = clean_page_content(content)
    assert len(cleaned["sections"]) == len(SECTION_TYPES) == 19  # Template 9 added bento_grid


def test_content_rejects_bad_structure() -> None:
    hero = new_section("hero_banner")
    cases = [
        {"sections": [{**hero, "type": "script"}]},
        {"sections": [{**hero, "settings": {"heading": "x", "onclick": "x"}}]},
        {"sections": [hero, {**new_section("rich_text"), "id": hero["id"]}]},
        {"sections": [{**hero, "blocks": [{"id": "b_aaaa", "type": "text", "settings": {}}]}]},
        {
            "sections": [
                {
                    **new_section("columns"),
                    "blocks": [{"id": "b_aaaa", "type": "video", "settings": {}}],
                }
            ]
        },
        {"sections": [{**hero, "responsive": {"watch": {}}}]},
        {"sections": [{**hero, "html": "<b>x</b>"}]},
        {"sections": [new_section("rich_text")] * 61},
    ]
    for content in cases:
        with pytest.raises(ContentError):
            clean_page_content(content)


def test_responsive_overrides_are_partial() -> None:
    s = {**new_section("hero_banner"), "responsive": {"mobile": {"align": "center"}}}
    cleaned = clean_page_content({"sections": [s]})
    assert cleaned["sections"][0]["responsive"] == {"mobile": {"align": "center"}}


def test_old_section_versions_are_upgraded(monkeypatch) -> None:
    base = SECTION_TYPES["rich_text"]
    v2 = SectionType(
        base.type,
        base.label,
        base.category,
        2,
        base.fields,
        upgraders={
            1: lambda s: {
                **{k: v for k, v in s.items() if k != "title"},
                "heading": s.get("title", ""),
            }
        },
    )
    monkeypatch.setitem(SECTION_TYPES, "rich_text", v2)
    old = {
        **new_section("rich_text"),
        "version": 1,
        "settings": {"title": "Legacy heading", "body": "x"},
    }
    cleaned = clean_page_content({"sections": [old]})["sections"][0]
    assert cleaned["version"] == 2 and cleaned["settings"]["heading"] == "Legacy heading"
    with pytest.raises(ContentError):
        clean_page_content({"sections": [{**old, "version": 3}]})


# ---------------------------------------------------------------------------
# Pages, drafts, publishing
# ---------------------------------------------------------------------------
def _home(client, token):
    r = call(client, "post", "/pages", token, {"title": "Home", "is_home": True})
    assert r.status_code == 201, r.json()
    return r.json()


def test_page_draft_publish_lifecycle(client, tenant_a) -> None:
    token = owner(client)
    page = _home(client, token)
    assert page["slug"] == "home" and len(page["draft_content"]["sections"]) == 3
    assert public(client, "home").status_code == 404  # nothing published yet

    content = page["draft_content"]
    content["sections"].insert(
        1,
        {
            **new_section("hero_banner"),
            "settings": {**new_section("hero_banner")["settings"], "heading": "Hello world"},
        },
    )
    saved = call(
        client,
        "put",
        f"/pages/{page['id']}/draft",
        token,
        {"content": content, "revision": page["draft_revision"]},
    )
    assert saved.status_code == 200, saved.json()
    assert saved.json()["revision"] == page["draft_revision"] + 1

    stale = call(
        client,
        "put",
        f"/pages/{page['id']}/draft",
        token,
        {"content": content, "revision": page["draft_revision"]},
    )
    assert stale.status_code == 409 and stale.json()["code"] == "draft_conflict"

    pub = call(client, "post", f"/pages/{page['id']}/publish", token, {"note": "launch"})
    assert pub.json()["published_version_number"] == 1
    live = public(client, "home")
    assert live.status_code == 200
    assert live.json()["content"]["sections"][1]["settings"]["heading"] == "Hello world"
    assert "primary" in live.json()["theme"]

    # Draft edits stay private until published again.
    content["sections"][1]["settings"]["heading"] = "Changed"
    call(
        client,
        "put",
        f"/pages/{page['id']}/draft",
        token,
        {"content": content, "revision": saved.json()["revision"]},
    )
    assert (
        public(client, "home").json()["content"]["sections"][1]["settings"]["heading"]
        == "Hello world"
    )

    versions = call(client, "get", f"/pages/{page['id']}/versions", token).json()
    assert [v["number"] for v in versions] == [1] and versions[0]["is_live"]
    restored = call(
        client, "post", f"/pages/{page['id']}/versions/{versions[0]['id']}/restore", token
    )
    assert restored.json()["draft_content"]["sections"][1]["settings"]["heading"] == "Hello world"


def test_invalid_draft_reports_field_paths(client, tenant_a) -> None:
    token = owner(client)
    page = _home(client, token)
    bad = {
        "sections": [
            {
                **new_section("hero_banner"),
                "settings": {
                    **new_section("hero_banner")["settings"],
                    "button_url": "javascript:alert(1)",
                },
            }
        ]
    }
    r = call(
        client,
        "put",
        f"/pages/{page['id']}/draft",
        token,
        {"content": bad, "revision": page["draft_revision"]},
    )
    assert r.status_code == 400
    assert any("button_url" in k for k in r.json()["fields"])


def test_custom_pages(client, tenant_a) -> None:
    token = owner(client)
    _home(client, token)
    about = call(client, "post", "/pages", token, {"title": "About", "slug": "about"}).json()
    assert call(client, "post", "/pages", token, {"title": "X", "slug": "about"}).status_code == 409
    assert call(client, "post", "/pages", token, {"title": "X", "slug": "admin"}).status_code == 400
    call(client, "post", f"/pages/{about['id']}/publish", token)
    assert public(client, "about").status_code == 200
    call(client, "post", f"/pages/{about['id']}/unpublish", token)
    assert public(client, "about").status_code == 404
    copy = call(client, "post", f"/pages/{about['id']}/duplicate", token).json()
    assert copy["slug"] == "about-copy"
    ids = {s["id"] for s in copy["draft_content"]["sections"]}
    assert not ids & {s["id"] for s in about["draft_content"]["sections"]}
    assert call(client, "delete", f"/pages/{copy['id']}", token).status_code == 204
    home = next(p for p in call(client, "get", "/pages", token).json() if p["is_home"])
    assert call(client, "delete", f"/pages/{home['id']}", token).status_code == 409


def test_scheduled_publishing(client, tenant_a) -> None:
    token = owner(client)
    page = _home(client, token)
    past = call(
        client,
        "post",
        f"/pages/{page['id']}/schedule",
        token,
        {"publish_at": (timezone.now() - timedelta(minutes=1)).isoformat()},
    )
    assert past.status_code == 400
    at = timezone.now() + timedelta(hours=1)
    sched = call(
        client, "post", f"/pages/{page['id']}/schedule", token, {"publish_at": at.isoformat()}
    )
    assert sched.status_code == 201 and sched.json()["kind"] == "scheduled"
    assert publish_due(timezone.now()) == 0
    assert public(client, "home").status_code == 404
    assert publish_due(at + timedelta(seconds=1)) == 1
    assert public(client, "home").status_code == 200

    second = call(
        client, "post", f"/pages/{page['id']}/schedule", token, {"publish_at": at.isoformat()}
    ).json()
    cancel = call(client, "post", f"/pages/{page['id']}/versions/{second['id']}/cancel", token)
    assert cancel.json()["kind"] == "cancelled"
    assert publish_due(at + timedelta(days=1)) == 0


def test_builder_permissions(client, tenant_a, make_customer) -> None:
    make_staff(tenant_a.tenant, "viewer@alpha.test", grants={"builder.page.view": "all"})
    token = token_for(client, "viewer@alpha.test")
    assert call(client, "get", "/pages", token).status_code == 200
    assert call(client, "post", "/pages", token, {"title": "x", "slug": "x"}).status_code == 403
    assert call(client, "put", "/theme", token, {}).status_code == 403
    make_customer(tenant_a)
    cust = login(
        client, prefix="/api/v1/store", host_name=host("alpha"), email="shopper@example.com"
    ).json()["access_token"]
    assert call(client, "get", "/pages", cust).status_code == 401


def test_pages_are_tenant_isolated(client, tenant_a, tenant_b) -> None:
    a = owner(client, "alpha")
    page = _home(client, a)
    call(client, "post", f"/pages/{page['id']}/publish", a)
    b = owner(client, "bravo")
    assert call(client, "get", f"/pages/{page['id']}", b, slug="bravo").status_code == 404
    assert call(client, "post", f"/pages/{page['id']}/publish", b, slug="bravo").status_code == 404
    assert public(client, "home", slug="bravo").status_code == 404
    with tenant_context(tenant_b.tenant):
        assert not Page.objects.exists() and not PageVersion.objects.exists()


# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
def test_theme_draft_publish_and_branding(client, tenant_a) -> None:
    token = owner(client)
    theme = call(client, "get", "/theme", token).json()
    assert theme["draft"]["primary"] == "#111827"
    bad = call(client, "put", "/theme", token, {**theme["draft"], "primary": "red"})
    assert bad.status_code == 400
    ok = call(
        client,
        "put",
        "/theme",
        token,
        {**theme["draft"], "primary": "#0055FF", "heading_font": "lora"},
    )
    assert ok.json()["draft"]["primary"] == "#0055ff"
    assert (
        client.get("/api/v1/store/bootstrap", HTTP_HOST=host("alpha")).json()["branding"][
            "primary_color"
        ]
        == "#111827"
    )
    call(client, "post", "/theme/publish", token)
    assert (
        client.get("/api/v1/store/bootstrap", HTTP_HOST=host("alpha")).json()["branding"][
            "primary_color"
        ]
        == "#0055ff"
    )


# ---------------------------------------------------------------------------
# Media
# ---------------------------------------------------------------------------
def _png(w=40, h=30, fmt="PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, fmt)
    return buf.getvalue()


def test_media_upload_validation(client, tenant_a, tenant_b, settings) -> None:
    token = owner(client)
    up = lambda name, data, ct="image/png": call(  # noqa: E731
        client,
        "post",
        "/media",
        token,
        {"file": SimpleUploadedFile(name, data, content_type=ct)},
        fmt="multipart",
    )
    ok = up("photo.png", _png() + b"<script>trailing payload</script>")
    assert ok.status_code == 201, ok.json()
    body = ok.json()
    assert body["width"] == 40 and body["content_type"] == "image/png"
    with tenant_context(tenant_a.tenant):
        asset = MediaAsset.objects.get()
        assert asset.file.name.startswith(f"tenants/{tenant_a.tenant.pk}/media/")
        assert b"<script>" not in asset.file.read()  # re-encoded

    assert (
        up(
            "x.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            "image/svg+xml",
        ).status_code
        == 400
    )
    assert up("x.png", b"not really an image").status_code == 400
    assert up("photo.jpg", _png(fmt="JPEG"), "image/jpeg").json()["content_type"] == "image/jpeg"
    settings.MEDIA_MAX_BYTES = 100
    assert up("big.png", _png(200, 200)).status_code == 400

    assert call(client, "get", "/media", token).json()["count"] == 2
    assert call(client, "get", "/media", owner(client, "bravo"), slug="bravo").json()["count"] == 0


# ---------------------------------------------------------------------------
# Templates & section types (console)
# ---------------------------------------------------------------------------
def _ptoken(client) -> str:
    return login(client, prefix=P, host_name=CONSOLE, email="root@platform.test").json()[
        "access_token"
    ]


def pcall(client, method, path, token, data=None):
    kwargs = {"format": "json"} if method != "get" else {}
    return getattr(client, method)(
        f"{P}{path}", data if data is not None else {}, HTTP_HOST=CONSOLE, **kwargs, **bearer(token)
    )


def test_template_lifecycle_never_overwrites_published_store_content(
    client, tenant_a, platform_admin
) -> None:
    pt = _ptoken(client)
    bad = pcall(
        client,
        "post",
        "/templates",
        pt,
        {"code": "bad", "name": "Bad", "content": {"theme": {}, "pages": []}},
    )
    assert bad.status_code == 400
    starter = pcall(client, "get", "/templates/starter", pt).json()
    t = pcall(
        client, "post", "/templates", pt, {"code": "classic", "name": "Classic", "content": starter}
    )
    assert t.status_code == 201, t.json()
    tid = t.json()["id"]

    token = owner(client)
    assert call(client, "get", "/templates", token).json() == []  # unpublished = invisible
    assert call(client, "post", "/templates/apply", token, {"code": "classic"}).status_code == 404
    pcall(client, "post", f"/templates/{tid}/publish", pt)

    # Store already has a published home page.
    home = _home(client, token)
    call(client, "post", f"/pages/{home['id']}/publish", token)
    before = public(client, "home").json()["content"]

    applied = call(client, "post", "/templates/apply", token, {"code": "classic"})
    assert applied.status_code == 200, applied.json()
    assert {p["slug"] for p in applied.json()} == {"home", "about"}
    assert public(client, "home").json()["content"] == before  # published untouched
    draft = call(client, "get", f"/pages/{home['id']}", token).json()
    assert len(draft["draft_content"]["sections"]) == 11 and draft["source_template"] == "classic"
    kinds = [v["kind"] for v in call(client, "get", f"/pages/{home['id']}/versions", token).json()]
    assert "backup" in kinds  # previous draft kept

    # A later template update bumps its version but never touches the store.
    updated = pcall(
        client, "patch", f"/templates/{tid}", pt, {"content": starter, "name": "Classic 2"}
    )
    assert updated.json()["version"] == 2
    assert (
        call(client, "get", f"/pages/{home['id']}", token).json()["draft_revision"]
        == draft["draft_revision"]
    )


def test_section_type_can_be_disabled_platform_wide(client, tenant_a, platform_admin) -> None:
    pt = _ptoken(client)
    assert (
        pcall(client, "patch", "/section-types/video", pt, {"is_enabled": False}).status_code == 200
    )
    token = owner(client)
    types = [t["type"] for t in call(client, "get", "/schema", token).json()["types"]]
    assert "video" not in types and "hero_banner" in types
    page = _home(client, token)
    content = {"sections": [new_section("video")]}
    r = call(
        client,
        "put",
        f"/pages/{page['id']}/draft",
        token,
        {"content": content, "revision": page["draft_revision"]},
    )
    assert r.status_code == 400
    pcall(client, "patch", "/section-types/video", pt, {"is_enabled": True})
    r = call(
        client,
        "put",
        f"/pages/{page['id']}/draft",
        token,
        {"content": content, "revision": page["draft_revision"]},
    )
    assert r.status_code == 200


def test_schema_describes_every_field(client, tenant_a) -> None:
    schema = call(client, "get", "/schema", owner(client)).json()
    assert len(schema["types"]) == 19  # Template 9 added bento_grid
    columns = next(t for t in schema["types"] if t["type"] == "columns")
    assert {b["type"] for b in columns["blocks"]} == {"text", "image", "button"}
    assert {f["name"] for f in schema["style_fields"]} >= {
        "background_color",
        "padding_top",
        "hide_on",
    }
    assert {f["name"] for f in schema["theme_fields"]} >= {"primary", "heading_font"}


# ---------------------------------------------------------------------------
# Newsletter
# ---------------------------------------------------------------------------
def test_newsletter(client, tenant_a, tenant_b) -> None:
    for _ in range(2):
        r = client.post(
            "/api/v1/store/newsletter",
            {"email": "Fan@Example.com"},
            format="json",
            HTTP_HOST=host("alpha"),
        )
        assert r.status_code == 202
    subs = call(client, "get", "/subscribers", owner(client)).json()
    assert [s["email"] for s in subs["results"]] == ["fan@example.com"]
    assert (
        call(client, "get", "/subscribers", owner(client, "bravo"), slug="bravo").json()["count"]
        == 0
    )


def test_starter_template_is_valid() -> None:
    from apps.builder.services import validate_template_content

    content = validate_template_content(starter_template_content())
    assert [p["slug"] for p in content["pages"]] == ["home", "about"]
    assert PASSWORD  # shared fixture constant import guard


def test_page_with_video_link_saves_and_publishes(client, tenant_a) -> None:
    token = owner(client)
    page = _home(client, token)
    content = page["draft_content"]
    video = new_section("video")
    video["settings"] = {**video["settings"], "video": "https://youtu.be/dQw4w9WgXcQ"}
    content["sections"].append(video)
    saved = call(
        client,
        "put",
        f"/pages/{page['id']}/draft",
        token,
        {"content": content, "revision": page["draft_revision"]},
    )
    assert saved.status_code == 200, saved.json()
    assert (
        saved.json()["draft_content"]["sections"][-1]["settings"]["video"] == "youtube:dQw4w9WgXcQ"
    )
    published = call(client, "post", f"/pages/{page['id']}/publish", token, {})
    assert published.status_code == 200, published.json()
    live = public(client, "home").json()
    assert live["content"]["sections"][-1]["settings"]["video"] == "youtube:dQw4w9WgXcQ"

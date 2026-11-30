# Phase 4 plan — Page builder and templates

Status: complete (2026-11-30). See [phase-4-report.md](phase-4-report.md). Decided autonomously per owner instruction.

## Content model (JSON, validated server-side)

```jsonc
// Page draft / published version content
{
  "sections": [
    {
      "id": "s_3f2a…",            // unique per page
      "type": "hero_banner",       // registered section type
      "version": 1,                // section schema version (upgraded on load)
      "settings": { "heading": "…", "button_url": "/collections" },
      "style": { "background_color": "#111827", "padding_top": "lg", "hide_on": [] },
      "responsive": { "tablet": { "padding_top": "md" }, "mobile": { "align": "center" } },
      "blocks": []                 // nested blocks, only for types that allow children (columns)
    }
  ]
}
```

- **Section types live in code** (`apps/builder/sections.py`): unique type, version, typed field
  schema, defaults, allowed child blocks, plus an upgrade function per version. The schema is served
  to the builder, which generates its settings forms from it. Super Admin can disable a type
  platform-wide; new types ship with releases.
- **Strict validation**: unknown keys rejected, typed fields (text, multiline text, URL, image asset,
  color, number range, select, boolean, repeatable list, video), length and count limits. URLs must
  be relative (`/…`) or `http(s)`; colors are hex; videos are YouTube/Vimeo IDs (rendered via
  privacy-enhanced embeds) or https MP4. **No HTML or script is ever stored or rendered.**
- **Responsive**: per-section style with tablet / mobile overrides (spacing, alignment, visibility),
  rendered with CSS container queries so the builder's desktop / tablet / mobile previews behave
  exactly like real devices.

## Features

| Area | Scope |
| --- | --- |
| Pages | Home + custom pages (slug), SEO title/description, draft content autosaved |
| Editing | Add from library, drag-and-drop reorder (dnd-kit), duplicate, delete, hide, nested blocks (columns), settings + style + responsive panels |
| Preview | Desktop / tablet / mobile widths using the same renderer as the storefront |
| Publishing | Publish = immutable version snapshot; version history; restore into draft; scheduled publishing (Celery beat) |
| Theme | Colors, font (allowlisted), radius, button style; draft + publish |
| Media | Image uploads (type/size checked, re-encoded by Pillow), tenant-prefixed storage |
| Templates | Super Admin creates/publishes templates (theme + pages); stores apply one explicitly; template updates never overwrite store content |
| Storefront | Renders published home and custom pages with the published theme |
| Section types | 16 required (announcement bar … footer) + rich text + columns (nested) |

Product-driven sections (featured, best sellers, new arrivals, carousel, category grid) show
placeholders in the editor and stay hidden on the storefront until catalog data exists (Phase 5/7).
Newsletter section stores subscriptions.

## Security

Escaping by React only (no `dangerouslySetInnerHTML`), URL scheme allowlist, image re-encoding,
video provider allowlist, per-tenant RLS on pages/versions/theme/media/subscribers,
permissions `builder.*` (store) and `platform.template.*` (console).

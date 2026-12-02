"""Generate the original vector artwork used by the built-in store templates.

Writes public/templates/<code>/{hero,promo,cat-1..cat-4}.svg. Everything is drawn from simple
shapes (no photos, no third-party assets), so the artwork is free to ship with every store.
Then convert to JPEG (the Flutter apps cannot decode SVG) and remove the SVGs:
    python web/apps/storefront/scripts/generate-template-art.py
    cd web/e2e && node scripts/rasterize-template-art.mjs
Preview screenshots (preview.jpg) are taken from the admin template preview.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "public" / "templates"


def svg(w: int, h: int, body: str, defs: str = "") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'preserveAspectRatio="xMidYMid slice"><defs>{defs}</defs>{body}</svg>\n'
    )


def lin(id_: str, a: str, b: str, x2: float = 1, y2: float = 1) -> str:
    return (
        f'<linearGradient id="{id_}" x1="0" y1="0" x2="{x2}" y2="{y2}">'
        f'<stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient>'
    )


def rad(id_: str, a: str, b: str) -> str:
    return (
        f'<radialGradient id="{id_}" cx="0.5" cy="0.5" r="0.5">'
        f'<stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}" stop-opacity="0"/>'
        "</radialGradient>"
    )


# ---------------------------------------------------------------------------
# Motifs (each returns SVG markup for a w x h canvas)
# ---------------------------------------------------------------------------
def arches(w, h, cols, seed=1):
    r = random.Random(seed)
    out = []
    n = 5
    for i in range(n):
        aw = w / n * r.uniform(0.7, 1.1)
        x = i * w / n + r.uniform(-20, 20)
        top = h * r.uniform(0.25, 0.55)
        c = cols[i % len(cols)]
        out.append(
            f'<path d="M{x:.0f},{h} V{top + aw / 2:.0f} A{aw / 2:.0f},{aw / 2:.0f} 0 0 1 '
            f'{x + aw:.0f},{top + aw / 2:.0f} V{h} Z" fill="{c}" opacity="0.9"/>'
        )
    return "".join(out)


def drapes(w, h, color, n=6, seed=2):
    r = random.Random(seed)
    out = []
    for i in range(n):
        y = h * (0.15 + i * 0.12)
        amp = r.uniform(25, 60)
        out.append(
            f'<path d="M-50,{y:.0f} C{w * 0.25:.0f},{y - amp:.0f} {w * 0.55:.0f},{y + amp:.0f} '
            f'{w + 50},{y - amp / 2:.0f}" stroke="{color}" stroke-width="{r.uniform(1.5, 4):.1f}" '
            f'fill="none" opacity="{r.uniform(0.25, 0.6):.2f}"/>'
        )
    return "".join(out)


def circuit(w, h, color, glow, seed=3):
    r = random.Random(seed)
    out = []
    for _ in range(28):
        x, y = r.randrange(0, w, 40), r.randrange(0, h, 40)
        pts = [(x, y)]
        for _ in range(r.randint(2, 4)):
            if r.random() < 0.5:
                x += r.choice([-1, 1]) * r.randrange(80, 260, 40)
            else:
                y += r.choice([-1, 1]) * r.randrange(80, 200, 40)
            pts.append((x, y))
        d = "M" + " L".join(f"{px},{py}" for px, py in pts)
        out.append(f'<path d="{d}" stroke="{color}" stroke-width="2" fill="none" opacity="0.55"/>')
        ex, ey = pts[-1]
        out.append(f'<circle cx="{ex}" cy="{ey}" r="5" fill="{glow}"/>')
        out.append(f'<circle cx="{ex}" cy="{ey}" r="14" fill="{glow}" opacity="0.18"/>')
    return "".join(out)


def grid(w, h, color, step=48):
    lines = [
        f'<path d="M{x},0 V{h}" stroke="{color}" stroke-width="1" opacity="0.12"/>'
        for x in range(0, w, step)
    ]
    lines += [
        f'<path d="M0,{y} H{w}" stroke="{color}" stroke-width="1" opacity="0.12"/>'
        for y in range(0, h, step)
    ]
    return "".join(lines)


def leaf(cx, cy, size, angle, color, opacity=1.0):
    return (
        f'<g transform="translate({cx:.0f},{cy:.0f}) rotate({angle:.0f})" opacity="{opacity:.2f}">'
        f'<path d="M0,0 C{size * 0.45:.0f},{-size * 0.35:.0f} {size * 0.85:.0f},{-size * 0.25:.0f} '
        f'{size:.0f},0 C{size * 0.85:.0f},{size * 0.25:.0f} {size * 0.45:.0f},{size * 0.35:.0f} 0,0 Z" '
        f'fill="{color}"/><path d="M0,0 H{size * 0.9:.0f}" stroke="#ffffff" stroke-width="2" '
        'opacity="0.45"/></g>'
    )


def leaves(w, h, cols, n=26, seed=4):
    r = random.Random(seed)
    return "".join(
        leaf(r.uniform(0, w), r.uniform(0, h), r.uniform(60, 160), r.uniform(0, 360),
             r.choice(cols), r.uniform(0.6, 1))
        for _ in range(n)
    )


def fruits(w, h, cols, n=9, seed=5):
    r = random.Random(seed)
    out = []
    for _ in range(n):
        cx, cy, rr = r.uniform(w * 0.1, w * 0.9), r.uniform(h * 0.2, h * 0.85), r.uniform(40, 110)
        c = r.choice(cols)
        out.append(f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="{rr:.0f}" fill="{c}"/>')
        out.append(
            f'<ellipse cx="{cx - rr * 0.3:.0f}" cy="{cy - rr * 0.35:.0f}" rx="{rr * 0.25:.0f}" '
            f'ry="{rr * 0.15:.0f}" fill="#ffffff" opacity="0.35"/>'
        )
        out.append(leaf(cx, cy - rr * 0.95, rr * 0.55, -60, "#3f8f3a"))
    return "".join(out)


def blobs(w, h, cols, n=7, seed=6):
    r = random.Random(seed)
    out = []
    for _ in range(n):
        cx, cy = r.uniform(0, w), r.uniform(0, h)
        rr = r.uniform(120, 320)
        pts = []
        for k in range(8):
            a = k / 8 * math.tau
            d = rr * r.uniform(0.75, 1.15)
            pts.append((cx + d * math.cos(a), cy + d * math.sin(a)))
        d = f"M{pts[0][0]:.0f},{pts[0][1]:.0f} "
        for k in range(8):
            p1, p2 = pts[k], pts[(k + 1) % 8]
            mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
            d += f"Q{p1[0]:.0f},{p1[1]:.0f} {mx:.0f},{my:.0f} "
        out.append(f'<path d="{d}Z" fill="{r.choice(cols)}" opacity="0.75"/>')
    return "".join(out)


def sparkles(w, h, color, n=14, seed=7):
    r = random.Random(seed)
    out = []
    for _ in range(n):
        x, y, s = r.uniform(0, w), r.uniform(0, h), r.uniform(8, 22)
        out.append(
            f'<path d="M{x:.0f},{y - s:.0f} Q{x:.0f},{y:.0f} {x + s:.0f},{y:.0f} Q{x:.0f},{y:.0f} '
            f'{x:.0f},{y + s:.0f} Q{x:.0f},{y:.0f} {x - s:.0f},{y:.0f} Q{x:.0f},{y:.0f} {x:.0f},'
            f'{y - s:.0f} Z" fill="{color}" opacity="{r.uniform(0.5, 0.95):.2f}"/>'
        )
    return "".join(out)


def droplet(cx, cy, s, color):
    return (
        f'<path d="M{cx},{cy - s} C{cx + s * 0.75},{cy - s * 0.1} {cx + s * 0.6},{cy + s * 0.7} '
        f'{cx},{cy + s * 0.7} C{cx - s * 0.6},{cy + s * 0.7} {cx - s * 0.75},{cy - s * 0.1} '
        f'{cx},{cy - s} Z" fill="{color}"/>'
    )


def rings(w, h, color, seed=8):
    r = random.Random(seed)
    out = []
    for _ in range(9):
        cx, cy, rr = r.uniform(0, w), r.uniform(0, h), r.uniform(60, 260)
        out.append(
            f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="{rr:.0f}" fill="none" stroke="{color}" '
            f'stroke-width="{r.uniform(1, 3):.1f}" opacity="{r.uniform(0.3, 0.8):.2f}"/>'
        )
    return "".join(out)


def gem(cx, cy, s, fill, edge):
    top = [(cx - s, cy - s * 0.2), (cx - s * 0.55, cy - s * 0.65), (cx + s * 0.55, cy - s * 0.65),
           (cx + s, cy - s * 0.2)]
    poly = top + [(cx, cy + s)]
    pts = " ".join(f"{x:.0f},{y:.0f}" for x, y in poly)
    facets = (
        f'<path d="M{cx - s:.0f},{cy - s * 0.2:.0f} H{cx + s:.0f} M{cx - s * 0.55:.0f},'
        f'{cy - s * 0.65:.0f} L{cx - s * 0.25:.0f},{cy - s * 0.2:.0f} L{cx:.0f},{cy + s:.0f} '
        f'L{cx + s * 0.25:.0f},{cy - s * 0.2:.0f} L{cx + s * 0.55:.0f},{cy - s * 0.65:.0f}" '
        f'stroke="{edge}" stroke-width="2" fill="none"/>'
    )
    return f'<polygon points="{pts}" fill="{fill}" stroke="{edge}" stroke-width="2.5"/>{facets}'


def wheat(x, y, height, color):
    out = [f'<path d="M{x},{y} V{y - height}" stroke="{color}" stroke-width="4" '
           'stroke-linecap="round"/>']
    for k in range(7):
        yy = y - height * 0.35 - k * height * 0.09
        for side in (-1, 1):
            out.append(
                f'<ellipse cx="{x + side * 12}" cy="{yy:.0f}" rx="9" ry="20" fill="{color}" '
                f'transform="rotate({side * 30} {x + side * 12} {yy:.0f})"/>'
            )
    return "".join(out)


def loaf(cx, cy, s, body, crust):
    return (
        f'<ellipse cx="{cx}" cy="{cy}" rx="{s}" ry="{s * 0.62:.0f}" fill="{body}"/>'
        + "".join(
            f'<path d="M{cx - s * 0.55 + k * s * 0.35:.0f},{cy - s * 0.25:.0f} q{s * 0.12:.0f},'
            f'{s * 0.22:.0f} {s * 0.24:.0f},{s * 0.32:.0f}" stroke="{crust}" stroke-width="6" '
            'fill="none" stroke-linecap="round"/>'
            for k in range(4)
        )
    )


# ---------------------------------------------------------------------------
# Templates: (background gradient, motif painter) per image
# ---------------------------------------------------------------------------
def fashion(kind, w, h, i=0):
    d = lin("bg", "#f6ece7", "#e9d5cc")
    body = f'<rect width="{w}" height="{h}" fill="url(#bg)"/>'
    body += arches(w, h, ["#c46a4e", "#e2b4a3", "#8c4a3a", "#f1d9cf", "#b5806b"], seed=11 + i)
    body += drapes(w, h, "#1f1d1b", seed=12 + i)
    return svg(w, h, body, d)


def electronics(kind, w, h, i=0):
    d = lin("bg", "#0b1220", "#132a4a") + rad("glow", "#3b82f6", "#3b82f6")
    body = f'<rect width="{w}" height="{h}" fill="url(#bg)"/>{grid(w, h, "#60a5fa")}'
    body += f'<circle cx="{w * 0.72:.0f}" cy="{h * 0.45:.0f}" r="{h * 0.45:.0f}" fill="url(#glow)" opacity="0.55"/>'
    body += circuit(w, h, "#38bdf8", "#22d3ee", seed=21 + i)
    return svg(w, h, body, d)


def grocery(kind, w, h, i=0):
    d = lin("bg", "#fbf7ef", "#eef6e4")
    body = f'<rect width="{w}" height="{h}" fill="url(#bg)"/>'
    body += leaves(w, h, ["#2f7d32", "#6aa84f", "#a3d977"], seed=31 + i)
    body += fruits(w, h, ["#f97316", "#ef4444", "#facc15", "#84cc16"], n=6 if kind == "cat" else 9, seed=32 + i)
    return svg(w, h, body, d)


def home(kind, w, h, i=0):
    d = lin("bg", "#f3ede4", "#e6dccd")
    body = f'<rect width="{w}" height="{h}" fill="url(#bg)"/>'
    body += arches(w, h, ["#d9cbb6", "#8a9a7b", "#c8b59a", "#b9c4ad", "#6b4f3a"], seed=41 + i)
    r = random.Random(43 + i)
    for _ in range(3):  # pendant lamps
        x = r.uniform(w * 0.15, w * 0.85)
        drop = r.uniform(h * 0.15, h * 0.35)
        body += f'<path d="M{x:.0f},0 V{drop:.0f}" stroke="#3f3328" stroke-width="2"/>'
        body += f'<path d="M{x - 45:.0f},{drop + 40:.0f} Q{x:.0f},{drop - 30:.0f} {x + 45:.0f},{drop + 40:.0f} Z" fill="#6b4f3a"/>'
        body += f'<circle cx="{x:.0f}" cy="{drop + 44:.0f}" r="10" fill="#f5c26b"/>'
    body += leaves(w, h, ["#8a9a7b", "#a7b59a"], n=8, seed=44 + i)
    return svg(w, h, body, d)


def beauty(kind, w, h, i=0):
    d = lin("bg", "#fbe4ea", "#ece0f8")
    body = f'<rect width="{w}" height="{h}" fill="url(#bg)"/>'
    body += blobs(w, h, ["#f6c1cf", "#e3d5f5", "#fde2e4", "#f3b6c8"], seed=51 + i)
    r = random.Random(52 + i)
    for _ in range(4):
        body += droplet(r.uniform(w * 0.1, w * 0.9), r.uniform(h * 0.2, h * 0.8), r.uniform(30, 70), "#c2577a")
    body += sparkles(w, h, "#ffffff", seed=53 + i)
    return svg(w, h, body, d)


def jewellery(kind, w, h, i=0):
    d = lin("bg", "#0d0d0d", "#1f1a12") + lin("gold", "#f3dc9a", "#b8892f")
    body = f'<rect width="{w}" height="{h}" fill="url(#bg)"/>'
    body += rings(w, h, "url(#gold)", seed=61 + i)
    r = random.Random(62 + i)
    for _ in range(3 if kind == "cat" else 4):
        body += gem(r.uniform(w * 0.2, w * 0.8), r.uniform(h * 0.3, h * 0.7), r.uniform(40, 90),
                    "#1d1b17", "#d4b062")
    body += sparkles(w, h, "#f3dc9a", n=10, seed=63 + i)
    return svg(w, h, body, d)


def bakery(kind, w, h, i=0):
    d = lin("bg", "#fff3e0", "#f6dcb8")
    body = f'<rect width="{w}" height="{h}" fill="url(#bg)"/>'
    r = random.Random(71 + i)
    for _ in range(40):  # sprinkles of flour
        body += f'<circle cx="{r.uniform(0, w):.0f}" cy="{r.uniform(0, h):.0f}" r="{r.uniform(2, 6):.0f}" fill="#ffffff" opacity="0.8"/>'
    for k in range(5):
        body += wheat(w * (0.08 + k * 0.05), h * 0.98, h * r.uniform(0.45, 0.7), "#c99a4b")
    for _ in range(3 if kind == "cat" else 4):
        body += loaf(round(r.uniform(w * 0.4, w * 0.9)), round(r.uniform(h * 0.35, h * 0.8)),
                     round(r.uniform(70, 130)), "#c47f3a", "#f2c27a")
    return svg(w, h, body, d)


def minimal(kind, w, h, i=0):
    """Calm, deliberate composition: one large disc, one block, one fine line (varies by i)."""
    d = lin("bg", "#f5f5f4", "#ecebe9")
    flip = i % 2 == 1
    cx = w * (0.3 if flip else 0.68)
    r = min(w, h) * (0.34 if kind != "cat" else 0.3)
    bx = w * (0.62 if flip else 0.18)
    body = f'<rect width="{w}" height="{h}" fill="url(#bg)"/>'
    body += f'<circle cx="{cx:.0f}" cy="{h * 0.5:.0f}" r="{r:.0f}" fill="#d6d3d1"/>'
    body += f'<rect x="{bx:.0f}" y="{h * 0.56:.0f}" width="{w * 0.2:.0f}" height="{h * 0.28:.0f}" fill="#111111"/>'
    body += f'<circle cx="{cx + r * 0.62:.0f}" cy="{h * 0.5 - r * 0.62:.0f}" r="{r * 0.16:.0f}" fill="#2563eb"/>'
    body += f'<path d="M{w * 0.08:.0f},{h * 0.9:.0f} H{w * 0.92:.0f}" stroke="#111111" stroke-width="2"/>'
    return svg(w, h, body, d)


PAINTERS = {
    "fashion": fashion,
    "electronics": electronics,
    "grocery": grocery,
    "home-decor": home,
    "beauty": beauty,
    "jewellery": jewellery,
    "bakery": bakery,
    "minimal": minimal,
}


def main() -> None:
    for code, paint in PAINTERS.items():
        folder = OUT / code
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "hero.svg").write_text(paint("hero", 1600, 900, 0), encoding="utf-8")
        (folder / "promo.svg").write_text(paint("promo", 1200, 900, 5), encoding="utf-8")
        for n in range(1, 5):
            (folder / f"cat-{n}.svg").write_text(paint("cat", 800, 800, n * 7), encoding="utf-8")
    total = sum(p.stat().st_size for p in OUT.rglob("*.svg"))
    print(f"wrote {len(list(OUT.rglob('*.svg')))} files, {total // 1024} KB")


if __name__ == "__main__":
    main()

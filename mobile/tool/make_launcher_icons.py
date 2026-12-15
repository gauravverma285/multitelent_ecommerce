"""Generate Android launcher icons (legacy + adaptive) for the customer and seller apps.

Usage (from the repo root, needs Pillow):
    python mobile/tool/make_launcher_icons.py mobile/apps <preview dir>
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

NAVY = (17, 24, 39, 255)  # 0xFF111827, the apps' default primary colour
AMBER = (245, 158, 11, 255)  # 0xFFF59E0B, the default secondary colour
WHITE = (255, 255, 255, 255)
S = 1024  # drawing canvas (supersampled), represents the 108dp adaptive canvas

LEGACY = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
ADAPTIVE = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}


def bag(fg, accent):
    """Shopping bag glyph on a transparent 108dp-equivalent canvas (safe zone ~ centre 61%)."""
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # handle
    w = 40
    d.arc((380, 250, 644, 520), 180, 360, fill=accent, width=w)
    d.line((380, 385, 380, 470), fill=accent, width=w)
    d.line((644 - 1, 385, 644 - 1, 470), fill=accent, width=w)
    # body
    d.rounded_rectangle((300, 400, 724, 760), radius=48, fill=fg)
    d.rectangle((360, 400, 400, 470), fill=accent)
    d.rectangle((624, 400, 664, 470), fill=accent)
    # handle eyelets
    for x in (380, 644):
        d.ellipse((x - 22, 448, x + 22, 492), fill=accent)
    return im


def store(fg, accent):
    """Storefront glyph: striped awning over a shop with a door."""
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    left, right = 290, 734
    # awning: 4 scallops alternating colours
    top, bottom = 290, 420
    n = 4
    step = (right - left) / n
    d.rectangle((left, top, right, bottom - 40), fill=fg)
    for i in range(n):
        x0 = left + i * step
        col = fg if i % 2 == 0 else WHITE
        d.rectangle((x0, top, x0 + step, bottom - 40), fill=col)
        d.ellipse((x0, bottom - 80, x0 + step, bottom), fill=col)
    # roof edge
    d.rounded_rectangle((left - 20, top - 30, right + 20, top + 10), radius=16, fill=fg)
    # building
    d.rectangle((left + 25, bottom - 10, right - 25, 740), fill=fg)
    # window and door
    d.rounded_rectangle((left + 70, 480, 500, 600), radius=14, fill=accent)
    d.rounded_rectangle((540, 480, right - 70, 740), radius=14, fill=accent)
    d.rectangle((left - 10, 730, right + 10, 760), fill=fg)
    return im


def legacy(bg, glyph):
    """Full legacy icon: rounded square background with the glyph scaled up a little."""
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((40, 40, S - 40, S - 40), radius=200, fill=bg)
    g = glyph.resize((int(S * 1.25), int(S * 1.25)), Image.LANCZOS)
    off = (S - g.width) // 2
    im.alpha_composite(g, (off, off))
    return im


ADAPTIVE_XML = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/ic_launcher_background"/>
    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>
    <monochrome android:drawable="@mipmap/ic_launcher_foreground"/>
</adaptive-icon>
"""


def write_app(res: Path, bg, glyph, preview: Path, name: str):
    full = legacy(bg, glyph)
    for dens, px in LEGACY.items():
        full.resize((px, px), Image.LANCZOS).save(
            res / f"mipmap-{dens}" / "ic_launcher.png"
        )
    for dens, px in ADAPTIVE.items():
        glyph.resize((px, px), Image.LANCZOS).save(
            res / f"mipmap-{dens}" / "ic_launcher_foreground.png"
        )
    any_dir = res / "mipmap-anydpi-v26"
    any_dir.mkdir(exist_ok=True)
    (any_dir / "ic_launcher.xml").write_text(
        ADAPTIVE_XML, encoding="utf-8", newline="\n"
    )
    hexbg = "#{:02X}{:02X}{:02X}".format(*bg[:3])
    (res / "values" / "ic_launcher_background.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
        f'    <color name="ic_launcher_background">{hexbg}</color>\n</resources>\n',
        encoding="utf-8",
        newline="\n",
    )
    # preview: legacy + adaptive (circle mask) side by side
    circ = Image.new("RGBA", (S, S), bg)
    circ.alpha_composite(glyph)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, S, S), fill=255)
    out = Image.new("RGBA", (2 * S + 60, S), (240, 240, 240, 255))
    out.alpha_composite(full, (0, 0))
    out.paste(circ, (S + 60, 0), mask)
    out.resize((out.width // 4, out.height // 4), Image.LANCZOS).save(
        preview / f"{name}.png"
    )


def main():
    apps, preview = Path(sys.argv[1]), Path(sys.argv[2])
    preview.mkdir(parents=True, exist_ok=True)
    write_app(
        apps / "customer_app/android/app/src/main/res",
        NAVY,
        bag(AMBER, WHITE),
        preview,
        "customer",
    )
    write_app(
        apps / "seller_app/android/app/src/main/res",
        AMBER,
        store(NAVY, WHITE),
        preview,
        "seller",
    )


if __name__ == "__main__":
    main()

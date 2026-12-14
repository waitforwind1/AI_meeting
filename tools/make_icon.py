"""Generate app icons from the source picture.

Usage:
    python tools/make_icon.py [source_image]

The source image is cropped around the character, padded to a square and
written to assets/app.ico (multi-resolution), assets/logo.png (256px) and
assets/logo_small.png (64px).  Re-run this script whenever the picture
changes.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

DEFAULT_SOURCE = Path.home() / "Desktop" / "微信图片_20261214154518_193_2.png"

# Crop box tuned for the default picture (character on the left, Big Ben behind).
CROP = (18, 96, 352, 430)


def build(source: Path) -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    img = Image.open(source).convert("RGB")

    crop = img.crop(CROP)
    w, h = crop.size
    side = max(w, h)
    square = Image.new("RGB", (side, side), (245, 208, 92))
    square.paste(crop, ((side - w) // 2, (side - h) // 2))

    # Round the corners a little so the icon does not look like a raw photo.
    radius = int(side * 0.16)
    mask = Image.new("L", (side, side), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), radius=radius, fill=255)
    rounded = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    rounded.paste(square, (0, 0), mask)

    sizes = [256, 128, 64, 48, 40, 32, 24, 16]
    icons = [rounded.resize((s, s), Image.LANCZOS) for s in sizes]
    icons[0].save(
        ASSETS / "app.ico",
        format="ICO",
        sizes=[(s, s) for s in sizes],
        append_images=icons[1:],
    )
    icons[0].save(ASSETS / "logo.png")
    icons[2].save(ASSETS / "logo_small.png")
    rounded.resize((48, 48), Image.LANCZOS).save(ASSETS / "logo_header.png")
    print(f"wrote {ASSETS / 'app.ico'} and png logos from {source}")


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SOURCE
    build(src)
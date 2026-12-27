"""Refresh the two shortcut illustrations on the 3x landing phone. Requires Pillow."""
import argparse
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

SRC = Path(__file__).resolve().parents[1] / "webapp/src"
TEXTURE = SRC / "assets/landing/handset.webp"
ART = SRC / "cabinet/assets"
# The baked 3x screen has two 520px wide cards. Match account.css:
# 54% of each card, 3 CSS px from the right, aligned at the bottom.
SLOTS = (
    ("referral-gift-v2.webp", 602, 6),
    ("support-agent-v2.webp", 1151, 5),
)


def compose(screen):
    if screen.size != (1233, 2553):
        raise ValueError("Check shortcut coordinates for the new phone layout")
    result = screen.copy()
    size = round(520 * 0.54)
    for name, right, bottom in SLOTS:
        # Clear only the flat area below the label. Follow the curved corner
        # inside the card so its antialiased edge and the arrow stay untouched.
        fill = screen.getpixel((right - 302, 1800))
        ImageDraw.Draw(result).rounded_rectangle(
            (right - 300, 1740, right - 7, 2047), radius=76,
            fill=fill, corners=(False, False, True, False),
        )
        with Image.open(ART / name) as image:
            if image.width != image.height or "A" not in image.getbands():
                raise ValueError(f"Expected square transparent artwork for {name}")
            icon = image.resize((size, size), Image.Resampling.LANCZOS)
        result.alpha_composite(icon, (right - 9 - size, 2056 - bottom * 3 - size))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Report stale artwork without writing")
    args = parser.parse_args()
    with Image.open(TEXTURE) as original:
        screen = original.convert("RGBA")
    updated = compose(screen)
    if ImageChops.difference(screen, updated).getbbox(alpha_only=False):
        if args.check:
            raise SystemExit("Stale phone texture. Run python scripts/render_handset_cards.py")
        updated.save(TEXTURE, lossless=True, method=6)

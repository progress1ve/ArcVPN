"""Regenerate the approved Telegram artwork and tab icons from the v9 layouts.

Offline design tool. Requires NumPy, Pillow, fonttools[woff] and the Inter
package already installed by npm in webapp/. No production dependencies.
"""

from io import BytesIO
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "bot/assets"
ADMIN = ROOT / "admin_webapp/public"
LAYOUTS = {
    "cabinet": 9, "feedback": 4, "help": 2, "payment": 4,
    "referral": 4, "settings": 3, "subscription": 3, "tariffs": 2, "winback": 3,
}

# Radius from top centre in units of the artwork width and height.
# The bright band crosses the cabinet action gradient and its solid --blue.
STOPS = {
    0.000: "010719",
    0.210: "010719",
    0.344: "030d28",
    0.500: "081c4c",
    0.625: "0e307d",
    0.750: "1844ac",
    0.858: "2357dc",
    0.932: "2e64ed",
    0.982: "326cf3",
    1.024: "4e83fc",
    1.074: "7ea8ff",
    1.119: "a1c0ff",
}


def background(size):
    width, height = size
    r = np.hypot(np.linspace(-.5, .5, width), np.linspace(0, 1, height)[:, None])
    palette = np.array([list(bytes.fromhex(value)) for value in STOPS.values()])
    # Use common subpixel noise across RGB to avoid stripes or chromatic speckles.
    noise = np.random.default_rng(20261226).random(r.shape)
    pixels = np.empty((height, width, 3), dtype=np.uint8)
    for channel, values in enumerate(palette.T):
        pixels[:, :, channel] = np.interp(r, list(STOPS), values) + noise
    return Image.fromarray(pixels)


def ink(art):
    # All source artwork is white on a background with red <= 4 in the
    # marked region. Recover the anti-aliased silhouettes, not the old hue.
    mask = art.getchannel("R").point(lambda x: 0 if x <= 4 else (x - 1) * 255 / 254)
    # The pale outer corners in v9 fall outside the mark and title.
    x = np.linspace(-.5, .5, art.width)
    y = np.linspace(0, 1, art.height)
    mask.paste(0, mask=Image.fromarray(np.hypot(x, y[:, None]) > .82))
    return mask


def welcome():
    font_dir = ROOT / "webapp/node_modules/@fontsource-variable/inter/files"
    font = TTFont(font_dir / "inter-cyrillic-wght-normal.woff2")
    instantiateVariableFont(font, {"wght": 540}, inplace=True)
    font.flavor = None
    data = BytesIO()
    font.save(data)
    data.seek(0)
    heading = ImageFont.truetype(data, 296)
    text = "Добро пожаловать"
    mask = Image.new("L", (3300, 550))
    draw = ImageDraw.Draw(mask)
    x = 20
    for glyph in text:
        draw.text((x, 50), glyph, 255, font=heading)
        x += heading.getlength(glyph) - .055 * heading.size
    glyphs = mask.crop(mask.getbbox())
    glyphs.thumbnail((1430, 140), Image.Resampling.LANCZOS)
    return glyphs


def render():
    base = background((1920, 1080))
    for name, version in LAYOUTS.items():
        art = base.copy()
        mask = ink(Image.open(ASSETS / f"arc-{name}-v{version}.png"))
        art.paste("white", (0, 0, *base.size), mask)
        art.save(ASSETS / f"arc-{name}-v{version + 1}.png")
    # Use the same lockup and the exact 640x360 dimensions for Telegram Bot Info.
    art = base.copy()
    mask = ink(Image.open(ASSETS / "arc-cabinet-v9.png"))
    art.paste("white", (0, 0, 1920, 475), mask.crop((0, 0, 1920, 475)))
    title = welcome()
    x = (1920 - title.width) // 2
    art.paste("white", (x, 530, x + title.width, 530 + title.height), title)
    art.resize((640, 360), Image.Resampling.LANCZOS).save(ASSETS / "arc-welcome-v2.png")

    for path, dest in [
        (ASSETS / "arc-bot-avatar-v4.png", ASSETS / "arc-bot-avatar-v5.png"),
        (ADMIN / "arc-tab-v1.png", ADMIN / "arc-tab-v2.png"),
    ]:
        original = Image.open(path)
        art = background(original.size)
        art.paste("white", (0, 0, *original.size), ink(original))
        if original.mode == "RGBA":
            alpha = original.getchannel("A")
            art.paste("black", mask=alpha.point(lambda x: 255 if x == 0 else 0))
            art.putalpha(alpha)
            art.save(ROOT / "webapp/public/favicon.png")
        art.save(dest)
        if dest.name == "arc-bot-avatar-v5.png":
            # Social previews and maskable home-screen icons need a full square.
            art.resize((1254, 1254), Image.Resampling.LANCZOS).save(ROOT / "webapp/public/arcvpn-logo.png")


if __name__ == "__main__":
    render()

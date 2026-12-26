"""Build the six specular masks for the approved 640px Haze renders.

Offline only. Run with Pillow and NumPy. White metal reflects more than the
satin field. Keep the original art untouched, especially its alpha silhouette.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ART = Path(__file__).resolve().parents[1] / "webapp/src/assets/landing"


def ramp(low, high, value):
    t = np.clip((value - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def mask_for(image):
    red, _, blue, alpha = np.asarray(image.convert("RGBA"), dtype=np.float32).transpose(2, 0, 1)
    # The silver inlays are brighter and less saturated than the blue enamel.
    silver = ramp(135, 165, red) * (1 - ramp(52, 72, blue - red))
    # Limit the sharpest light to the lip, raised edges and machined sidewall.
    # Measure local relief inside the actual silhouette, including foreshortening.
    luminance = image.convert("L")
    recess = np.asarray(luminance.filter(ImageFilter.MinFilter(11)), dtype=np.float32)
    relief = ramp(10, 78, np.asarray(luminance, dtype=np.float32) - recess)
    rim = 1 - np.asarray(image.getchannel("A").filter(ImageFilter.MinFilter(17))) / 255
    # A bright/dark transition beside the emblem can also be the *shadow*
    # of its bevel. Only the metal-facing side should carry a highlight.
    metal = np.maximum(relief * ramp(137, 170, red), rim)
    strength = .068 + .39 * silver + (.93 - .39 * silver) * metal
    mask = Image.fromarray(np.rint(strength * alpha).astype(np.uint8))
    # Quantize the mask only. Preserve the full colour and resolution of the base.
    mask = mask.resize((320, 320), Image.Resampling.LANCZOS)
    mask = mask.point(lambda v: round(v / 17) * 17)
    result = Image.new("RGB", mask.size, "white")
    result.putalpha(mask)
    return result


if __name__ == "__main__":
    for name in ("arc", "bolt", "infinity", "mark", "pulse", "shield"):
        with Image.open(ART / f"haze-{name}.webp") as art:
            mask_for(art).save(ART / f"specular-{name}.webp", lossless=True, method=6)

#!/usr/bin/env python3
"""Render the code-native Sei mascot into PNG and macOS ICNS assets."""

from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "assets" / "icons"
SIZE = 1024
INK = (7, 16, 36, 255)
INK_GLOW = (19, 42, 62, 190)
MINT = (114, 224, 195, 255)
IVORY = (247, 243, 232, 255)
IVORY_EDGE = (222, 216, 202, 255)


def rounded_line(draw: ImageDraw.ImageDraw, points: list[tuple[int, int]], fill: tuple[int, ...], width: int) -> None:
    draw.line(points, fill=fill, width=width, joint="curve")
    radius = width // 2
    for x, y in (points[0], points[-1]):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=fill)


def render_sei_icon() -> Image.Image:
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))

    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((54, 58, 970, 974), radius=218, fill=(0, 0, 0, 115))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(28)))

    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((48, 40, 976, 968), radius=220, fill=INK)

    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((175, 120, 849, 794), fill=INK_GLOW)
    canvas.alpha_composite(glow.filter(ImageFilter.GaussianBlur(135)))
    draw = ImageDraw.Draw(canvas)

    # The orbit matches the same controlled-queue gesture used by the live mascot.
    orbit_box = (171, 224, 853, 798)
    draw.arc(orbit_box, start=18, end=298, fill=MINT, width=27)
    dot_angle = math.radians(18)
    center_x = (orbit_box[0] + orbit_box[2]) / 2
    center_y = (orbit_box[1] + orbit_box[3]) / 2
    radius_x = (orbit_box[2] - orbit_box[0]) / 2
    radius_y = (orbit_box[3] - orbit_box[1]) / 2
    dot_x = round(center_x + math.cos(dot_angle) * radius_x)
    dot_y = round(center_y + math.sin(dot_angle) * radius_y)
    draw.ellipse((dot_x - 23, dot_y - 23, dot_x + 23, dot_y + 23), fill=MINT)

    key_shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(key_shadow).rounded_rectangle((310, 306, 714, 710), radius=91, fill=(0, 0, 0, 105))
    canvas.alpha_composite(key_shadow.filter(ImageFilter.GaussianBlur(22)))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((310, 286, 714, 690), radius=91, fill=IVORY, outline=IVORY_EDGE, width=7)

    eye_y = 523
    for eye_x in (438, 586):
        draw.ellipse((eye_x - 21, eye_y - 27, eye_x + 21, eye_y + 27), fill=INK)

    rounded_line(draw, [(427, 426), (512, 341), (597, 426)], MINT, 31)
    return canvas


def main() -> None:
    image = render_sei_icon()
    ICONS.mkdir(parents=True, exist_ok=True)
    image.resize((512, 512), Image.Resampling.LANCZOS).save(ICONS / "seigyo.png")
    image.resize((128, 128), Image.Resampling.LANCZOS).save(ICONS / "seigyo-128.png")

    iconset = ICONS / "seigyo.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir()
    for points in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            pixels = points * scale
            suffix = "@2x" if scale == 2 else ""
            filename = iconset / f"icon_{points}x{points}{suffix}.png"
            image.resize((pixels, pixels), Image.Resampling.LANCZOS).save(filename)

    subprocess.run(
        ["iconutil", "-c", "icns", str(iconset), "-o", str(ICONS / "seigyo.icns")],
        check=True,
    )
    shutil.rmtree(iconset)
    print(f"generated code-native Sei icon: {ICONS / 'seigyo.icns'}")


if __name__ == "__main__":
    main()

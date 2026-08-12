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
    # Current macOS expects an opaque, full-bleed square background and applies
    # the platform mask itself. A transparent pre-rounded tile is normalized as
    # legacy artwork and can appear inset inside an extra Finder container.
    canvas = Image.new("RGBA", (SIZE, SIZE), INK)

    draw = ImageDraw.Draw(canvas)

    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((80, 92, 944, 906), fill=INK_GLOW)
    canvas.alpha_composite(glow.filter(ImageFilter.GaussianBlur(135)))
    draw = ImageDraw.Draw(canvas)

    # The orbit matches the same controlled-queue gesture used by the live mascot.
    orbit_box = (86, 156, 938, 884)
    draw.arc(orbit_box, start=18, end=298, fill=MINT, width=32)
    dot_angle = math.radians(18)
    center_x = (orbit_box[0] + orbit_box[2]) / 2
    center_y = (orbit_box[1] + orbit_box[3]) / 2
    radius_x = (orbit_box[2] - orbit_box[0]) / 2
    radius_y = (orbit_box[3] - orbit_box[1]) / 2
    dot_x = round(center_x + math.cos(dot_angle) * radius_x)
    dot_y = round(center_y + math.sin(dot_angle) * radius_y)
    draw.ellipse((dot_x - 28, dot_y - 28, dot_x + 28, dot_y + 28), fill=MINT)

    key_shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(key_shadow).rounded_rectangle((242, 270, 782, 810), radius=122, fill=(0, 0, 0, 105))
    canvas.alpha_composite(key_shadow.filter(ImageFilter.GaussianBlur(22)))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((242, 244, 782, 784), radius=122, fill=IVORY, outline=IVORY_EDGE, width=8)

    eye_y = 564
    for eye_x in (414, 610):
        draw.ellipse((eye_x - 25, eye_y - 32, eye_x + 25, eye_y + 32), fill=INK)

    rounded_line(draw, [(397, 428), (512, 313), (627, 428)], MINT, 38)
    return canvas


def render_sei_small(pixels: int) -> Image.Image:
    """Render a faithful, simplified Sei for Finder list sizes."""
    working_size = 256
    canvas = Image.new("RGBA", (working_size, working_size), (11, 28, 48, 255))
    draw = ImageDraw.Draw(canvas)

    # Keep the orbit subordinate at small sizes. The prior oversized ring made
    # the 16 px icon resemble a generic aqua badge instead of Sei.
    draw.arc((30, 35, 226, 221), start=25, end=305, fill=MINT, width=10)
    draw.ellipse((207, 72, 223, 88), fill=MINT)

    # Preserve the recognizable key-face silhouette with enough navy around it
    # to match the full-size app icon.
    draw.rounded_rectangle(
        (69, 57, 187, 201),
        radius=30,
        fill=IVORY,
        outline=IVORY_EDGE,
        width=4,
    )
    for eye_x in (109, 147):
        draw.ellipse((eye_x - 7, 145, eye_x + 7, 165), fill=INK)
    rounded_line(draw, [(98, 119), (128, 89), (158, 119)], MINT, 12)

    rendered = canvas.resize((pixels, pixels), Image.Resampling.LANCZOS)
    return rendered


def validate_alpha_footprint(image: Image.Image, label: str) -> None:
    """Reject icons that macOS could normalize as transparent legacy artwork."""
    alpha = image.getchannel("A")
    if alpha.getextrema() != (255, 255):
        raise ValueError(f"{label} must use an opaque, full-bleed macOS background")


def main() -> None:
    image = render_sei_icon()
    validate_alpha_footprint(image, "1024 px icon")
    validate_alpha_footprint(render_sei_small(16), "16 px icon")
    validate_alpha_footprint(render_sei_small(32), "32 px icon")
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
            rendered = render_sei_small(pixels) if points <= 32 else image.resize(
                (pixels, pixels), Image.Resampling.LANCZOS
            )
            rendered.save(filename)

    subprocess.run(
        ["iconutil", "-c", "icns", str(iconset), "-o", str(ICONS / "seigyo.icns")],
        check=True,
    )
    shutil.rmtree(iconset)
    print(f"generated code-native Sei icon: {ICONS / 'seigyo.icns'}")


if __name__ == "__main__":
    main()

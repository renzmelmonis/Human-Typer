from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from build_icon import render_sei_icon, render_sei_small, validate_alpha_footprint


class IconAlphaTests(unittest.TestCase):
    def test_large_icon_uses_full_bleed_opaque_background(self) -> None:
        icon = render_sei_icon()

        validate_alpha_footprint(icon, "large test icon")
        self.assertEqual(icon.getchannel("A").getextrema(), (255, 255))

    def test_small_finder_icons_use_full_bleed_opaque_background(self) -> None:
        for size in (16, 32, 64):
            with self.subTest(size=size):
                icon = render_sei_small(size)
                validate_alpha_footprint(icon, f"{size} px test icon")
                self.assertEqual(icon.getpixel((0, 0))[3], 255)


if __name__ == "__main__":
    unittest.main()

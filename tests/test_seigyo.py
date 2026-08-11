from __future__ import annotations

import tempfile
import unittest
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import seigyo
import seigyo_engine


class FakePyAutoGUI:
    FAILSAFE = False
    PAUSE = 1.0

    def __init__(self) -> None:
        self.actions: list[tuple[str, str]] = []

    def write(self, value: str, interval: float = 0) -> None:
        self.actions.append(("write", value))

    def press(self, value: str) -> None:
        self.actions.append(("press", value))

    def keyDown(self, value: str) -> None:
        self.actions.append(("down", value))

    def keyUp(self, value: str) -> None:
        self.actions.append(("up", value))


class SeigyoTests(unittest.TestCase):
    def test_source_resource_path_points_to_project_assets(self) -> None:
        self.assertTrue(seigyo.resource_path("assets/icons/seigyo-128.png").is_file())

    def test_shortcut_configuration_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            shortcuts = seigyo.default_shortcuts()
            shortcuts["stop"] = "<cmd>+<shift>+x"
            seigyo.save_shortcuts(shortcuts, path)
            self.assertEqual(seigyo.load_shortcuts(path), shortcuts)

    def test_shortcut_validation_rejects_conflicts(self) -> None:
        shortcuts = seigyo.default_shortcuts()
        shortcuts["resume"] = shortcuts["pause"]
        self.assertEqual(seigyo.validate_shortcuts(shortcuts), "Each action must have a unique shortcut.")

    def test_shortcut_label_uses_macos_symbols(self) -> None:
        self.assertEqual(seigyo.shortcut_label("<ctrl>+<alt>+s"), "⌃⌥S")

    def test_default_shortcuts_have_unique_macos_signatures(self) -> None:
        signatures = {
            seigyo.mac_shortcut_signature(shortcut) for shortcut in seigyo.default_shortcuts().values()
        }
        self.assertEqual(len(signatures), len(seigyo.default_shortcuts()))
        self.assertEqual(seigyo.mac_shortcut_signature("<ctrl>+<alt>+s")[1], 1)

    def test_load_script_reads_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.txt"
            path.write_text("controlled rhythm — 制御", encoding="utf-8")
            self.assertEqual(seigyo.load_script(str(path)), "controlled rhythm — 制御")

    def test_fifo_sender_keeps_character_order(self) -> None:
        fake = FakePyAutoGUI()
        original = seigyo_engine.pyautogui
        seigyo_engine.pyautogui = fake
        try:
            typer = seigyo.HumanTyper(
                "Ab\n",
                seigyo.Settings(
                    wpm=400,
                    max_pause=0,
                    start_delay=0,
                    think_chance=0,
                    false_start_chance=0,
                    typo_chance=0,
                ),
            )
            typer.run()
        finally:
            seigyo_engine.pyautogui = original

        self.assertEqual(
            fake.actions,
            [
                ("down", "shift"),
                ("press", "a"),
                ("up", "shift"),
                ("write", "b"),
                ("press", "enter"),
            ],
        )


if __name__ == "__main__":
    unittest.main()

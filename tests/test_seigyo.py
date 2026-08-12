from __future__ import annotations

import tempfile
import threading
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import seigyo
import seigyo_engine
from seigyo_preferences import GeneratedPreferences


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


class FakeBootSequence:
    def __init__(self) -> None:
        self.destroyed = False

    def destroy(self) -> None:
        self.destroyed = True


class FakeRoot:
    def __init__(self) -> None:
        self.background = ""

    def configure(self, *, bg: str) -> None:
        self.background = bg


class FakeShell:
    def __init__(self) -> None:
        self.mapped = False

    def grid(self, **_kwargs: object) -> None:
        self.mapped = True


class FakeVariable:
    def __init__(self, value: object) -> None:
        self.value = value

    def get(self) -> object:
        return self.value

    def set(self, value: object) -> None:
        self.value = value


class FakeSounds:
    def __init__(self) -> None:
        self.played: list[str] = []

    def play(self, cue: str) -> None:
        self.played.append(cue)


class SeigyoTests(unittest.TestCase):
    def test_begin_callback_has_direct_engine_readiness_check(self) -> None:
        self.assertIs(seigyo.ensure_pyautogui_ready, seigyo_engine.ensure_pyautogui_ready)

        ui = seigyo.HumanTyperUI.__new__(seigyo.HumanTyperUI)
        ui.worker = None
        ui.wpm_var = FakeVariable("150")
        ui.max_pause_var = FakeVariable("1.0")
        ui.start_delay_var = FakeVariable("2")
        ui.wpm_slider_var = FakeVariable(150)
        ui.think_enabled_var = FakeVariable(True)
        ui.false_start_enabled_var = FakeVariable(True)
        ui.typo_enabled_var = FakeVariable(True)
        ui.playback_mode_var = FakeVariable("generated_actions")
        ui.generated_preferences = GeneratedPreferences()
        ui.countdown_var = FakeVariable("")
        ui.sounds = FakeSounds()
        ui._get_script_text = lambda: "Begin works directly."
        ui._set_progress = lambda *_args: None
        ui._set_running_state = lambda running: setattr(ui, "direct_running", running)
        ui._signal = lambda *_args: None
        ui._set_status = lambda *_args: None

        class FakeTyper:
            def __init__(self, **_kwargs: object) -> None:
                pass

            def run(self) -> None:
                pass

        class FakeThread:
            def __init__(self, **_kwargs: object) -> None:
                self.started = False

            def start(self) -> None:
                self.started = True

        with (
            patch.object(seigyo, "ensure_pyautogui_ready") as readiness,
            patch.object(seigyo, "HumanTyper", FakeTyper),
            patch.object(seigyo.threading, "Thread", FakeThread),
        ):
            ui.start()

        readiness.assert_called_once_with()
        self.assertTrue(ui.direct_running)
        self.assertTrue(ui.worker.started)
        self.assertEqual(ui.sounds.played, ["start"])

    def test_boot_handoff_waits_for_animation_and_loading(self) -> None:
        ui = seigyo.HumanTyperUI.__new__(seigyo.HumanTyperUI)
        boot = FakeBootSequence()
        ui.boot_sequence = boot
        ui.boot_animation_complete = True
        ui.application_ready = False
        ui.root = FakeRoot()
        ui.app_shell = FakeShell()
        ui.header_mascot = None
        ui._signal = lambda *_args: None

        ui._finish_boot_if_ready()
        self.assertFalse(boot.destroyed)
        self.assertFalse(ui.app_shell.mapped)

        ui.application_ready = True
        ui._finish_boot_if_ready()
        self.assertTrue(boot.destroyed)
        self.assertTrue(ui.app_shell.mapped)
        self.assertIsNone(ui.boot_sequence)
        self.assertEqual(ui.root.background, ui.BG)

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
            with patch.object(seigyo_engine, "macos_accessibility_is_trusted", return_value=True):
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

    def test_resume_inherits_the_configured_start_delay(self) -> None:
        fake = FakePyAutoGUI()
        pause_event = threading.Event()
        pause_event.set()
        original = seigyo_engine.pyautogui
        seigyo_engine.pyautogui = fake
        try:
            with patch.object(seigyo_engine, "macos_accessibility_is_trusted", return_value=True):
                typer = seigyo.HumanTyper(
                    "x",
                    seigyo.Settings(start_delay=2.5),
                    pause_event=pause_event,
                )
            with (
                patch.object(typer, "_wait_while_paused", return_value=True),
                patch.object(typer, "_countdown") as countdown,
            ):
                typer._block_if_paused()
        finally:
            seigyo_engine.pyautogui = original

        countdown.assert_called_once_with(2.5)

    def test_untrusted_macos_accessibility_blocks_typing_with_guidance(self) -> None:
        fake = FakePyAutoGUI()
        original = seigyo_engine.pyautogui
        seigyo_engine.pyautogui = fake
        try:
            with patch.object(seigyo_engine, "macos_accessibility_is_trusted", return_value=False):
                with self.assertRaisesRegex(RuntimeError, "Accessibility"):
                    seigyo_engine.ensure_pyautogui_ready()
        finally:
            seigyo_engine.pyautogui = original

    def test_readiness_check_does_not_reopen_system_settings(self) -> None:
        fake = FakePyAutoGUI()
        original = seigyo_engine.pyautogui
        seigyo_engine.pyautogui = fake
        try:
            with patch.object(
                seigyo_engine,
                "macos_accessibility_is_trusted",
                return_value=True,
            ) as accessibility:
                seigyo_engine.ensure_pyautogui_ready()
        finally:
            seigyo_engine.pyautogui = original

        accessibility.assert_called_once_with(prompt=False)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import seigyo_engine
from seigyo_actions import (
    ActionKind,
    ActionScriptError,
    PlaybackMode,
    compile_action_script,
    scan_action_annotations,
)
from seigyo_ai import (
    build_action_budget,
    build_full_prompt,
    describe_action_control,
    source_fidelity_issue,
    validate_ai_result,
)
from seigyo_engine import HumanTyper, Settings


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


def action_script(source: str, body: str) -> str:
    return body


class ActionScriptTests(unittest.TestCase):
    def test_full_action_language_reconstructs_exact_source(self) -> None:
        source = "So here's what happened:\nI jumped in the pool $"
        enhanced = action_script(
            source,
            "So "
            '[[sg:pause ms=120 reason="forming the explanation"]]'
            "here's what happened:\n"
            '[[sg:false-start text="Actually, " pause_ms=200 reason="reframing the sentence"]]'
            "I "
            '[[sg:mistype wrong="jmuped" correct="jumped" pause_ms=180 reason="letter transposition"]]'
            " in the "
            '[[sg:pace factor=0.82 reason="slower phrase"]]'
            "pool"
            '[[sg:pace factor=1.0 reason="normal cadence resumes"]]'
            " "
            '[[sg:key value="$" pre_ms=90 reason="Shift+4 reach"]]',
        )

        compiled = compile_action_script(enhanced, 1.0)

        self.assertEqual(compiled.canonical_text, source)
        self.assertEqual(compiled.estimated_added_delay_ms, 590)
        counts = compiled.action_counts()
        self.assertEqual(counts[ActionKind.PAUSE], 1)
        self.assertEqual(counts[ActionKind.MISTYPE], 1)
        self.assertEqual(counts[ActionKind.FALSE_START], 1)
        self.assertEqual(counts[ActionKind.KEY], 1)
        self.assertEqual(counts[ActionKind.PACE], 2)

    def test_headerless_action_script_is_accepted_and_duration_limit_is_enforced(self) -> None:
        self.assertEqual(compile_action_script("Plain text", 1.0).canonical_text, "Plain text")
        source = "Wait."
        enhanced = action_script(
            source,
            'Wait[[sg:pause ms=1001 reason="too long"]].',
        )
        with self.assertRaisesRegex(ActionScriptError, "current Max pause"):
            compile_action_script(enhanced, 1.0)

    def test_legacy_hash_header_is_ignored_without_fidelity_errors(self) -> None:
        legacy = '[[sg:script version=1 source_sha256="deadbeef"]]Changed text'
        self.assertEqual(compile_action_script(legacy, 1.0).canonical_text, "Changed text")

    def test_literal_action_prefix_can_be_escaped(self) -> None:
        source = "Show [[sg: literally."
        enhanced = action_script(source, "Show \\[[sg: literally.")
        self.assertEqual(
            compile_action_script(enhanced, 1.0).canonical_text,
            source,
        )

    def test_annotation_scanner_marks_valid_and_invalid_actions(self) -> None:
        text = (
            'A[[sg:pause ms=100 reason="thinking"]]B '
            '[[sg:pause ms=nope reason="broken"]]'
        )
        annotations = scan_action_annotations(text, 1.0)
        self.assertEqual([item.kind for item in annotations], [ActionKind.PAUSE, ActionKind.INVALID])
        self.assertTrue(annotations[1].error)

    def test_prompt_appends_source_exactly_without_metadata_header(self) -> None:
        source = "First line\n  indented $ value"
        prompt = build_full_prompt(source, 132, 1.5)
        self.assertTrue(prompt.endswith(source))
        self.assertNotIn("source_sha256", prompt)
        self.assertNotIn("version=", prompt)
        self.assertIn("Baseline cadence: 132 words per minute", prompt)
        self.assertIn("Maximum explicit delay: 1500 ms", prompt)
        self.assertIn("SOURCE-SPECIFIC ACTION BUDGET", prompt)
        self.assertNotIn("[ ACTION BUDGET CALCULATED WHEN COPIED ]", prompt)
        self.assertIn("Put at least half of all controls inside sentences", prompt)
        self.assertIn("REPLACEMENT SEMANTICS — CRITICAL EXAMPLES", prompt)
        self.assertIn("mistype already contributes", prompt)
        self.assertIn("FINAL COMPLIANCE GATE", prompt)
        self.assertIn("The lower bounds are required", prompt)
        self.assertIn("TYPIST PERSONA — WRITE THE RHYTHM LIKE THIS PERSON", prompt)
        self.assertIn("thoughtful high-school student", prompt)
        self.assertIn("stop inside a difficult word", prompt)
        self.assertIn("Avoid one unchanging cadence", prompt)
        self.assertIn("pausing every fixed number of characters", prompt)

    def test_action_budget_scales_with_source_length(self) -> None:
        short_budget = build_action_budget("one short sentence")
        long_budget = build_action_budget("word " * 250)
        self.assertIn("3 words", short_budget)
        self.assertIn("250 words", long_budget)
        self.assertIn("Aim for roughly 10–15 total tags", short_budget)
        self.assertIn("Aim for roughly 52–95 total tags", long_budget)

    def test_fidelity_validation_needs_no_hash_or_version(self) -> None:
        self.assertIsNone(source_fidelity_issue("Curiosity", "Curiosity"))
        issue = source_fidelity_issue("Curiosity", "?Curiosity")
        self.assertIn("line 1, column 1", issue)
        self.assertIn("No hash or version header is required", issue)

    def test_ai_result_accepts_plain_markup_and_strips_code_fences(self) -> None:
        result, compiled = validate_ai_result(
            '```text\nHello[[sg:pause ms=50 reason="thinking"]] world\n```',
            1.0,
        )
        self.assertTrue(result.startswith("Hello"))
        self.assertEqual(compiled.canonical_text, "Hello world")

    def test_ai_result_preserves_unwrapped_edge_whitespace(self) -> None:
        result, compiled = validate_ai_result("  Hello\n", 1.0)
        self.assertEqual(result, "  Hello\n")
        self.assertEqual(compiled.canonical_text, "  Hello\n")

    def test_compact_control_description_is_semantic(self) -> None:
        title, detail, reason = describe_action_control(
            '[[sg:key value="c" pre_ms=50 reason="nearby key"]]',
            1.0,
        )
        self.assertEqual(title, "Key action")
        self.assertEqual(detail, "Write “c” after 0.05s of preparation")
        self.assertEqual(reason, "nearby key")


class ActionPlaybackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = FakePyAutoGUI()
        self.original_pyautogui = seigyo_engine.pyautogui
        seigyo_engine.pyautogui = self.fake

    def tearDown(self) -> None:
        seigyo_engine.pyautogui = self.original_pyautogui

    def _typer(self, enhanced: str, source: str, mode: PlaybackMode) -> HumanTyper:
        compiled = compile_action_script(enhanced, 1.0)
        with patch.object(seigyo_engine, "macos_accessibility_is_trusted", return_value=True):
            return HumanTyper(
                source,
                Settings(
                    wpm=400,
                    max_pause=1.0,
                    start_delay=0,
                    think_chance=0,
                    false_start_chance=0,
                    typo_chance=0,
                ),
                compiled_script=compiled,
                playback_mode=mode,
            )

    def test_text_actions_type_temporary_errors_then_exact_final_text(self) -> None:
        source = "the$"
        enhanced = action_script(
            source,
            '[[sg:false-start text="Well " pause_ms=0 reason="opening hesitation"]]'
            '[[sg:mistype wrong="teh" correct="the" pause_ms=0 reason="transposition"]]'
            '[[sg:key value="$" pre_ms=0 reason="Shift+4 reach"]]',
        )
        typer = self._typer(enhanced, source, PlaybackMode.TEXT_ACTIONS)

        with patch.object(seigyo_engine.time, "sleep"):
            typer.run()

        self.assertEqual("".join(typer.buf), source)
        self.assertEqual(
            self.fake.actions,
            [("down", "shift"), ("press", "w"), ("up", "shift")]
            + [("write", char) for char in "ell "]
            + [("press", "backspace")] * 5
            + [("write", char) for char in "teh"]
            + [("press", "backspace")] * 3
            + [("write", char) for char in "the$"]
        )

    def test_off_mode_ignores_authored_actions_and_types_canonical_text(self) -> None:
        source = "the$"
        enhanced = action_script(
            source,
            '[[sg:mistype wrong="teh" correct="the" pause_ms=0 reason="transposition"]]'
            '[[sg:key value="$" pre_ms=0 reason="Shift+4 reach"]]',
        )
        typer = self._typer(enhanced, source, PlaybackMode.OFF)

        with patch.object(seigyo_engine.time, "sleep"):
            typer.run()

        self.assertEqual(self.fake.actions, [("write", char) for char in source])
        self.assertEqual("".join(typer.buf), source)

    def test_both_mode_executes_text_actions_and_generated_behavior(self) -> None:
        source = "ok"
        enhanced = 'o[[sg:pause ms=0 reason="brief thought"]]k'
        typer = self._typer(enhanced, source, PlaybackMode.BOTH)
        with (
            patch.object(seigyo_engine.time, "sleep"),
            patch.object(typer, "_maybe_false_start") as generated_false_start,
        ):
            typer.run()
        self.assertEqual(generated_false_start.call_count, 2)
        self.assertEqual("".join(typer.buf), source)


if __name__ == "__main__":
    unittest.main()

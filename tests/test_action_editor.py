from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from seigyo_action_editor import build_control_directive
from seigyo_actions import compile_action_script


class ActionEditorTests(unittest.TestCase):
    def test_manual_mistake_control_preserves_correct_text(self) -> None:
        directive = build_control_directive(
            "mistype",
            {
                "wrong": "teh",
                "correct": "the",
                "pause_ms": "280",
                "reason": "transposed letters",
            },
            1.0,
        )
        self.assertEqual(compile_action_script(directive, 1.0).canonical_text, "the")

    def test_manual_control_escapes_quotes_and_backslashes(self) -> None:
        directive = build_control_directive(
            "false-start",
            {
                "text": 'say "hi" \\',
                "pause_ms": "250",
                "reason": "rephrasing",
            },
            1.0,
        )
        action = compile_action_script(directive, 1.0).actions[0]
        self.assertEqual(action.text, 'say "hi" \\')

    def test_manual_control_obeys_current_max_pause(self) -> None:
        with self.assertRaises(ValueError):
            build_control_directive(
                "pause",
                {"ms": "1500", "reason": "too long"},
                1.0,
            )


if __name__ == "__main__":
    unittest.main()

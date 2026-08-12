from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from seigyo_preferences import GeneratedPreferences, load_generated_preferences, save_generated_preferences


class GeneratedPreferencesTests(unittest.TestCase):
    def test_behavior_preferences_round_trip_custom_expressions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "generated-actions.json"
            expected = GeneratedPreferences(
                think_chance=0.02,
                false_start_chance=0.04,
                typo_chance=0.01,
                delayed_fix_chance=0.75,
                expressions=("AHHHH", "let me think"),
            )
            save_generated_preferences(expected, path)
            self.assertEqual(load_generated_preferences(path), expected)

    def test_empty_expression_pool_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "generated-actions.json"
            expected = GeneratedPreferences(expressions=())
            save_generated_preferences(expected, path)
            self.assertEqual(load_generated_preferences(path).expressions, ())


if __name__ == "__main__":
    unittest.main()

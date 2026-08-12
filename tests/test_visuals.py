from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from seigyo_visuals import SoundManager


class SoundManagerTests(unittest.TestCase):
    def test_macos_playback_uses_prepared_native_player(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            sound = Path(directory) / "boot.wav"
            sound.touch()
            player = MagicMock()
            with (
                patch("seigyo_visuals.sys.platform", "darwin"),
                patch("seigyo_visuals.resource_path", return_value=sound),
                patch.object(SoundManager, "_load_macos_player", return_value=player) as load,
                patch("seigyo_visuals.threading.Thread") as thread,
            ):
                SoundManager(lambda: True).play("boot")

            load.assert_called_once_with("boot")
            player.setCurrentTime_.assert_called_once_with(0.0)
            player.play.assert_called_once_with()
            thread.assert_not_called()


if __name__ == "__main__":
    unittest.main()

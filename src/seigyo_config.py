"""Shared identity, defaults, and resource lookup for Seigyo."""

from __future__ import annotations

import sys
from pathlib import Path

APP_NAME = "Seigyo"
APP_VERSION = "1.2.2"

SHORTCUT_ACTIONS = {
    "start": ("Start sequence", "<ctrl>+<alt>+s"),
    "pause": ("Pause sequence", "<ctrl>+<alt>+p"),
    "resume": ("Resume sequence", "<ctrl>+<alt>+r"),
    "stop": ("Stop sequence", "<ctrl>+<alt>+x"),
    "show": ("Show Seigyo", "<ctrl>+<alt>+o"),
}

DEFAULT_SCRIPT = """Seigyo sends text to the focused window one key action at a time.

Each character, enter key, tab key, and correction joins a controlled queue before it is sent. Sei keeps the rhythm natural while the order stays precise.
"""


def resource_path(relative: str) -> Path:
    """Resolve project assets both from source and a PyInstaller bundle."""
    source_root = Path(__file__).resolve().parents[1]
    base = Path(getattr(sys, "_MEIPASS", source_root))
    return base / relative

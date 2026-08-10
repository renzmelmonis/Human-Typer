#!/usr/bin/env python3
"""Seigyo — human rhythm, under control.

Seigyo simulates human typing into the active window with:
- FIFO key-action sending
- variable typing speed
- thinking pauses
- false starts
- typos and later corrections

Note: this sends real keystrokes. Focus the target window before starting.
"""

from __future__ import annotations

import math
import os
import json
import random
import queue
import shutil
import string
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

if getattr(sys, "frozen", False):
    bundle_root = Path(getattr(sys, "_MEIPASS"))
    os.environ["TCL_LIBRARY"] = str(bundle_root / "tcl8.6")
    os.environ["TK_LIBRARY"] = str(bundle_root / "tk8.6")

import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter import ttk

try:
    import pyautogui
except ImportError:  # pragma: no cover - runtime dependency
    pyautogui = None

try:
    from pynput import keyboard as pynput_keyboard
except ImportError:  # pragma: no cover - runtime dependency
    pynput_keyboard = None

try:
    if sys.platform == "darwin":
        from AppKit import (
            NSEvent,
            NSEventMaskKeyDown,
            NSEventModifierFlagCommand,
            NSEventModifierFlagControl,
            NSEventModifierFlagOption,
            NSEventModifierFlagShift,
        )
    else:  # pragma: no cover - platform-specific import
        NSEvent = None
except ImportError:  # pragma: no cover - runtime dependency
    NSEvent = None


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


def settings_path() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME / "settings.json"
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA", Path.home())) / APP_NAME / "settings.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP_NAME.lower() / "settings.json"


def default_shortcuts() -> dict[str, str]:
    return {action: details[1] for action, details in SHORTCUT_ACTIONS.items()}


def load_shortcuts(path: Path | None = None) -> dict[str, str]:
    shortcuts = default_shortcuts()
    config_path = path or settings_path()
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        stored = payload.get("shortcuts", {})
        if isinstance(stored, dict):
            for action in shortcuts:
                value = stored.get(action)
                if isinstance(value, str) and value.strip():
                    shortcuts[action] = value.strip().lower()
    except (OSError, ValueError, TypeError):
        pass
    return shortcuts


def save_shortcuts(shortcuts: dict[str, str], path: Path | None = None) -> None:
    config_path = path or settings_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "shortcuts": shortcuts}
    config_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def shortcut_label(shortcut: str) -> str:
    symbols = {
        "<ctrl>": "⌃",
        "<alt>": "⌥",
        "<shift>": "⇧",
        "<cmd>": "⌘",
    }
    parts = shortcut.lower().split("+")
    rendered = [symbols.get(part, part.strip("<>").upper()) for part in parts]
    return "".join(rendered)


def validate_shortcuts(shortcuts: dict[str, str]) -> str | None:
    values = list(shortcuts.values())
    if len(values) != len(set(values)):
        return "Each action must have a unique shortcut."
    for action, value in shortcuts.items():
        if not any(modifier in value for modifier in ("<ctrl>", "<alt>", "<cmd>")):
            return f"{SHORTCUT_ACTIONS[action][0]} needs Control, Option, or Command."
    return None


MAC_KEY_CODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7,
    "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16,
    "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "9": 25, "7": 26, "8": 28, "0": 29, "o": 31, "u": 32, "i": 34,
    "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
    "<enter>": 36,
    "<tab>": 48,
    "<space>": 49,
    "<home>": 115,
    "<end>": 119,
    "<left>": 123,
    "<right>": 124,
    "<down>": 125,
    "<up>": 126,
    **{f"<f{number}>": code for number, code in enumerate((0, 122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111), start=0) if number},
}


def mac_shortcut_signature(shortcut: str) -> tuple[int, int]:
    """Convert a saved shortcut to AppKit modifier flags and a virtual key code."""
    parts = shortcut.lower().split("+")
    terminal = parts[-1]
    if terminal not in MAC_KEY_CODES:
        raise ValueError(f"Unsupported macOS shortcut key: {terminal}")
    modifier_flags = 0
    modifier_map = {
        "<ctrl>": NSEventModifierFlagControl if NSEvent is not None else 1 << 18,
        "<alt>": NSEventModifierFlagOption if NSEvent is not None else 1 << 19,
        "<shift>": NSEventModifierFlagShift if NSEvent is not None else 1 << 17,
        "<cmd>": NSEventModifierFlagCommand if NSEvent is not None else 1 << 20,
    }
    for modifier in parts[:-1]:
        modifier_flags |= int(modifier_map.get(modifier, 0))
    return modifier_flags, MAC_KEY_CODES[terminal]


def clamp(n: float, lo: float, hi: float) -> float:
    return lo if n < lo else hi if n > hi else n


def ensure_pyautogui_ready() -> None:
    if pyautogui is None:
        raise RuntimeError("pyautogui is required. Install with: pip install pyautogui")
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.0


class StopTyping(Exception):
    pass


@dataclass
class Settings:
    wpm: int = 150
    max_pause: float = 1.0
    think_chance: float = 0.007           # chance to pause briefly on any char
    false_start_chance: float = 0.006     # chance at word boundaries
    typo_chance: float = 0.003            # chance to type a wrong character
    delayed_fix_chance: float = 0.55     # of typos: fix later vs immediate
    seed: int | None = None
    start_delay: float = 2            # delay in seconds before typing starts


@dataclass(frozen=True)
class KeyAction:
    kind: str
    value: str = ""


class HumanTyper:
    def __init__(
        self,
        script: str,
        settings: Settings,
        pause_event: threading.Event | None = None,
        stop_event: threading.Event | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        countdown_callback: Callable[[float], None] | None = None,
    ):
        ensure_pyautogui_ready()

        self.script = script
        self.s = settings
        self.pause_event = pause_event
        self.stop_event = stop_event
        self.progress_callback = progress_callback
        self.countdown_callback = countdown_callback
        self._last_progress_emit = 0.0

        if self.s.seed is not None:
            random.seed(self.s.seed)

        # Buffer is the "current document"
        self.buf: list[str] = []

        # Pending typo correction:
        # (mistake_pos_in_buf, correct_char, fix_after_n_more_chars)
        self.pending_fix: tuple[int, str, int] | None = None
        self.key_actions: queue.Queue[KeyAction] = queue.Queue()

        # Base delay per character derived from WPM (approx 5 chars per word)
        self.base_char_delay = 60.0 / (max(1, self.s.wpm) * 5)

        self.false_starts = [
            "uh", "wait", "okay", "so", "actually", "maybe", "no", "hmm",
            "listen", "look", "hold on", "just", "fine"
        ]

    def _send_char(self, c: str) -> None:
        self.key_actions.put(KeyAction("char", c))
        self._drain_key_actions()

    def _send_backspace(self) -> None:
        self.key_actions.put(KeyAction("backspace"))
        self._drain_key_actions()

    def _drain_key_actions(self) -> None:
        while True:
            self._check_stop()
            self._block_if_paused()
            try:
                action = self.key_actions.get_nowait()
            except queue.Empty:
                return

            try:
                if action.kind == "char":
                    self._press_char(action.value)
                elif action.kind == "backspace":
                    pyautogui.press("backspace")
            finally:
                self.key_actions.task_done()

    def _press_char(self, c: str) -> None:
        if c == "\r":
            return
        if c == "\n":
            pyautogui.press("enter")
            return
        if c == "\t":
            pyautogui.press("tab")
            return
        if c in string.ascii_uppercase:
            pyautogui.keyDown("shift")
            pyautogui.press(c.lower())
            pyautogui.keyUp("shift")
            return
        pyautogui.write(c, interval=0)

    def _check_stop(self) -> None:
        if self.stop_event is not None and self.stop_event.is_set():
            raise StopTyping()

    def _block_if_paused(self) -> None:
        while self.pause_event is not None and self.pause_event.is_set():
            self._check_stop()
            time.sleep(0.05)

    def _wait(self, seconds: float) -> None:
        remaining = max(0.0, seconds)
        while remaining > 0:
            self._check_stop()
            self._block_if_paused()
            step = min(0.05, remaining)
            time.sleep(step)
            remaining -= step

    def _sleep(self, seconds: float) -> None:
        self._wait(clamp(seconds, 0.0, self.s.max_pause))

    def update_wpm(self, wpm: int) -> None:
        wpm = max(1, int(wpm))
        self.s.wpm = wpm
        self.base_char_delay = 60.0 / (wpm * 5)

    def _report_progress(self, current: int, total: int) -> None:
        if self.progress_callback is None:
            return
        now = time.monotonic()
        if current == total or now - self._last_progress_emit >= 0.1:
            self._last_progress_emit = now
            self.progress_callback(current, total)

    def _countdown(self, seconds: float) -> None:
        remaining = max(0.0, seconds)
        if self.countdown_callback is not None and remaining == 0.0:
            self.countdown_callback(0.0)
            return

        while remaining > 0:
            self._check_stop()
            self._block_if_paused()
            if self.countdown_callback is not None:
                self.countdown_callback(remaining)
            step = min(0.1, remaining)
            time.sleep(step)
            remaining -= step

        if self.countdown_callback is not None:
            self.countdown_callback(0.0)

    def _char_delay(self, c: str) -> float:
        # Jitter around base delay; punctuation tends to slow people down.
        jitter = random.uniform(0.45, 1.75)
        delay = self.base_char_delay * jitter

        if c in ",;:":
            delay += random.uniform(0.05, 0.35)
        elif c in ".?!":
            delay += random.uniform(0.10, 0.65)
        elif c == "\n":
            delay += random.uniform(0.15, 1.10)

        return clamp(delay, 0.01, self.s.max_pause)

    def _think_pause(self, c: str) -> None:
        # Occasional "thinking" pauses, stronger at sentence/paragraph boundaries.
        if random.random() < self.s.think_chance:
            self._sleep(random.uniform(0.15, 2.5))

        if c in ".?!" and random.random() < 0.30:
            self._sleep(random.uniform(0.6, 5.5))

        if c == "\n" and random.random() < 0.35:
            self._sleep(random.uniform(0.6, 6.0))

        # Rare longer pause, still capped
        if random.random() < 0.01:
            self._sleep(random.uniform(6.0, self.s.max_pause))

    def _type_char(self, c: str) -> None:
        self._check_stop()
        self._block_if_paused()
        self.buf.append(c)
        self._send_char(c)
        self._sleep(self._char_delay(c))
        self._think_pause(c)

    def _backspace(self, n: int) -> None:
        n = min(n, len(self.buf))
        for _ in range(n):
            self._check_stop()
            self._block_if_paused()
            if not self.buf:
                return
            self.buf.pop()
            self._send_backspace()
            self._sleep(clamp(random.uniform(0.03, 0.20), 0.01, self.s.max_pause))

    def _maybe_false_start(self) -> None:
        # Trigger only at plausible boundaries (start or after whitespace/newline)
        if not self.buf or self.buf[-1].isspace():
            if random.random() < self.s.false_start_chance:
                word = random.choice(self.false_starts)

                # Type it
                for ch in word:
                    self._type_char(ch)
                # Maybe add a space then pause like they're unsure
                if random.random() < 0.7:
                    self._type_char(" ")
                self._sleep(random.uniform(0.3, 3.2))
                # Erase it all (including the trailing space if we added one)
                self._backspace(len(word) + (1 if (len(self.buf) > 0 and self.buf[-1] == " ") else 0))

    def _wrong_char_for(self, correct: str) -> str:
        # Make a plausible typo: wrong letter, swapped case, or nearby-ish random
        if correct.isalpha():
            if random.random() < 0.25:
                return correct.swapcase()
            choices = string.ascii_lowercase if correct.islower() else string.ascii_uppercase
            wrong = random.choice(choices)
            return wrong if wrong != correct else random.choice(choices)
        if correct.isdigit():
            wrong = random.choice(string.digits)
            return wrong if wrong != correct else "0"
        # For punctuation/space/newlines, "typo" is less useful; just return correct
        return correct

    def _maybe_schedule_typo(self, correct_char: str) -> str:
        # Only typo letters/digits most of the time
        if not (correct_char.isalpha() or correct_char.isdigit()):
            return correct_char

        if random.random() >= self.s.typo_chance:
            return correct_char

        wrong = self._wrong_char_for(correct_char)

        # Immediate fix: type wrong, then backspace, then correct
        if random.random() > self.s.delayed_fix_chance:
            return wrong  # we'll fix immediately after typing it (handled in loop)
        else:
            # Delayed fix: remember where it happened; fix after a few more chars
            mistake_pos = len(self.buf)  # position where wrong char will land
            fix_after = random.randint(6, 28)
            self.pending_fix = (mistake_pos, correct_char, fix_after)
            return wrong

    def _maybe_apply_delayed_fix(self) -> None:
        if self.pending_fix is None:
            return

        mistake_pos, correct_char, fix_after = self.pending_fix

        # Count how many chars exist after mistake position
        tail_len = len(self.buf) - (mistake_pos + 1)
        if tail_len < fix_after:
            return

        # Do a very human thing: pause, then backspace a bunch, fix, retype tail
        self._sleep(random.uniform(0.4, 2.8))

        # Capture tail (what was typed after the mistaken char)
        tail = self.buf[mistake_pos + 1 :]

        # Backspace tail + wrong char
        self._backspace(len(tail) + 1)

        # Type correct char
        self._type_char(correct_char)

        # Retype tail
        for ch in tail:
            self._type_char(ch)

        # Done
        self.pending_fix = None

    def run(self) -> None:
        try:
            total_chars = len(self.script)
            self._report_progress(0, total_chars)

            if self.s.start_delay > 0:
                self._countdown(self.s.start_delay)
            elif self.countdown_callback is not None:
                self.countdown_callback(0.0)

            self.buf = []

            i = 0
            while i < len(self.script):
                self._check_stop()
                self._block_if_paused()
                c = self.script[i]

                # False starts at boundaries
                if c != "\n":
                    self._maybe_false_start()

                # Possibly create a typo
                out_c = self._maybe_schedule_typo(c)

                # Type char (possibly wrong)
                self._type_char(out_c)

                # Immediate correction path (if we typed wrong and didn't schedule delayed)
                if out_c != c and self.pending_fix is None:
                    # Small pause like "oops"
                    self._sleep(random.uniform(0.10, 1.25))
                    self._backspace(1)
                    self._type_char(c)

                # Maybe apply delayed fix if it's time
                self._maybe_apply_delayed_fix()

                i += 1
                self._report_progress(i, total_chars)

            # End pause like the person is done
            self._sleep(random.uniform(0.5, 3.0))
            self._report_progress(total_chars, total_chars)
        except StopTyping:
            return


def load_script(path: str | None) -> str:
    if not path:
        return DEFAULT_SCRIPT
    p = Path(path).expanduser()
    return p.read_text(encoding="utf-8")


class GlobalShortcutManager:
    """Own native/global key monitors and marshal actions onto Tk's UI thread."""

    def __init__(self, root: tk.Tk, callbacks: dict[str, Callable[[], None]]) -> None:
        self.root = root
        self.callbacks = callbacks
        self.listener: object | None = None
        self.global_monitor: object | None = None
        self.local_monitor: object | None = None
        self.native_handlers: tuple[Callable[..., object], Callable[..., object]] | None = None
        self.pending_actions: queue.SimpleQueue[str] = queue.SimpleQueue()
        self.native_bindings: dict[tuple[int, int], str] = {}
        self.root.after(30, self._dispatch_pending)

    def apply(self, shortcuts: dict[str, str]) -> str | None:
        self.stop()
        validation_error = validate_shortcuts(shortcuts)
        if validation_error:
            return validation_error

        if sys.platform == "darwin" and NSEvent is not None:
            return self._apply_macos(shortcuts)
        if pynput_keyboard is None:
            return "Global shortcuts require pynput. Reinstall Seigyo's dependencies."

        hotkeys: dict[str, Callable[[], None]] = {}
        for action, shortcut in shortcuts.items():
            callback = self.callbacks[action]
            hotkeys[shortcut] = lambda callback=callback: self.root.after(0, callback)
        try:
            self.listener = pynput_keyboard.GlobalHotKeys(hotkeys)
            self.listener.start()
        except (ValueError, OSError) as exc:
            self.listener = None
            return f"Could not register shortcuts: {exc}"
        return None

    def _apply_macos(self, shortcuts: dict[str, str]) -> str | None:
        try:
            self.native_bindings = {
                mac_shortcut_signature(shortcut): action for action, shortcut in shortcuts.items()
            }
        except ValueError as exc:
            return str(exc)

        modifier_mask = int(
            NSEventModifierFlagControl
            | NSEventModifierFlagOption
            | NSEventModifierFlagShift
            | NSEventModifierFlagCommand
        )

        def handle_event(event: object) -> None:
            if bool(event.isARepeat()):
                return
            signature = (int(event.modifierFlags()) & modifier_mask, int(event.keyCode()))
            action = self.native_bindings.get(signature)
            if action is not None:
                self.pending_actions.put(action)

        def handle_local_event(event: object) -> object:
            handle_event(event)
            return event

        self.native_handlers = (handle_event, handle_local_event)
        self.global_monitor = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            NSEventMaskKeyDown, handle_event
        )
        self.local_monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            NSEventMaskKeyDown, handle_local_event
        )
        if self.global_monitor is None or self.local_monitor is None:
            self.stop()
            return "Could not register native macOS shortcuts."
        return None

    def _dispatch_pending(self) -> None:
        try:
            while True:
                action = self.pending_actions.get_nowait()
                callback = self.callbacks.get(action)
                if callback is not None:
                    callback()
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(30, self._dispatch_pending)

    def stop(self) -> None:
        if NSEvent is not None:
            for monitor in (self.global_monitor, self.local_monitor):
                if monitor is not None:
                    NSEvent.removeMonitor_(monitor)
        self.global_monitor = None
        self.local_monitor = None
        self.native_handlers = None
        self.native_bindings = {}
        listener = self.listener
        self.listener = None
        if listener is not None:
            try:
                listener.stop()
            except (AttributeError, RuntimeError):
                pass


class ShortcutSettingsDialog:
    """Modal recorder for safe, human-readable global shortcut bindings."""

    MODIFIERS = {
        "Control_L": "<ctrl>",
        "Control_R": "<ctrl>",
        "Alt_L": "<alt>",
        "Alt_R": "<alt>",
        "Option_L": "<alt>",
        "Option_R": "<alt>",
        "Shift_L": "<shift>",
        "Shift_R": "<shift>",
        "Meta_L": "<cmd>",
        "Meta_R": "<cmd>",
        "Command": "<cmd>",
    }
    MODIFIER_ORDER = ("<ctrl>", "<alt>", "<shift>", "<cmd>")
    SPECIAL_KEYS = {
        "Return": "<enter>",
        "Tab": "<tab>",
        "space": "<space>",
        "Up": "<up>",
        "Down": "<down>",
        "Left": "<left>",
        "Right": "<right>",
        "Home": "<home>",
        "End": "<end>",
    }

    def __init__(
        self,
        parent: tk.Tk,
        shortcuts: dict[str, str],
        on_save: Callable[[dict[str, str]], str | None],
        on_cancel: Callable[[], None],
    ) -> None:
        self.parent = parent
        self.on_save = on_save
        self.on_cancel = on_cancel
        self.shortcuts = dict(shortcuts)
        self.recording_action: str | None = None
        self.pressed_modifiers: set[str] = set()
        self.buttons: dict[str, tk.Button] = {}
        self.closed = False

        self.window = tk.Toplevel(parent)
        self.window.title("Seigyo — Global Shortcuts")
        self.window.geometry("560x475")
        self.window.resizable(False, False)
        self.window.transient(parent)
        self.window.configure(bg="#ECE9E2")
        self.window.protocol("WM_DELETE_WINDOW", self.cancel)
        self.window.bind("<KeyPress>", self._on_key_press, add="+")
        self.window.bind("<KeyRelease>", self._on_key_release, add="+")
        self._build()
        self.window.update_idletasks()
        parent_x = parent.winfo_rootx()
        parent_y = parent.winfo_rooty()
        dialog_x = parent_x + max(0, (parent.winfo_width() - 560) // 2)
        dialog_y = parent_y + max(0, (parent.winfo_height() - 475) // 2)
        self.window.geometry(f"560x475+{dialog_x}+{dialog_y}")
        self.window.wait_visibility()
        self.window.lift()
        self.window.grab_set()
        self.window.focus_force()
        self.window.after_idle(self.window.lift)

    def _build(self) -> None:
        shell = tk.Frame(self.window, bg="#ECE9E2", padx=22, pady=20)
        shell.pack(fill="both", expand=True)
        tk.Label(
            shell,
            text="GLOBAL CONTROL SHORTCUTS",
            bg="#ECE9E2",
            fg="#287D6F",
            font=("Avenir Next", 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            shell,
            text="Control Seigyo from any app",
            bg="#ECE9E2",
            fg="#111827",
            font=("Avenir Next", 20, "bold"),
        ).pack(anchor="w", pady=(2, 2))
        tk.Label(
            shell,
            text="Select a binding, then press a modified key combination.\nShortcuts remain active while your target window has focus.",
            bg="#ECE9E2",
            fg="#697386",
            justify="left",
            font=("Avenir Next", 10),
        ).pack(anchor="w", pady=(0, 14))

        card = tk.Frame(shell, bg="#FAF8F2", highlightbackground="#D8D4CA", highlightthickness=1, padx=14, pady=8)
        card.pack(fill="x")
        for action, (label, _default) in SHORTCUT_ACTIONS.items():
            row = tk.Frame(card, bg="#FAF8F2", pady=5)
            row.pack(fill="x")
            tk.Label(row, text=label, bg="#FAF8F2", fg="#111827", font=("Avenir Next", 11)).pack(side="left")
            button = tk.Button(
                row,
                text=shortcut_label(self.shortcuts[action]),
                command=lambda action=action: self._begin_recording(action),
                bg="#DDF8EE",
                fg="#111827",
                activebackground="#72E0C3",
                activeforeground="#111827",
                highlightbackground="#DDF8EE",
                highlightcolor="#72E0C3",
                width=15,
                relief="flat",
                padx=8,
                pady=5,
                font=("Menlo", 10, "bold"),
            )
            button.pack(side="right")
            self.buttons[action] = button

        self.status_var = tk.StringVar(value="Select a shortcut to record it.")
        tk.Label(
            shell,
            textvariable=self.status_var,
            bg="#ECE9E2",
            fg="#697386",
            font=("Avenir Next", 10),
        ).pack(anchor="w", pady=(12, 12))

        actions = tk.Frame(shell, bg="#ECE9E2")
        actions.pack(fill="x")
        ttk.Button(actions, text="Reset defaults", command=self._reset_defaults).pack(side="left")
        ttk.Button(actions, text="Cancel", command=self.cancel).pack(side="right")
        ttk.Button(actions, text="Save shortcuts", style="Accent.TButton", command=self.save).pack(
            side="right", padx=(0, 8)
        )

    def _begin_recording(self, action: str) -> None:
        if self.recording_action is not None:
            self.buttons[self.recording_action].configure(text=shortcut_label(self.shortcuts[self.recording_action]))
        self.recording_action = action
        self.pressed_modifiers.clear()
        self.buttons[action].configure(text="Press keys…", bg="#72E0C3", highlightbackground="#72E0C3")
        self.status_var.set("Hold a modifier, then press a letter, number, arrow, or function key.")
        self.window.focus_force()

    def _terminal_key(self, event: tk.Event) -> str | None:
        if event.keysym in self.SPECIAL_KEYS:
            return self.SPECIAL_KEYS[event.keysym]
        if event.keysym.startswith("F") and event.keysym[1:].isdigit():
            return f"<{event.keysym.lower()}>"
        if len(event.keysym) == 1 and event.keysym.isalnum():
            return event.keysym.lower()
        character = (event.char or "").lower()
        if len(character) == 1 and character.isprintable() and not character.isspace():
            return character
        return None

    def _on_key_press(self, event: tk.Event) -> str | None:
        if self.recording_action is None:
            return None
        if event.keysym == "Escape":
            action = self.recording_action
            self.recording_action = None
            self.pressed_modifiers.clear()
            self.buttons[action].configure(
                text=shortcut_label(self.shortcuts[action]), bg="#DDF8EE", highlightbackground="#DDF8EE"
            )
            self.status_var.set("Recording cancelled.")
            return "break"
        modifier = self.MODIFIERS.get(event.keysym)
        if modifier:
            self.pressed_modifiers.add(modifier)
            return "break"
        terminal = self._terminal_key(event)
        if terminal is None:
            self.status_var.set("That key is not supported. Try a letter, number, arrow, or F-key.")
            return "break"
        if not any(item in self.pressed_modifiers for item in ("<ctrl>", "<alt>", "<cmd>")):
            self.status_var.set("Include Control, Option, or Command so normal typing stays safe.")
            return "break"

        modifiers = [item for item in self.MODIFIER_ORDER if item in self.pressed_modifiers]
        shortcut = "+".join([*modifiers, terminal])
        action = self.recording_action
        self.shortcuts[action] = shortcut
        self.recording_action = None
        self.pressed_modifiers.clear()
        self.buttons[action].configure(
            text=shortcut_label(shortcut), bg="#DDF8EE", highlightbackground="#DDF8EE"
        )
        self.status_var.set(f"Recorded {SHORTCUT_ACTIONS[action][0]} as {shortcut_label(shortcut)}.")
        return "break"

    def _on_key_release(self, event: tk.Event) -> str | None:
        modifier = self.MODIFIERS.get(event.keysym)
        if modifier:
            self.pressed_modifiers.discard(modifier)
        return "break" if self.recording_action is not None else None

    def _reset_defaults(self) -> None:
        self.shortcuts = default_shortcuts()
        self.recording_action = None
        self.pressed_modifiers.clear()
        for action, button in self.buttons.items():
            button.configure(
                text=shortcut_label(self.shortcuts[action]), bg="#DDF8EE", highlightbackground="#DDF8EE"
            )
        self.status_var.set("Default global shortcuts restored. Save to apply them.")

    def save(self) -> None:
        error = validate_shortcuts(self.shortcuts)
        if error is None:
            error = self.on_save(dict(self.shortcuts))
        if error:
            self.status_var.set(error)
            return
        self._close()

    def cancel(self) -> None:
        self.on_cancel()
        self._close()

    def _close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.window.grab_release()
        except tk.TclError:
            pass
        self.window.destroy()


class SoundManager:
    """Dependency-free player for Seigyo's bundled cinematic cues."""

    def __init__(self, enabled: Callable[[], bool]) -> None:
        self.enabled = enabled

    def play(self, cue: str) -> None:
        if not self.enabled():
            return
        sound = resource_path(f"assets/sounds/{cue}.wav")
        if not sound.exists():
            return
        threading.Thread(target=self._play_file, args=(sound,), daemon=True).start()

    @staticmethod
    def _play_file(sound: Path) -> None:
        try:
            if sys.platform == "darwin":
                command = ["afplay", str(sound)]
            elif sys.platform.startswith("win"):
                import winsound

                winsound.PlaySound(str(sound), winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            else:
                player = shutil.which("paplay") or shutil.which("aplay")
                if not player:
                    return
                command = [player, str(sound)]
            subprocess.run(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except (OSError, ImportError):
            return


def mix_color(start: str, end: str, amount: float) -> str:
    """Blend two Tk hex colors for fade animation."""
    amount = clamp(amount, 0.0, 1.0)
    start_rgb = tuple(int(start[index : index + 2], 16) for index in (1, 3, 5))
    end_rgb = tuple(int(end[index : index + 2], 16) for index in (1, 3, 5))
    mixed = tuple(round(a + (b - a) * amount) for a, b in zip(start_rgb, end_rgb))
    return "#" + "".join(f"{channel:02x}" for channel in mixed)


def ease_out_cubic(value: float) -> float:
    value = clamp(value, 0.0, 1.0)
    return 1 - (1 - value) ** 3


class CinematicBoot(tk.Canvas):
    """Full-window control-system awakening sequence for Sei."""

    DURATION = 3.35
    INK = "#071024"
    INK_GLOW = "#10263A"
    MINT = "#72E0C3"
    IVORY = "#F7F3E8"

    def __init__(self, parent: tk.Widget, on_complete: Callable[[], None]) -> None:
        super().__init__(parent, bg=self.INK, highlightthickness=0, borderwidth=0)
        self.on_complete = on_complete
        self.started = time.monotonic()
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.tk.call("raise", self._w)
        self._draw_frame()

    def _keycap(self, center_x: float, center_y: float, size: float, accent: str) -> None:
        half = size / 2
        radius = size * 0.19
        x1, y1, x2, y2 = center_x - half, center_y - half, center_x + half, center_y + half
        points = [
            x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
            x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
            x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
        ]
        self.create_polygon(points, smooth=True, splinesteps=28, fill=self.IVORY, outline="#DED8CA", width=2)
        eye_y = center_y + size * 0.10
        for eye_x in (center_x - size * 0.16, center_x + size * 0.16):
            self.create_oval(eye_x - 4, eye_y - 5, eye_x + 4, eye_y + 5, fill=self.INK, outline="")
        self.create_line(
            center_x - size * 0.13,
            center_y - size * 0.09,
            center_x,
            center_y - size * 0.22,
            center_x + size * 0.13,
            center_y - size * 0.09,
            fill=accent,
            width=max(4, round(size * 0.055)),
            capstyle="round",
            joinstyle="round",
        )

    def _draw_frame(self) -> None:
        if not self.winfo_exists():
            return
        elapsed = time.monotonic() - self.started
        progress = clamp(elapsed / self.DURATION, 0.0, 1.0)
        width = max(640, self.winfo_width())
        height = max(520, self.winfo_height())
        center_x = width / 2
        center_y = height * 0.41
        self.delete("all")

        # Restrained depth: horizon bands, targeting ticks, and expanding signal rings.
        for band in range(11):
            y1 = band * height / 11
            shade = mix_color(self.INK, self.INK_GLOW, 0.12 + band * 0.025)
            self.create_rectangle(0, y1, width, y1 + height / 11 + 1, fill=shade, outline="")
        for x in range(0, width, 80):
            self.create_line(x, 0, x, height, fill="#0C1B2B")
        for y in range(0, height, 80):
            self.create_line(0, y, width, y, fill="#0C1B2B")

        reveal = ease_out_cubic(progress / 0.32)
        accent = mix_color(self.INK_GLOW, self.MINT, reveal)
        for ring_index in range(3):
            ring_progress = (progress * 2.1 - ring_index * 0.24) % 1.0
            radius = 86 + ring_progress * 150
            ring_color = mix_color(self.MINT, self.INK_GLOW, ring_progress)
            self.create_oval(
                center_x - radius,
                center_y - radius,
                center_x + radius,
                center_y + radius,
                outline=ring_color,
                width=2,
            )

        orbit_rotation = elapsed * 118
        orbit_radius = 118 + math.sin(elapsed * 3.4) * 5
        self.create_arc(
            center_x - orbit_radius,
            center_y - orbit_radius * 0.72,
            center_x + orbit_radius,
            center_y + orbit_radius * 0.72,
            start=orbit_rotation,
            extent=285,
            style="arc",
            outline=accent,
            width=3,
        )
        dot_angle = math.radians(orbit_rotation + 18)
        dot_x = center_x + math.cos(dot_angle) * orbit_radius
        dot_y = center_y - math.sin(dot_angle) * orbit_radius * 0.72
        self.create_oval(dot_x - 5, dot_y - 5, dot_x + 5, dot_y + 5, fill=accent, outline="")

        mascot_scale = 0.72 + reveal * 0.28 + math.sin(elapsed * 2.6) * 0.012
        self._keycap(center_x, center_y, 128 * mascot_scale, accent)

        title_reveal = ease_out_cubic((progress - 0.20) / 0.28)
        title_color = mix_color(self.INK_GLOW, "#FFFFFF", title_reveal)
        self.create_text(
            center_x,
            height * 0.69,
            text="S E I G Y O",
            fill=title_color,
            font=("Avenir Next", 28, "bold"),
        )
        stages = (
            (0.00, "INITIALIZING CONTROL CORE"),
            (0.34, "CALIBRATING HUMAN RHYTHM"),
            (0.67, "SYNCHRONIZING KEY QUEUE"),
            (0.88, "CONTROL LINK ESTABLISHED"),
        )
        stage_text = stages[0][1]
        for threshold, label in stages:
            if progress >= threshold:
                stage_text = label
        self.create_text(
            center_x,
            height * 0.76,
            text=stage_text,
            fill=accent,
            font=("Avenir Next", 10, "bold"),
        )
        line_width = min(width * 0.46, 460)
        line_x = center_x - line_width / 2
        self.create_line(line_x, height * 0.81, line_x + line_width, height * 0.81, fill="#193248", width=2)
        self.create_line(
            line_x,
            height * 0.81,
            line_x + line_width * ease_out_cubic(progress),
            height * 0.81,
            fill=self.MINT,
            width=3,
        )

        if progress >= 1.0:
            self.destroy()
            self.on_complete()
            return
        self.after(16, self._draw_frame)


class SignalBanner(tk.Canvas):
    """A compact cinematic telemetry strip for meaningful actions."""

    def __init__(self, parent: tk.Widget, bg: str, width: int = 440) -> None:
        super().__init__(parent, width=width, height=24, bg=bg, highlightthickness=0, borderwidth=0)
        self.message = "SEI // CONTROL LINK READY"
        self.accent = "#72E0C3"
        self.triggered = time.monotonic() - 2
        self._animate()

    def trigger(self, message: str, accent: str = "#72E0C3") -> None:
        self.message = message
        self.accent = accent
        self.triggered = time.monotonic()

    def _animate(self) -> None:
        if not self.winfo_exists():
            return
        elapsed = time.monotonic() - self.triggered
        reveal = ease_out_cubic(min(1.0, elapsed / 0.42))
        width = max(260, self.winfo_width())
        self.delete("all")
        self.create_line(0, 21, width, 21, fill="#243247", width=1)
        self.create_line(0, 21, width * reveal, 21, fill=self.accent, width=2)
        x = 8 + (1 - reveal) * 42
        text_color = mix_color("#243247", self.accent, reveal)
        self.create_text(x, 9, text=self.message, anchor="w", fill=text_color, font=("Avenir Next", 9, "bold"))
        scanner_x = (time.monotonic() * 92) % width
        self.create_oval(scanner_x - 2, 19, scanner_x + 2, 23, fill=self.accent, outline="")
        self.after(30, self._animate)


class SeiMascot(tk.Canvas):
    """Animated, code-drawn companion that stays crisp at every DPI."""

    STATE_COLORS = {
        "Idle": "#72E0C3",
        "Starting": "#F2C96D",
        "Running": "#72E0C3",
        "Paused": "#B8A8F8",
        "Stopping": "#FF7A70",
    }

    def __init__(self, parent: tk.Widget, size: int = 92, bg: str = "#111827") -> None:
        super().__init__(
            parent,
            width=size,
            height=size,
            bg=bg,
            highlightthickness=0,
            borderwidth=0,
        )
        self.size = size
        self.state = "Idle"
        self.phase = 0.0
        self._pulse = 0.0
        self._alive = True
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._animate()

    def _on_destroy(self, _event: tk.Event) -> None:
        self._alive = False

    def set_state(self, state: str) -> None:
        self.state = state
        self._pulse = 1.0

    def nudge(self) -> None:
        self._pulse = 1.0

    def _rounded_keycap(self, x1: float, y1: float, x2: float, y2: float) -> None:
        radius = 14
        points = [
            x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
            x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
            x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
        ]
        self.create_polygon(points, smooth=True, splinesteps=24, fill="#F7F3E8", outline="#DDD8CB", width=1)

    def _animate(self) -> None:
        if not self._alive:
            return
        self.delete("all")
        scale = self.size / 92
        t = self.phase
        active = self.state in {"Starting", "Running"}
        speed = 0.16 if active else 0.07
        self.phase = (self.phase + speed) % (math.pi * 2)
        breathe = math.sin(t * 0.75) * 1.4
        pulse = self._pulse * 2.2
        self._pulse *= 0.82
        accent = self.STATE_COLORS.get(self.state, "#72E0C3")

        # A single orbit is the visual shorthand for queued, controlled motion.
        self.create_arc(
            7 * scale,
            (12 + breathe) * scale,
            85 * scale,
            (82 + breathe) * scale,
            start=18 + math.degrees(t),
            extent=274,
            style="arc",
            outline=accent,
            width=max(2, round(2.4 * scale)),
        )
        angle = t + 0.28
        dot_x = (46 + math.cos(angle) * 39) * scale
        dot_y = (47 + breathe + math.sin(angle) * 35) * scale
        dot_r = (3.3 + pulse * 0.12) * scale
        self.create_oval(dot_x - dot_r, dot_y - dot_r, dot_x + dot_r, dot_y + dot_r, fill=accent, outline="")

        x1, y1, x2, y2 = 23 * scale, (22 + breathe - pulse) * scale, 70 * scale, (70 + breathe + pulse) * scale
        self._rounded_keycap(x1, y1, x2, y2)
        blink = (t % (math.pi * 2)) > 5.83
        eye_h = 0.8 if blink else 2.6
        for eye_x in (38, 55):
            self.create_oval(
                (eye_x - 2.2) * scale,
                (48 + breathe - eye_h) * scale,
                (eye_x + 2.2) * scale,
                (48 + breathe + eye_h) * scale,
                fill="#111827",
                outline="",
            )
        self.create_line(
            40 * scale,
            (39 + breathe) * scale,
            46.5 * scale,
            (32.5 + breathe) * scale,
            53 * scale,
            (39 + breathe) * scale,
            fill=accent,
            width=max(2, round(3.2 * scale)),
            capstyle="round",
            joinstyle="round",
        )
        interval = 42 if active else 70
        self.after(interval, self._animate)


class HumanTyperUI:
    BG = "#ECE9E2"
    SURFACE = "#FAF8F2"
    EDITOR = "#FFFCF6"
    INK = "#111827"
    MUTED = "#697386"
    BORDER = "#D8D4CA"
    ACCENT = "#287D6F"
    MINT = "#72E0C3"
    DANGER = "#B94A44"
    SUCCESS = "#287D6F"
    WARNING = "#9A681B"
    PURPLE = "#6555A5"

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_NAME} — Human Typer")
        self.root.geometry("1080x720")
        self.root.minsize(960, 640)
        self.root.configure(bg=self.BG)

        self.app_icon: tk.PhotoImage | None = None
        try:
            self.app_icon = tk.PhotoImage(file=str(resource_path("assets/icons/seigyo-128.png")))
            self.root.iconphoto(True, self.app_icon)
        except tk.TclError:
            pass

        self.script_path_var = tk.StringVar()
        self.wpm_var = tk.StringVar(value="150")
        self.max_pause_var = tk.StringVar(value="1.0")
        self.start_delay_var = tk.StringVar(value="2")
        self.status_var = tk.StringVar(value="Idle")
        self.status_detail_var = tk.StringVar(value="Sei is ready")
        self.pause_text = tk.StringVar(value="Pause")
        self.wpm_slider_var = tk.IntVar(value=150)
        self.progress_var = tk.DoubleVar(value=0.0)
        self.progress_text_var = tk.StringVar(value="0 / 0")
        self.countdown_var = tk.StringVar(value="")
        self.char_count_var = tk.StringVar(value="0 characters")
        self.sound_enabled_var = tk.BooleanVar(value=True)
        self.think_enabled_var = tk.BooleanVar(value=True)
        self.false_start_enabled_var = tk.BooleanVar(value=True)
        self.typo_enabled_var = tk.BooleanVar(value=True)

        self.worker: threading.Thread | None = None
        self.pause_event: threading.Event | None = None
        self.stop_event: threading.Event | None = None
        self.typer: HumanTyper | None = None
        self.total_chars = 0
        self.is_paused = False
        self.status_badge: tk.Label | None = None
        self.header_mascot: SeiMascot | None = None
        self.signal_banner: SignalBanner | None = None
        self.boot_sequence: CinematicBoot | None = None
        self.script_text: tk.Text | None = None
        self.file_controls: list[tk.Widget] = []
        self.locked_controls: list[tk.Widget] = []
        self.sounds = SoundManager(self.sound_enabled_var.get)
        self.shortcut_bindings = load_shortcuts()
        self.shortcut_dialog: ShortcutSettingsDialog | None = None
        self.shortcut_manager = GlobalShortcutManager(
            self.root,
            {
                "start": self._shortcut_start,
                "pause": self._pause_sequence,
                "resume": self._resume_sequence,
                "stop": self.stop,
                "show": self._shortcut_show,
            },
        )

        self._apply_theme()
        self._build()
        self._load_script_to_editor(DEFAULT_SCRIPT)
        shortcut_error = self.shortcut_manager.apply(self.shortcut_bindings)
        if shortcut_error:
            self.root.after(3600, lambda: self._signal("GLOBAL SHORTCUTS UNAVAILABLE", "#FF7A70"))
        self.root.update_idletasks()
        self.sounds.play("boot")
        self.boot_sequence = CinematicBoot(self.root, self._on_boot_complete)

    def _on_boot_complete(self) -> None:
        self.boot_sequence = None
        self._signal("CONTROL LINK ESTABLISHED")
        if self.header_mascot is not None:
            self.header_mascot.nudge()

    def _signal(self, message: str, accent: str = "#72E0C3") -> None:
        if self.signal_banner is not None:
            self.signal_banner.trigger(message, accent)

    def _open_shortcuts(self) -> None:
        if self.shortcut_dialog is not None and self.shortcut_dialog.window.winfo_exists():
            self.shortcut_dialog.window.lift()
            self.shortcut_dialog.window.focus_force()
            return
        self.shortcut_manager.stop()
        self.shortcut_dialog = ShortcutSettingsDialog(
            self.root,
            self.shortcut_bindings,
            self._save_shortcut_settings,
            self._restore_shortcut_listener,
        )

    def _save_shortcut_settings(self, shortcuts: dict[str, str]) -> str | None:
        old_shortcuts = dict(self.shortcut_bindings)
        error = self.shortcut_manager.apply(shortcuts)
        if error:
            self.shortcut_manager.apply(old_shortcuts)
            return error
        try:
            save_shortcuts(shortcuts)
        except OSError as exc:
            self.shortcut_manager.apply(old_shortcuts)
            return f"Could not save shortcuts: {exc}"
        self.shortcut_bindings = shortcuts
        self.shortcut_dialog = None
        self.sounds.play("ready")
        self._signal("GLOBAL CONTROL SHORTCUTS UPDATED")
        return None

    def _restore_shortcut_listener(self) -> None:
        self.shortcut_manager.apply(self.shortcut_bindings)
        self.shortcut_dialog = None

    def _shortcut_start(self) -> None:
        if self.boot_sequence is None:
            self.start()

    def _shortcut_show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self._signal("SEIGYO BROUGHT TO FRONT")

    def _apply_theme(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        base_font = ("Avenir Next", 11)
        style.configure(".", font=base_font)
        style.configure("App.TFrame", background=self.BG)
        style.configure("Panel.TFrame", background=self.SURFACE)
        style.configure("Header.TFrame", background=self.INK)
        style.configure("Panel.TLabel", background=self.SURFACE, foreground=self.INK)
        style.configure("Muted.Panel.TLabel", background=self.SURFACE, foreground=self.MUTED)
        style.configure("App.TLabel", background=self.BG, foreground=self.INK)
        style.configure("Subtitle.App.TLabel", background=self.BG, foreground=self.MUTED)
        style.configure(
            "Section.Panel.TLabel",
            background=self.SURFACE,
            foreground=self.INK,
            font=("Avenir Next", 12, "bold"),
        )
        style.configure("TButton", padding=(13, 8), borderwidth=0)
        style.configure("Accent.TButton", foreground="#FFFFFF", background=self.ACCENT, font=("Avenir Next", 11, "bold"))
        style.map("Accent.TButton", background=[("active", "#21695E"), ("disabled", "#A4B4AF")])
        style.configure("Danger.TButton", foreground="#FFFFFF", background=self.DANGER)
        style.map("Danger.TButton", background=[("active", "#9D3D38"), ("disabled", "#B9B4AE")])
        style.configure("TCheckbutton", background=self.SURFACE, foreground=self.INK)
        style.configure("Header.TCheckbutton", background=self.INK, foreground="#D6D9E0")
        style.map("Header.TCheckbutton", background=[("active", self.INK)], foreground=[("active", "#FFFFFF")])
        style.configure("Header.TButton", padding=(8, 4), foreground="#FFFFFF", background="#243247")
        style.map("Header.TButton", background=[("active", self.ACCENT)])
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor="#DEDAD1",
            background=self.MINT,
            bordercolor="#DEDAD1",
            lightcolor=self.MINT,
            darkcolor=self.MINT,
            thickness=8,
        )

    def _build(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        shell = ttk.Frame(self.root, style="App.TFrame", padding=20)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(1, weight=1)

        header = tk.Frame(shell, bg=self.INK, padx=18, pady=14)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        header.columnconfigure(1, weight=1)

        self.header_mascot = SeiMascot(header, size=86, bg=self.INK)
        self.header_mascot.grid(row=0, column=0, rowspan=3, sticky="w", padx=(0, 15))

        tk.Label(
            header,
            text="HUMAN RHYTHM CONTROLLER",
            bg=self.INK,
            fg=self.MINT,
            font=("Avenir Next", 9, "bold"),
        ).grid(row=0, column=1, sticky="sw")
        tk.Label(
            header,
            text=APP_NAME,
            bg=self.INK,
            fg="#FFFFFF",
            font=("Avenir Next", 28, "bold"),
        ).grid(row=1, column=1, sticky="w")
        self.signal_banner = SignalBanner(header, bg=self.INK)
        self.signal_banner.grid(row=2, column=1, sticky="w")

        status_wrap = ttk.Frame(header, style="Header.TFrame")
        status_wrap.grid(row=0, column=2, rowspan=3, sticky="e", padx=(16, 2))
        self.status_badge = tk.Label(
            status_wrap,
            textvariable=self.status_var,
            bg="#DDF8EE",
            fg=self.ACCENT,
            padx=13,
            pady=6,
            font=("Avenir Next", 10, "bold"),
        )
        self.status_badge.grid(row=0, column=0, sticky="e")
        tk.Label(
            status_wrap,
            textvariable=self.status_detail_var,
            bg=self.INK,
            fg="#AAB2C2",
            font=("Avenir Next", 10),
        ).grid(row=1, column=0, sticky="e", pady=(6, 1))
        header_actions = ttk.Frame(status_wrap, style="Header.TFrame")
        header_actions.grid(row=2, column=0, sticky="e")
        shortcut_button = ttk.Button(
            header_actions,
            text="Shortcuts…",
            style="Header.TButton",
            command=self._open_shortcuts,
        )
        shortcut_button.grid(row=0, column=0, padx=(0, 9))
        shortcut_button.bind("<Return>", lambda _event: self._open_shortcuts())
        shortcut_button.bind("<space>", lambda _event: self._open_shortcuts())
        self.root.bind("<Command-comma>", lambda _event: self._open_shortcuts())
        ttk.Checkbutton(
            header_actions,
            text="Sound cues",
            variable=self.sound_enabled_var,
            style="Header.TCheckbutton",
            command=lambda: self.sounds.play("ready"),
        ).grid(row=0, column=1)

        body = ttk.Frame(shell, style="App.TFrame")
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        self._build_script_panel(body)
        self._build_control_panel(body)

        ttk.Label(
            shell,
            text="Move the pointer to a screen corner to trigger PyAutoGUI's fail-safe.",
            style="Subtitle.App.TLabel",
        ).grid(row=2, column=0, sticky="w", pady=(11, 0))

    def _panel(self, parent: tk.Widget, padx: int = 14, pady: int = 14) -> tk.Frame:
        panel = tk.Frame(
            parent,
            bg=self.SURFACE,
            highlightbackground=self.BORDER,
            highlightthickness=1,
            padx=padx,
            pady=pady,
        )
        panel.columnconfigure(0, weight=1)
        return panel

    def _build_script_panel(self, parent: tk.Widget) -> None:
        panel = self._panel(parent, padx=17, pady=17)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        panel.rowconfigure(3, weight=1)

        title_row = ttk.Frame(panel, style="Panel.TFrame")
        title_row.grid(row=0, column=0, sticky="ew")
        title_row.columnconfigure(0, weight=1)
        ttk.Label(title_row, text="Typing script", style="Section.Panel.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(title_row, textvariable=self.char_count_var, style="Muted.Panel.TLabel").grid(
            row=0, column=1, sticky="e"
        )

        path_row = ttk.Frame(panel, style="Panel.TFrame")
        path_row.grid(row=1, column=0, sticky="ew", pady=(12, 8))
        path_row.columnconfigure(0, weight=1)
        path_entry = ttk.Entry(path_row, textvariable=self.script_path_var, state="readonly")
        path_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        open_button = ttk.Button(path_row, text="Open file", command=self._browse_script)
        open_button.grid(row=0, column=1, padx=(0, 8))
        reset_button = ttk.Button(path_row, text="Use sample", command=self._reset_sample)
        reset_button.grid(row=0, column=2)
        self.file_controls.extend([open_button, reset_button])

        ttk.Separator(panel, orient="horizontal").grid(row=2, column=0, sticky="ew", pady=(0, 10))

        editor_wrap = ttk.Frame(panel, style="Panel.TFrame")
        editor_wrap.grid(row=3, column=0, sticky="nsew")
        editor_wrap.columnconfigure(0, weight=1)
        editor_wrap.rowconfigure(0, weight=1)

        self.script_text = tk.Text(
            editor_wrap,
            wrap="word",
            undo=True,
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=self.BORDER,
            highlightcolor=self.ACCENT,
            bg=self.EDITOR,
            fg=self.INK,
            insertbackground=self.INK,
            selectbackground="#BCE8DC",
            padx=12,
            pady=12,
            font=("Menlo", 12),
            relief="flat",
        )
        self.script_text.grid(row=0, column=0, sticky="nsew")
        self.script_text.bind("<<Modified>>", self._on_script_modified)

        scrollbar = ttk.Scrollbar(editor_wrap, orient="vertical", command=self.script_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.script_text.configure(yscrollcommand=scrollbar.set)

    def _build_control_panel(self, parent: tk.Widget) -> None:
        panel = self._panel(parent, padx=17, pady=17)
        panel.grid(row=0, column=1, sticky="nsew")
        panel.rowconfigure(9, weight=1)

        ttk.Label(panel, text="Cadence", style="Section.Panel.TLabel").grid(row=0, column=0, sticky="w")

        speed = ttk.Frame(panel, style="Panel.TFrame")
        speed.grid(row=1, column=0, sticky="ew", pady=(14, 0))
        speed.columnconfigure(1, weight=1)
        ttk.Label(speed, text="Words per minute", style="Panel.TLabel").grid(row=0, column=0, sticky="w")
        wpm_spin = ttk.Spinbox(
            speed,
            from_=1,
            to=400,
            textvariable=self.wpm_var,
            width=7,
            command=self._commit_wpm,
        )
        wpm_spin.grid(row=0, column=1, sticky="e")
        wpm_spin.bind("<Return>", self._commit_wpm)
        wpm_spin.bind("<FocusOut>", self._commit_wpm)

        self.wpm_slider = tk.Scale(
            speed,
            from_=1,
            to=400,
            orient="horizontal",
            variable=self.wpm_slider_var,
            command=self._on_wpm_slider,
            showvalue=False,
            bg=self.SURFACE,
            fg=self.INK,
            troughcolor="#CDE6DF",
            activebackground=self.ACCENT,
            highlightthickness=0,
            borderwidth=0,
        )
        self.wpm_slider.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        timing = ttk.Frame(panel, style="Panel.TFrame")
        timing.grid(row=2, column=0, sticky="ew", pady=(18, 0))
        timing.columnconfigure(1, weight=1)
        ttk.Label(timing, text="Max pause", style="Panel.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        max_pause_spin = ttk.Spinbox(
            timing,
            from_=0.1,
            to=60.0,
            increment=0.5,
            textvariable=self.max_pause_var,
            width=7,
        )
        max_pause_spin.grid(row=0, column=1, sticky="e", pady=(0, 8))
        ttk.Label(timing, text="Start delay", style="Panel.TLabel").grid(row=1, column=0, sticky="w")
        start_delay_spin = ttk.Spinbox(
            timing,
            from_=0,
            to=60,
            increment=0.5,
            textvariable=self.start_delay_var,
            width=7,
        )
        start_delay_spin.grid(row=1, column=1, sticky="e")
        self.locked_controls.extend([max_pause_spin, start_delay_spin])

        ttk.Separator(panel, orient="horizontal").grid(row=3, column=0, sticky="ew", pady=18)

        behavior = ttk.Frame(panel, style="Panel.TFrame")
        behavior.grid(row=4, column=0, sticky="ew")
        ttk.Label(behavior, text="Sei's rhythm", style="Section.Panel.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )
        think_check = ttk.Checkbutton(behavior, text="Thinking pauses", variable=self.think_enabled_var)
        false_check = ttk.Checkbutton(behavior, text="False starts", variable=self.false_start_enabled_var)
        typo_check = ttk.Checkbutton(behavior, text="Typo corrections", variable=self.typo_enabled_var)
        think_check.grid(row=1, column=0, sticky="w", pady=2)
        false_check.grid(row=2, column=0, sticky="w", pady=2)
        typo_check.grid(row=3, column=0, sticky="w", pady=2)
        self.locked_controls.extend([think_check, false_check, typo_check])

        ttk.Separator(panel, orient="horizontal").grid(row=5, column=0, sticky="ew", pady=18)

        ttk.Label(panel, text="Progress", style="Section.Panel.TLabel").grid(row=6, column=0, sticky="w")
        self.progress_bar = ttk.Progressbar(panel, variable=self.progress_var, maximum=100)
        self.progress_bar.grid(row=7, column=0, sticky="ew", pady=(10, 6))

        progress_row = ttk.Frame(panel, style="Panel.TFrame")
        progress_row.grid(row=8, column=0, sticky="ew")
        progress_row.columnconfigure(0, weight=1)
        ttk.Label(progress_row, textvariable=self.progress_text_var, style="Muted.Panel.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(progress_row, textvariable=self.countdown_var, style="Muted.Panel.TLabel").grid(
            row=0, column=1, sticky="e"
        )

        button_row = ttk.Frame(panel, style="Panel.TFrame")
        button_row.grid(row=10, column=0, sticky="ew", pady=(18, 0))
        button_row.columnconfigure((0, 1, 2), weight=1)
        self.start_button = ttk.Button(button_row, text="Begin", style="Accent.TButton", command=self.start)
        self.pause_button = ttk.Button(
            button_row,
            textvariable=self.pause_text,
            command=self.toggle_pause,
            state="disabled",
        )
        self.stop_button = ttk.Button(
            button_row,
            text="Stop",
            style="Danger.TButton",
            command=self.stop,
            state="disabled",
        )
        self.start_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.pause_button.grid(row=0, column=1, sticky="ew", padx=6)
        self.stop_button.grid(row=0, column=2, sticky="ew", padx=(6, 0))

    def _browse_script(self) -> None:
        path = filedialog.askopenfilename(
            title="Select script file",
            filetypes=(("Text files", "*.txt *.md *.py"), ("All files", "*.*")),
        )
        if path:
            try:
                self._load_script_to_editor(load_script(path), path)
                self.sounds.play("ready")
                self._signal("SCRIPT ACQUIRED")
                if self.header_mascot is not None:
                    self.header_mascot.nudge()
            except Exception as exc:
                messagebox.showerror("Script error", f"Failed to read script: {exc}")

    def _reset_sample(self) -> None:
        self._load_script_to_editor(DEFAULT_SCRIPT)
        self.sounds.play("ready")
        self._signal("SAMPLE RHYTHM RESTORED")
        if self.header_mascot is not None:
            self.header_mascot.nudge()

    def _load_script_to_editor(self, script: str, path: str = "") -> None:
        if self.script_text is None:
            return
        self.script_text.configure(state="normal", bg=self.EDITOR)
        self.script_text.delete("1.0", "end")
        self.script_text.insert("1.0", script)
        self.script_text.edit_modified(False)
        self.script_path_var.set(path)
        self._update_script_count()

    def _get_script_text(self) -> str:
        if self.script_text is None:
            return ""
        return self.script_text.get("1.0", "end-1c")

    def _on_script_modified(self, event: tk.Event | None = None) -> None:
        if self.script_text is None or not self.script_text.edit_modified():
            return
        self._update_script_count()
        self.script_text.edit_modified(False)

    def _update_script_count(self) -> None:
        text = self._get_script_text()
        chars = len(text)
        words = len(text.split())
        self.char_count_var.set(f"{chars:,} characters / {words:,} words")

    def _set_editor_enabled(self, enabled: bool) -> None:
        if self.script_text is None:
            return
        self.script_text.configure(state="normal" if enabled else "disabled")
        self.script_text.configure(bg=self.EDITOR if enabled else "#E8E4DC")
        for control in self.file_controls:
            control.configure(state="normal" if enabled else "disabled")

    def _set_status(self, status: str, detail: str | None = None) -> None:
        self.status_var.set(status)
        if detail is not None:
            self.status_detail_var.set(detail)

        palette = {
            "Idle": ("#E6E8EC", "#465064"),
            "Starting": ("#FAEBC7", self.WARNING),
            "Running": ("#DDF8EE", self.SUCCESS),
            "Paused": ("#E9E4FA", self.PURPLE),
            "Stopping": ("#F8DEDC", self.DANGER),
        }
        bg, fg = palette.get(status, ("#E6E8EC", "#465064"))
        if self.status_badge is not None:
            self.status_badge.configure(bg=bg, fg=fg)
        if self.header_mascot is not None:
            self.header_mascot.set_state(status)

    def _on_wpm_slider(self, value: str) -> None:
        wpm = max(1, int(float(value)))
        self.wpm_var.set(str(wpm))
        if self.typer is not None and self._is_running():
            self.typer.update_wpm(wpm)

    def _commit_wpm(self, event: tk.Event | None = None) -> None:
        try:
            wpm = int(float(self.wpm_var.get().strip()))
        except ValueError:
            return
        wpm = int(clamp(wpm, 1, 400))
        self.wpm_var.set(str(wpm))
        self.wpm_slider_var.set(wpm)
        if self.typer is not None and self._is_running():
            self.typer.update_wpm(wpm)

    def _progress_callback(self, current: int, total: int) -> None:
        self.root.after(0, lambda: self._set_progress(current, total))

    def _set_progress(self, current: int, total: int) -> None:
        total = max(0, total)
        current = max(0, min(current, total))
        percent = 0.0 if total == 0 else (current / total) * 100.0
        self.progress_var.set(percent)
        self.progress_text_var.set(f"{current:,} / {total:,} ({percent:.1f}%)")

    def _countdown_callback(self, remaining: float) -> None:
        self.root.after(0, lambda: self._set_countdown(remaining))

    def _set_countdown(self, remaining: float) -> None:
        if self.stop_event is not None and self.stop_event.is_set():
            return
        if remaining <= 0:
            self.countdown_var.set("")
            if self._is_running() and not self.is_paused:
                self._set_status("Running", "Sending queued key actions")
            return
        text = f"Starts in {remaining:.1f}s"
        self.countdown_var.set(text)
        if not self.is_paused and self.status_var.get() != "Stopping":
            self._set_status("Starting", text)

    def _is_running(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def _set_running_state(self, running: bool) -> None:
        if running:
            self.start_button.config(state="disabled")
            self.pause_button.config(state="normal")
            self.stop_button.config(state="normal")
            self._set_editor_enabled(False)
            for control in self.locked_controls:
                control.configure(state="disabled")
        else:
            self.start_button.config(state="normal")
            self.pause_button.config(state="disabled")
            self.stop_button.config(state="disabled")
            self.pause_text.set("Pause")
            self._set_editor_enabled(True)
            for control in self.locked_controls:
                control.configure(state="normal")

    def start(self) -> None:
        if self._is_running():
            return

        try:
            ensure_pyautogui_ready()
        except RuntimeError as exc:
            messagebox.showerror("Missing dependency", str(exc))
            return

        try:
            wpm = int(float(self.wpm_var.get().strip()))
            max_pause = float(self.max_pause_var.get().strip())
            start_delay = float(self.start_delay_var.get().strip())
        except ValueError:
            messagebox.showerror(
                "Invalid settings",
                "WPM, max pause, and start delay must be numbers.",
            )
            return

        if not 1 <= wpm <= 400 or not 0.1 <= max_pause <= 60 or not 0 <= start_delay <= 60:
            messagebox.showerror(
                "Invalid settings",
                "WPM must be 1-400; max pause must be 0.1-60 seconds; "
                "start delay must be 0-60 seconds.",
            )
            return

        script = self._get_script_text()
        if not script.strip():
            messagebox.showerror("Script error", "The script is empty.")
            return

        self.wpm_slider_var.set(wpm)
        self.total_chars = len(script)
        self._set_progress(0, self.total_chars)
        self.is_paused = False

        settings = Settings(
            wpm=wpm,
            max_pause=max_pause,
            start_delay=start_delay,
            think_chance=0.007 if self.think_enabled_var.get() else 0.0,
            false_start_chance=0.006 if self.false_start_enabled_var.get() else 0.0,
            typo_chance=0.003 if self.typo_enabled_var.get() else 0.0,
        )

        self.stop_event = threading.Event()
        self.pause_event = threading.Event()

        self.typer = HumanTyper(
            script=script,
            settings=settings,
            pause_event=self.pause_event,
            stop_event=self.stop_event,
            progress_callback=self._progress_callback,
            countdown_callback=self._countdown_callback,
        )

        self._set_running_state(True)
        self.sounds.play("start")
        self._signal("QUEUE SYNCHRONIZED // SEQUENCE ARMED")
        if start_delay > 0:
            self._set_status("Starting", f"Starts in {start_delay:.1f}s")
            self.countdown_var.set(f"Starts in {start_delay:.1f}s")
        else:
            self._set_status("Running", "Sending queued key actions")
            self.countdown_var.set("")

        def worker() -> None:
            err: Exception | None = None
            try:
                self.typer.run()
            except StopTyping:
                pass
            except Exception as exc:
                err = exc
            self.root.after(0, lambda: self._on_done(err))

        self.worker = threading.Thread(target=worker, daemon=True)
        self.worker.start()

    def _on_done(self, err: Exception | None) -> None:
        was_stopped = self.stop_event is not None and self.stop_event.is_set()
        self._set_running_state(False)
        self.countdown_var.set("")
        self.typer = None
        self.is_paused = False
        self._set_status("Idle", "Sei is ready" if was_stopped else "Queue complete")
        if err is None and not was_stopped:
            self.sounds.play("complete")
            self._signal("SEQUENCE COMPLETE // RHYTHM RESOLVED")
        elif err is not None:
            self.sounds.play("stop")
            self._signal("SEQUENCE FAULT // SAFE HALT", "#FF7A70")
        if err is not None:
            messagebox.showerror("Error", f"Typing stopped: {err}")

    def toggle_pause(self) -> None:
        if not self._is_running() or self.pause_event is None:
            return

        if self.pause_event.is_set():
            self._resume_sequence()
        else:
            self._pause_sequence()

    def _pause_sequence(self) -> None:
        if not self._is_running() or self.pause_event is None or self.pause_event.is_set():
            return
        self.pause_event.set()
        self.pause_text.set("Resume")
        self._set_status("Paused", "Queue is held")
        self.is_paused = True
        self.sounds.play("pause")
        self._signal("RHYTHM SUSPENDED", "#B8A8F8")

    def _resume_sequence(self) -> None:
        if not self._is_running() or self.pause_event is None or not self.pause_event.is_set():
            return
        self.pause_event.clear()
        self.pause_text.set("Pause")
        self.is_paused = False
        self.sounds.play("resume")
        self._signal("RHYTHM RE-ENGAGED")
        if self.countdown_var.get():
            self._set_status("Starting", self.countdown_var.get())
        else:
            self._set_status("Running", "Sending queued key actions")

    def stop(self) -> None:
        if not self._is_running() or self.stop_event is None:
            return
        self.stop_event.set()
        if self.pause_event is not None:
            self.pause_event.clear()
        self._set_status("Stopping", "Finishing current key action")
        self.sounds.play("stop")
        self._signal("SAFE HALT ENGAGED", "#FF7A70")
        self.countdown_var.set("")
        self.is_paused = False

    def on_close(self) -> None:
        if self.stop_event is not None:
            self.stop_event.set()
        self.shortcut_manager.stop()
        self.root.destroy()


def launch_ui() -> None:
    root = tk.Tk()
    ui = HumanTyperUI(root)
    root.protocol("WM_DELETE_WINDOW", ui.on_close)
    root.mainloop()


def main() -> None:
    launch_ui()


if __name__ == "__main__":
    main()

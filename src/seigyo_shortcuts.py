"""Persistent, configurable global shortcut support for Seigyo."""

from __future__ import annotations

import json
import os
import queue
import sys
from pathlib import Path
from typing import Callable

import tkinter as tk
from tkinter import ttk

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

from seigyo_config import APP_NAME, SHORTCUT_ACTIONS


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
        # Keep the native window unmapped until its final size and position are
        # known; otherwise macOS briefly shows it at Tk's provisional origin.
        self.window.withdraw()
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
        self.window.deiconify()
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

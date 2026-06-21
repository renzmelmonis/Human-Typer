#!/usr/bin/env python3
"""
keys.py
Auto Typer simulates human typing into the active window with:
- FIFO key-action sending
- variable typing speed
- thinking pauses
- false starts
- typos and later corrections

Note: this sends real keystrokes. Focus the target window before starting.
"""

from __future__ import annotations

import random
import queue
import string
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter import ttk

try:
    import pyautogui
except ImportError:  # pragma: no cover - runtime dependency
    pyautogui = None


DEFAULT_SCRIPT = """Auto Typer sends text to the focused window one key action at a time.

Each character, enter key, tab key, and correction is placed in a FIFO queue before it is sent. This keeps the generated typing order predictable even when the app adds pauses, mistakes, and corrections.
"""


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
    max_pause: float = 20.0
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
        self.glitch_bits = [
            "[...]", "[???]", "<<", ">>", "///", "--", "...", "ERROR", "ACCESS"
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

                # Occasionally add a glitchy bit to sell the "character-in-the-game" vibe
                if random.random() < 0.12:
                    word += random.choice([" ", " "]) + random.choice(self.glitch_bits)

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


class HumanTyperUI:
    BG = "#f4f6f8"
    SURFACE = "#ffffff"
    INK = "#1f2937"
    MUTED = "#64748b"
    BORDER = "#d9e2ec"
    ACCENT = "#2563eb"
    DANGER = "#b91c1c"
    SUCCESS = "#0f766e"
    WARNING = "#b45309"
    PURPLE = "#6d28d9"

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Auto Typer")
        self.root.attributes("-topmost", True)
        self.root.geometry("980x680")
        self.root.minsize(880, 600)
        self.root.configure(bg=self.BG)

        self.script_path_var = tk.StringVar()
        self.wpm_var = tk.StringVar(value="150")
        self.max_pause_var = tk.StringVar(value="20.0")
        self.start_delay_var = tk.StringVar(value="2")
        self.status_var = tk.StringVar(value="Idle")
        self.status_detail_var = tk.StringVar(value="Ready")
        self.pause_text = tk.StringVar(value="Pause")
        self.wpm_slider_var = tk.IntVar(value=150)
        self.progress_var = tk.DoubleVar(value=0.0)
        self.progress_text_var = tk.StringVar(value="0 / 0")
        self.countdown_var = tk.StringVar(value="")
        self.char_count_var = tk.StringVar(value="0 characters")
        self.always_on_top_var = tk.BooleanVar(value=True)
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
        self.script_text: tk.Text | None = None
        self.file_controls: list[tk.Widget] = []
        self.locked_controls: list[tk.Widget] = []

        self._apply_theme()
        self._build()
        self._load_script_to_editor(DEFAULT_SCRIPT)

    def _apply_theme(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        base_font = ("Helvetica", 11)
        style.configure(".", font=base_font)
        style.configure("App.TFrame", background=self.BG)
        style.configure("Panel.TFrame", background=self.SURFACE)
        style.configure("Panel.TLabel", background=self.SURFACE, foreground=self.INK)
        style.configure("Muted.Panel.TLabel", background=self.SURFACE, foreground=self.MUTED)
        style.configure("App.TLabel", background=self.BG, foreground=self.INK)
        style.configure("Title.App.TLabel", background=self.BG, foreground=self.INK, font=("Helvetica", 24, "bold"))
        style.configure("Subtitle.App.TLabel", background=self.BG, foreground=self.MUTED)
        style.configure("Section.Panel.TLabel", background=self.SURFACE, foreground=self.INK, font=("Helvetica", 12, "bold"))
        style.configure("TButton", padding=(12, 7))
        style.configure("Accent.TButton", foreground="#ffffff", background=self.ACCENT)
        style.map("Accent.TButton", background=[("active", "#1d4ed8"), ("disabled", "#94a3b8")])
        style.configure("Danger.TButton", foreground="#ffffff", background=self.DANGER)
        style.map("Danger.TButton", background=[("active", "#991b1b"), ("disabled", "#94a3b8")])
        style.configure("TCheckbutton", background=self.SURFACE, foreground=self.INK)
        style.configure("Horizontal.TProgressbar", troughcolor="#e8eef6", background=self.SUCCESS, bordercolor="#e8eef6")

    def _build(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        shell = ttk.Frame(self.root, style="App.TFrame", padding=18)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(1, weight=1)

        header = ttk.Frame(shell, style="App.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        header.columnconfigure(0, weight=1)

        ttk.Label(header, text="Auto Typer", style="Title.App.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text="Human-like queued key sending for the active window",
            style="Subtitle.App.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        status_wrap = ttk.Frame(header, style="App.TFrame")
        status_wrap.grid(row=0, column=1, rowspan=2, sticky="e")
        self.status_badge = tk.Label(
            status_wrap,
            textvariable=self.status_var,
            bg="#e2e8f0",
            fg="#334155",
            padx=12,
            pady=5,
            font=("Helvetica", 11, "bold"),
        )
        self.status_badge.grid(row=0, column=0, sticky="e")
        ttk.Label(status_wrap, textvariable=self.status_detail_var, style="Subtitle.App.TLabel").grid(
            row=1, column=0, sticky="e", pady=(5, 0)
        )

        body = ttk.Frame(shell, style="App.TFrame")
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        self._build_script_panel(body)
        self._build_control_panel(body)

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
        panel = self._panel(parent)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        panel.rowconfigure(3, weight=1)

        title_row = ttk.Frame(panel, style="Panel.TFrame")
        title_row.grid(row=0, column=0, sticky="ew")
        title_row.columnconfigure(0, weight=1)
        ttk.Label(title_row, text="Script", style="Section.Panel.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(title_row, textvariable=self.char_count_var, style="Muted.Panel.TLabel").grid(
            row=0, column=1, sticky="e"
        )

        path_row = ttk.Frame(panel, style="Panel.TFrame")
        path_row.grid(row=1, column=0, sticky="ew", pady=(12, 8))
        path_row.columnconfigure(0, weight=1)
        path_entry = ttk.Entry(path_row, textvariable=self.script_path_var, state="readonly")
        path_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        open_button = ttk.Button(path_row, text="Open File", command=self._browse_script)
        open_button.grid(row=0, column=1, padx=(0, 8))
        reset_button = ttk.Button(path_row, text="Reset Sample", command=self._reset_sample)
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
            bg="#fbfdff",
            fg=self.INK,
            insertbackground=self.INK,
            selectbackground="#bfdbfe",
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
        panel = self._panel(parent)
        panel.grid(row=0, column=1, sticky="nsew")
        panel.rowconfigure(9, weight=1)

        ttk.Label(panel, text="Controls", style="Section.Panel.TLabel").grid(row=0, column=0, sticky="w")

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
            troughcolor="#dbeafe",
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
        ttk.Label(behavior, text="Human variation", style="Section.Panel.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )
        think_check = ttk.Checkbutton(behavior, text="Thinking pauses", variable=self.think_enabled_var)
        false_check = ttk.Checkbutton(behavior, text="False starts", variable=self.false_start_enabled_var)
        typo_check = ttk.Checkbutton(behavior, text="Typo corrections", variable=self.typo_enabled_var)
        top_check = ttk.Checkbutton(
            behavior,
            text="Always on top",
            variable=self.always_on_top_var,
            command=self._toggle_topmost,
        )
        think_check.grid(row=1, column=0, sticky="w", pady=2)
        false_check.grid(row=2, column=0, sticky="w", pady=2)
        typo_check.grid(row=3, column=0, sticky="w", pady=2)
        top_check.grid(row=4, column=0, sticky="w", pady=(10, 0))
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
        self.start_button = ttk.Button(button_row, text="Start", style="Accent.TButton", command=self.start)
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
            except Exception as exc:
                messagebox.showerror("Script error", f"Failed to read script: {exc}")

    def _reset_sample(self) -> None:
        self._load_script_to_editor(DEFAULT_SCRIPT)

    def _load_script_to_editor(self, script: str, path: str = "") -> None:
        if self.script_text is None:
            return
        self.script_text.configure(state="normal", bg="#fbfdff")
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
        self.script_text.configure(bg="#fbfdff" if enabled else "#eef2f7")
        for control in self.file_controls:
            control.configure(state="normal" if enabled else "disabled")

    def _toggle_topmost(self) -> None:
        self.root.attributes("-topmost", self.always_on_top_var.get())

    def _set_status(self, status: str, detail: str | None = None) -> None:
        self.status_var.set(status)
        if detail is not None:
            self.status_detail_var.set(detail)

        palette = {
            "Idle": ("#e2e8f0", "#334155"),
            "Starting": ("#fef3c7", self.WARNING),
            "Running": ("#ccfbf1", self.SUCCESS),
            "Paused": ("#ede9fe", self.PURPLE),
            "Stopping": ("#fee2e2", self.DANGER),
        }
        bg, fg = palette.get(status, ("#e2e8f0", "#334155"))
        if self.status_badge is not None:
            self.status_badge.configure(bg=bg, fg=fg)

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
                "WPM must be 1-400; max pause and start delay must be 0.1-60 seconds.",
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
        self._set_status("Idle", "Stopped" if was_stopped else "Complete")
        if err is not None:
            messagebox.showerror("Error", f"Typing stopped: {err}")

    def toggle_pause(self) -> None:
        if not self._is_running() or self.pause_event is None:
            return

        if self.pause_event.is_set():
            self.pause_event.clear()
            self.pause_text.set("Pause")
            self.is_paused = False
            if self.countdown_var.get():
                self._set_status("Starting", self.countdown_var.get())
            else:
                self._set_status("Running", "Sending queued key actions")
        else:
            self.pause_event.set()
            self.pause_text.set("Resume")
            self._set_status("Paused", "Queue is held")
            self.is_paused = True

    def stop(self) -> None:
        if not self._is_running() or self.stop_event is None:
            return
        self.stop_event.set()
        if self.pause_event is not None:
            self.pause_event.clear()
        self._set_status("Stopping", "Finishing current key action")
        self.countdown_var.set("")
        self.is_paused = False

    def on_close(self) -> None:
        if self.stop_event is not None:
            self.stop_event.set()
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

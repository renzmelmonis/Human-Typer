"""FIFO typing engine and cadence model for Seigyo."""

from __future__ import annotations

import queue
import random
import string
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

try:
    import pyautogui
except ImportError:  # pragma: no cover - runtime dependency
    pyautogui = None

from seigyo_config import DEFAULT_SCRIPT
from seigyo_actions import ActionKind, CompiledScript, PlaybackMode, compile_action_script

def clamp(n: float, lo: float, hi: float) -> float:
    return lo if n < lo else hi if n > hi else n


def macos_accessibility_is_trusted(*, prompt: bool = False) -> bool:
    """Return whether this process may post keyboard events on macOS."""
    if sys.platform != "darwin":
        return True

    try:
        from ApplicationServices import (
            AXIsProcessTrusted,
            AXIsProcessTrustedWithOptions,
            kAXTrustedCheckOptionPrompt,
        )
    except ImportError:
        # PyAutoGUI will report its own backend error if Quartz is unavailable.
        return True

    if prompt:
        return bool(
            AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
        )
    return bool(AXIsProcessTrusted())


def ensure_pyautogui_ready() -> None:
    if pyautogui is None:
        raise RuntimeError("pyautogui is required. Install with: pip install pyautogui")
    if not macos_accessibility_is_trusted(prompt=False):
        raise RuntimeError(
            "macOS is not recognizing this build's Accessibility permission.\n\n"
            "If Seigyo already appears enabled, that switch belongs to an older "
            "build. Quit Seigyo, remove the existing Seigyo entry with the minus "
            "button, then add the current Seigyo.app from the Distributions folder "
            "and enable it. Reopen Seigyo afterward.\n\n"
            "This build now uses a stable identity, so this refresh should only be "
            "needed once."
        )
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
    false_starts: tuple[str, ...] = (
        "uh", "wait", "okay", "so", "actually", "maybe", "no", "hmm",
        "listen", "look", "hold on", "just", "fine",
    )


@dataclass(frozen=True)
class KeyAction:
    kind: str
    value: str = ""


class HumanTyper:
    def __init__(
        self,
        script: str,
        settings: Settings,
        compiled_script: CompiledScript | None = None,
        playback_mode: PlaybackMode = PlaybackMode.GENERATED_ACTIONS,
        pause_event: threading.Event | None = None,
        stop_event: threading.Event | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        countdown_callback: Callable[[float], None] | None = None,
    ):
        ensure_pyautogui_ready()

        self.compiled_script = compiled_script or compile_action_script(script, settings.max_pause)
        self.script = self.compiled_script.canonical_text
        self.playback_mode = playback_mode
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

        self.false_starts = list(self.s.false_starts)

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

    def _wait_while_paused(self) -> bool:
        was_paused = False
        while self.pause_event is not None and self.pause_event.is_set():
            was_paused = True
            self._check_stop()
            time.sleep(0.05)
        return was_paused

    def _block_if_paused(self) -> None:
        if self._wait_while_paused() and self.s.start_delay > 0:
            self._countdown(self.s.start_delay)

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
            # A pause during either the initial or resume countdown arms a fresh
            # full delay. This gives the user the same focus-switching window
            # every time typing is resumed.
            if self._wait_while_paused():
                remaining = max(0.0, seconds)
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

    def _type_char(
        self,
        c: str,
        *,
        cadence_factor: float = 1.0,
        allow_thinking: bool = True,
        fixed_cadence: bool = False,
        subtle_cadence: bool = False,
    ) -> None:
        self._check_stop()
        self._block_if_paused()
        self.buf.append(c)
        self._send_char(c)
        factor = max(0.25, cadence_factor)
        if fixed_cadence:
            delay = self.base_char_delay
        elif subtle_cadence:
            delay = self.base_char_delay * random.uniform(0.82, 1.18)
        else:
            delay = self._char_delay(c)
        self._sleep(delay / factor)
        if allow_thinking:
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
        if self.false_starts and (not self.buf or self.buf[-1].isspace()):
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

    def _maybe_apply_delayed_fix(self, *, force: bool = False) -> None:
        if self.pending_fix is None:
            return

        mistake_pos, correct_char, fix_after = self.pending_fix

        # Count how many chars exist after mistake position
        tail_len = len(self.buf) - (mistake_pos + 1)
        if tail_len < fix_after and not force:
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

    def _run_generated_actions(self, total_chars: int) -> None:
        for index, c in enumerate(self.script, start=1):
            self._check_stop()
            self._block_if_paused()
            if c != "\n":
                self._maybe_false_start()

            out_c = self._maybe_schedule_typo(c)
            self._type_char(out_c)
            if out_c != c and self.pending_fix is None:
                self._sleep(random.uniform(0.10, 1.25))
                self._backspace(1)
                self._type_char(c)
            self._maybe_apply_delayed_fix()
            self._report_progress(index, total_chars)

        self._maybe_apply_delayed_fix(force=True)
        self._sleep(random.uniform(0.5, 3.0))

    def _run_fixed_text(self, total_chars: int) -> None:
        for index, c in enumerate(self.script, start=1):
            self._type_char(c, allow_thinking=False, fixed_cadence=True)
            self._report_progress(index, total_chars)

    def _run_text_actions(self, total_chars: int, *, include_generated: bool = False) -> None:
        current = 0
        pace_factor = 1.0

        def type_canonical(value: str) -> None:
            nonlocal current
            for character in value:
                if include_generated:
                    if character != "\n":
                        self._maybe_false_start()
                    output = self._maybe_schedule_typo(character)
                    self._type_char(output, cadence_factor=pace_factor)
                    if output != character and self.pending_fix is None:
                        self._sleep(random.uniform(0.10, 1.25))
                        self._backspace(1)
                        self._type_char(character, cadence_factor=pace_factor)
                    self._maybe_apply_delayed_fix()
                else:
                    self._type_char(
                        character,
                        cadence_factor=pace_factor,
                        allow_thinking=False,
                        subtle_cadence=True,
                    )
                current += 1
                self._report_progress(current, total_chars)

        def type_temporary(value: str) -> None:
            for character in value:
                self._type_char(
                    character,
                    cadence_factor=pace_factor,
                    allow_thinking=False,
                    subtle_cadence=True,
                )

        for action in self.compiled_script.actions:
            self._check_stop()
            self._block_if_paused()
            if action.kind == ActionKind.TEXT:
                type_canonical(action.text)
            elif action.kind == ActionKind.PAUSE:
                self._wait(action.milliseconds / 1000.0)
            elif action.kind == ActionKind.MISTYPE:
                type_temporary(action.wrong)
                self._wait(action.milliseconds / 1000.0)
                self._backspace(len(action.wrong))
                type_canonical(action.correct)
            elif action.kind == ActionKind.FALSE_START:
                type_temporary(action.text)
                self._wait(action.milliseconds / 1000.0)
                self._backspace(len(action.text))
            elif action.kind == ActionKind.KEY:
                self._wait(action.milliseconds / 1000.0)
                type_canonical(action.text)
            elif action.kind == ActionKind.PACE:
                pace_factor = action.factor
        if include_generated:
            self._maybe_apply_delayed_fix(force=True)

    def run(self) -> None:
        try:
            total_chars = len(self.script)
            self._report_progress(0, total_chars)

            if self.s.start_delay > 0:
                self._countdown(self.s.start_delay)
            elif self.countdown_callback is not None:
                self.countdown_callback(0.0)

            self.buf = []
            if self.playback_mode == PlaybackMode.TEXT_ACTIONS:
                self._run_text_actions(total_chars)
            elif self.playback_mode == PlaybackMode.BOTH:
                self._run_text_actions(total_chars, include_generated=True)
            elif self.playback_mode == PlaybackMode.OFF:
                self._run_fixed_text(total_chars)
            else:
                self._run_generated_actions(total_chars)
            self._report_progress(total_chars, total_chars)
        except StopTyping:
            return


def load_script(path: str | None) -> str:
    if not path:
        return DEFAULT_SCRIPT
    p = Path(path).expanduser()
    return p.read_text(encoding="utf-8")

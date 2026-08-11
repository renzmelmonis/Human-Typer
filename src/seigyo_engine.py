"""FIFO typing engine and cadence model for Seigyo."""

from __future__ import annotations

import queue
import random
import string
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

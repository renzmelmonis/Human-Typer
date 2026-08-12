"""Cinematic sound, boot, signal, and Sei mascot components."""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import tkinter as tk

from seigyo_config import resource_path
from seigyo_engine import clamp

class SoundManager:
    """Dependency-free player for Seigyo's bundled cinematic cues."""

    def __init__(self, enabled: Callable[[], bool], preload: tuple[str, ...] = ()) -> None:
        self.enabled = enabled
        self._macos_players: dict[str, object] = {}
        if sys.platform == "darwin":
            for cue in preload:
                self._load_macos_player(cue)

    def _load_macos_player(self, cue: str) -> object | None:
        """Load, decode, and prime a cue before latency-sensitive playback."""
        existing = self._macos_players.get(cue)
        if existing is not None:
            return existing
        sound = resource_path(f"assets/sounds/{cue}.wav")
        if not sound.exists():
            return None
        try:
            import objc
            from Foundation import NSURL

            objc.loadBundle(
                "AVFoundation",
                globals(),
                bundle_path="/System/Library/Frameworks/AVFoundation.framework",
            )
            player_class = objc.lookUpClass("AVAudioPlayer")
            url = NSURL.fileURLWithPath_(str(sound))
            player = player_class.alloc().initWithContentsOfURL_error_(url, None)
            if isinstance(player, tuple):
                player = player[0]
            if player is None or not player.prepareToPlay():
                return None
            self._macos_players[cue] = player
            return player
        except Exception:
            return None

    def play(self, cue: str) -> None:
        if not self.enabled():
            return
        sound = resource_path(f"assets/sounds/{cue}.wav")
        if not sound.exists():
            return
        if sys.platform == "darwin":
            player = self._load_macos_player(cue)
            if player is not None:
                player.setCurrentTime_(0.0)
                player.play()
                return
            # Keep a best-effort fallback for unusual systems where the native
            # AVFoundation bridge is unavailable.
            threading.Thread(target=self._play_macos_fallback, args=(sound,), daemon=True).start()
            return
        threading.Thread(target=self._play_file, args=(sound,), daemon=True).start()

    @staticmethod
    def _play_macos_fallback(sound: Path) -> None:
        try:
            subprocess.run(
                ["/usr/bin/afplay", str(sound)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except OSError:
            return

    @staticmethod
    def _play_file(sound: Path) -> None:
        try:
            if sys.platform.startswith("win"):
                import winsound

                winsound.PlaySound(str(sound), winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            elif not sys.platform == "darwin":
                player = shutil.which("paplay") or shutil.which("aplay")
                if not player:
                    return
                command = [player, str(sound)]
            else:
                return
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
        self.completed = False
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
            if not self.completed:
                self.completed = True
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

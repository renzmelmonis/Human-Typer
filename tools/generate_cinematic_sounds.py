#!/usr/bin/env python3
"""Synthesize Seigyo's original cinematic sound system."""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path


SAMPLE_RATE = 44_100
OUTPUT = Path(__file__).resolve().parents[1] / "assets" / "sounds"
DURATIONS = {
    "boot": 3.35,
    "ready": 0.34,
    "start": 0.96,
    "pause": 0.72,
    "resume": 0.84,
    "complete": 1.56,
    "stop": 0.78,
}


def smoothstep(value: float) -> float:
    value = max(0.0, min(1.0, value))
    return value * value * (3 - 2 * value)


def envelope(t: float, duration: float, attack: float = 0.025, release: float = 0.16) -> float:
    return smoothstep(t / attack) * smoothstep((duration - t) / release)


def tone(frequency: float, t: float, phase: float = 0.0) -> float:
    return math.sin(2 * math.pi * frequency * t + phase)


def bell(t: float, onset: float, frequency: float, amplitude: float, decay: float = 5.0) -> float:
    position = t - onset
    if position < 0:
        return 0.0
    strike = min(1.0, position / 0.012) * math.exp(-position * decay)
    body = tone(frequency, position) + tone(frequency * 2.01, position, 0.2) * 0.24
    body += tone(frequency * 3.98, position, 0.5) * 0.08
    return body * strike * amplitude


def chirp(t: float, onset: float, duration: float, start_hz: float, end_hz: float, amplitude: float) -> float:
    position = t - onset
    if not 0 <= position <= duration:
        return 0.0
    rate = (end_hz - start_hz) / duration
    phase = 2 * math.pi * (start_hz * position + 0.5 * rate * position * position)
    shape = max(0.0, math.sin(math.pi * position / duration)) ** 1.5
    return math.sin(phase) * shape * amplitude


def cinematic_sample(name: str, t: float, duration: float, wind: float) -> float:
    master = envelope(t, duration)
    sample = 0.0

    if name == "boot":
        # Be clearly audible as soon as the first boot frame appears. The old
        # 0.55 s attack plus a 0.28 s first bell sounded like playback latency.
        pad = envelope(t, duration, attack=0.12, release=0.55)
        sample += sum(tone(frequency, t) for frequency in (82.41, 123.47, 164.81)) * 0.022 * pad
        sample += chirp(t, 0.02, 2.50, 145, 920, 0.055)
        sample += wind * math.sin(math.pi * min(1.0, t / duration)) * 0.028
        for onset, frequency in ((0.00, 220), (0.72, 277.18), (1.45, 329.63), (2.18, 440)):
            sample += bell(t, onset, frequency, 0.075, decay=6.2)
        sample += bell(t, 2.46, 783.99, 0.095, decay=3.6)
        sample += bell(t, 2.62, 1046.50, 0.078, decay=3.8)
        sample += bell(t, 2.80, 1318.51, 0.058, decay=4.2)

    elif name == "ready":
        sample += bell(t, 0.00, 783.99, 0.14, decay=9.0)
        sample += bell(t, 0.035, 1174.66, 0.065, decay=11.0)

    elif name == "start":
        sample += chirp(t, 0.02, 0.72, 180, 960, 0.10)
        sample += wind * math.sin(math.pi * min(1.0, t / 0.78)) * 0.035
        sample += bell(t, 0.48, 523.25, 0.11, decay=5.5)
        sample += bell(t, 0.62, 783.99, 0.105, decay=4.8)

    elif name == "pause":
        sample += chirp(t, 0.00, 0.50, 620, 210, 0.095)
        sample += tone(220, t) * math.exp(-t * 4.5) * 0.045
        sample += wind * max(0.0, 1 - t / duration) * 0.022

    elif name == "resume":
        sample += chirp(t, 0.00, 0.58, 240, 740, 0.095)
        sample += bell(t, 0.38, 659.25, 0.10, decay=5.8)
        sample += bell(t, 0.52, 987.77, 0.065, decay=6.2)

    elif name == "complete":
        sample += chirp(t, 0.00, 0.80, 210, 720, 0.045)
        for onset, frequency, amplitude in (
            (0.12, 523.25, 0.09),
            (0.34, 659.25, 0.10),
            (0.56, 783.99, 0.11),
            (0.78, 1046.50, 0.085),
        ):
            sample += bell(t, onset, frequency, amplitude, decay=3.8)
        sample += sum(tone(frequency, t) for frequency in (130.81, 196.0, 261.63)) * 0.018 * master

    elif name == "stop":
        sample += chirp(t, 0.00, 0.62, 460, 92, 0.105)
        sample += tone(110, t) * math.exp(-t * 3.8) * 0.055
        sample += wind * max(0.0, 1 - t / duration) * 0.024

    return math.tanh(sample * 1.35) * master


def render(name: str, duration: float) -> None:
    rng = random.Random(f"seigyo-{name}-v2")
    frames: list[bytes] = []
    smoothed_noise = 0.0
    for index in range(int(duration * SAMPLE_RATE)):
        t = index / SAMPLE_RATE
        smoothed_noise = smoothed_noise * 0.965 + rng.uniform(-1.0, 1.0) * 0.035
        sample = cinematic_sample(name, t, duration, smoothed_noise)
        movement = math.sin(t * 2.4 + len(name)) * 0.08
        left = int(max(-1.0, min(1.0, sample * (0.92 - movement))) * 32_767)
        right = int(max(-1.0, min(1.0, sample * (0.92 + movement))) * 32_767)
        frames.append(struct.pack("<hh", left, right))

    OUTPUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUTPUT / f"{name}.wav"), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(b"".join(frames))


def main() -> None:
    expected = {f"{name}.wav" for name in DURATIONS}
    for existing in OUTPUT.glob("*.wav"):
        if existing.name not in expected:
            existing.unlink()
    for cue_name, cue_duration in DURATIONS.items():
        render(cue_name, cue_duration)
        print(f"generated cinematic {cue_name}.wav ({cue_duration:.2f}s)")


if __name__ == "__main__":
    main()

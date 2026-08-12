"""Compact right-side cadence and playback controls for Seigyo."""

from __future__ import annotations

from typing import Any

import tkinter as tk
from tkinter import ttk

from seigyo_actions import PlaybackMode


def build_control_panel(ui: Any, parent: tk.Widget) -> None:
    panel = ui._panel(parent, padx=15, pady=14)
    panel.grid(row=0, column=1, sticky="nsew")
    panel.rowconfigure(9, weight=1)

    ttk.Label(panel, text="Cadence", style="Section.Panel.TLabel").grid(row=0, column=0, sticky="w")

    speed = ttk.Frame(panel, style="Panel.TFrame")
    speed.grid(row=1, column=0, sticky="ew", pady=(10, 0))
    speed.columnconfigure(1, weight=1)
    ttk.Label(speed, text="Words per minute", style="Panel.TLabel").grid(row=0, column=0, sticky="w")
    wpm_spin = ttk.Spinbox(
        speed,
        from_=1,
        to=400,
        textvariable=ui.wpm_var,
        width=7,
        command=ui._commit_wpm,
    )
    wpm_spin.grid(row=0, column=1, sticky="e")
    wpm_spin.bind("<Return>", ui._commit_wpm)
    wpm_spin.bind("<FocusOut>", ui._commit_wpm)

    ui.wpm_slider = tk.Scale(
        speed,
        from_=1,
        to=400,
        orient="horizontal",
        variable=ui.wpm_slider_var,
        command=ui._on_wpm_slider,
        showvalue=False,
        bg=ui.SURFACE,
        fg=ui.INK,
        troughcolor="#CDE6DF",
        activebackground=ui.ACCENT,
        highlightthickness=0,
        borderwidth=0,
    )
    ui.wpm_slider.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))

    timing = ttk.Frame(panel, style="Panel.TFrame")
    timing.grid(row=2, column=0, sticky="ew", pady=(10, 0))
    timing.columnconfigure(1, weight=1)
    ttk.Label(timing, text="Max pause", style="Panel.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
    max_pause_spin = ttk.Spinbox(
        timing,
        from_=0.1,
        to=60.0,
        increment=0.5,
        textvariable=ui.max_pause_var,
        width=7,
    )
    max_pause_spin.grid(row=0, column=1, sticky="e", pady=(0, 6))
    ttk.Label(timing, text="Start delay", style="Panel.TLabel").grid(row=1, column=0, sticky="w")
    start_delay_spin = ttk.Spinbox(
        timing,
        from_=0,
        to=60,
        increment=0.5,
        textvariable=ui.start_delay_var,
        width=7,
    )
    start_delay_spin.grid(row=1, column=1, sticky="e")
    ui.locked_controls.extend([max_pause_spin, start_delay_spin])

    ttk.Separator(panel, orient="horizontal").grid(row=3, column=0, sticky="ew", pady=9)

    behavior = ttk.Frame(panel, style="Panel.TFrame")
    behavior.grid(row=4, column=0, sticky="ew")
    behavior.columnconfigure((0, 1), weight=1)
    ttk.Label(behavior, text="Action source", style="Section.Panel.TLabel").grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, 4)
    )
    source_buttons = (
        ("Text Actions", PlaybackMode.TEXT_ACTIONS, 1, 0),
        ("Generated Actions", PlaybackMode.GENERATED_ACTIONS, 1, 1),
        ("Both", PlaybackMode.BOTH, 2, 0),
        ("Off", PlaybackMode.OFF, 2, 1),
    )
    source_controls: list[ttk.Radiobutton] = []
    for label, mode, row, column in source_buttons:
        radio = ttk.Radiobutton(
            behavior,
            text=label,
            value=mode.value,
            variable=ui.playback_mode_var,
            command=ui._sync_playback_mode,
        )
        radio.grid(row=row, column=column, sticky="w", pady=1, padx=(0, 8))
        source_controls.append(radio)

    ttk.Label(behavior, text="Generated behavior", style="Section.Panel.TLabel").grid(
        row=3, column=0, columnspan=2, sticky="w", pady=(7, 3)
    )
    think_check = ttk.Checkbutton(behavior, text="Thinking pauses", variable=ui.think_enabled_var)
    false_check = ttk.Checkbutton(behavior, text="False starts", variable=ui.false_start_enabled_var)
    typo_check = ttk.Checkbutton(behavior, text="Typo corrections", variable=ui.typo_enabled_var)
    customize_button = ttk.Button(behavior, text="Customize…", command=ui._open_generated_preferences)
    think_check.grid(row=4, column=0, sticky="w", pady=1, padx=(0, 8))
    false_check.grid(row=4, column=1, sticky="w", pady=1)
    typo_check.grid(row=5, column=0, sticky="w", pady=1, padx=(0, 8))
    customize_button.grid(row=5, column=1, sticky="w", pady=1)
    generated_controls = [think_check, false_check, typo_check, customize_button]
    ui.generated_behavior_controls.extend(generated_controls)
    ui.locked_controls.extend([*source_controls, *generated_controls])
    ui._sync_playback_mode()

    ttk.Separator(panel, orient="horizontal").grid(row=5, column=0, sticky="ew", pady=9)

    ttk.Label(panel, text="Progress", style="Section.Panel.TLabel").grid(row=6, column=0, sticky="w")
    ui.progress_bar = ttk.Progressbar(panel, variable=ui.progress_var, maximum=100)
    ui.progress_bar.grid(row=7, column=0, sticky="ew", pady=(7, 4))

    progress_row = ttk.Frame(panel, style="Panel.TFrame")
    progress_row.grid(row=8, column=0, sticky="ew")
    progress_row.columnconfigure(0, weight=1)
    ttk.Label(progress_row, textvariable=ui.progress_text_var, style="Muted.Panel.TLabel").grid(
        row=0, column=0, sticky="w"
    )
    ttk.Label(progress_row, textvariable=ui.countdown_var, style="Muted.Panel.TLabel").grid(
        row=0, column=1, sticky="e"
    )

    button_row = ttk.Frame(panel, style="Panel.TFrame")
    button_row.grid(row=10, column=0, sticky="ew", pady=(8, 0))
    button_row.columnconfigure((0, 1, 2), weight=1)
    ui.start_button = ttk.Button(button_row, text="Begin", style="Accent.TButton", command=ui.start)
    ui.pause_button = ttk.Button(
        button_row,
        textvariable=ui.pause_text,
        command=ui.toggle_pause,
        state="disabled",
    )
    ui.stop_button = ttk.Button(
        button_row,
        text="Stop",
        style="Danger.TButton",
        command=ui.stop,
        state="disabled",
    )
    ui.start_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))
    ui.pause_button.grid(row=0, column=1, sticky="ew", padx=5)
    ui.stop_button.grid(row=0, column=2, sticky="ew", padx=(5, 0))

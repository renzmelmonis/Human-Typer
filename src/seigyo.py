#!/usr/bin/env python3
"""Seigyo application UI and executable entrypoint."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Callable

if getattr(sys, "frozen", False):
    bundle_root = Path(getattr(sys, "_MEIPASS"))
    os.environ["TCL_LIBRARY"] = str(bundle_root / "tcl8.6")
    os.environ["TK_LIBRARY"] = str(bundle_root / "tk8.6")

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from seigyo_action_editor import ActionControlDialog, ActionPasteGuard
from seigyo_actions import ActionScriptError, CompiledScript, PlaybackMode, compile_action_script
from seigyo_ai import AIAssistPanel, ActionHighlighter
from seigyo_config import APP_NAME, APP_VERSION, DEFAULT_SCRIPT, SHORTCUT_ACTIONS, resource_path
from seigyo_controls import build_control_panel
from seigyo_engine import (
    HumanTyper,
    KeyAction,
    Settings,
    StopTyping,
    clamp,
    ensure_pyautogui_ready,
    load_script,
    pyautogui,
)
from seigyo_shortcuts import (
    GlobalShortcutManager,
    ShortcutSettingsDialog,
    default_shortcuts,
    load_shortcuts,
    mac_shortcut_signature,
    save_shortcuts,
    settings_path,
    shortcut_label,
    validate_shortcuts,
)
from seigyo_preferences import (
    GeneratedPreferences,
    GeneratedPreferencesDialog,
    load_generated_preferences,
    save_generated_preferences,
)
from seigyo_visuals import CinematicBoot, SeiMascot, SignalBanner, SoundManager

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
    SELECTION_BG = "#185C53"
    SELECTION_FG = "#FFFFFF"

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_NAME} — Human Typer")
        self.root.geometry("1080x720")
        self.root.minsize(960, 640)
        self.root.configure(bg=CinematicBoot.INK)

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
        self.playback_mode_var = tk.StringVar(value=PlaybackMode.GENERATED_ACTIONS.value)
        self.compact_actions_var = tk.BooleanVar(value=True)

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
        self.boot_animation_complete = False
        self.application_ready = False
        self.app_shell: ttk.Frame | None = None
        self.script_text: tk.Text | None = None
        self.script_notebook: ttk.Notebook | None = None
        self.ai_panel: AIAssistPanel | None = None
        self.action_highlighter: ActionHighlighter | None = None
        self.action_control_dialog: ActionControlDialog | None = None
        self.action_control_selection: tuple[str, str] | None = None
        self.action_paste_guard: ActionPasteGuard | None = None
        self.generated_preferences = load_generated_preferences()
        self.generated_preferences_dialog: GeneratedPreferencesDialog | None = None
        self.file_controls: list[tk.Widget] = []
        self.locked_controls: list[tk.Widget] = []
        self.generated_behavior_controls: list[tk.Widget] = []
        # AVAudioPlayer prepares the boot cue and audio hardware before the
        # animation clock begins, eliminating cold-start playback latency.
        self.sounds = SoundManager(self.sound_enabled_var.get, preload=("boot",))
        self.shortcut_bindings = default_shortcuts()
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

        # The boot surface is the first widget ever presented. Main UI creation
        # is deferred until macOS has composited this initial cinematic frame.
        self.root.update_idletasks()
        self.boot_sequence = CinematicBoot(self.root, self._on_boot_animation_complete)
        self.root.update_idletasks()
        # Start the already-visible boot frame and its audio from the same
        # startup phase, before application construction competes for time.
        self.sounds.play("boot")
        self.root.deiconify()
        self.root.lift()
        self.root.update()
        self.root.after(20, self._initialize_application)

    def _initialize_application(self) -> None:
        """Build the application without mapping it during the boot sequence."""
        self._apply_theme()
        self._build()
        self._load_script_to_editor(DEFAULT_SCRIPT)
        self.root.after_idle(self._initialize_services)

    def _initialize_services(self) -> None:
        self.shortcut_bindings = load_shortcuts()
        shortcut_error = self.shortcut_manager.apply(self.shortcut_bindings)
        if shortcut_error:
            self.root.after(3600, lambda: self._signal("GLOBAL SHORTCUTS UNAVAILABLE", "#FF7A70"))
        self.application_ready = True
        self._finish_boot_if_ready()

    def _on_boot_animation_complete(self) -> None:
        self.boot_animation_complete = True
        self._finish_boot_if_ready()

    def _finish_boot_if_ready(self) -> None:
        if not self.boot_animation_complete or not self.application_ready:
            return
        if self.app_shell is not None:
            self.app_shell.grid(row=0, column=0, sticky="nsew")
        if self.boot_sequence is not None:
            self.boot_sequence.destroy()
        self.boot_sequence = None
        self.root.configure(bg=self.BG)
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
        self.root.option_add("*selectBackground", self.SELECTION_BG)
        self.root.option_add("*selectForeground", self.SELECTION_FG)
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
        style.configure(
            "TEntry",
            selectbackground=self.SELECTION_BG,
            selectforeground=self.SELECTION_FG,
        )
        style.configure(
            "TSpinbox",
            selectbackground=self.SELECTION_BG,
            selectforeground=self.SELECTION_FG,
        )
        style.configure("Accent.TButton", foreground="#FFFFFF", background=self.ACCENT, font=("Avenir Next", 11, "bold"))
        style.map("Accent.TButton", background=[("active", "#21695E"), ("disabled", "#A4B4AF")])
        style.configure("Danger.TButton", foreground="#FFFFFF", background=self.DANGER)
        style.map("Danger.TButton", background=[("active", "#9D3D38"), ("disabled", "#B9B4AE")])
        style.configure("TCheckbutton", background=self.SURFACE, foreground=self.INK)
        style.configure("TRadiobutton", background=self.SURFACE, foreground=self.INK)
        style.map("TRadiobutton", background=[("active", self.SURFACE)])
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
        self.app_shell = shell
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
        add_control_button = ttk.Button(
            title_row,
            text="Add control…",
            command=self._open_action_control,
        )
        add_control_button.grid(row=0, column=1, sticky="e", padx=(8, 4))
        ttk.Checkbutton(
            title_row,
            text="Compact actions",
            variable=self.compact_actions_var,
            command=self._toggle_compact_actions,
        ).grid(row=0, column=2, sticky="e", padx=(4, 12))
        ttk.Label(title_row, textvariable=self.char_count_var, style="Muted.Panel.TLabel").grid(
            row=0, column=3, sticky="e"
        )
        self.file_controls.append(add_control_button)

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

        self.script_notebook = ttk.Notebook(panel)
        self.script_notebook.grid(row=3, column=0, sticky="nsew")

        script_tab = ttk.Frame(self.script_notebook, style="Panel.TFrame", padding=9)
        ai_tab = ttk.Frame(self.script_notebook, style="Panel.TFrame")
        self.script_notebook.add(script_tab, text="Script")
        self.script_notebook.add(ai_tab, text="AI Assist")
        script_tab.columnconfigure(0, weight=1)
        script_tab.rowconfigure(0, weight=1)
        ai_tab.columnconfigure(0, weight=1)
        ai_tab.rowconfigure(0, weight=1)

        editor_wrap = ttk.Frame(script_tab, style="Panel.TFrame")
        editor_wrap.grid(row=0, column=0, sticky="nsew")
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
            selectbackground=self.SELECTION_BG,
            selectforeground=self.SELECTION_FG,
            padx=12,
            pady=12,
            spacing1=2,
            spacing3=2,
            font=("Menlo", 12),
            relief="flat",
        )
        self.script_text.tag_configure(
            "sel",
            background=self.SELECTION_BG,
            foreground=self.SELECTION_FG,
            borderwidth=1,
            relief="flat",
        )
        self.script_text.grid(row=0, column=0, sticky="nsew")
        self.action_paste_guard = ActionPasteGuard(self, self.script_text)
        self.script_text.bind("<<Paste>>", self.action_paste_guard.before_paste, add="+")
        self.script_text.bind("<<Modified>>", self._on_script_modified)

        scrollbar = ttk.Scrollbar(editor_wrap, orient="vertical", command=self.script_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.script_text.configure(yscrollcommand=scrollbar.set)

        self.action_highlighter = ActionHighlighter(
            self.script_text,
            self._current_max_pause,
            self.compact_actions_var.get,
            self.SELECTION_BG,
            self.SELECTION_FG,
        )
        self.ai_panel = AIAssistPanel(
            ai_tab,
            get_script=self._get_ai_source_text,
            get_wpm=self._current_wpm,
            get_max_pause=self._current_max_pause,
            accept_result=self._accept_ai_result,
            signal=self._signal,
            surface=self.SURFACE,
            editor=self.EDITOR,
            ink=self.INK,
            muted=self.MUTED,
            border=self.BORDER,
            selection_background=self.SELECTION_BG,
            selection_foreground=self.SELECTION_FG,
        )
        self.ai_panel.grid(row=0, column=0, sticky="nsew")
        self.script_notebook.bind("<<NotebookTabChanged>>", self._on_script_tab_changed)

    def _build_control_panel(self, parent: tk.Widget) -> None:
        build_control_panel(self, parent)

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
        if self.action_highlighter is not None:
            self.action_highlighter.apply()
        self._auto_detect_text_actions(script)

    def _toggle_compact_actions(self) -> None:
        if self.action_highlighter is not None:
            self.action_highlighter.apply()

    def _open_action_control(self) -> None:
        if self.script_text is None:
            return
        if self.action_control_dialog is not None and self.action_control_dialog.window.winfo_exists():
            self.action_control_dialog.window.lift()
            self.action_control_dialog.window.focus_force()
            return
        try:
            selection_start = self.script_text.index("sel.first")
            selection_end = self.script_text.index("sel.last")
            selected_text = self.script_text.get(selection_start, selection_end)
            self.action_control_selection = (selection_start, selection_end)
        except tk.TclError:
            selected_text = ""
            self.action_control_selection = None
        self.action_control_dialog = ActionControlDialog(
            self.root,
            selected_text=selected_text,
            max_pause=self._current_max_pause(),
            on_insert=self._insert_action_control,
            on_close=self._action_control_closed,
        )

    def _insert_action_control(self, directive: str, replace_selection: bool) -> None:
        if self.script_text is None:
            return
        if replace_selection and self.action_control_selection is not None:
            selection_start, selection_end = self.action_control_selection
            try:
                self.script_text.mark_set("insert", selection_start)
                self.script_text.delete(selection_start, selection_end)
            except tk.TclError:
                pass
        self.script_text.insert("insert", directive)
        self.script_text.focus_set()
        self.playback_mode_var.set(PlaybackMode.TEXT_ACTIONS.value)
        self._sync_playback_mode()
        self._update_script_count()
        if self.action_highlighter is not None:
            self.action_highlighter.apply()

    def _action_control_closed(self) -> None:
        self.action_control_dialog = None
        self.action_control_selection = None

    def _current_wpm(self) -> int:
        return int(float(self.wpm_var.get().strip()))

    def _current_max_pause(self) -> float:
        return float(self.max_pause_var.get().strip())

    def _on_script_tab_changed(self, _event: tk.Event | None = None) -> None:
        if self.ai_panel is not None:
            self.ai_panel.refresh_template()

    def _get_ai_source_text(self) -> str:
        """Return canonical source when the editor already contains action markup."""
        script = self._get_script_text()
        try:
            return compile_action_script(script, self._current_max_pause()).canonical_text
        except (ActionScriptError, ValueError):
            return script

    def _accept_ai_result(self, result: str, _compiled: CompiledScript) -> None:
        self._load_script_to_editor(result, "AI-assisted action script")
        self.playback_mode_var.set(PlaybackMode.TEXT_ACTIONS.value)
        self._sync_playback_mode()
        self.sounds.play("ready")
        if self.header_mascot is not None:
            self.header_mascot.nudge()

    def _auto_detect_text_actions(self, script: str) -> None:
        if "[[sg:" not in script:
            return
        if self.playback_mode_var.get() != PlaybackMode.GENERATED_ACTIONS.value:
            return
        try:
            compiled = compile_action_script(script, self._current_max_pause())
        except (ActionScriptError, ValueError):
            return
        if any(action.kind.value != "text" for action in compiled.actions):
            self.playback_mode_var.set(PlaybackMode.TEXT_ACTIONS.value)
            self._sync_playback_mode()

    def _open_generated_preferences(self) -> None:
        if (
            self.generated_preferences_dialog is not None
            and self.generated_preferences_dialog.window.winfo_exists()
        ):
            self.generated_preferences_dialog.window.lift()
            self.generated_preferences_dialog.window.focus_force()
            return
        self.generated_preferences_dialog = GeneratedPreferencesDialog(
            self.root,
            self.generated_preferences,
            self._save_generated_preferences,
        )

    def _save_generated_preferences(self, preferences: GeneratedPreferences) -> None:
        try:
            save_generated_preferences(preferences)
        except OSError as exc:
            messagebox.showerror("Generated Actions", f"Could not save settings: {exc}")
            return
        self.generated_preferences = preferences
        self.generated_preferences_dialog = None
        self.sounds.play("ready")
        self._signal("GENERATED RHYTHM PROFILE UPDATED")

    def _sync_playback_mode(self) -> None:
        generated = self.playback_mode_var.get() in {
            PlaybackMode.GENERATED_ACTIONS.value,
            PlaybackMode.BOTH.value,
        }
        enabled = generated and not self._is_running()
        for control in self.generated_behavior_controls:
            control.configure(state="normal" if enabled else "disabled")

    def _get_script_text(self) -> str:
        if self.script_text is None:
            return ""
        return self.script_text.get("1.0", "end-1c")

    def _on_script_modified(self, event: tk.Event | None = None) -> None:
        if self.script_text is None or not self.script_text.edit_modified():
            return
        self._update_script_count()
        if self.action_highlighter is not None:
            self.action_highlighter.schedule()
        self._auto_detect_text_actions(self._get_script_text())
        self.script_text.edit_modified(False)

    def _update_script_count(self) -> None:
        text = self._get_script_text()
        try:
            visible_text = compile_action_script(text, self._current_max_pause()).canonical_text
        except (ActionScriptError, ValueError):
            visible_text = text
        chars = len(visible_text)
        words = len(visible_text.split())
        self.char_count_var.set(f"{chars:,} characters / {words:,} words")

    def _set_editor_enabled(self, enabled: bool) -> None:
        if self.script_text is None:
            return
        self.script_text.configure(state="normal" if enabled else "disabled")
        self.script_text.configure(bg=self.EDITOR if enabled else "#E8E4DC")
        for control in self.file_controls:
            control.configure(state="normal" if enabled else "disabled")
        if self.ai_panel is not None:
            self.ai_panel.set_enabled(enabled)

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
            self._sync_playback_mode()

    def start(self) -> None:
        if self._is_running():
            return

        try:
            ensure_pyautogui_ready()
        except RuntimeError as exc:
            messagebox.showerror("Typing unavailable", str(exc))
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

        try:
            playback_mode = PlaybackMode(self.playback_mode_var.get())
            compiled_script = compile_action_script(
                script,
                max_pause,
            )
        except (ValueError, ActionScriptError) as exc:
            messagebox.showerror("Action script error", str(exc))
            return
        if not compiled_script.canonical_text:
            messagebox.showerror("Script error", "The final reconstructed script is empty.")
            return

        self.wpm_slider_var.set(wpm)
        self.total_chars = len(compiled_script.canonical_text)
        self._set_progress(0, self.total_chars)
        self.is_paused = False

        uses_generated = playback_mode in {
            PlaybackMode.GENERATED_ACTIONS,
            PlaybackMode.BOTH,
        }
        preferences = self.generated_preferences
        settings = Settings(
            wpm=wpm,
            max_pause=max_pause,
            start_delay=start_delay,
            think_chance=(
                preferences.think_chance
                if uses_generated and self.think_enabled_var.get()
                else 0.0
            ),
            false_start_chance=(
                preferences.false_start_chance
                if uses_generated and self.false_start_enabled_var.get()
                else 0.0
            ),
            typo_chance=(
                preferences.typo_chance
                if uses_generated and self.typo_enabled_var.get()
                else 0.0
            ),
            delayed_fix_chance=preferences.delayed_fix_chance,
            false_starts=preferences.expressions,
        )

        self.stop_event = threading.Event()
        self.pause_event = threading.Event()

        self.typer = HumanTyper(
            script=script,
            settings=settings,
            compiled_script=compiled_script,
            playback_mode=playback_mode,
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
        resume_delay = self.typer.s.start_delay if self.typer is not None else 0
        if resume_delay > 0:
            text = f"Starts in {resume_delay:.1f}s"
            self.countdown_var.set(text)
            self._set_status("Starting", text)
            self._signal("RHYTHM RE-ENGAGED // DELAY ARMED")
        else:
            self._signal("RHYTHM RE-ENGAGED")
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
    root.withdraw()
    ui = HumanTyperUI(root)
    root.protocol("WM_DELETE_WINDOW", ui.on_close)
    root.mainloop()


def main() -> None:
    launch_ui()


if __name__ == "__main__":
    main()

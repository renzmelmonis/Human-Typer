"""Manual authoring dialog for inline Seigyo text controls."""

from __future__ import annotations

from collections.abc import Callable

import tkinter as tk
from tkinter import messagebox, ttk

from seigyo_actions import ActionScriptError, compile_action_script
from seigyo_ai import source_fidelity_issue


def _quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_control_directive(kind: str, values: dict[str, str], max_pause: float) -> str:
    """Build and validate one inline control from plain form values."""
    reason = values.get("reason", "").strip()
    if not reason:
        raise ValueError("Add a short reason for this control.")

    if kind == "pause":
        directive = f'[[sg:pause ms={int(values["ms"])} reason={_quoted(reason)}]]'
    elif kind == "mistype":
        directive = (
            f'[[sg:mistype wrong={_quoted(values["wrong"])} '
            f'correct={_quoted(values["correct"])} pause_ms={int(values["pause_ms"])} '
            f'reason={_quoted(reason)}]]'
        )
    elif kind == "false-start":
        directive = (
            f'[[sg:false-start text={_quoted(values["text"])} '
            f'pause_ms={int(values["pause_ms"])} reason={_quoted(reason)}]]'
        )
    elif kind == "key":
        directive = (
            f'[[sg:key value={_quoted(values["value"])} pre_ms={int(values["pre_ms"])} '
            f'reason={_quoted(reason)}]]'
        )
    elif kind == "pace":
        directive = f'[[sg:pace factor={float(values["factor"]):g} reason={_quoted(reason)}]]'
    else:
        raise ValueError(f"Unsupported control type: {kind}")

    compile_action_script(directive, max_pause)
    return directive


class ActionPasteGuard:
    """Validate a full-editor AI paste against the source it replaced."""

    def __init__(self, ui: object, widget: tk.Text) -> None:
        self.ui = ui
        self.widget = widget
        self.pending: tuple[str, str, str, str] | None = None

    def before_paste(self, _event: tk.Event | None = None) -> None:
        try:
            start = self.widget.index("sel.first")
            end = self.widget.index("sel.last")
        except tk.TclError:
            return
        if not (
            self.widget.compare(start, "==", "1.0")
            and self.widget.compare(end, "==", "end-1c")
        ):
            return
        old_raw = self.ui._get_script_text()
        try:
            expected = compile_action_script(old_raw, self.ui._current_max_pause()).canonical_text
        except (ActionScriptError, ValueError):
            expected = old_raw
        self.pending = (
            old_raw,
            expected,
            self.ui.script_path_var.get(),
            self.ui.playback_mode_var.get(),
        )
        self.ui.root.after_idle(self.validate)

    def validate(self) -> None:
        pending, self.pending = self.pending, None
        if pending is None:
            return
        old_raw, expected, old_path, old_mode = pending
        pasted = self.ui._get_script_text()
        if "[[sg:" not in pasted:
            return
        try:
            compiled = compile_action_script(pasted, self.ui._current_max_pause())
            issue = source_fidelity_issue(expected, compiled.canonical_text)
        except (ActionScriptError, ValueError) as exc:
            issue = str(exc)
        if issue is None:
            self.ui._signal("PASTED ACTION SCRIPT VALIDATED")
            return
        self.ui._load_script_to_editor(old_raw, old_path)
        self.ui.playback_mode_var.set(old_mode)
        self.ui._sync_playback_mode()
        self.ui._signal("PASTED ACTION SCRIPT REJECTED", "#FF7A70")
        messagebox.showerror(
            "Pasted action script rejected",
            f"Seigyo restored the previous script.\n\n{issue}",
        )


class ActionControlDialog:
    """Insert a validated control at the editor cursor or over its selection."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        selected_text: str,
        max_pause: float,
        on_insert: Callable[[str, bool], None],
        on_close: Callable[[], None],
    ) -> None:
        self.parent = parent
        self.selected_text = selected_text
        self.max_pause = max_pause
        self.on_insert = on_insert
        self.on_close = on_close
        self.window = tk.Toplevel(parent)
        self.window.withdraw()
        self.window.title("Seigyo — Add Text Control")
        self.window.geometry("570x430")
        self.window.minsize(520, 390)
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        self.fields: dict[str, dict[str, tk.StringVar]] = {}
        shell = ttk.Frame(self.window, padding=18)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(2, weight=1)

        ttk.Label(shell, text="Add text control", font=("Avenir Next", 19, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            shell,
            text=(
                "Insert a pause, correction, false start, key action, or cadence change. "
                "The same control can still be authored directly with [[sg:…]] tags."
            ),
            wraplength=520,
        ).grid(row=1, column=0, sticky="w", pady=(3, 13))

        self.notebook = ttk.Notebook(shell)
        self.notebook.grid(row=2, column=0, sticky="nsew")
        self._add_tab(
            "Pause",
            "pause",
            (("Duration (ms)", "ms", "650"), ("Reason", "reason", "forming the next thought")),
        )
        self._add_tab(
            "Mistake",
            "mistype",
            (
                ("Type first", "wrong", "teh"),
                ("Correct result", "correct", selected_text or "the"),
                ("Pause before correction (ms)", "pause_ms", "280"),
                ("Reason", "reason", "nearby-key typing error"),
            ),
        )
        self._add_tab(
            "False start",
            "false-start",
            (
                ("Temporary text", "text", "Actually, "),
                ("Pause before erasing (ms)", "pause_ms", "700"),
                ("Reason", "reason", "reframing the sentence"),
            ),
        )
        self._add_tab(
            "Key",
            "key",
            (
                ("Character or enter / tab / space", "value", selected_text if len(selected_text) == 1 else "$"),
                ("Preparation (ms)", "pre_ms", "90"),
                ("Reason", "reason", "special-key reach"),
            ),
        )
        self._add_tab(
            "Pace",
            "pace",
            (("Cadence factor (0.25–2.0)", "factor", "0.82"), ("Reason", "reason", "dense phrase")),
        )

        buttons = ttk.Frame(shell)
        buttons.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        buttons.columnconfigure(0, weight=1)
        if selected_text:
            ttk.Label(
                buttons,
                text=f"Selection: {len(selected_text)} character{'s' if len(selected_text) != 1 else ''}",
            ).grid(row=0, column=0, sticky="w")
        ttk.Button(buttons, text="Cancel", command=self.close).grid(row=0, column=1, padx=(0, 8))
        ttk.Button(buttons, text="Insert control", command=self._insert).grid(row=0, column=2)

        self.window.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.window.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.window.winfo_height()) // 2)
        self.window.geometry(f"+{x}+{y}")
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()
        self.window.grab_set()

    def _add_tab(self, label: str, kind: str, specifications: tuple[tuple[str, str, str], ...]) -> None:
        frame = ttk.Frame(self.notebook, padding=16)
        frame.columnconfigure(1, weight=1)
        self.notebook.add(frame, text=label)
        variables: dict[str, tk.StringVar] = {}
        for row, (field_label, name, default) in enumerate(specifications):
            ttk.Label(frame, text=field_label).grid(row=row, column=0, sticky="w", pady=7, padx=(0, 12))
            variable = tk.StringVar(value=default)
            ttk.Entry(frame, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=7)
            variables[name] = variable
        self.fields[kind] = variables

    def _insert(self) -> None:
        tab_index = self.notebook.index(self.notebook.select())
        kind = ("pause", "mistype", "false-start", "key", "pace")[tab_index]
        values = {name: variable.get() for name, variable in self.fields[kind].items()}
        try:
            directive = build_control_directive(kind, values, self.max_pause)
        except (ValueError, KeyError, ActionScriptError) as exc:
            messagebox.showerror("Invalid text control", str(exc), parent=self.window)
            return
        replace_selection = bool(self.selected_text) and kind in {"mistype", "key"}
        self.on_insert(directive, replace_selection)
        self.close()

    def close(self) -> None:
        try:
            self.window.grab_release()
        except tk.TclError:
            pass
        self.window.destroy()
        self.on_close()

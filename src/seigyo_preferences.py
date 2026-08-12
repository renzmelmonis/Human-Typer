"""Persistent, user-editable Generated Actions behavior."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from collections.abc import Callable

import tkinter as tk
from tkinter import messagebox, ttk

from seigyo_config import APP_NAME


DEFAULT_EXPRESSIONS = (
    "uh",
    "wait",
    "okay",
    "so",
    "actually",
    "maybe",
    "no",
    "hmm",
    "listen",
    "look",
    "hold on",
    "just",
    "fine",
)


@dataclass(frozen=True)
class GeneratedPreferences:
    think_chance: float = 0.007
    false_start_chance: float = 0.006
    typo_chance: float = 0.003
    delayed_fix_chance: float = 0.55
    expressions: tuple[str, ...] = DEFAULT_EXPRESSIONS


def behavior_settings_path() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_NAME
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP_NAME.lower()
    return base / "generated-actions.json"


def load_generated_preferences(path: Path | None = None) -> GeneratedPreferences:
    config_path = path or behavior_settings_path()
    defaults = GeneratedPreferences()
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        expressions = payload.get("expressions", list(defaults.expressions))
        if not isinstance(expressions, list):
            expressions = list(defaults.expressions)
        normalized_expressions = tuple(
            value.strip() for value in expressions if isinstance(value, str) and value.strip()
        )
        return GeneratedPreferences(
            think_chance=max(0.0, min(1.0, float(payload.get("think_chance", defaults.think_chance)))),
            false_start_chance=max(
                0.0,
                min(1.0, float(payload.get("false_start_chance", defaults.false_start_chance))),
            ),
            typo_chance=max(0.0, min(1.0, float(payload.get("typo_chance", defaults.typo_chance)))),
            delayed_fix_chance=max(
                0.0,
                min(1.0, float(payload.get("delayed_fix_chance", defaults.delayed_fix_chance))),
            ),
            expressions=normalized_expressions,
        )
    except (OSError, ValueError, TypeError):
        return defaults


def save_generated_preferences(
    preferences: GeneratedPreferences,
    path: Path | None = None,
) -> None:
    config_path = path or behavior_settings_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(preferences)
    payload["expressions"] = list(preferences.expressions)
    config_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class GeneratedPreferencesDialog:
    def __init__(
        self,
        parent: tk.Misc,
        current: GeneratedPreferences,
        on_save: Callable[[GeneratedPreferences], None],
    ) -> None:
        self.parent = parent
        self.on_save = on_save
        self.window = tk.Toplevel(parent)
        self.window.withdraw()
        self.window.title("Seigyo — Generated Actions")
        self.window.geometry("610x560")
        self.window.minsize(560, 500)
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        self.think_var = tk.StringVar(value=f"{current.think_chance * 100:.2f}")
        self.false_start_var = tk.StringVar(value=f"{current.false_start_chance * 100:.2f}")
        self.typo_var = tk.StringVar(value=f"{current.typo_chance * 100:.2f}")
        self.delayed_fix_var = tk.StringVar(value=f"{current.delayed_fix_chance * 100:.1f}")

        shell = ttk.Frame(self.window, padding=20)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(3, weight=1)

        ttk.Label(shell, text="Generated Actions", font=("Avenir Next", 20, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            shell,
            text="Tune Seigyo's own humanization. Zero disables a behavior even when its checkbox is on.",
            wraplength=550,
        ).grid(row=1, column=0, sticky="w", pady=(4, 16))

        rates = ttk.LabelFrame(shell, text="Probabilities", padding=12)
        rates.grid(row=2, column=0, sticky="ew")
        rates.columnconfigure(1, weight=1)
        fields = (
            ("Thinking pause per character", self.think_var),
            ("False start per word boundary", self.false_start_var),
            ("Typo per letter or digit", self.typo_var),
            ("Delayed correction share", self.delayed_fix_var),
        )
        for row, (label, variable) in enumerate(fields):
            ttk.Label(rates, text=label).grid(row=row, column=0, sticky="w", pady=4)
            ttk.Spinbox(
                rates,
                from_=0,
                to=100,
                increment=0.1,
                textvariable=variable,
                width=9,
            ).grid(row=row, column=1, sticky="e", pady=4)
            ttk.Label(rates, text="%").grid(row=row, column=2, sticky="w", padx=(4, 0))

        expressions = ttk.LabelFrame(shell, text="False-start expressions — one per line", padding=12)
        expressions.grid(row=3, column=0, sticky="nsew", pady=(14, 0))
        expressions.columnconfigure(0, weight=1)
        expressions.rowconfigure(1, weight=1)
        ttk.Label(
            expressions,
            text="Add entries such as AHHHH, or remove every entry to prevent generated expressions.",
            wraplength=520,
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))
        text_wrap = ttk.Frame(expressions)
        text_wrap.grid(row=1, column=0, sticky="nsew")
        text_wrap.columnconfigure(0, weight=1)
        text_wrap.rowconfigure(0, weight=1)
        self.expressions_text = tk.Text(text_wrap, wrap="none", height=9, font=("Menlo", 11), padx=8, pady=8)
        self.expressions_text.grid(row=0, column=0, sticky="nsew")
        self.expressions_text.insert("1.0", "\n".join(current.expressions))
        scrollbar = ttk.Scrollbar(text_wrap, orient="vertical", command=self.expressions_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.expressions_text.configure(yscrollcommand=scrollbar.set)

        buttons = ttk.Frame(shell)
        buttons.grid(row=4, column=0, sticky="ew", pady=(16, 0))
        buttons.columnconfigure(1, weight=1)
        ttk.Button(buttons, text="Reset defaults", command=self._reset).grid(row=0, column=0, sticky="w")
        ttk.Button(buttons, text="Cancel", command=self.close).grid(row=0, column=2, padx=(0, 8))
        ttk.Button(buttons, text="Save", command=self._save).grid(row=0, column=3)

        self.window.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.window.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.window.winfo_height()) // 2)
        self.window.geometry(f"+{x}+{y}")
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()
        self.window.grab_set()

    def _reset(self) -> None:
        defaults = GeneratedPreferences()
        self.think_var.set(f"{defaults.think_chance * 100:.2f}")
        self.false_start_var.set(f"{defaults.false_start_chance * 100:.2f}")
        self.typo_var.set(f"{defaults.typo_chance * 100:.2f}")
        self.delayed_fix_var.set(f"{defaults.delayed_fix_chance * 100:.1f}")
        self.expressions_text.delete("1.0", "end")
        self.expressions_text.insert("1.0", "\n".join(defaults.expressions))

    def _save(self) -> None:
        try:
            percentages = [
                float(self.think_var.get()),
                float(self.false_start_var.get()),
                float(self.typo_var.get()),
                float(self.delayed_fix_var.get()),
            ]
        except ValueError:
            messagebox.showerror("Invalid Generated Actions settings", "Every probability must be a number.", parent=self.window)
            return
        if any(value < 0 or value > 100 for value in percentages):
            messagebox.showerror("Invalid Generated Actions settings", "Probabilities must be between 0% and 100%.", parent=self.window)
            return
        expressions = tuple(
            line.strip()
            for line in self.expressions_text.get("1.0", "end-1c").splitlines()
            if line.strip()
        )
        if any(len(value) > 80 for value in expressions):
            messagebox.showerror("Invalid Generated Actions settings", "Each expression must be 80 characters or fewer.", parent=self.window)
            return
        preferences = GeneratedPreferences(
            think_chance=percentages[0] / 100,
            false_start_chance=percentages[1] / 100,
            typo_chance=percentages[2] / 100,
            delayed_fix_chance=percentages[3] / 100,
            expressions=expressions,
        )
        self.on_save(preferences)
        self.close()

    def close(self) -> None:
        try:
            self.window.grab_release()
        except tk.TclError:
            pass
        self.window.destroy()

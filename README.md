# Auto Typer

Auto Typer is a small Tkinter desktop app that sends text to the active window with human-like timing. It keeps outgoing key actions in FIFO order, then adds natural pacing through pauses, false starts, and typo corrections.

## Features

- Editable script panel with file loading and sample reset
- FIFO key-action queue for characters, enter, tab, backspace, and corrections
- Live words-per-minute control while typing
- Optional thinking pauses, false starts, and typo corrections
- Start delay, progress tracking, pause/resume, and stop controls
- Local-only desktop app with no network calls

## Requirements

- Python 3.11 or newer
- Tkinter
- pyautogui

## Queue Model

Auto Typer turns typing work into ordered key actions. Each character or correction enters the queue in the order it should happen, and the sender drains that queue one action at a time. This keeps the visible output consistent even when the app inserts pauses, backspaces, and retyped text.

## Safety Notes

Auto Typer sends real keystrokes to whichever window currently has focus. PyAutoGUI fail-safe remains enabled, so moving the mouse pointer to a screen corner can interrupt automation.

## License

MIT License. See [LICENSE](LICENSE).

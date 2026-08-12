# Seigyo

**Human cadence. Precise control.**

Seigyo is a focused macOS desktop utility that sends a script to the active window with human-like timing. It preserves FIFO key order while adding adjustable pace, thinking pauses, false starts, and typo corrections.

The name comes from 制御 (*seigyo*): control, regulation, or governing a system. Sei, the minimal keycap-shaped control spirit, gives the app a calm visual and audio identity built around deliberate rhythm.

## Features

- Editable script workspace with file loading and a built-in sample
- FIFO queue for characters, Enter, Tab, Backspace, and corrections
- Live words-per-minute control while typing
- Optional thinking pauses, false starts, and typo corrections
- Read-only AI prompt template with clipboard validation and direct editor paste support
- Tiny, color-coded, hoverable action icons for pauses, mistakes, false starts, special keys, and pace changes
- Text Actions, Generated Actions, Both, and Off playback modes
- Configurable generated probabilities, correction style, and false-start expression library
- Start delay, progress tracking, pause/resume, and stop controls
- Cinematic control-core boot sequence and animated mascot states
- Layered original stereo cues for boot, begin, pause, resume, stop, and completion
- Multi-resolution macOS icon with an optically enlarged small-size Sei for Finder list views
- Configurable global shortcuts for Start, Pause, Resume, Stop, and Show Seigyo
- Local-only operation with no application network calls
- Reproducible macOS `.app` packaging

## Run from source

Requirements: Python 3.11 or newer, Tkinter, and macOS Accessibility permission for the terminal or application sending keystrokes.

The packaged app uses a stable local signing requirement so Accessibility approval survives subsequent development rebuilds. When upgrading from an older build that used a changing hash-based identity, remove the existing Seigyo row from System Settings > Privacy & Security > Accessibility, add `Distributions/Seigyo.app` again, and enable it once.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python src/seigyo.py
```

Seigyo sends real keystrokes to whichever window has focus after the configured delay. PyAutoGUI's fail-safe remains enabled: move the pointer to a screen corner to interrupt automation.

## Global shortcuts

Choose **Shortcuts…** in the header to record custom bindings. Each shortcut must be unique and include Control, Option, or Command; Shift can be added as an extra modifier. On macOS, Seigyo uses native AppKit key monitors and dispatches actions safely back to the UI thread. Defaults:

- Start: `⌃⌥S`
- Pause: `⌃⌥P`
- Resume: `⌃⌥R`
- Stop: `⌃⌥X`
- Show Seigyo: `⌃⌥O`

Bindings remain active while another application has focus and are restored at launch. On macOS they are saved to `~/Library/Application Support/Seigyo/settings.json`. Global key monitoring uses the same macOS Accessibility permission required for typing control.

## AI Assist and Text Actions

Open the **AI Assist** tab and choose **Copy Full Prompt**. Seigyo builds a provider-neutral prompt using the current script, WPM, and maximum pause. You can submit that prompt to an external AI of your choice; Seigyo itself remains local-only and makes no network requests.

The copied prompt calculates a source-specific action budget and requests varied coverage across the entire script. Its typist persona models a thoughtful high-school student composing an assignment: alternating fluent bursts with spelling recollection, mid-word hesitation, rereading, revisions, and changing confidence without falling into a mechanical rhythm. It explicitly balances contextual pauses, QWERTY-based corrections, false starts, special-key preparation, and paired pace regions while requiring most controls to appear inside phrases rather than only at sentence boundaries. Replacement examples and a final compliance gate teach external models that `mistype` and `key` tags replace source characters instead of preceding duplicate copies.

Copy the AI response, then either choose **Paste AI Result** or paste it directly over the complete Script editor. Seigyo requires no metadata header, version, or source hash. It directly compares reconstructed output with the current source; a mismatching full paste is rejected and the previous script is restored. Valid actions automatically select **Text Actions**, and control markup is never typed into the target window.

The action language supports:

- `[[sg:pause ms=650 reason="forming the next clause"]]`
- `[[sg:mistype wrong="teh" correct="the" pause_ms=280 reason="letter transposition"]]`
- `[[sg:false-start text="Actually, " pause_ms=700 reason="reframing the sentence"]]`
- `[[sg:key value="$" pre_ms=90 reason="Shift+4 reach"]]`
- `[[sg:pace factor=0.82 reason="dense technical token"]]`

Action controls collapse to tiny icons by default so heavily formatted scripts remain readable. Hover an icon for a structured card describing what Seigyo will type, how long it will wait, what it will correct, and why. Turn off **Compact actions** to edit the full markup, or choose **Add control…** to build a validated control with a form. Raw `[[sg:…]]` tags remain fully editable for external-AI and advanced manual workflows.

Playback modes:

- **Text Actions** executes authored actions with subtle low-level key jitter.
- **Generated Actions** ignores authored behavior and applies Seigyo's existing random options to the reconstructed final text.
- **Both** executes authored actions and layers enabled Generated Actions on canonical text.
- **Off** ignores both action sources and types the reconstructed final text at fixed WPM cadence.

Choose **Customize…** under Generated behavior to set thinking, false-start, typo, and delayed-correction percentages. The false-start expression library is fully editable: add entries such as `AHHHH`, replace the defaults, or leave it empty to disable generated expressions.

## Build the macOS app

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
./tools/build_macos_app.sh
```

The sole runtime export is written to `Distributions/Seigyo.app`. No ZIP, loose executable, source file, or duplicate PyInstaller directory is placed beside it.

The Python modules under `src/` are the maintainable source used to rebuild or modify Seigyo. They are not needed by someone who only runs the packaged application.

## Test

```bash
.venv/bin/python -m unittest discover -s tests -v
```

## Project map

```text
src/seigyo.py          application UI and executable entrypoint
src/seigyo_action_editor.py manual inline-control authoring dialog
src/seigyo_actions.py  action parser, validation, and playback models
src/seigyo_ai.py       AI prompt, clipboard workflow, summary, and editor highlighting
src/seigyo_controls.py compact cadence, playback-source, progress, and run controls
src/seigyo_config.py   identity, defaults, and resource lookup
src/seigyo_engine.py   FIFO typing and human-cadence engine
src/seigyo_preferences.py generated-action preferences and editor
src/seigyo_shortcuts.py persistent global shortcut subsystem
src/seigyo_visuals.py  mascot, animation, signal, and sound components
assets/branding/       original ImageGen mascot master
assets/icons/          runtime PNG and macOS ICNS assets
assets/sounds/         generated cinematic stereo cues
docs/BRAND.md          name, mascot, theme, motion, and sound rationale
docs/archive/          useful pre-rebrand reference material
tools/                 reproducible asset and macOS build tools
tests/                 core queue and file-loading checks
Distributions/         contains only the exported Seigyo.app
```

## License

MIT License. See [LICENSE](LICENSE).

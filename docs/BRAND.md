# Seigyo Brand System

## Name

**Seigyo** is the romanization of 制御: control, regulation, or governing a system. The name fits a human typer because the product is not about raw automation speed; it governs cadence, variation, pausing, correction, and the order of every queued key action.

## Mascot

**Sei** is a small control spirit built from the silhouette of a rounded keycap. Two dot eyes keep the face calm and readable at small sizes. The caret on Sei's forehead connects the character to text input, while the orbit represents a queue moving in a deliberate rhythm.

Sei is intentionally not an animal or a culturally specific character. The minimal geometry makes the mascot flexible, neutral, and recognizable from a 16-pixel icon to the animated app header.

## Visual theme

- Ink `#111827`: focus and control
- Signal mint `#72E0C3`: active motion and successful flow
- Warm ivory `#F7F3E8`: a tactile keycap and a human touch
- Paper `#ECE9E2`: a softer workspace than conventional utility gray
- Coral `#FF7A70`: stop and caution moments only

The interface uses strong hierarchy, generous spacing, rounded key-like surfaces, and one orbit motif. The cinematic boot presents Seigyo as a control system coming online: Sei resolves inside expanding signal rings while telemetry calibrates rhythm and synchronizes the key queue. During use, breathing, blinking, orbit speed, state pulses, and an animated signal strip communicate meaningful actions without distracting from the script.

Global shortcuts extend the control-system metaphor beyond the window. Their settings panel uses the same keycap surfaces and telemetry language, while shortcut-driven actions trigger the corresponding mascot state, signal animation, and cinematic sound cue.

## Sound theme

The seven original stereo cues are synthesized locally by `tools/generate_cinematic_sounds.py`. The 3.35-second boot cue layers a low control-core pad, signal pulses, a rising synchronization sweep, and an ivory-bright resolve. Begin and resume use upward motion; pause and stop fall and dampen; completion resolves as a restrained four-note arc. They can be disabled from the header after startup.

## Image generation record

The mascot master was created with the built-in ImageGen workflow using a `logo-brand` prompt. The prompt specified a centered ivory keycap spirit with dot eyes, a mint caret, one controlled orbit, an ink background, no text, and no resemblance to an existing brand. It remains the concept reference. Runtime PNG and ICNS assets are rendered deterministically by `tools/build_icon.py`, using the same rounded keycap, caret, eyes, and orbit geometry as the live in-app mascot.

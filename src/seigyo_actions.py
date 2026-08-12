"""Readable action scripts for AI-assisted Seigyo playback."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from enum import Enum


ACTION_PREFIX = "[[sg:"
ACTION_SUFFIX = "]]"


class PlaybackMode(str, Enum):
    TEXT_ACTIONS = "text_actions"
    GENERATED_ACTIONS = "generated_actions"
    BOTH = "both"
    OFF = "off"


class ActionKind(str, Enum):
    TEXT = "text"
    SCRIPT = "script"
    PAUSE = "pause"
    MISTYPE = "mistype"
    FALSE_START = "false-start"
    KEY = "key"
    PACE = "pace"
    INVALID = "invalid"


@dataclass(frozen=True)
class PlaybackAction:
    kind: ActionKind
    text: str = ""
    wrong: str = ""
    correct: str = ""
    milliseconds: int = 0
    factor: float = 1.0
    reason: str = ""


@dataclass(frozen=True)
class ActionAnnotation:
    start: int
    end: int
    kind: ActionKind
    reason: str = ""
    error: str = ""


@dataclass(frozen=True)
class CompiledScript:
    source: str
    canonical_text: str
    actions: tuple[PlaybackAction, ...]
    annotations: tuple[ActionAnnotation, ...]
    estimated_added_delay_ms: int

    def action_counts(self) -> dict[ActionKind, int]:
        counts = {kind: 0 for kind in ActionKind if kind not in {ActionKind.TEXT, ActionKind.INVALID}}
        for action in self.actions:
            if action.kind in counts:
                counts[action.kind] += 1
        return counts


class ActionScriptError(ValueError):
    def __init__(self, message: str, source: str, offset: int) -> None:
        self.message = message
        self.offset = max(0, min(offset, len(source)))
        self.line = source.count("\n", 0, self.offset) + 1
        last_newline = source.rfind("\n", 0, self.offset)
        self.column = self.offset - last_newline
        super().__init__(f"Line {self.line}, column {self.column}: {message}")


def _parse_attributes(tokens: list[str], source: str, offset: int) -> dict[str, str]:
    attributes: dict[str, str] = {}
    for token in tokens:
        if "=" not in token:
            raise ActionScriptError(f"Expected name=value, found {token!r}.", source, offset)
        name, value = token.split("=", 1)
        if not name or not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            raise ActionScriptError(f"Invalid attribute name {name!r}.", source, offset)
        if name in attributes:
            raise ActionScriptError(f"Duplicate attribute {name!r}.", source, offset)
        attributes[name] = value
    return attributes


def _require_attributes(
    action_name: str,
    attributes: dict[str, str],
    required: set[str],
    optional: set[str],
    source: str,
    offset: int,
) -> None:
    missing = sorted(required - attributes.keys())
    unknown = sorted(attributes.keys() - required - optional)
    if missing:
        raise ActionScriptError(
            f"{action_name} is missing {', '.join(missing)}.", source, offset
        )
    if unknown:
        raise ActionScriptError(
            f"{action_name} does not support {', '.join(unknown)}.", source, offset
        )


def _milliseconds(
    value: str,
    name: str,
    max_pause: float,
    source: str,
    offset: int,
) -> int:
    try:
        milliseconds = int(value)
    except ValueError as exc:
        raise ActionScriptError(f"{name} must be a whole number of milliseconds.", source, offset) from exc
    maximum = int(max_pause * 1000)
    if not 0 <= milliseconds <= maximum:
        raise ActionScriptError(
            f"{name} must be between 0 and {maximum} ms for the current Max pause.",
            source,
            offset,
        )
    return milliseconds


def _reason(attributes: dict[str, str], source: str, offset: int) -> str:
    reason = attributes["reason"].strip()
    if not reason:
        raise ActionScriptError("reason cannot be empty.", source, offset)
    if len(reason) > 160:
        raise ActionScriptError("reason must be 160 characters or fewer.", source, offset)
    return reason


def _parse_directive(
    inner: str,
    source: str,
    offset: int,
    max_pause: float,
) -> tuple[PlaybackAction | None, str]:
    try:
        tokens = shlex.split(inner, posix=True)
    except ValueError as exc:
        raise ActionScriptError(f"Malformed action: {exc}.", source, offset) from exc
    if not tokens:
        raise ActionScriptError("Action name is missing.", source, offset)

    action_name = tokens[0]
    attributes = _parse_attributes(tokens[1:], source, offset)

    if action_name == ActionKind.SCRIPT.value:
        # Legacy metadata from Seigyo 1.3.0 is accepted and ignored. New prompts
        # intentionally emit no version or fingerprint header.
        return None, ""

    if action_name == ActionKind.PAUSE.value:
        _require_attributes(action_name, attributes, {"ms", "reason"}, set(), source, offset)
        milliseconds = _milliseconds(attributes["ms"], "ms", max_pause, source, offset)
        reason = _reason(attributes, source, offset)
        return PlaybackAction(ActionKind.PAUSE, milliseconds=milliseconds, reason=reason), ""

    if action_name == ActionKind.MISTYPE.value:
        _require_attributes(
            action_name,
            attributes,
            {"wrong", "correct", "pause_ms", "reason"},
            set(),
            source,
            offset,
        )
        wrong = attributes["wrong"]
        correct = attributes["correct"]
        if not wrong or not correct:
            raise ActionScriptError("mistype wrong and correct text cannot be empty.", source, offset)
        if len(wrong) > 80 or len(correct) > 80:
            raise ActionScriptError("mistype text must be 80 characters or fewer.", source, offset)
        milliseconds = _milliseconds(attributes["pause_ms"], "pause_ms", max_pause, source, offset)
        reason = _reason(attributes, source, offset)
        return (
            PlaybackAction(
                ActionKind.MISTYPE,
                wrong=wrong,
                correct=correct,
                milliseconds=milliseconds,
                reason=reason,
            ),
            correct,
        )

    if action_name == ActionKind.FALSE_START.value:
        _require_attributes(action_name, attributes, {"text", "pause_ms", "reason"}, set(), source, offset)
        temporary = attributes["text"]
        if not temporary:
            raise ActionScriptError("false-start text cannot be empty.", source, offset)
        if len(temporary) > 80:
            raise ActionScriptError("false-start text must be 80 characters or fewer.", source, offset)
        milliseconds = _milliseconds(attributes["pause_ms"], "pause_ms", max_pause, source, offset)
        reason = _reason(attributes, source, offset)
        return (
            PlaybackAction(
                ActionKind.FALSE_START,
                text=temporary,
                milliseconds=milliseconds,
                reason=reason,
            ),
            "",
        )

    if action_name == ActionKind.KEY.value:
        _require_attributes(action_name, attributes, {"value", "pre_ms", "reason"}, set(), source, offset)
        key_value = attributes["value"]
        named_keys = {"enter": "\n", "tab": "\t", "space": " "}
        canonical = named_keys.get(key_value.lower(), key_value)
        if len(canonical) != 1:
            raise ActionScriptError("key value must be enter, tab, space, or one literal character.", source, offset)
        milliseconds = _milliseconds(attributes["pre_ms"], "pre_ms", max_pause, source, offset)
        reason = _reason(attributes, source, offset)
        return (
            PlaybackAction(
                ActionKind.KEY,
                text=canonical,
                milliseconds=milliseconds,
                reason=reason,
            ),
            canonical,
        )

    if action_name == ActionKind.PACE.value:
        _require_attributes(action_name, attributes, {"factor", "reason"}, set(), source, offset)
        try:
            factor = float(attributes["factor"])
        except ValueError as exc:
            raise ActionScriptError("pace factor must be a number.", source, offset) from exc
        if not 0.25 <= factor <= 2.0:
            raise ActionScriptError("pace factor must be between 0.25 and 2.0.", source, offset)
        reason = _reason(attributes, source, offset)
        return PlaybackAction(ActionKind.PACE, factor=factor, reason=reason), ""

    raise ActionScriptError(f"Unsupported action {action_name!r}.", source, offset)


def _append_text_action(actions: list[PlaybackAction], text: str) -> None:
    if not text:
        return
    if actions and actions[-1].kind == ActionKind.TEXT:
        previous = actions[-1]
        actions[-1] = PlaybackAction(ActionKind.TEXT, text=previous.text + text)
    else:
        actions.append(PlaybackAction(ActionKind.TEXT, text=text))


def compile_action_script(
    text: str,
    max_pause: float,
) -> CompiledScript:
    """Validate markup and compile it into canonical text plus ordered actions."""
    actions: list[PlaybackAction] = []
    annotations: list[ActionAnnotation] = []
    canonical_parts: list[str] = []
    literal: list[str] = []
    added_delay = 0
    index = 0

    def flush_literal() -> None:
        if not literal:
            return
        value = "".join(literal)
        literal.clear()
        canonical_parts.append(value)
        _append_text_action(actions, value)

    while index < len(text):
        if text.startswith("\\" + ACTION_PREFIX, index):
            literal.append(ACTION_PREFIX)
            index += len(ACTION_PREFIX) + 1
            continue
        if not text.startswith(ACTION_PREFIX, index):
            literal.append(text[index])
            index += 1
            continue

        flush_literal()
        end_marker = text.find(ACTION_SUFFIX, index + len(ACTION_PREFIX))
        if end_marker < 0:
            raise ActionScriptError("Action is missing its closing ]].", text, index)
        directive_end = end_marker + len(ACTION_SUFFIX)
        inner = text[index + len(ACTION_PREFIX) : end_marker].strip()
        action, canonical = _parse_directive(inner, text, index, max_pause)
        action_name = inner.split(maxsplit=1)[0] if inner else ""
        try:
            kind = ActionKind(action_name)
        except ValueError:
            kind = ActionKind.INVALID

        if kind != ActionKind.SCRIPT:
            if action is not None:
                actions.append(action)
                added_delay += action.milliseconds
            canonical_parts.append(canonical)

        reason = action.reason if action is not None else "Action script metadata"
        annotations.append(ActionAnnotation(index, directive_end, kind, reason=reason))
        index = directive_end

    flush_literal()
    canonical_text = "".join(canonical_parts)
    return CompiledScript(
        source=text,
        canonical_text=canonical_text,
        actions=tuple(actions),
        annotations=tuple(annotations),
        estimated_added_delay_ms=added_delay,
    )


def scan_action_annotations(text: str, max_pause: float = 60.0) -> tuple[ActionAnnotation, ...]:
    """Tolerantly scan editor markup so valid and invalid actions can be colored."""
    annotations: list[ActionAnnotation] = []
    index = 0
    while index < len(text):
        marker = text.find(ACTION_PREFIX, index)
        if marker < 0:
            break
        if marker > 0 and text[marker - 1] == "\\":
            index = marker + len(ACTION_PREFIX)
            continue
        end_marker = text.find(ACTION_SUFFIX, marker + len(ACTION_PREFIX))
        if end_marker < 0:
            annotations.append(
                ActionAnnotation(marker, len(text), ActionKind.INVALID, error="Missing closing ]].")
            )
            break
        directive_end = end_marker + len(ACTION_SUFFIX)
        inner = text[marker + len(ACTION_PREFIX) : end_marker].strip()
        try:
            action, _canonical = _parse_directive(inner, text, marker, max_pause)
            action_name = inner.split(maxsplit=1)[0] if inner else ""
            kind = ActionKind(action_name)
            reason = action.reason if action is not None else "Action script metadata"
            annotations.append(ActionAnnotation(marker, directive_end, kind, reason=reason))
        except (ActionScriptError, ValueError) as exc:
            annotations.append(
                ActionAnnotation(marker, directive_end, ActionKind.INVALID, error=str(exc))
            )
        index = directive_end
    return tuple(annotations)

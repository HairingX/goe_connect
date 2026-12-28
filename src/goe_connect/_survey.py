"""What of a charger is not understood, and what is different after a new firmware."""
from __future__ import annotations

from collections.abc import Mapping
from typing import cast

from ._details import DETAILS, Kind
from ._keys import NAMED
from ._settings import ACTIONS, ALL
from ._state import parse_state


def not_understood(raw: Mapping[str, object]) -> dict[str, str]:
    """What the charger gives and this library cannot read, by its name here with its key there.

    A choice with a number that has no name, or a value that has another form than it had.
    """
    found = {one.name: one.key for one in ALL if one.exists(raw) and one.read(raw) is None
             and one.given(raw)}
    # A moment can be from before the charger last started, which is no fault of its form.
    found |= {one.name: one.key for one in DETAILS if one.kind is not Kind.SINCE_START
              and one.given(raw) and one.read(raw) is None}
    state = parse_state(raw)
    if state.reason_number is not None and state.reason is None:
        found["reason"] = "modelStatus"
    if state.error_number is not None and state.error is None:
        found["error"] = "err"
    return found


def lacking(raw: Mapping[str, object]) -> tuple[str, ...]:
    """The names of the settings, actions and details this charger does not have."""
    return tuple(one.name for one in (*ALL, *ACTIONS, *DETAILS) if not one.exists(raw))


def _form(key: str, value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "list"
    inside = sorted(cast(Mapping[str, object], value))
    # The names inside a value nobody knows could be private.
    return f"object of {', '.join(inside)}" if key in NAMED else f"object of {len(inside)}"


def forms(raw: Mapping[str, object]) -> dict[str, str]:
    """The form of each value the charger gives, without the value: to be kept and compared."""
    return {key: _form(key, value) for key, value in raw.items()}


def compare_forms(before: Mapping[str, str], after: Mapping[str, str]) -> dict[str, object]:
    """What came, what went and what has another form, as after a new firmware.

    A value that is or was null has no form to compare.
    """
    changed = {key: f"{before[key]} -> {after[key]}" for key in sorted(before.keys() & after.keys())
               if before[key] != after[key] and "null" not in (before[key], after[key])}
    return {"new": sorted(after.keys() - before.keys()), "gone": sorted(before.keys() - after.keys()),
            "changed": changed}

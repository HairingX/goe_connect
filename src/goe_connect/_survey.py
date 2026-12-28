"""What of a charger is not understood, and what is different after a new firmware."""
from __future__ import annotations

from collections.abc import Mapping
from typing import cast

from ._details import DETAILS, Kind
from ._keys import NAMED, PRIVATE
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


NOTHING = ("null", "empty list")
"""The forms of a value that has none yet."""


def _form(value: object, names: bool) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        items = [_form(item, names) for item in cast(list[object], value)]
        if not items:
            return "empty list"
        # Numbers have their meaning by their place, while other lists grow and shrink.
        length = f"{len(items)} " if set(items) == {"number"} else ""
        return f"list of {length}{' or '.join(sorted(set(items)))}"
    inside = cast(Mapping[str, object], value)
    return f"object of {', '.join(sorted(inside))}" if names else f"object of {len(inside)}"


def forms(raw: Mapping[str, object]) -> dict[str, str]:
    """The form of each value the charger gives, without the value: to be kept and compared.

    The names inside an object are given when they are go-e's own; else they could be private.
    """
    return {key: _form(value, key == "cards" or (key in NAMED and key not in PRIVATE))
            for key, value in raw.items()}


def compare_forms(before: Mapping[str, str], after: Mapping[str, str]) -> dict[str, object]:
    """What came, what went, what has another form, and what no longer or only now has a value,
    as after a new firmware."""
    both = sorted(before.keys() & after.keys())
    return {
        "new": sorted(after.keys() - before.keys()),
        "gone": sorted(before.keys() - after.keys()),
        "changed": {key: f"{before[key]} -> {after[key]}" for key in both if before[key] != after[key]
                    and before[key] not in NOTHING and after[key] not in NOTHING},
        "no_value_now": [key for key in both
                         if after[key] in NOTHING and before[key] not in NOTHING],
        "a_value_now": [key for key in both
                        if before[key] in NOTHING and after[key] not in NOTHING],
    }

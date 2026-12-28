"""The scheduler of firmware 60: up to ten rules in one list."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import time
from typing import cast

from ._settings import RULES, SCHEDULE, NotPossibleError

MOST_RULES = 10

WEEKDAYS = {"sunday": 1, "monday": 2, "tuesday": 4, "wednesday": 8, "thursday": 16, "friday": 32,
            "saturday": 64}
"""The bit of each day."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class Rule:
    """When the charger may charge, or may not."""

    enabled: bool
    days: frozenset[str]
    begin: time
    end: time
    control: str
    """What it does in that time: one of the scheduler's choices but `off`."""

    def write(self) -> dict[str, object]:
        """The rule in the charger's form.

        Raises:
            NotPossibleError: a day or `control` is not one there is.
        """
        if not self.days or self.days - WEEKDAYS.keys() or SCHEDULE.get(self.control, 0) == 0:
            raise NotPossibleError("schedule", "no_choice")
        return {
            "enabled": self.enabled,
            "weekdays": sum(WEEKDAYS[day] for day in self.days),
            "begin": [self.begin.hour, self.begin.minute, self.begin.second],
            "end": [self.end.hour, self.end.minute, self.end.second],
            "control": SCHEDULE[self.control],
        }


def _time(value: object) -> time | None:
    parts = cast(list[object], value) if isinstance(value, list) else []
    if len(parts) != 3 or not all(isinstance(part, int) for part in parts):
        return None
    hour, minute, second = cast(list[int], parts)
    try:
        return time(hour, minute, second)
    except ValueError:
        return None


def _rule(value: object) -> Rule | None:
    if not isinstance(value, dict):
        return None
    raw = cast(Mapping[str, object], value)
    begin, end, days = _time(raw.get("begin")), _time(raw.get("end")), raw.get("weekdays")
    control = next((name for name, number in SCHEDULE.items() if number == raw.get("control")), None)
    if begin is None or end is None or control is None or not isinstance(days, int):
        return None
    return Rule(enabled=raw.get("enabled") is True, begin=begin, end=end, control=control,
                days=frozenset(day for day, bit in WEEKDAYS.items() if days & bit))


def rules(raw: Mapping[str, object]) -> tuple[Rule | None, ...] | None:
    """The scheduler's rules, None for one in a form that is not known; None without the scheduler."""
    found = raw.get(RULES)
    return tuple(_rule(each) for each in cast(Sequence[object], found)) if isinstance(
        found, list) else None

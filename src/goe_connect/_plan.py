"""The charger's own plan for charging in the cheapest hours before a deadline."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import cast

HOUR = timedelta(hours=1)
QUARTER = timedelta(minutes=15)
"""The two lengths a price can be for: firmware from 60.0 also takes prices for each quarter."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class Block:
    """Slots in a row that the charger has chosen."""

    start: datetime
    end: datetime


@dataclass(frozen=True, kw_only=True, match_args=False)
class ChargingPlan:
    """When the charger means to charge.

    It works the plan out again all the time, so a later reading can have another one.
    """

    deadline: datetime
    """When the energy must be in the car."""

    charging_time: timedelta
    """How long the charger expects to charge."""

    enough_time: bool
    """Whether the energy can be delivered before the deadline."""

    slots: tuple[datetime, ...]
    """The start of each slot the charger has chosen, the earliest first."""

    @property
    def slot_length(self) -> timedelta:
        """How long a slot is. The charger does not say it; the slots and the time needed do."""
        apart = (later - earlier for earlier, later in pairwise(self.slots))
        if (any(slot.minute for slot in self.slots) or any(gap < HOUR for gap in apart)
                or self.charging_time <= len(self.slots) * QUARTER):
            return QUARTER
        return HOUR

    @property
    def blocks(self) -> tuple[Block, ...]:
        """The chosen slots, those in a row put together.

        A single slot ends when the charging time is over. With more slots the charger does not
        say which one it uses only a part of, so each block ends with its last slot.
        """
        length = self.slot_length
        if len(self.slots) == 1:
            start = self.slots[0]
            return (Block(start=start, end=start + min(self.charging_time, length)),)
        found: list[Block] = []
        for slot in self.slots:
            if found and found[-1].end == slot:
                found[-1] = Block(start=found[-1].start, end=slot + length)
            else:
                found.append(Block(start=slot, end=slot + length))
        return tuple(found)

    @property
    def start(self) -> datetime | None:
        """When the first chosen slot starts."""
        return self.slots[0] if self.slots else None

    @property
    def end(self) -> datetime | None:
        """When the last block ends, at the latest."""
        return self.blocks[-1].end if self.slots else None


def _moment(value: object) -> datetime | None:
    """A moment the charger gives in UTC, without saying so."""
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return found.replace(tzinfo=UTC) if found.tzinfo is None else found.astimezone(UTC)


def _duration(value: object) -> timedelta | None:
    if not isinstance(value, str) or not (found := re.fullmatch(r"(\d+):(\d\d):(\d\d)", value)):
        return None
    hours, minutes, seconds = (int(part) for part in found.groups())
    return timedelta(hours=hours, minutes=minutes, seconds=seconds)


def parse_plan(value: object) -> ChargingPlan | None:
    """The plan in the charger's own form, or None when it has none that can be read."""
    if not isinstance(value, dict):
        return None
    raw = cast(Mapping[str, object], value)
    deadline, charging_time = _moment(raw.get("utc")), _duration(raw.get("neededTime"))
    if deadline is None or charging_time is None:
        return None
    prices = raw.get("prices")
    chosen = cast(Sequence[object], prices) if isinstance(prices, list) else ()
    slots = {slot for item in chosen if (slot := _moment(item)) is not None}
    return ChargingPlan(
        deadline=deadline,
        charging_time=charging_time,
        enough_time=raw.get("notEnoughActivated") is not True,
        slots=tuple(sorted(slots)),
    )

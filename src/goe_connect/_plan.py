"""The charger's own plan for charging in the cheapest hours before a deadline."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import MAXYEAR, MINYEAR, UTC, datetime, timedelta
from itertools import pairwise
from typing import cast

HOUR = timedelta(hours=1)
QUARTER = timedelta(minutes=15)
"""The two lengths a price can be for: firmware from 60.0 also takes prices for each quarter."""

LONGEST = timedelta(days=30)
"""No plan is longer; a larger number is an error."""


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

    made_at: datetime
    """The charger's own clock at the reading."""

    charging_time: timedelta
    """How long the charger expects to charge from now on. It gets shorter while it charges."""

    enough_time: bool
    """Whether the energy can be delivered before the deadline."""

    slots: tuple[datetime, ...]
    """The start of each slot the charger has chosen, the earliest first."""

    slot_length: timedelta
    """How long each slot is."""

    @property
    def blocks(self) -> tuple[Block, ...]:
        """The chosen slots, those in a row put together.

        The end of a single slot is when the charging is over. With more slots the charger does
        not say which one it uses only a part of, so each block ends with its last slot.
        """
        if len(self.slots) == 1:
            start = self.slots[0]
            over = max(start, self.made_at) + self.charging_time
            return (Block(start=start, end=min(over, start + self.slot_length)),)
        found: list[Block] = []
        for slot in self.slots:
            if found and found[-1].end == slot:
                found[-1] = Block(start=found[-1].start, end=slot + self.slot_length)
            else:
                found.append(Block(start=slot, end=slot + self.slot_length))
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
        found = found.replace(tzinfo=UTC) if found.tzinfo is None else found.astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    # Far from any plan, and near where a calculation would leave the calendar.
    return found if MINYEAR + 1 < found.year < MAXYEAR else None


def _duration(value: object) -> timedelta | None:
    if not isinstance(value, str) or not (
            found := re.fullmatch(r"(\d{1,4}):(\d\d):(\d\d)", value)):
        return None
    hours, minutes, seconds = (int(part) for part in found.groups())
    length = timedelta(hours=hours, minutes=minutes, seconds=seconds)
    return length if length <= LONGEST else None


def _slot_length(slots: Sequence[datetime], price: object) -> timedelta:
    """An hour or a quarter, as the slots or else the charger's present price show."""
    if any(slot.minute for slot in slots) or any(
            later - earlier < HOUR for earlier, later in pairwise(slots)):
        return QUARTER
    if isinstance(price, dict):
        start, end = (cast(Mapping[str, object], price).get(key) for key in ("start", "end"))
        if isinstance(start, int) and isinstance(end, int) and (
                end - start == QUARTER.total_seconds()):
            return QUARTER
    return HOUR


def parse_plan(value: object, price: object = None) -> ChargingPlan | None:
    """The plan in the charger's own form, or None when it has none that can be read.

    Args:
        price: the present price in the charger's own form, which tells how long a price lasts.
    """
    if not isinstance(value, dict):
        return None
    raw = cast(Mapping[str, object], value)
    deadline, charging_time, remaining = (
        _moment(raw.get("utc")), _duration(raw.get("neededTime")),
        _duration(raw.get("remainingTime")))
    if deadline is None or charging_time is None or remaining is None:
        return None
    prices = raw.get("prices")
    chosen = cast(Sequence[object], prices) if isinstance(prices, list) else ()
    slots = tuple(sorted({slot for item in chosen if (slot := _moment(item)) is not None}))
    return ChargingPlan(
        deadline=deadline,
        made_at=deadline - remaining,
        charging_time=charging_time,
        enough_time=raw.get("notEnoughActivated") is not True,
        slots=slots,
        slot_length=_slot_length(slots, price),
    )

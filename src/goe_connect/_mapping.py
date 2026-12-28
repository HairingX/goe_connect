"""Finding out what a value means, by comparing readings with what go-e's app shows.

Nothing here talks to a charger: each function takes readings of every value it has.
"""
from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

LARGEST = 10**15
"""A larger number is no measurement."""

type Plain = str | float | bool | None

SCALES = (1.0, 10.0, 60.0, 100.0, 1000.0, 3600.0, 60_000.0, 3_600_000.0)
"""How much larger the charger's number may be than the one shown: Wh for kWh, ms for minutes."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class ValueChange:
    """A value that is not the same in two readings."""

    path: str
    before: Plain
    after: Plain


@dataclass(frozen=True, kw_only=True, match_args=False)
class ValueMatch:
    """A value that can be the one shown."""

    path: str
    value: Plain
    scale: float
    """The charger's number is this many times the one shown."""


def _walk(path: str, value: object) -> Iterator[tuple[str, Plain]]:
    if isinstance(value, dict):
        for key, item in cast(Mapping[str, object], value).items():
            yield from _walk(f"{path}.{key}", item)
    elif isinstance(value, list):
        for index, item in enumerate(cast(Sequence[object], value)):
            yield from _walk(f"{path}[{index}]", item)
    else:
        yield path, cast(Plain, value)


def flatten(raw: Mapping[str, object]) -> dict[str, Plain]:
    """Each single value by its path, such as `car`, `nrg[11]` or `atp.utc`."""
    return {path: plain for key, value in raw.items() for path, plain in _walk(key, value)}


def restless(first: Mapping[str, object], second: Mapping[str, object]) -> frozenset[str]:
    """The paths that change by themselves, such as clocks, seen in two readings of a charger
    nobody touched in between."""
    return frozenset(change.path for change in changes(first, second))


def changes(
    before: Mapping[str, object],
    after: Mapping[str, object],
    ignore: frozenset[str] = frozenset(),
) -> tuple[ValueChange, ...]:
    """What is different in the later reading, sorted by path."""
    old, new = flatten(before), flatten(after)
    return tuple(
        ValueChange(path=path, before=old.get(path), after=new.get(path))
        for path in sorted((old.keys() | new.keys()) - ignore)
        if old.get(path) != new.get(path) or type(old.get(path)) is not type(new.get(path))
    )


def matches(raw: Mapping[str, object], shown: str) -> tuple[ValueMatch, ...]:
    """The values that can be the one go-e's app shows, those that need no scale first.

    Args:
        shown: what the app says: a number with or without its unit and with a decimal comma or
            point, a time of day such as 06:00, or a text.
    """
    text = shown.strip()
    if clock := re.fullmatch(r"(\d{1,2}):(\d\d)", text):
        number, tolerance = int(clock[1]) * 60.0 + int(clock[2]), 0.0
    elif figure := re.match(r"[-+]?\d+(?:[.,](\d+))?", text):
        number = float(figure[0].replace(",", "."))
        tolerance = 0.5 * 10.0 ** -len(figure[1] or "")
    else:
        return tuple(ValueMatch(path=path, value=value, scale=1.0)
                     for path, value in flatten(raw).items()
                     if isinstance(value, str) and text and value.casefold() == text.casefold())
    found = [
        ValueMatch(path=path, value=value, scale=scale)
        for path, value in flatten(raw).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        and abs(value) <= LARGEST
        for scale in (SCALES if number else (1.0,))
        if abs(value / scale - number) <= tolerance + 1e-9
    ]
    return tuple(sorted(found, key=lambda match: match.scale))

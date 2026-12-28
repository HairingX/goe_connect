"""The firmware versions a charger offers."""
from __future__ import annotations

from collections.abc import Mapping
from typing import cast

KEY = "ocu"


def number(version: str) -> str:
    """The number in what a charger calls a version, such as `V 057.1 OUTDATED`."""
    words = [word for word in version.split() if word[:1].isdigit()]
    return words[0].lstrip("0") if words else ""


def _in_order(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".") if part.isdigit())


def offered(raw: Mapping[str, object]) -> dict[str, str]:
    """The versions the charger can install by their number, each as the charger calls it."""
    found = raw.get(KEY)
    names = [name for name in cast(list[object], found) if isinstance(name, str)] if isinstance(
        found, list) else []
    return {found_number: name for name in names if (found_number := number(name))}


def newest(raw: Mapping[str, object]) -> str | None:
    """The number of the newest version that is neither a beta nor outdated."""
    finished = [each for each, name in offered(raw).items()
                if not {"BETA", "OUTDATED"} & set(name.upper().split())]
    return max(finished, key=_in_order, default=None)

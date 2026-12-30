"""The prices the charger has, which it plans by."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

PRICE_LIST = "awpl"
"""The charger's value with its list of prices. It sends it over the live connection only: a
go-eCharger_V5 with firmware 59.4 does not answer with it over HTTP (seen 2026-12-30)."""

LATEST = 4102444800
"""2100-01-01 in seconds since 1970: a later moment is no price's."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class Price:
    """What the power costs from one moment to another."""

    start: datetime
    end: datetime
    price: float
    """In the unit of the charger's tariff, a hundredth of a currency for each kWh, without
    tariffs and tax."""


def _price(item: object) -> Price | None:
    if not isinstance(item, dict):
        return None
    raw = cast(Mapping[str, object], item)
    start, end, price = raw.get("start"), raw.get("end"), raw.get("marketprice")
    if (isinstance(start, bool) or not isinstance(start, int)
            or isinstance(end, bool) or not isinstance(end, int)
            or isinstance(price, bool) or not isinstance(price, (int, float))):
        return None
    # Written so that NaN, which compares as false, is refused too.
    if not (0 <= start < end <= LATEST and abs(price) <= LATEST):
        return None
    return Price(start=datetime.fromtimestamp(start, UTC), end=datetime.fromtimestamp(end, UTC),
                 price=float(price))


def parse_prices(value: object) -> tuple[Price, ...] | None:
    """The charger's list of prices in its own form, the earliest first; None when the charger
    did not give a list. What in it cannot be read as a price is left out."""
    if not isinstance(value, list):
        return None
    found = (_price(item) for item in cast(list[object], value))
    return tuple(sorted((price for price in found if price is not None),
                        key=lambda price: price.start))

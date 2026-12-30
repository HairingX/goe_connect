"""go-e's list of electricity tariffs: the country, supplier and tariff of a price area, and the
unit its prices come in.

A charger has only the number of its price area. go-e's app reads the rest from a list go-e
publishes, and so is it read here. A copy of the list comes with the package, so nothing here needs
the internet; `fetch_tariffs` reads go-e's present one.
"""
from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import cast

import aiohttp

from ._client import DEFAULT_TIMEOUT, CannotConnectError, GoeError

TARIFFS_URL = "https://data.v3.go-e.io/list"
"""Where go-e publishes its list. It is open: no login, and nothing is sent to it."""

LARGEST_LIST = 20_000_000
"""Bytes a list may be. go-e's was 1 MB at the end of 2026, as it has the prices in it too."""

HIGHEST_ID = 65_535


class NotATariffListError(GoeError):
    """What was read is not go-e's list, or has no tariff in it. Nothing of it is used."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class Tariff:
    """One electricity tariff of go-e's list."""

    id: int
    """The charger's number for it: its price area."""
    country: str
    """Two capital letters, as DK."""
    supplier: str
    name: str
    unit: str
    """What its prices are counted in: øre/kWh, öre/kWh, ct/kWh or p/kWh."""


WRITTEN_WITH_OE = frozenset({"DK", "NO"})
"""The countries that write ø. go-e writes the Swedish öre for Denmark and Norway too."""


def _unit(unit: str, country: str) -> str:
    """The unit as it is written in the tariff's country."""
    if country in WRITTEN_WITH_OE:
        return unit.replace("ö", "ø").replace("Ö", "Ø")
    return unit


def _text(raw: Mapping[str, object], key: str) -> str | None:
    found = raw.get(key)
    return found.strip() or None if isinstance(found, str) else None


def _tariff(raw: object) -> Tariff | None:
    """The tariff an entry of the list is; None for one that is not complete."""
    if not isinstance(raw, dict):
        return None
    entry = cast(Mapping[str, object], raw)
    number, country = entry.get("id"), _text(entry, "country")
    supplier, name, unit = _text(entry, "companyname"), _text(entry, "name"), _text(entry, "unit")
    if (not isinstance(number, int) or isinstance(number, bool) or not 0 <= number <= HIGHEST_ID
            or country is None or len(country) != 2 or not country.isalpha()
            or supplier is None or name is None or unit is None):
        return None
    country = country.upper()
    return Tariff(
        id=number, country=country, supplier=supplier, name=name, unit=_unit(unit, country))


@dataclass(frozen=True, kw_only=True, match_args=False)
class Tariffs:
    """The tariffs that are known, by the charger's number for them."""

    by_id: Mapping[int, Tariff]

    def __len__(self) -> int:
        """How many tariffs are known."""
        return len(self.by_id)

    def __iter__(self) -> Iterator[Tariff]:
        """Each tariff, by its number."""
        return iter(sorted(self.by_id.values(), key=lambda each: each.id))

    def get(self, number: object) -> Tariff | None:
        """The tariff a charger's price area is; None for one that is not known."""
        if not isinstance(number, int) or isinstance(number, bool):
            return None
        return self.by_id.get(number)

    def countries(self) -> list[str]:
        """The countries that have a tariff."""
        return sorted({each.country for each in self.by_id.values()})

    def suppliers(self, country: str) -> list[str]:
        """The suppliers of a country."""
        return sorted({each.supplier for each in self.by_id.values() if each.country == country},
                      key=str.casefold)

    def of(self, country: str, supplier: str) -> list[Tariff]:
        """The tariffs of a supplier in a country."""
        return sorted((each for each in self.by_id.values()
                       if each.country == country and each.supplier == supplier),
                      key=lambda each: (each.name.casefold(), each.id))

    def with_newer(self, newer: Tariffs) -> Tariffs:
        """These, with those of `newer` in place of the same ones here.

        A tariff that is not in `newer` stays: a charger can still be set to one go-e has taken
        off its list, and a list that came with less than it should takes nothing away.
        """
        return Tariffs(by_id={**self.by_id, **newer.by_id})

    def stored(self) -> list[dict[str, object]]:
        """These as `parse_tariffs` reads them, to keep them in a file."""
        return [{"id": each.id, "country": each.country, "companyname": each.supplier,
                 "name": each.name, "unit": each.unit} for each in self]


def parse_tariffs(raw: object) -> Tariffs:
    """The tariffs in go-e's list, as it is read from JSON. An entry that is not complete is left
    out.

    Raises:
        NotATariffListError: it is no list, or there is no tariff in it.
    """
    if not isinstance(raw, list):
        raise NotATariffListError("not a list")
    found = [tariff for entry in cast(list[object], raw) if (tariff := _tariff(entry)) is not None]
    if not found:
        raise NotATariffListError("no tariff in it")
    return Tariffs(by_id={each.id: each for each in found})


@cache
def bundled_tariffs() -> Tariffs:
    """The tariffs that came with this package: go-e's list as it was when the package was made."""
    text = files(__package__ or "").joinpath("tariffs.json").read_text(encoding="utf-8")
    return parse_tariffs(json.loads(text))


async def fetch_tariffs(
    session: aiohttp.ClientSession, *, url: str = TARIFFS_URL, timeout: float = DEFAULT_TIMEOUT
) -> Tariffs:
    """go-e's present list, read from the internet.

    Put them on those already known with `Tariffs.with_newer`, and do not use them alone.

    Raises:
        CannotConnectError: go-e's server could not be reached, or did not answer in time.
        NotATariffListError: it did not answer with its list.
    """
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as response:
            status, body = response.status, bytearray()
            # It comes in pieces. No more of it is taken than a list can be.
            async for piece in response.content.iter_any():
                body += piece
                if len(body) > LARGEST_LIST:
                    break
    except TimeoutError as err:
        raise CannotConnectError(f"no answer within {timeout:g} s") from err
    except (aiohttp.ClientError, OSError, ValueError) as err:
        raise CannotConnectError(type(err).__name__) from err
    if status != 200:
        raise NotATariffListError(f"HTTP {status}")
    if len(body) > LARGEST_LIST:
        raise NotATariffListError("too large")
    try:
        raw: object = json.loads(body)
    except (ValueError, RecursionError) as err:
        raise NotATariffListError("not JSON") from err
    return parse_tariffs(raw)

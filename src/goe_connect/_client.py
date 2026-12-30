"""The charger's local HTTP API."""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from math import isfinite
from typing import cast
from urllib.parse import quote

import aiohttp

from ._settings import NotPossibleError

DEFAULT_TIMEOUT = 15.0
"""Seconds a request may take."""


class GoeError(Exception):
    """Something went wrong talking to the charger."""


class CannotConnectError(GoeError):
    """The charger could not be reached, or did not answer in time."""


class ResponseError(GoeError):
    """The charger answered, but not with its values.

    Its local HTTP API is then most likely switched off: it is off until its owner switches it on
    in go-e's app. Some firmware has also been seen to stop answering until the charger was
    restarted, and firmware before 51.4 does not take the names of the values as they are sent.
    """


class NotAChargerError(ResponseError):
    """What answered is not a go-e charger, or one that does not say what it is."""


class RefusedError(GoeError):
    """The charger said no to being set."""


class NotTakenError(GoeError):
    """The charger said yes to being set, and still has another value."""


LONGEST_QUERY = 400
"""Characters asked for at once. A charger answered 456 and refused 592 with HTTP 414."""


LONGEST_VALUE = 241
"""Characters one value may have, as it is written in the address. That many were taken, and 260
were not."""


def _portions(keys: Iterable[str]) -> list[str]:
    """The keys, joined, in as few portions as a charger takes."""
    portions = [""]
    for key in dict.fromkeys(keys):
        longer = f"{portions[-1]},{key}" if portions[-1] else key
        if portions[-1] and len(longer) > LONGEST_QUERY:
            portions.append(key)
        else:
            portions[-1] = longer
    return portions


def _finite(text: str) -> float | None:
    number = float(text)
    return number if isfinite(number) else None


def from_json(text: str) -> object:
    """What a JSON text says.

    Python also reads NaN and Infinity, which are no JSON and no measurements: they are None.

    Raises:
        ValueError, RecursionError: it is no JSON.
    """
    return json.loads(text, parse_constant=lambda _: None, parse_float=_finite)


class GoeClient:
    """Reads and sets one go-e charger, on a session its owner keeps."""

    def __init__(
        self, session: aiohttp.ClientSession, host: str, *, timeout: float = DEFAULT_TIMEOUT
    ) -> None:
        """A client for the charger at `host`, an address or name with an optional port."""
        self._session = session
        self._host = host.strip().removeprefix("http://").rstrip("/")
        self._timeout = timeout

    @property
    def host(self) -> str:
        """The charger's address, as it is reached."""
        return self._host

    async def read(self, keys: Iterable[str] | None = None) -> Mapping[str, object]:
        """The charger's values by their API key.

        Args:
            keys: the values to read; every value the charger has when not given, which costs
                the charger more. More than it takes at once are asked for one portion after the
                other, so those are not from the same moment.
        """
        if keys is None:
            return await self._status("")
        found: dict[str, object] = {}
        for portion in _portions(keys):
            found |= await self._status(f"filter={quote(portion, safe=',')}")
        return found

    async def write(self, values: Mapping[str, object]) -> None:
        """Set values by their API key, each in the charger's own form.

        This is the bare API: nothing is checked first. `Charger.set` checks, and sees that the
        charger has taken it.

        Raises:
            NotPossibleError: a value is longer than the charger has room for. Nothing was sent.
            RefusedError: the charger did not say yes to every one of them.
        """
        # Written out here, as aiohttp makes a space a plus sign, which only a web form means so.
        written = {key: quote(json.dumps(
            value, separators=(",", ":"), ensure_ascii=False, allow_nan=False), safe=":,")
            for key, value in values.items()}
        for key, text in written.items():
            if len(text) > LONGEST_VALUE:
                raise NotPossibleError(key, "too_long")
        status, answer = await self._get(
            "set", "&".join(f"{quote(key)}={text}" for key, text in written.items()))
        refused = {key: answer.get(key, f"HTTP {status}, no answer") for key in values
                   if answer.get(key) is not True}
        if refused:
            raise RefusedError(", ".join(f"{key}: {why}" for key, why in refused.items()))

    async def _status(self, query: str) -> Mapping[str, object]:
        status, found = await self._get("status", query)
        # A charger without one of the values asked for answers 400, with all the others in it.
        if status not in (200, 400) or not found:
            raise ResponseError(f"HTTP {status}, not an object of values")
        return found

    async def _get(self, what: str, query: str) -> tuple[int, dict[str, object]]:
        address = f"http://{self._host}/api/{what}" + (f"?{query}" if query else "")
        try:
            async with self._session.get(
                address, timeout=aiohttp.ClientTimeout(total=self._timeout),
            ) as response:
                status, text = response.status, await response.text()
        except TimeoutError as err:
            raise CannotConnectError(f"no answer within {self._timeout:g} s") from err
        except UnicodeDecodeError as err:
            raise ResponseError("the answer is not text") from err
        except (aiohttp.ClientError, OSError, ValueError) as err:
            # A host name that cannot be written as one gives the ValueError. The error is named
            # without its text, which can hold what was sent.
            raise CannotConnectError(type(err).__name__) from err
        try:
            found = from_json(text)
        except (ValueError, RecursionError) as err:
            raise ResponseError(f"HTTP {status}, not JSON") from err
        if not isinstance(found, dict):
            raise ResponseError(f"HTTP {status}, not an object of values")
        return status, cast(dict[str, object], found)

"""The charger's local HTTP API."""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from math import isfinite
from typing import cast

import aiohttp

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


def _finite(text: str) -> float | None:
    number = float(text)
    return number if isfinite(number) else None


class GoeClient:
    """Reads one go-e charger, on a session its owner keeps.

    It only reads: the API's address for changing a setting is never used.
    """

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
                the charger more.
        """
        wanted = None if keys is None else ",".join(keys)
        try:
            async with self._session.get(
                f"http://{self._host}/api/status",
                params=None if wanted is None else {"filter": wanted},
                timeout=aiohttp.ClientTimeout(total=self._timeout),
            ) as response:
                status, text = response.status, await response.text()
        except TimeoutError as err:
            raise CannotConnectError(f"no answer within {self._timeout:g} s") from err
        except UnicodeDecodeError as err:
            raise ResponseError("the answer is not text") from err
        except (aiohttp.ClientError, OSError, UnicodeEncodeError) as err:
            # A host name that cannot be written as one gives the UnicodeEncodeError.
            raise CannotConnectError(repr(err)) from err
        try:
            # Python also reads NaN and Infinity, which are no JSON and no measurements.
            found: object = json.loads(
                text, parse_constant=lambda _: None, parse_float=_finite)
        except (ValueError, RecursionError) as err:
            raise ResponseError(f"HTTP {status}, not JSON") from err
        # A charger without one of the values asked for answers 400, with all the others in it.
        if status not in (200, 400) or not isinstance(found, dict) or not found:
            raise ResponseError(f"HTTP {status}, not an object of values")
        return cast(dict[str, object], found)

"""A simulated charger, for tests of this library and of what is built on it."""
from __future__ import annotations

import json
from importlib.resources import files
from itertools import zip_longest
from typing import Self, cast
from urllib.parse import unquote

from aiohttp import web
from aiohttp.test_utils import TestServer

__all__ = ["SimulatedCharger", "example_values"]


def example_values() -> dict[str, object]:
    """Every value of a go-eCharger V5 with firmware 59.4 that waits for its cheapest hour.

    They are a real charger's, with the private ones replaced.
    """
    text = files(__package__ or "").joinpath("example.json").read_text(encoding="utf-8")
    return cast(dict[str, object], json.loads(text))


LONGEST_QUERY = 456
"""Characters after the question mark a charger was measured to take."""

LONGEST_VALUE = 255
"""Characters of one value, as it is written in the address. 241 were seen to work, and 260 not."""

NOT_KEPT = {"del", "delw", "ids", "lrn", "oct", "rst"}
"""What is told to a charger and is no value of its own."""


class SimulatedCharger:
    """An HTTP server on 127.0.0.1 that answers as a charger was measured to."""

    def __init__(self) -> None:
        """A charger with the example values, not yet started."""
        self.values = example_values()
        """What it answers with; a test changes them as it likes."""
        self.answer: tuple[int, str] | None = None
        """A status and a text to answer with instead."""
        self.refuses_unknown = False
        """Whether it answers 400 when it lacks a value it is asked for, with those it has."""
        self.asked: list[tuple[str, ...] | None] = []
        """The values each request asked for, None for all of them."""
        self.was_set: list[tuple[str, object]] = []
        """What it was set to, in order, also what it refused."""
        self.refuses: dict[str, str] = {}
        """Values it refuses to have set, and what it says then."""
        self.ignores: set[str] = set()
        """Values it says yes to having set, and does not change."""
        self.was_silenced = False
        """Whether its local API was switched off, so that it answers nothing any more."""
        app = web.Application()
        app.router.add_get("/api/status", self._status)
        app.router.add_get("/api/set", self._set)
        self._server = TestServer(app)

    @property
    def host(self) -> str:
        """Its address, with the port."""
        return self._server.make_url("").authority

    async def __aenter__(self) -> Self:
        """Start it."""
        await self._server.start_server()
        return self

    async def __aexit__(self, *_: object) -> None:
        """Stop it."""
        await self.stop()

    async def stop(self) -> None:
        """Take it off the network."""
        await self._server.close()

    async def _set(self, request: web.Request) -> web.Response:
        if self.was_silenced:
            return web.Response(status=404, text="Not found")
        if len(request.rel_url.raw_query_string) > LONGEST_QUERY:
            return web.Response(status=414, text="URI too long")
        if self.answer is not None:
            return web.Response(status=self.answer[0], text=self.answer[1])
        said: dict[str, object] = {}
        for part in request.rel_url.raw_query_string.split("&"):
            key, _, written = part.partition("=")
            if len(written) > LONGEST_VALUE:
                said[key] = f"{key}: httpd_query_key_value() failed with ESP_ERR_HTTPD_RESULT_TRUNC"
                continue
            value: object = json.loads(unquote(written))
            self.was_set.append((key, value))
            said[key] = self.refuses.get(key, True)
            if (key, value) == ("hai", False) and key not in self.ignores:
                self.was_silenced = True
            if key == "delw" and key not in self.ignores:
                cast(list[dict[str, object]], self.values["wifis"])[cast(int, value)]["ssid"] = ""
            if said[key] is True and key not in self.ignores | NOT_KEPT:
                self.values[key] = self._kept(key, value)
        # It answers 500 when it refuses one of them, with what it says of each.
        taken = all(answer is True for answer in said.values())
        return web.json_response(said, status=200 if taken else 500)

    def _kept(self, key: str, value: object) -> object:
        """What the charger has after it was set: of its cards and networks only what was sent is
        changed."""
        if key not in ("cards", "wifis"):
            return value
        cards = cast(list[dict[str, object]], self.values[key])
        changes = cast(list[dict[str, object]], value)
        nothing: dict[str, object] = {}
        return [card | change for card, change in zip_longest(cards, changes, fillvalue=nothing)]

    async def _status(self, request: web.Request) -> web.Response:
        if self.was_silenced:
            return web.Response(status=404, text="Not found")
        if len(request.rel_url.raw_query_string) > LONGEST_QUERY:
            return web.Response(status=414, text="URI too long")
        wanted = request.query.get("filter")
        keys = None if wanted is None else tuple(wanted.split(","))
        self.asked.append(keys)
        if self.answer is not None:
            return web.Response(status=self.answer[0], text=self.answer[1])
        if keys is None:
            return web.json_response(self.values)
        found = {key: self.values[key] for key in keys if key in self.values}
        lacks = self.refuses_unknown and len(found) < len(keys)
        return web.json_response(found, status=400 if lacks else 200)

"""A simulated charger, for tests of this library and of what is built on it."""
from __future__ import annotations

import json
from importlib.resources import files
from typing import Self, cast

from aiohttp import web
from aiohttp.test_utils import TestServer

__all__ = ["SimulatedCharger", "example_values"]


def example_values() -> dict[str, object]:
    """Every value of a go-eCharger V5 with firmware 59.4 that waits for its cheapest hour.

    They are a real charger's, with the private ones replaced.
    """
    text = files(__package__ or "").joinpath("example.json").read_text(encoding="utf-8")
    return cast(dict[str, object], json.loads(text))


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
        app = web.Application()
        app.router.add_get("/api/status", self._status)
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

    async def _status(self, request: web.Request) -> web.Response:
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

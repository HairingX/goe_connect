"""A simulated charger, for tests of this library and of what is built on it."""
from __future__ import annotations

import json
import secrets
from collections.abc import Mapping
from importlib.resources import files
from itertools import zip_longest
from typing import Self, cast
from urllib.parse import unquote

import msgpack
from aiohttp import web
from aiohttp.test_utils import TestServer

from ._live import hash_kind, hashed_password, login_hash, signature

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


CLOSES = 1.0
"""Seconds a client gets to say goodbye when its connection is closed."""


class SimulatedCharger:
    """A server on 127.0.0.1 that answers over HTTP as a charger was measured to, and speaks the
    websocket as it is reported to."""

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
        self.password: str | None = None
        """Its password; None for a charger that asks for none on the websocket."""
        self.names_hash: str | None = "pbkdf2"
        """The kind of password hash it names when it asks for the password; None for a charger
        that names none, and is to be known by its kind of device."""
        self.device_type = "go-eCharger_V5"
        """What kind of device it says it is on the websocket."""
        self.binary = True
        """Whether it sends its messages as MessagePack with a zero byte first, as a charger was
        measured to; False for one that sends JSON text."""
        self.parts = 1
        """How many messages it sends its values in when a connection opens."""
        self.opens_with: list[str | bytes] | None = None
        """Frames to send when a connection opens, in place of what a charger sends. An empty
        list is a charger that says nothing."""
        self.answers: tuple[str, ...] = ("value",)
        """What it answers when it is set over the websocket: `value` for the value's own
        request, `envelope` for the signed message around it."""
        self.takes_connections = True
        """Whether it takes a websocket connection; one that does not still answers over HTTP."""
        self.connections = 0
        """How many websocket connections it has taken."""
        self.live_lacks: set[str] = set()
        """Values it has over HTTP and never sends over the websocket."""
        self.tells_changes = True
        """Whether it sends a value that was set to those that follow it."""
        self.synchronises = True
        """Whether it finds its time server, when that is turned on after having been off. It then
        says so in one answer, as a charger does for part of a second."""
        self._synchronised = False
        self._sockets: set[web.WebSocketResponse] = set()
        self._following: set[web.WebSocketResponse] = set()
        app = web.Application()
        app.router.add_get("/api/status", self._status)
        app.router.add_get("/api/set", self._set)
        app.router.add_get("/ws", self._live)
        self._server = TestServer(app)

    @property
    def host(self) -> str:
        """Its address, with the port."""
        return self._server.make_url("").authority

    @property
    def open_connections(self) -> int:
        """How many websocket connections are open now."""
        return len(self._sockets)

    async def __aenter__(self) -> Self:
        """Start it."""
        await self._server.start_server()
        return self

    async def __aexit__(self, *_: object) -> None:
        """Stop it."""
        await self.stop()

    async def stop(self) -> None:
        """Take it off the network."""
        await self.drop()
        await self._server.close()

    async def drop(self) -> None:
        """Close every websocket connection."""
        for socket in tuple(self._sockets):
            await socket.close()

    async def push(self, changes: Mapping[str, object]) -> None:
        """Change values, and send the changes to those that follow it."""
        self.values.update(changes)
        await self._tell(changes)

    async def send(self, frame: str | bytes) -> None:
        """Send a frame as it is to those that follow it."""
        for socket in tuple(self._following):
            await (socket.send_str(frame) if isinstance(frame, str) else socket.send_bytes(frame))

    async def _tell(self, changes: Mapping[str, object]) -> None:
        sent = {key: value for key, value in changes.items() if key not in self.live_lacks}
        for socket in tuple(self._following):
            await self._say(socket, {"type": "deltaStatus", "status": sent})

    async def _live(self, request: web.Request) -> web.StreamResponse:
        if not self.takes_connections:
            return web.Response(status=503)
        socket = web.WebSocketResponse(timeout=CLOSES)
        await socket.prepare(request)
        self.connections += 1
        self._sockets.add(socket)
        try:
            await self._speak(socket)
        finally:
            self._sockets.discard(socket)
            self._following.discard(socket)
        return socket

    async def _speak(self, socket: web.WebSocketResponse) -> None:
        serial, token1, token2 = str(self.values["sse"]), secrets.token_hex(16), secrets.token_hex(16)
        hashed = ""
        if self.opens_with is not None:
            for frame in self.opens_with:
                await (socket.send_str(frame) if isinstance(frame, str)
                       else socket.send_bytes(frame))
        else:
            await self._say(socket, {
                "type": "hello", "serial": serial, "hostname": f"go-echarger_{serial}",
                "version": self.values["fwv"], "manufacturer": "go-e",
                "devicetype": self.device_type, "protocol": 2, "secured": self.password is not None})
            if self.password is None:
                await self._follow(socket)
            else:
                named = {"hash": self.names_hash} if self.names_hash else {}
                await self._say(socket, 
                    {"type": "authRequired", "token1": token1, "token2": token2, **named})
        async for frame in socket:
            message = cast(dict[str, object], json.loads(cast(str, frame.data)))
            if message["type"] == "auth":
                hashed = hashed_password(hash_kind(self.names_hash, self.device_type),
                                         self.password or "", serial)
                if message["hash"] == login_hash(token1, token2, str(message["token3"]), hashed):
                    await self._say(socket, {"type": "authSuccess"})
                    await self._follow(socket)
                else:
                    await self._say(socket, {"type": "authError", "message": "Wrong password"})
            elif message["type"] == "securedMsg":
                data = str(message["data"])
                if message["hmac"] == signature(hashed, data):
                    await self._set_live(socket, json.loads(data), str(message["requestId"]))
                else:
                    await self._say(socket, {"type": "response", "requestId": message["requestId"],
                                            "success": False, "message": "Wrong signature"})
            else:
                await self._set_live(socket, message, None)

    async def _say(self, socket: web.WebSocketResponse, message: object) -> None:
        if self.binary:
            await socket.send_bytes(b"\x00" + msgpack.packb(message))
        else:
            await socket.send_json(message)

    async def _follow(self, socket: web.WebSocketResponse) -> None:
        """Send every value, in as many parts as it is set to, and each change from then on."""
        self._following.add(socket)
        values = [each for each in self.values.items() if each[0] not in self.live_lacks]
        size = -(-len(values) // self.parts)
        for part in range(self.parts):
            await self._say(socket, {
                "type": "fullStatus", "partial": part < self.parts - 1,
                "status": dict(values[part * size:(part + 1) * size])})

    async def _set_live(
        self, socket: web.WebSocketResponse, message: dict[str, object], envelope: str | None
    ) -> None:
        key, value = str(message["key"]), message["value"]
        said = self._take(key, value)
        await self._told(key, said)
        if envelope is not None and "envelope" in self.answers:
            await self._say(socket, {"type": "response", "requestId": envelope, "success": True})
        if "value" in self.answers:
            answer = ({"success": True, "status": {key: self.values.get(key)}} if said is True
                      else {"success": False, "message": said})
            await self._say(socket, 
                {"type": "response", "requestId": str(message["requestId"]), **answer})

    async def _told(self, key: str, said: object) -> None:
        """Send what a value is after it was set, as a charger sends every change."""
        changed = "wifis" if key == "delw" else key
        if said is True and changed in self.values and self.tells_changes:
            await self._tell({changed: self.values[changed]})

    def _take(self, key: str, value: object) -> object:
        """Be set to a value, and say True or why not."""
        self.was_set.append((key, value))
        said: object = self.refuses.get(key, True)
        if (key, value) == ("hai", False) and key not in self.ignores:
            self.was_silenced = True
        if key == "delw" and key not in self.ignores:
            cast(list[dict[str, object]], self.values["wifis"])[cast(int, value)]["ssid"] = ""
        if said is True and key not in self.ignores | NOT_KEPT:
            if key == "tse" and value is True and self.values.get(key) is False:
                self._synchronised = self.synchronises
            self.values[key] = self._kept(key, value)
        return said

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
            said[key] = self._take(key, value)
            await self._told(key, said[key])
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
        if self._synchronised and "tsss" in found:
            self._synchronised, found["tsss"] = False, 1
        lacks = self.refuses_unknown and len(found) < len(keys)
        return web.json_response(found, status=400 if lacks else 200)

"""The charger's local websocket: every value as it changes, without asking for it.

go-e does not document it. Its own app speaks it, and `docs/protocol.md` says what is known of it
and from where.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import secrets
import traceback
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from typing import NoReturn, cast

import aiohttp
import bcrypt
import msgpack

from ._client import (
    DEFAULT_TIMEOUT,
    CannotConnectError,
    GoeError,
    RefusedError,
    ResponseError,
    from_json,
)

_LOGGER = logging.getLogger(__name__)


DIGITS = 10
"""The digits the charger writes a number with decimals in over HTTP, those before the point
counted too: 71.27127838, 4522.160966 and 0.159999996. Measured 2026-12-30 on a go-eCharger_V5
with firmware 59.4: all 13 such numbers of `GET /api/status` were so, 11 of them numbers of 32
bits. The websocket sends the number itself, which made each of them another number than HTTP
gave, and the comparison of the two find a difference."""


def as_http_writes(number: float) -> float:
    """A number as the charger writes it over HTTP: `DIGITS` digits, those before the point too."""
    return round(number, max(0, DIGITS - len(str(int(abs(number))))))


def from_messagepack(frame: bytes) -> object:
    """What a binary frame of the charger says.

    A charger was measured (go-eCharger_V5, firmware 59.4, 2026-12-30) to send every message as
    MessagePack with one zero byte before it, also when it is written to in JSON text. Another
    project reads frames without that byte as well, which is not measured here.

    Texts the charger sends as bytes are made texts, and NaN and Infinity are None. A number with
    decimals is rounded as the charger writes it over HTTP (`as_http_writes`). So what
    comes out is what `from_json` gives for the same message.

    Raises:
        ValueError, RecursionError: it is no MessagePack.
    """
    try:
        value = msgpack.unpackb(
            frame[1:] if frame[:1] == b"\x00" else frame,
            raw=False, strict_map_key=False, unicode_errors="replace")
    except Exception as err:
        # msgpack raises its own errors, which are not all ValueError.
        raise ValueError(type(err).__name__) from err
    return _plain(value)


def _plain(value: object) -> object:
    if isinstance(value, bytes):
        return value.decode(errors="replace")
    if isinstance(value, float):
        return as_http_writes(value) if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key if isinstance(key, str) else str(_plain(key)): _plain(each)
                for key, each in cast(dict[object, object], value).items()}
    if isinstance(value, list):
        return [_plain(each) for each in cast(list[object], value)]
    return value

QUIET = 15.0
"""Seconds without a message after which the connection counts as lost. A charger was seen to send
about once a second, and a connection that hangs must not show old values for long."""

FIRST_PAUSE = 5.0
"""Seconds before the first try to connect again; twice as long before each try after it."""

LONGEST_PAUSE = 300.0
"""Seconds between tries at most."""

STEADY = 60.0
"""Seconds a connection has to hold its values before the pause starts from the first one again.
A charger that takes the login and ends the connection right after is then asked less and less
often, and one that was followed for a minute and is lost once is back within seconds."""

AFTER_ENVELOPE = 3.0
"""Seconds the charger gets to answer a value, once it has said yes to the message around it."""

CLOSES = 2.0
"""Seconds the charger gets to say goodbye when the connection is closed."""

PBKDF2, BCRYPT = "pbkdf2", "bcrypt"

_BASE64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_BCRYPT_BASE64 = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
_TO_BCRYPT = str.maketrans(_BASE64, _BCRYPT_BASE64, "=")

_SALT_BYTES = 16


class WrongPasswordError(GoeError):
    """The charger did not take the password, or asks for one and none was given."""


def hash_kind(named: object, device_type: str) -> str:
    """How this charger wants the password hashed: `PBKDF2` or `BCRYPT`.

    Args:
        named: what the charger names when it asks for the password, if it names one.
        device_type: what kind of device it says it is.

    Raises:
        ResponseError: it names a kind that is not known.
    """
    if isinstance(named, str) and named:
        if named.lower() not in (PBKDF2, BCRYPT):
            raise ResponseError(f"an unknown kind of password hash, {named[:20]!r}")
        return named.lower()
    device = device_type.lower().replace("_", " ")
    newer = device == "wattpilot flex" or any(
        word in device for word in ("phoenix", "core", " pro"))
    return BCRYPT if newer else PBKDF2


def hashed_password(kind: str, password: str, serial: str) -> str:
    """The password as the charger keeps it: what both sides know and neither sends.

    Args:
        kind: `PBKDF2` or `BCRYPT`.
        serial: the charger's serial number, which salts it.

    Raises:
        ResponseError: the serial number is not one a salt can be made of.
    """
    if kind == PBKDF2:
        key = hashlib.pbkdf2_hmac("sha512", password.encode(), serial.encode(), 100_000, 256)
        return base64.b64encode(key)[:32].decode()
    if not (serial.isascii() and serial.isdigit() and len(serial) <= _SALT_BYTES):
        raise ResponseError("the serial number is not up to 16 digits")
    # Each digit is one byte of the salt, by its value and not as a character.
    digits = bytes(int(digit) for digit in serial).rjust(_SALT_BYTES, b"\0")
    salt = "$2a$08$" + base64.b64encode(digits).decode().translate(_TO_BCRYPT)
    digest = hashlib.sha256(password.encode()).hexdigest()
    return bcrypt.hashpw(digest.encode(), salt.encode())[len(salt):].decode()


def login_hash(token1: str, token2: str, token3: str, hashed: str) -> str:
    """The answer that proves the password is known.

    Args:
        token1: the charger's first token.
        token2: its second.
        token3: the client's own.
        hashed: what `hashed_password` gives.
    """
    first = hashlib.sha256((token1 + hashed).encode()).hexdigest()
    return hashlib.sha256((token3 + token2 + first).encode()).hexdigest()


def signature(hashed: str, data: str) -> str:
    """The signature of a message that sets a value, with what `hashed_password` gives as the key."""
    return hmac.new(hashed.encode(), data.encode(), hashlib.sha256).hexdigest()


class LiveClient:
    """Follows one go-e charger over its websocket, on a session its owner keeps.

    The charger sends every value once and then each change. They are thrown away the moment the
    connection is lost, so what is read is never older than the connection.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        password: str | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        quiet: float = QUIET,
    ) -> None:
        """A client for the charger at `host`, an address or name with an optional port.

        Args:
            password: the charger's own, as it is set in go-e's app; None for a charger without.
            timeout: seconds the charger gets to connect and send its values, and to answer.
            quiet: seconds without a message after which the connection counts as lost.
        """
        self._session = session
        self._host = host.strip().removeprefix("http://").removeprefix("ws://").rstrip("/")
        self._password = password or None
        self._timeout = timeout
        self._quiet = quiet
        self._values: dict[str, object] = {}
        self._complete = False
        """Whether every value of this connection has arrived."""
        self._socket: aiohttp.ClientWebSocketResponse | None = None
        """The connection, once it is complete."""
        self._task: asyncio.Task[None] | None = None
        self._wrong: str | None = None
        """Why the charger did not take the password, when that ended the connection."""
        self._listeners: list[Callable[[], None]] = []
        self._serial: str | None = None
        self._secured = False
        self._device = ""
        self._hashes: dict[tuple[str, str], str] = {}
        self._hashed = ""
        self._asked = 0
        self._waiting: dict[str, asyncio.Future[Mapping[str, object]]] = {}
        self._pause = FIRST_PAUSE
        self._frame_at = 0.0
        """When the last frame came, on the loop's clock."""
        self._arriving: set[str] = set()
        """The values the parts of a full status have named so far."""
        self.not_understood = 0
        """How many frames the charger sent that could not be read. They are left out."""
        self.longest_silence = 0.0
        """The most seconds between two frames while the connection had its values."""
        self.writes_answered = 0
        """How many values the charger answered by their own number."""
        self.writes_answered_around = 0
        """How many it answered only by the number of the signed message around them."""
        self.writes_unanswered = 0
        """How many it did not answer in time."""
        self.full_status_keys: tuple[str, ...] = ()
        """The names of the values in the last complete full status, without what changed since."""
        self.connections = 0
        """How many connections have had every value: each one starts from nothing."""
        self.password_asked = False
        """Whether the charger asked for the password on the last connection it said hello on."""

    @property
    def host(self) -> str:
        """The charger's address, as it is reached."""
        return self._host

    @property
    def ready(self) -> bool:
        """Whether the connection is up and has every value."""
        return self._socket is not None

    def listen(self, heard: Callable[[], None]) -> Callable[[], None]:
        """Call `heard` when a value has changed, and when the values come or are lost.

        Returns:
            What takes it away again.
        """
        self._listeners.append(heard)

        def remove() -> None:
            if heard in self._listeners:
                self._listeners.remove(heard)

        return remove

    async def start(self) -> None:
        """Connect, log in and wait for the charger's values; then keep the connection.

        A connection that is lost later is made again by itself, after 5 seconds and then after
        twice as long each time, up to 5 minutes; after a connection that held for a minute it is
        5 seconds again. A password that is no longer taken ends that.

        Raises:
            CannotConnectError: the charger could not be reached. Nothing keeps trying.
            WrongPasswordError: it did not take the password.
            ResponseError: it connected and did not send its values in time.
        """
        if self._task is not None and not self._task.done():
            return
        self._wrong = None
        first: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._keep(first))
        try:
            await first
        except BaseException:
            await self.stop()
            raise

    async def stop(self) -> None:
        """End the connection, and throw its values away."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def read(self, keys: Iterable[str] | None = None) -> Mapping[str, object]:
        """The charger's values by their API key, as it sent them last. It is not asked.

        Args:
            keys: the values to give; every value when not given. Those it lacks are left out.

        Raises:
            CannotConnectError: there is no connection now. Nothing older is given instead.
            WrongPasswordError: the charger no longer takes the password.
            ResponseError: it has none of the values named.
        """
        self._connection()
        if keys is None:
            return dict(self._values)
        found = {key: self._values[key] for key in keys if key in self._values}
        if not found:
            raise ResponseError("the charger has none of the values named")
        return found

    async def write(self, values: Mapping[str, object]) -> None:
        """Set values by their API key, each in the charger's own form.

        This is the bare API: nothing is checked first. `Charger.set` checks, and sees that the
        charger has taken it.

        A charger answers a signed value twice: the message around it, and the value. A yes to the
        message alone, with no answer to the value some seconds later, is taken as a yes, which is
        not known to be right (`docs/protocol.md`). `writes_answered_around` counts them.

        Raises:
            CannotConnectError: there is no connection, or the charger did not answer.
            WrongPasswordError: the charger no longer takes the password.
            RefusedError: the charger did not say yes to every one of them. The others are set.
        """
        refused: dict[str, object] = {}
        for key, value in values.items():
            answer = await self._set(self._connection(), key, value)
            if answer.get("success") is not True:
                refused[key] = answer.get("message", "no reason given")
        if refused:
            raise RefusedError(", ".join(f"{key}: {why}" for key, why in refused.items()))

    def _connection(self) -> aiohttp.ClientWebSocketResponse:
        if self._wrong is not None:
            raise WrongPasswordError(self._wrong)
        if self._socket is None:
            raise CannotConnectError("there is no live connection")
        return self._socket

    async def _set(
        self, socket: aiohttp.ClientWebSocketResponse, key: str, value: object
    ) -> Mapping[str, object]:
        """Send one value, and give the charger's answer to it."""
        self._asked += 1
        number = str(self._asked)
        message: dict[str, object] = {
            "type": "setValue", "requestId": self._asked, "key": key, "value": value}
        if self._secured:
            data = json.dumps(message, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
            message = {"type": "securedMsg", "data": data, "requestId": f"{number}sm",
                       "hmac": signature(self._hashed, data)}
        answer: asyncio.Future[Mapping[str, object]] = asyncio.get_running_loop().create_future()
        self._waiting[number] = answer
        try:
            await self._send(socket, message)
            async with asyncio.timeout(self._timeout):
                return await answer
        except TimeoutError as err:
            self.writes_unanswered += 1
            raise CannotConnectError(f"no answer within {self._timeout:g} s") from err
        finally:
            del self._waiting[number]
            if answer.done() and not answer.cancelled():
                # A connection lost while it was sent has left its error here, which is told
                # by the sending already.
                answer.exception()

    async def _send(self, socket: aiohttp.ClientWebSocketResponse, message: object) -> None:
        text = json.dumps(message, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        try:
            await socket.send_str(text)
        except (aiohttp.ClientError, OSError) as err:
            raise CannotConnectError(type(err).__name__) from err

    async def _keep(self, first: asyncio.Future[None]) -> None:
        """Hold the connection, and make it again when it is lost, until it is stopped."""
        self._pause = FIRST_PAUSE
        try:
            while True:
                try:
                    await self._connected(first)
                except Exception as err:
                    self._lost()
                    if isinstance(err, WrongPasswordError):
                        self._wrong = str(err)
                    if not first.done():
                        first.set_exception(err)
                        return
                    if self._wrong is not None:
                        return
                    if not isinstance(err, GoeError):
                        # Without its text, which could hold what the charger sent.
                        place = traceback.extract_tb(err.__traceback__)[-1]
                        _LOGGER.error(
                            "The connection to the charger ended unexpectedly: %s in %s, line %s",
                            type(err).__name__, place.name, place.lineno)
                await asyncio.sleep(self._pause)
                self._pause = min(self._pause * 2, LONGEST_PAUSE)
        finally:
            self._lost()
            if not first.done():
                first.set_exception(CannotConnectError("the connection was stopped"))

    async def _connected(self, first: asyncio.Future[None]) -> NoReturn:
        """Connect and follow the charger for as long as the connection lasts."""
        try:
            async with asyncio.timeout(self._timeout):
                socket = await self._session.ws_connect(f"ws://{self._host}/ws")
        except TimeoutError as err:
            raise CannotConnectError(f"no answer within {self._timeout:g} s") from err
        except (aiohttp.ClientError, OSError, ValueError) as err:
            # The error is named without its text, which can hold what was sent.
            raise CannotConnectError(type(err).__name__) from err
        clock, since = asyncio.get_running_loop().time, None
        try:
            try:
                async with asyncio.timeout(self._timeout):
                    while not self._complete:
                        await self._take(socket, None)
            except TimeoutError as err:
                raise ResponseError(
                    f"no values within {self._timeout:g} s, and {self.not_understood} frames "
                    "that could not be read") from err
            self._socket, since = socket, clock()
            self.connections += 1
            if not first.done():
                first.set_result(None)
            self._tell()
            while True:
                await self._take(socket, self._quiet)
        finally:
            if since is not None and clock() - since >= STEADY:
                self._pause = FIRST_PAUSE
            # Before the goodbye, which a charger that is gone is waited for.
            self._lost()
            with suppress(TimeoutError):
                async with asyncio.timeout(CLOSES):
                    await socket.close()

    async def _take(self, socket: aiohttp.ClientWebSocketResponse, wait: float | None) -> None:
        """Receive one frame and do what it says."""
        clock = asyncio.get_running_loop().time
        try:
            frame = await socket.receive(wait)
        except TimeoutError as err:
            self.longest_silence = max(self.longest_silence, clock() - self._frame_at)
            raise CannotConnectError(f"nothing was sent for {wait:g} s") from err
        if wait is not None:
            self.longest_silence = max(self.longest_silence, clock() - self._frame_at)
        self._frame_at = clock()
        try:
            if frame.type is aiohttp.WSMsgType.TEXT:
                message = from_json(cast(str, frame.data))
            elif frame.type is aiohttp.WSMsgType.BINARY:
                message = from_messagepack(cast(bytes, frame.data))
            else:
                raise CannotConnectError("the connection was closed")
        except (ValueError, RecursionError):
            message = None
        if not isinstance(message, dict):
            self.not_understood += 1
            return
        await self._heard(socket, cast(dict[str, object], message))

    async def _heard(
        self, socket: aiohttp.ClientWebSocketResponse, message: Mapping[str, object]
    ) -> None:
        kind = message.get("type")
        if kind == "hello":
            serial = message.get("serial")
            self._serial = None if serial is None else str(serial)
            self._secured = message.get("secured") is True
            self._device = str(message.get("devicetype") or "")
            self.password_asked = False
        elif kind == "authRequired":
            await self._log_in(socket, message)
        elif kind == "authError":
            raise WrongPasswordError("the charger did not take the password")
        elif kind == "deltaStatus":
            self._merge(message.get("status"))
        elif kind == "fullStatus":
            self._arriving.update(self._merge(message.get("status")))
            if message.get("partial") is not True:
                self._complete = True
                self.full_status_keys, self._arriving = tuple(sorted(self._arriving)), set()
        elif kind == "response":
            self._answered(message)

    async def _log_in(
        self, socket: aiohttp.ClientWebSocketResponse, message: Mapping[str, object]
    ) -> None:
        self.password_asked = True
        if self._password is None:
            raise WrongPasswordError("the charger asks for a password, and none was given")
        token1, token2 = message.get("token1"), message.get("token2")
        if not (isinstance(token1, str) and isinstance(token2, str) and self._serial):
            raise ResponseError("the charger asks for a password without what it takes to answer")
        chosen = (hash_kind(message.get("hash"), self._device), self._serial)
        if chosen not in self._hashes:
            # It takes a good part of a second, which a running program cannot stand still for.
            self._hashes[chosen] = await asyncio.to_thread(
                hashed_password, chosen[0], self._password, chosen[1])
        self._hashed = self._hashes[chosen]
        token3 = secrets.token_hex(16)
        await self._send(socket, {
            "type": "auth", "token3": token3,
            "hash": login_hash(token1, token2, token3, self._hashed)})

    def _merge(self, status: object) -> Mapping[str, object]:
        """Take the values of a message, tell when one of them is new, and give what it had."""
        new = cast(dict[str, object], status) if isinstance(status, dict) else {}
        changed = any(key not in self._values or self._values[key] != value
                      for key, value in new.items())
        self._values.update(new)
        if changed and self.ready:
            self._tell()
        return new

    def _answered(self, message: Mapping[str, object]) -> None:
        """Give the charger's answer to the value that waits for it."""
        asked = str(message.get("requestId"))
        answer = self._waiting.get(asked.removesuffix("sm"))
        if answer is None:
            return
        around = asked.endswith("sm")
        if around and message.get("success") is True:
            # A yes to the message around the value: the answer to the value itself may follow.
            asyncio.get_running_loop().call_later(
                AFTER_ENVELOPE, self._settle, answer, message, around)
            return
        self._settle(answer, message, around)

    def _settle(
        self, answer: asyncio.Future[Mapping[str, object]], message: Mapping[str, object],
        around: bool,
    ) -> None:
        if answer.done():
            return
        answer.set_result(message)
        if around:
            self.writes_answered_around += 1
        else:
            self.writes_answered += 1
        if message.get("success") is True:
            self._merge(message.get("status"))

    def _lost(self) -> None:
        """Throw away what the connection gave, as nothing of it is known to hold any longer."""
        was_ready = self.ready
        self._socket, self._complete, self._values, self._arriving = None, False, {}, set()
        for answer in self._waiting.values():
            if not answer.done():
                answer.set_exception(CannotConnectError("the connection was lost"))
        if was_ready:
            self._tell()

    def _tell(self) -> None:
        for heard in tuple(self._listeners):
            try:
                heard()
            except Exception:
                _LOGGER.exception("A listener of the charger failed")

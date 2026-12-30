"""Following a charger over its websocket, on the simulated charger."""
import asyncio
import gc
import hashlib
import hmac
import json
import logging
import struct
from collections.abc import Callable, Iterable, Mapping
from typing import cast

import aiohttp
import bcrypt
import msgpack
import pytest

from goe_connect import (
    NUMBERS,
    SWITCHES,
    CannotConnectError,
    Charger,
    ChargingStatus,
    GoeClient,
    LiveClient,
    NotTakenError,
    RefusedError,
    ResponseError,
    WrongPasswordError,
)
from goe_connect import _charger as charger_module
from goe_connect import _live as module
from goe_connect._live import from_messagepack
from goe_connect._state import KEYS
from goe_connect.testing import SimulatedCharger

CURRENT = next(one for one in NUMBERS if one.name == "charging_current")
LOCAL_API = next(one for one in SWITCHES if one.name == "local_api")
BUTTON_2 = next(one for one in NUMBERS if one.name == "button_current_2")

PASSWORD, SERIAL = "correct horse", "123456"

# What the code of two other projects gives for PASSWORD and SERIAL, worked out once by running
# ha-goecharger-api2's own functions; wattpilot-api describes the same steps.
PBKDF2_HASHED = "433E5ZOdr8oUEqA3vPHLqPH3oBixlvTr"
BCRYPT_HASHED = "ubGAuZifzsw/rhzkmdPyEqujfF88ace"
BCRYPT_SALTS = {"123456": "..............CA.uOD/e", "00012345": ".............../.eKC/O",
                "9": "....................AO"}


class Asked:
    """Counts what a client is asked over HTTP, answered or not."""

    def __init__(self, client: GoeClient, monkeypatch: pytest.MonkeyPatch) -> None:
        self.times = 0
        read = client.read

        async def counted(keys: Iterable[str] | None = None) -> Mapping[str, object]:
            self.times += 1
            return await read(keys)

        monkeypatch.setattr(client, "read", counted)


class Heard:
    """Counts what a listener is told, and lets a test wait for the next time."""

    def __init__(self) -> None:
        self.times = 0
        self._told = asyncio.Event()

    def __call__(self) -> None:
        self.times += 1
        self._told.set()

    async def more(self, than: int = 0) -> None:
        """Wait until it was told more than `than` times."""
        async with asyncio.timeout(5):
            while self.times <= than:
                self._told.clear()
                await self._told.wait()


async def until(done: Callable[[], bool]) -> None:
    """Wait for what no listener is told of."""
    async with asyncio.timeout(5):
        while not done():
            await asyncio.sleep(0.001)


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "FIRST_PAUSE", 0.01)
    monkeypatch.setattr(module, "LONGEST_PAUSE", 0.04)
    monkeypatch.setattr(charger_module, "LOOK_AGAIN", 0.001)
    monkeypatch.setattr(charger_module, "TAKES", 2.0)


# The password


def test_the_password_is_hashed_as_others_hash_it_with_pbkdf2() -> None:
    assert module.hashed_password("pbkdf2", PASSWORD, SERIAL) == PBKDF2_HASHED


def test_the_password_is_hashed_as_others_hash_it_with_bcrypt() -> None:
    assert module.hashed_password("bcrypt", PASSWORD, SERIAL) == BCRYPT_HASHED


@pytest.mark.parametrize(("serial", "salt"), BCRYPT_SALTS.items())
def test_the_serial_number_salts_the_bcrypt_hash_digit_by_digit(serial: str, salt: str) -> None:
    whole = f"$2a$08${salt}".encode()
    digest = hashlib.sha256(PASSWORD.encode()).hexdigest().encode()
    assert module.hashed_password("bcrypt", PASSWORD, serial) == (
        bcrypt.hashpw(digest, whole)[len(whole):].decode())


@pytest.mark.parametrize("serial", ["12a456", "", "12345678901234567", "١٢٣"])
def test_a_serial_number_that_is_no_number_cannot_salt_the_bcrypt_hash(serial: str) -> None:
    with pytest.raises(ResponseError):
        module.hashed_password("bcrypt", PASSWORD, serial)


def test_the_login_is_two_hashes_over_the_tokens_and_the_hashed_password() -> None:
    first = hashlib.sha256(b"one" + b"secret").hexdigest()
    assert module.login_hash("one", "two", "three", "secret") == (
        hashlib.sha256(("three" + "two" + first).encode()).hexdigest())


def test_a_message_is_signed_with_the_hashed_password() -> None:
    assert module.signature("secret", '{"a":1}') == (
        hmac.new(b"secret", b'{"a":1}', hashlib.sha256).hexdigest())


@pytest.mark.parametrize(("named", "device", "kind"), [
    ("pbkdf2", "go-eCharger_Phoenix", "pbkdf2"),
    ("BCRYPT", "go-eCharger_V5", "bcrypt"),
    (None, "go-eCharger_V5", "pbkdf2"),
    ("", "go-eCharger_V4", "pbkdf2"),
    (None, "wattpilot", "pbkdf2"),
    (None, "go-eCharger_Phoenix", "bcrypt"),
    (None, "go-eCharger_CORE", "bcrypt"),
    (None, "go-eCharger PRO", "bcrypt"),
    (None, "wattpilot_flex", "bcrypt"),
    (7, "go-eCharger_V5", "pbkdf2"),
])
def test_the_kind_of_hash_is_what_the_charger_names_or_else_follows_its_kind(
    named: object, device: str, kind: str
) -> None:
    assert module.hash_kind(named, device) == kind


def test_a_kind_of_hash_that_is_not_known_is_an_error() -> None:
    with pytest.raises(ResponseError):
        module.hash_kind("scrypt", "go-eCharger_V5")


# Connecting


async def test_every_value_is_there_once_it_has_started(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    assert not follower.ready
    await follower.start()
    assert follower.ready
    assert await follower.read() == charger.values
    assert follower.host == charger.host


@pytest.mark.parametrize("host", ["192.0.2.5", " http://192.0.2.5/ ", "ws://192.0.2.5"])
async def test_the_address_is_taken_as_it_is_written(
    session: aiohttp.ClientSession, host: str
) -> None:
    following = LiveClient(session, host)
    assert following.host == Charger(live=following).host == "192.0.2.5"


async def test_only_the_named_values_are_given_and_those_it_lacks_are_left_out(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    await follower.start()
    assert await follower.read(["car", "wh", "not_there"]) == {"car": 4, "wh": charger.values["wh"]}
    with pytest.raises(ResponseError):
        await follower.read(["not_there"])


async def test_what_is_read_is_a_copy(follower: LiveClient, charger: SimulatedCharger) -> None:
    await follower.start()
    read = await follower.read()
    await charger.push({"amp": 7})
    await until(lambda: follower._values["amp"] == 7)
    assert read["amp"] != 7


async def test_values_that_come_in_parts_are_complete_before_it_is_ready(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.parts = 6
    await follower.start()
    assert await follower.read() == charger.values
    assert follower.full_status_keys == tuple(sorted(charger.values))


async def test_the_names_of_the_full_status_do_not_follow_what_comes_later(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    heard = Heard()
    await follower.start()
    follower.listen(heard)
    named = follower.full_status_keys
    await charger.push({"new_value": 1})
    await heard.more()
    assert "new_value" in await follower.read()
    assert follower.full_status_keys == named
    await follower.stop()
    assert follower.full_status_keys == named


async def test_a_charger_that_never_sends_the_last_part_is_an_error(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> None:
    charger.opens_with = [
        json.dumps({"type": "hello", "serial": SERIAL}),
        json.dumps({"type": "fullStatus", "partial": True, "status": {"car": 1}}),
        "no json", b"\xff\xfe"]
    following = LiveClient(session, charger.host, timeout=5.0)
    starting = asyncio.create_task(following.start())
    # Connecting gets its time; only the wait for the values is short.
    await until(lambda: charger.connections == 1)
    following._timeout = 0.05
    with pytest.raises(ResponseError, match="2 frames"):
        await starting
    assert not following.ready
    assert following._task is None
    with pytest.raises(CannotConnectError):
        await following.read()


async def test_a_charger_off_the_network_cannot_be_reached(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    await charger.stop()
    with pytest.raises(CannotConnectError):
        await follower.start()
    assert follower._task is None


async def test_a_charger_that_takes_no_live_connection_still_answers_over_http(
    follower: LiveClient, charger: SimulatedCharger, session: aiohttp.ClientSession
) -> None:
    charger.takes_connections = False
    with pytest.raises(CannotConnectError):
        await follower.start()
    assert charger.connections == 0
    assert (await Charger(GoeClient(session, charger.host)).update()).state.serial == SERIAL


async def test_a_charger_that_does_not_answer_in_time_cannot_be_reached(
    session: aiohttp.ClientSession
) -> None:
    async def silent(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await gone.wait()
        writer.close()

    gone = asyncio.Event()
    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        with pytest.raises(CannotConnectError, match="no answer"):
            await LiveClient(session, f"127.0.0.1:{port}", timeout=0.05).start()
    finally:
        gone.set()
        server.close()
        await server.wait_closed()


async def test_starting_twice_connects_once(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    await follower.start()
    await follower.start()
    assert charger.connections == 1


async def test_stopping_throws_the_values_away(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    heard = Heard()
    follower.listen(heard)
    await follower.start()
    await follower.stop()
    assert not follower.ready
    assert heard.times == 2
    with pytest.raises(CannotConnectError):
        await follower.read()
    await follower.stop()


async def test_stopping_while_it_starts_ends_the_start(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.opens_with = []
    starting = asyncio.create_task(follower.start())
    await until(lambda: charger.connections == 1)
    await follower.stop()
    with pytest.raises(CannotConnectError):
        await starting


# The password, on the connection


@pytest.mark.parametrize(("names", "device"), [
    ("pbkdf2", "go-eCharger_V5"), ("bcrypt", "go-eCharger_V5"), (None, "go-eCharger_Phoenix")])
async def test_it_logs_in_with_the_password(
    session: aiohttp.ClientSession, charger: SimulatedCharger, names: str | None, device: str
) -> None:
    charger.password, charger.names_hash, charger.device_type = PASSWORD, names, device
    following = LiveClient(session, charger.host, PASSWORD, timeout=5.0)
    try:
        await following.start()
        assert await following.read(["car"]) == {"car": 4}
    finally:
        await following.stop()


async def test_a_wrong_password_is_not_taken(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> None:
    charger.password = PASSWORD
    following = LiveClient(session, charger.host, "another", timeout=5.0)
    with pytest.raises(WrongPasswordError):
        await following.start()
    assert following._task is None
    with pytest.raises(WrongPasswordError):
        await following.read()
    with pytest.raises(WrongPasswordError):
        await following.write({"amp": 6})


async def test_a_charger_that_asks_for_a_password_is_not_followed_without_one(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.password = PASSWORD
    with pytest.raises(WrongPasswordError):
        await follower.start()


async def test_a_password_is_not_needed_by_a_charger_that_asks_for_none(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> None:
    following = LiveClient(session, charger.host, PASSWORD, timeout=2.0)
    try:
        await following.start()
        assert following.ready
    finally:
        await following.stop()


@pytest.mark.parametrize("hello", [
    [], [{"type": "hello"}], [{"type": "hello", "serial": SERIAL}]])
async def test_a_password_cannot_be_answered_without_the_serial_number_and_the_tokens(
    session: aiohttp.ClientSession, charger: SimulatedCharger, hello: list[dict[str, object]]
) -> None:
    charger.opens_with = [json.dumps(one) for one in (*hello, {"type": "authRequired", "token1": "a"})]
    with pytest.raises(ResponseError):
        await LiveClient(session, charger.host, PASSWORD, timeout=2.0).start()


async def test_a_password_that_is_no_longer_taken_ends_the_following(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> None:
    charger.password = PASSWORD
    following, heard = LiveClient(session, charger.host, PASSWORD, timeout=5.0), Heard()
    following.listen(heard)
    try:
        await following.start()
        charger.password = "changed in the app"
        await charger.drop()
        await until(lambda: following._task is not None and following._task.done())
        assert heard.times == 2
        with pytest.raises(WrongPasswordError):
            await following.read()
        with pytest.raises(WrongPasswordError):
            await following.start()
        charger.password = PASSWORD
        await following.start()
        assert following.ready
    finally:
        await following.stop()


# Changes


async def test_a_change_is_there_at_once_and_is_told(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    heard = Heard()
    remove = follower.listen(heard)
    await follower.start()
    assert heard.times == 1
    await charger.push({"amp": 7, "car": 2})
    await heard.more(than=1)
    assert await follower.read(["amp", "car"]) == {"amp": 7, "car": 2}
    remove()
    remove()
    await charger.push({"amp": 8})
    await until(lambda: follower._values["amp"] == 8)
    assert heard.times == 2


async def test_a_message_without_a_new_value_is_not_told(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    heard = Heard()
    follower.listen(heard)
    await follower.start()
    await charger.push({"amp": charger.values["amp"]})
    await charger.send(json.dumps({"type": "deltaStatus"}))
    await charger.send(json.dumps({"type": "somethingNew", "status": {"amp": 1}}))
    await charger.send(json.dumps({"type": "response", "requestId": "99", "success": True}))
    await charger.push({"new_value": 1})
    await heard.more(than=1)
    assert heard.times == 2
    assert (await follower.read())["amp"] == charger.values["amp"]


async def test_frames_that_cannot_be_read_are_counted_and_left_out(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    heard = Heard()
    follower.listen(heard)
    await follower.start()
    for frame in ("no json", "[1, 2]", b"\xff\xfe", "NaN"):
        await charger.send(frame)
    await charger.send(json.dumps({"type": "deltaStatus", "status": {"amp": 9}}))
    await heard.more(than=1)
    assert follower.not_understood == 4
    assert (await follower.read())["amp"] == 9


async def test_a_number_that_is_none_is_none(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    heard = Heard()
    follower.listen(heard)
    await follower.start()
    await charger.send('{"type": "deltaStatus", "status": {"tma": [NaN, Infinity], "amp": 1e999}}')
    await heard.more(than=1)
    assert await follower.read(["tma", "amp"]) == {"tma": [None, None], "amp": None}


async def test_a_listener_that_fails_does_not_stop_the_others(
    follower: LiveClient, charger: SimulatedCharger, caplog: pytest.LogCaptureFixture
) -> None:
    def fails() -> None:
        raise RuntimeError("a listener's own fault")

    heard = Heard()
    follower.listen(fails)
    follower.listen(heard)
    await follower.start()
    await charger.push({"amp": 7})
    await heard.more(than=1)
    assert follower.ready
    assert "A listener of the charger failed" in caplog.text


# Losing the connection


async def test_a_lost_connection_throws_the_values_away_and_is_made_again(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    heard = Heard()
    await follower.start()
    follower.listen(heard)
    charger.values["amp"] = 11
    await charger.drop()
    await heard.more()
    await until(lambda: follower.ready)
    assert charger.connections == 2
    assert (await follower.read())["amp"] == 11


async def test_nothing_is_read_while_the_connection_is_lost(
    follower: LiveClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "FIRST_PAUSE", 60.0)
    heard = Heard()
    await follower.start()
    follower.listen(heard)
    await charger.drop()
    await heard.more()
    assert not follower.ready
    with pytest.raises(CannotConnectError):
        await follower.read(["car"])
    with pytest.raises(CannotConnectError):
        await follower.write({"amp": 6})


async def test_a_charger_that_goes_silent_counts_as_lost(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> None:
    following, heard = LiveClient(session, charger.host, timeout=2.0, quiet=0.05), Heard()
    try:
        await following.start()
        following.listen(heard)
        await heard.more()
        await until(lambda: charger.connections >= 2)
        assert following.longest_silence >= 0.05
    finally:
        await following.stop()


async def test_the_longest_silence_between_two_messages_is_kept(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    heard = Heard()
    await follower.start()
    follower.listen(heard)
    assert follower.longest_silence == 0.0
    await asyncio.sleep(0.05)
    await charger.push({"amp": 7})
    await heard.more()
    longest = follower.longest_silence
    assert 0.05 <= longest < 5
    await charger.push({"amp": 8})
    await heard.more(1)
    assert follower.longest_silence == longest


async def test_the_pause_grows_while_no_connection_has_the_values(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> None:
    following = LiveClient(session, charger.host, timeout=5.0)
    try:
        await following.start()
        # Connecting was given its time; a charger that then says nothing is not waited for long.
        following._timeout = 0.05
        charger.opens_with = []
        await charger.drop()
        await until(lambda: following._pause == 0.04 and charger.connections >= 4)
        assert not following.ready
        following._timeout = 5.0
        charger.opens_with = None
        await until(lambda: following.ready)
    finally:
        await following.stop()


async def test_a_charger_that_ends_each_connection_after_the_login_is_asked_less_often(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    await follower.start()
    for connections, pause in ((2, 0.02), (3, 0.04), (4, 0.04)):
        await charger.drop()
        await until(lambda: charger.connections == connections and follower.ready)
        assert follower._pause == pause


async def test_after_a_connection_that_held_the_pause_starts_over(
    follower: LiveClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "STEADY", 0.0)
    await follower.start()
    for connections in (2, 3, 4):
        await charger.drop()
        await until(lambda: charger.connections == connections and follower.ready)
        assert follower._pause == 0.02


async def test_an_unexpected_fault_is_logged_and_the_connection_is_made_again(
    follower: LiveClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture
) -> None:
    await follower.start()
    merge = follower._merge

    def faulty(status: object) -> None:
        monkeypatch.setattr(follower, "_merge", merge)
        raise RuntimeError("a fault of the library's own")

    monkeypatch.setattr(follower, "_merge", faulty)
    with caplog.at_level(logging.ERROR):
        await charger.push({"amp": 7})
        await until(lambda: charger.connections == 2 and follower.ready)
    # What went wrong is told as its kind and its place, never as its text.
    assert "ended unexpectedly: RuntimeError in faulty, line " in caplog.text
    assert "of the library's own" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)
    assert (await follower.read())["amp"] == 7


async def test_an_unexpected_fault_at_the_start_is_raised(
    follower: LiveClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def faulty(status: object) -> None:
        raise RuntimeError("a fault of the library's own")

    monkeypatch.setattr(follower, "_merge", faulty)
    with pytest.raises(RuntimeError):
        await follower.start()
    assert not follower.ready


# Setting


async def test_a_value_is_set_and_is_there(follower: LiveClient, charger: SimulatedCharger) -> None:
    await follower.start()
    await follower.write({"amp": 10, "fna": "Garage"})
    assert charger.was_set == [("amp", 10), ("fna", "Garage")]
    assert (follower.writes_answered, follower.writes_answered_around,
            follower.writes_unanswered) == (2, 0, 0)
    assert await follower.read(["amp", "fna"]) == {"amp": 10, "fna": "Garage"}


async def test_a_refusal_names_what_was_refused_and_the_rest_is_set(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.refuses = {"amp": "value too high"}
    await follower.start()
    with pytest.raises(RefusedError, match="amp: value too high"):
        await follower.write({"amp": 99, "fna": "Garage"})
    assert (await follower.read())["fna"] == "Garage"
    assert (await follower.read())["amp"] != 99


async def test_a_charger_that_does_not_answer_a_value_in_time_is_an_error(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> None:
    charger.answers = ()
    following = LiveClient(session, charger.host, timeout=0.2)
    try:
        await following.start()
        with pytest.raises(CannotConnectError, match="no answer"):
            await following.write({"amp": 10})
        assert following._waiting == {}
        assert (following.writes_answered, following.writes_answered_around,
                following.writes_unanswered) == (0, 0, 1)
    finally:
        await following.stop()


async def test_a_value_that_waits_for_its_answer_fails_when_the_connection_is_lost(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.answers = ()
    await follower.start()
    setting = asyncio.create_task(follower.write({"amp": 10}))
    await until(lambda: charger.was_set != [])
    await charger.drop()
    with pytest.raises(CannotConnectError, match="lost"):
        await setting


async def test_a_value_that_cannot_be_sent_is_an_error(
    follower: LiveClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(_text: str) -> None:
        raise aiohttp.ClientConnectionResetError("gone")

    await follower.start()
    monkeypatch.setattr(follower._socket, "send_str", broken)
    with pytest.raises(CannotConnectError):
        await follower.write({"amp": 10})


@pytest.fixture
async def secured(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> LiveClient:
    """A started client of a charger with a password; a test stops it."""
    charger.password = PASSWORD
    following = LiveClient(session, charger.host, PASSWORD, timeout=5.0)
    await following.start()
    return following


@pytest.mark.parametrize("answers", [("value",), ("envelope", "value")])
async def test_with_a_password_a_value_is_sent_signed(
    secured: LiveClient, charger: SimulatedCharger, answers: tuple[str, ...]
) -> None:
    charger.answers = answers
    try:
        await secured.write({"amp": 10})
        assert charger.was_set == [("amp", 10)]
        assert (await secured.read())["amp"] == 10
        charger.refuses = {"amp": "value too high"}
        with pytest.raises(RefusedError, match="value too high"):
            await secured.write({"amp": 99})
    finally:
        await secured.stop()


async def test_a_yes_to_the_signed_message_alone_counts_after_a_while(
    secured: LiveClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "AFTER_ENVELOPE", 0.01)
    charger.answers = ("envelope",)
    try:
        await secured.write({"amp": 10})
        assert charger.was_set == [("amp", 10)]
        assert (secured.writes_answered, secured.writes_answered_around,
                secured.writes_unanswered) == (0, 1, 0)
    finally:
        await secured.stop()


async def test_a_signature_that_is_not_taken_is_a_refusal(
    secured: LiveClient, charger: SimulatedCharger
) -> None:
    secured._hashed = "another"
    try:
        with pytest.raises(RefusedError, match="Wrong signature"):
            await secured.write({"amp": 10})
        assert charger.was_set == []
        assert (secured.writes_answered, secured.writes_answered_around) == (0, 1)
    finally:
        await secured.stop()


async def test_a_yes_that_comes_after_the_wait_is_over_changes_nothing(
    secured: LiveClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "AFTER_ENVELOPE", 0.1)
    charger.answers = ("envelope",)
    secured._timeout = 0.02
    settled: list[bool] = []
    settle = secured._settle

    def seen(
        answer: asyncio.Future[Mapping[str, object]], message: Mapping[str, object],
        around: bool,
    ) -> None:
        settle(answer, message, around)
        settled.append(answer.done())

    monkeypatch.setattr(secured, "_settle", seen)
    try:
        with pytest.raises(CannotConnectError, match="no answer"):
            await secured.write({"amp": 10})
        await until(lambda: settled != [])
        assert secured.ready
    finally:
        await secured.stop()


# The charger, followed


async def test_a_charger_needs_a_client() -> None:
    with pytest.raises(ValueError):
        Charger()


async def test_a_followed_charger_is_read_without_asking_it(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    followed = Charger(client, live=follower)
    assert not followed.live
    await follower.start()
    # It is first seen to have what HTTP gives.
    assert not followed.live
    await followed.update()
    assert followed.live and followed.live_lacks == ()
    assert charger.asked != []
    charger.asked.clear()
    reading = await followed.update()
    assert charger.asked == []
    assert reading.values == charger.values
    await charger.push({"amp": 7})
    await until(lambda: follower._values["amp"] == 7)
    assert (await followed.update()).state.requested_current == 7
    assert charger.asked == []
    asked = await Charger(client).update()
    assert isinstance(reading.status, ChargingStatus)
    assert (reading.status, reading.plan) == (asked.status, asked.plan)


async def test_a_change_is_heard_through_the_charger(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    followed, heard = Charger(live=follower), Heard()
    remove = followed.listen(heard)
    await follower.start()
    await charger.push({"amp": 7})
    await heard.more(than=1)
    remove()
    assert (await followed.update()).values["amp"] == 7


async def test_a_charger_that_is_not_followed_hears_nothing(client: GoeClient) -> None:
    heard = Heard()
    Charger(client).listen(heard)()
    assert heard.times == 0


async def test_a_charger_whose_connection_is_lost_is_asked_over_http(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger,
    monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "FIRST_PAUSE", 60.0)
    followed, heard = Charger(client, live=follower), Heard()
    await follower.start()
    await followed.update()
    followed.listen(heard)
    await charger.drop()
    await heard.more()
    assert not followed.live
    reading = await followed.update()
    assert charger.asked != []
    assert reading.values["car"] == 4


async def test_a_charger_that_is_only_followed_cannot_be_read_without_the_connection(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    followed = Charger(live=follower)
    with pytest.raises(CannotConnectError):
        await followed.update()
    await follower.start()
    assert (await followed.update()).values == charger.values


async def test_a_followed_charger_is_set_over_http_and_seen_to_have_taken_it(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    followed = Charger(client, live=follower)
    await follower.start()
    await followed.update()
    charger.asked.clear()
    await followed.set(CURRENT, 10)
    assert charger.was_set == [("amp", 10)]
    # Only what the setting needs is asked for, and the live values show that it was taken.
    assert charger.asked == [(*CURRENT.needs, "rbt")]
    assert (await followed.update()).state.requested_current == 10
    assert followed.live


async def test_what_is_written_back_is_asked_for_and_not_taken_from_the_live_values(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    followed = Charger(client, live=follower)
    await follower.start()
    await followed.update()
    assert followed.live
    # The first button current was changed, and the live connection did not send it.
    before = cast(list[int], charger.values["clp"])
    charger.values["clp"] = [before[0] + 1, *before[1:]]
    await followed.set(BUTTON_2, before[1] + 1)
    assert charger.values["clp"] == [before[0] + 1, before[1] + 1, *before[2:]]


async def test_a_charger_that_is_only_followed_is_set_over_the_connection(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    followed = Charger(live=follower)
    await follower.start()
    await followed.set(CURRENT, 10)
    await followed.set(LOCAL_API, False)
    assert charger.was_set == [("amp", 10), ("hai", False)]
    assert (await followed.update()).values["hai"] is False
    assert charger.asked == []


async def test_a_followed_charger_whose_http_api_is_switched_off_goes_silent_there(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    followed = Charger(client, live=follower)
    await follower.start()
    await followed.set(LOCAL_API, False)
    assert charger.was_silenced
    assert (await followed.update()).values["hai"] is False


# What the live connection is trusted with


async def test_a_live_connection_that_lacks_a_value_is_not_read_from(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.live_lacks = {"eto", "acs"}
    followed = Charger(client, live=follower)
    await follower.start()
    reading = await followed.update()
    assert not followed.live
    assert followed.live_lacks == ("acs", "eto")
    assert reading.values["eto"] == charger.values["eto"]
    charger.asked.clear()
    await followed.update()
    assert charger.asked != []
    # Another connection is judged anew.
    charger.live_lacks = set()
    await follower.stop()
    await follower.start()
    await followed.update()
    assert followed.live and followed.live_lacks == ()


async def test_a_live_connection_without_the_car_is_not_read_from(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.live_lacks = {"car"}
    followed = Charger(client, live=follower)
    await follower.start()
    assert (await followed.update()).values["car"] == 4
    assert not followed.live


async def test_a_followed_charger_that_does_not_answer_over_http_is_read_live(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger,
    monkeypatch: pytest.MonkeyPatch
) -> None:
    charger.was_silenced = True
    followed = Charger(client, live=follower)
    with pytest.raises(ResponseError):
        await followed.update()
    await follower.start()
    asked = Asked(client, monkeypatch)
    reading = await followed.update()
    assert reading.values == charger.values
    # Only for that update: it is not compared yet, so HTTP is asked first every time.
    assert not followed.live and asked.times == 1
    assert (await followed.update()).values == charger.values
    assert not followed.live and asked.times == 2
    charger.was_silenced = False
    await followed.update()
    assert followed.live


async def test_a_connection_that_lacks_a_value_is_not_read_from_once_http_answers(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.live_lacks = {"eto", "acs"}
    followed = Charger(client, live=follower)
    await follower.start()
    charger.was_silenced = True
    assert "eto" not in (await followed.update()).values
    assert not followed.live
    charger.was_silenced = False
    reading = await followed.update()
    assert not followed.live and followed.live_lacks == ("acs", "eto")
    assert reading.values["eto"] == charger.values["eto"]


async def test_after_an_unfit_connection_none_is_read_from_before_it_is_compared(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    charger.live_lacks = {"eto"}
    followed = Charger(client, live=follower)
    await follower.start()
    await followed.update()
    assert not followed.live and followed.live_lacks == ("eto",)
    await charger.drop()
    await until(lambda: follower.connections == 2 and follower.ready)
    charger.was_silenced = True
    # The new connection may lack it too, and without HTTP that cannot be seen.
    with pytest.raises(ResponseError):
        await followed.update()
    charger.was_silenced = False
    assert "eto" in (await followed.update()).values
    assert not followed.live
    # One that has every value is trusted again, also when HTTP is silent at first.
    charger.live_lacks = set()
    await charger.drop()
    await until(lambda: follower.connections == 3 and follower.ready)
    await followed.update()
    assert followed.live
    await charger.drop()
    await until(lambda: follower.connections == 4 and follower.ready)
    charger.was_silenced = True
    assert (await followed.update()).values == charger.values


async def test_what_was_asked_for_is_not_given_once_the_live_connection_has_come(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger,
    monkeypatch: pytest.MonkeyPatch
) -> None:
    followed = Charger(client, live=follower)
    answered, go_on = asyncio.Event(), asyncio.Event()
    read = client.read

    async def held(keys: object = None) -> Mapping[str, object]:
        found = await read(KEYS)
        answered.set()
        await go_on.wait()
        return found

    monkeypatch.setattr(client, "read", held)
    reading = asyncio.create_task(followed.update())
    await answered.wait()
    monkeypatch.setattr(client, "read", read)
    # The charger has answered; before the answer is used, it is followed and counts on.
    await follower.start()
    await charger.push({"eto": 4_000_000})
    await until(lambda: follower._values["eto"] == 4_000_000)
    go_on.set()
    assert (await reading).values["eto"] == 4_000_000
    assert followed.live


async def test_what_changed_while_followed_is_asked_for_anew_afterwards(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    followed = Charger(client, live=follower)
    assert (await followed.update()).values["acs"] == charger.values["acs"]
    await follower.start()
    await followed.update()
    await charger.push({"acs": 987_654})
    await until(lambda: follower._values["acs"] == 987_654)
    assert (await followed.update()).values["acs"] == 987_654
    await follower.stop()
    assert (await followed.update()).values["acs"] == 987_654


async def test_a_setting_the_live_connection_does_not_tell_of_is_asked_for(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger,
    monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(charger_module, "TAKES", 0.01)
    charger.tells_changes = False
    followed = Charger(client, live=follower)
    await follower.start()
    await followed.update()
    charger.asked.clear()
    await followed.set(CURRENT, 10)
    assert charger.asked == [(*CURRENT.needs, "rbt"), ("amp",)]
    # The connection did not send this change: that value is asked for from now on, and the
    # rest is still read from the connection.
    assert followed.live and followed.live_fault is None and followed.live_differs == ("amp",)
    assert (await follower.read())["amp"] != 10
    charger.asked.clear()
    reading = await followed.update()
    assert reading.state.requested_current == 10 and charger.asked == []
    assert reading.values == {**await follower.read(), "amp": 10}
    # The next time it is set, it is looked for over HTTP at once, and not waited for.
    await followed.set(CURRENT, 11)
    assert charger.asked == [(*CURRENT.needs, "rbt"), ("amp",)]
    assert (await followed.update()).state.requested_current == 11
    charger.ignores = {"amp"}
    with pytest.raises(NotTakenError):
        await followed.set(CURRENT, 12)
    # Until the connection is made anew, and has what the charger has.
    await charger.drop()
    await until(lambda: follower.connections == 2 and follower.ready)
    await followed.update()
    assert followed.live and followed.live_fault is None and followed.live_differs == ()


async def test_a_change_the_live_connection_did_not_send_is_found_by_comparing_with_http(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    now = [0.0]
    followed = Charger(client, live=follower, clock=lambda: now[0])
    await follower.start()
    await followed.update()
    assert followed.live
    # The charger has another current, and the connection does not tell of it.
    charger.values["amp"] = 7
    charger.asked.clear()
    now[0] = charger_module.CROSS_CHECK_EVERY - 1
    assert (await followed.update()).state.requested_current != 7
    assert charger.asked == []
    now[0] += 1
    # Differing once is not enough, and nothing that was asked for is in a live reading.
    reading = await followed.update()
    assert charger.asked != [] and followed.live
    assert reading.values == await follower.read() and reading.state.requested_current != 7
    charger.asked.clear()
    now[0] += charger_module.CHECK_AGAIN - 1
    await followed.update()
    assert charger.asked == [] and followed.live
    now[0] += 1
    reading = await followed.update()
    # That value is asked for from now on. The connection is still read from for the rest.
    assert followed.live and followed.live_differs == ("amp",) and followed.live_fault is None
    assert reading.state.requested_current == 7
    assert reading.values == {**await follower.read(), "amp": 7}
    charger.asked.clear()
    assert (await followed.update()).state.requested_current == 7
    assert charger.asked == []
    # A connection made anew starts with what the charger has, and is read from again.
    await charger.drop()
    await until(lambda: follower.connections == 2 and follower.ready)
    await followed.update()
    assert followed.live and followed.live_differs == () and followed.live_fault is None


async def test_live_values_that_are_only_newer_or_later_do_not_end_the_reading_of_them(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    now = [0.0]
    followed = Charger(client, live=follower, clock=lambda: now[0])
    await follower.start()
    await followed.update()
    # The first time one differs; the second time the connection has it.
    charger.values["amp"] = 7
    now[0] += charger_module.CROSS_CHECK_EVERY
    await followed.update()
    await charger.push({"amp": 7})
    await until(lambda: follower._values["amp"] == 7)
    now[0] += charger_module.CHECK_AGAIN
    charger.asked.clear()
    await followed.update()
    assert charger.asked != []
    assert followed.live and followed.live_differs == () and followed.live_behind == ()
    # The next comparison is a whole interval later.
    charger.asked.clear()
    now[0] += charger_module.CROSS_CHECK_EVERY - 1
    await followed.update()
    assert charger.asked == []
    # A value that goes on changing at the charger may only be sent less often.
    charger.values["eto"] = 4_000_000
    now[0] += 1
    await followed.update()
    charger.values["eto"] = 4_000_100
    now[0] += charger_module.CHECK_AGAIN
    await followed.update()
    assert followed.live and followed.live_differs == ()
    assert followed.live_behind == ("eto",)
    # Until a comparison finds nothing that differs.
    await charger.push({"eto": 4_000_200})
    await until(lambda: follower._values["eto"] == 4_000_200)
    now[0] += charger_module.CROSS_CHECK_EVERY
    await followed.update()
    assert followed.live and followed.live_behind == ()


async def test_a_comparison_that_http_does_not_answer_changes_nothing_and_is_made_later(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger,
    monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [0.0]
    followed = Charger(client, live=follower, clock=lambda: now[0])
    await follower.start()
    await followed.update()
    charger.values["amp"] = 7
    asked = Asked(client, monkeypatch)
    charger.was_silenced = True
    now[0] += charger_module.CROSS_CHECK_EVERY
    assert (await followed.update()).values == await follower.read()
    assert asked.times == 1 and followed.live
    charger.was_silenced = False
    # Not at every update: one that is not answered can take as long as the client waits.
    now[0] += charger_module.CHECK_LATER - 1
    await followed.update()
    assert asked.times == 1
    now[0] += 1
    await followed.update()
    assert asked.times == 2 and followed.live
    # A second look that is not answered is no look: both are made again.
    charger.was_silenced = True
    now[0] += charger_module.CHECK_AGAIN
    await followed.update()
    assert asked.times == 3 and followed.live
    charger.was_silenced = False
    now[0] += charger_module.CHECK_LATER
    await followed.update()
    assert followed.live
    now[0] += charger_module.CHECK_AGAIN
    await followed.update()
    assert followed.live and followed.live_differs == ("amp",)


async def test_a_value_the_live_connection_does_not_send_is_asked_for_every_half_minute(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    now = [0.0]
    followed = Charger(client, live=follower, clock=lambda: now[0])
    await follower.start()
    await followed.update()
    charger.values["mmp"] = 11_000
    now[0] += charger_module.CROSS_CHECK_EVERY
    await followed.update()
    now[0] += charger_module.CHECK_AGAIN
    assert (await followed.update()).values["mmp"] == 11_000
    assert followed.live and followed.live_differs == ("mmp",)
    # Not at every update: the charger sends a message a second, and is not asked that often.
    charger.values["mmp"] = 11_500
    charger.asked.clear()
    now[0] += charger_module.MORE_EVERY - 1
    for _ in range(20):
        assert (await followed.update()).values["mmp"] == 11_000
    assert charger.asked == []
    now[0] += 1
    assert (await followed.update()).values["mmp"] == 11_500
    assert charger.asked == [("mmp", "rbt")]
    # What the connection does send is still read from it, the moment it comes.
    await charger.push({"eto": 4_000_000})
    await until(lambda: follower._values["eto"] == 4_000_000)
    charger.asked.clear()
    assert (await followed.update()).values["eto"] == 4_000_000
    assert charger.asked == []


async def test_a_value_that_is_asked_for_has_no_value_while_http_does_not_answer(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    now = [0.0]
    followed = Charger(client, live=follower, clock=lambda: now[0])
    await follower.start()
    await followed.update()
    charger.values["mmp"] = 11_000
    now[0] += charger_module.CROSS_CHECK_EVERY
    await followed.update()
    now[0] += charger_module.CHECK_AGAIN
    await followed.update()
    charger.was_silenced = True
    now[0] += charger_module.MORE_EVERY
    reading = await followed.update()
    # Not the value from before, and not the connection's own old one. The rest is there.
    assert "mmp" not in reading.values and reading.values["eto"] == charger.values["eto"]
    assert followed.live
    # It is not asked again at once.
    assert "mmp" not in (await followed.update()).values
    charger.was_silenced = False
    now[0] += charger_module.MORE_EVERY
    assert (await followed.update()).values["mmp"] == 11_000


async def test_the_values_that_are_asked_for_are_not_compared_again_and_are_new_after_a_comparison(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    now = [0.0]
    followed = Charger(client, live=follower, clock=lambda: now[0])
    await follower.start()
    await followed.update()
    charger.values["mmp"] = 11_000
    now[0] += charger_module.CROSS_CHECK_EVERY
    await followed.update()
    now[0] += charger_module.CHECK_AGAIN
    await followed.update()
    # The next comparison finds nothing else that differs, so it looks once, and what it
    # asked for is the value's newest.
    charger.values["mmp"] = 11_700
    now[0] += charger_module.CROSS_CHECK_EVERY
    assert (await followed.update()).values["mmp"] == 11_700
    charger.asked.clear()
    now[0] += charger_module.CHECK_AGAIN
    await followed.update()
    assert charger.asked == [] and followed.live_differs == ("mmp",)


async def test_a_live_connection_that_leaves_out_many_changes_is_not_read_from(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    now = [0.0]
    followed = Charger(client, live=follower, clock=lambda: now[0])
    await follower.start()
    await followed.update()
    left_out = {"amp": 7, "mmp": 11_000, "ate": 9_000, "awp": 3.5, "lbr": 100, "dwo": 5_000}
    assert len(left_out) == charger_module.NOT_PUSHED_AT_MOST + 1
    charger.values.update(left_out)
    now[0] += charger_module.CROSS_CHECK_EVERY
    await followed.update()
    now[0] += charger_module.CHECK_AGAIN
    reading = await followed.update()
    assert not followed.live and followed.live_differs == tuple(sorted(left_out))
    assert followed.live_fault == "did not have a change of: " + ", ".join(sorted(left_out))
    assert reading.state.requested_current == 7


async def test_what_was_asked_for_before_a_live_reading_is_not_taken_for_new_after_a_change(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger,
    monkeypatch: pytest.MonkeyPatch
) -> None:
    followed = Charger(client, live=follower)
    assert (await followed.update()).values["acs"] == charger.values["acs"]
    write = client.write

    async def followed_meanwhile(values: Mapping[str, object]) -> None:
        await write(values)
        # While the change is waited for, the charger is followed, read live, and changes.
        await follower.start()
        await followed.update()
        assert followed.live
        await charger.push({"acs": 987_654})
        await until(lambda: follower._values["acs"] == 987_654)
        assert (await followed.update()).values["acs"] == 987_654

    monkeypatch.setattr(client, "write", followed_meanwhile)
    await followed.set(CURRENT, 10)
    await follower.stop()
    assert (await followed.update()).values["acs"] == 987_654


async def test_a_connection_lost_while_a_value_is_sent_leaves_nothing_behind(
    follower: LiveClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(_text: str) -> None:
        follower._lost()
        raise aiohttp.ClientConnectionResetError("gone")

    await follower.start()
    monkeypatch.setattr(follower._socket, "send_str", broken)
    with pytest.raises(CannotConnectError):
        await follower.write({"amp": 10})
    gc.collect()
    assert "never retrieved" not in caplog.text


async def test_the_connections_and_the_question_for_the_password_are_counted(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> None:
    following = LiveClient(session, charger.host, PASSWORD, timeout=5.0)
    await following.start()
    assert (following.connections, following.password_asked) == (1, False)
    await following.stop()
    charger.password = PASSWORD
    await following.start()
    assert (following.connections, following.password_asked) == (2, True)
    await following.stop()


async def test_a_live_connection_whose_values_cannot_be_read_gives_way_to_http(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger,
    monkeypatch: pytest.MonkeyPatch
) -> None:
    followed = Charger(client, live=follower)
    await follower.start()
    await followed.update()
    assert followed.live and followed.live_fault is None
    read = follower.read

    async def without_a_serial(keys: object = None) -> Mapping[str, object]:
        return {**await read(), "sse": None}

    with monkeypatch.context() as patched:
        patched.setattr(follower, "read", without_a_serial)
        charger.asked.clear()
        reading = await followed.update()
        assert reading.state.serial == charger.values["sse"]
        assert charger.asked != []
        assert not followed.live
        assert followed.live_fault == "NotAChargerError: the answer has no serial number, sse"
        # A connection made anew is tried again, and gives way again.
        await follower.stop()
        await follower.start()
        assert (await followed.update()).state.serial == charger.values["sse"]
        assert not followed.live and followed.live_fault is not None
    await follower.stop()
    await follower.start()
    await followed.update()
    assert followed.live and followed.live_fault is None


async def test_the_simulated_charger_tells_how_many_connections_are_open(
    follower: LiveClient, charger: SimulatedCharger
) -> None:
    assert charger.open_connections == 0
    await follower.start()
    assert charger.open_connections == 1
    await follower.stop()
    await until(lambda: charger.open_connections == 0)


async def test_a_live_connection_is_distrusted_by_the_one_who_reads_the_charger(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    asked = Charger(client)
    asked.distrust_live("nothing to distrust")
    assert asked.live_fault is None
    followed = Charger(client, live=follower)
    await follower.start()
    await followed.update()
    assert followed.live
    followed.distrust_live("another charger answered")
    assert not followed.live and followed.live_fault == "another charger answered"
    charger.asked.clear()
    assert (await followed.update()).state.serial == charger.values["sse"]
    assert charger.asked != []
    # Until the connection is made anew.
    await charger.drop()
    await until(lambda: follower.connections == 2 and follower.ready)
    await followed.update()
    assert followed.live and followed.live_fault is None


async def test_a_live_connection_alone_whose_values_cannot_be_read_is_an_error(
    follower: LiveClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch
) -> None:
    followed = Charger(live=follower)
    await follower.start()
    read = follower.read

    async def without_a_serial(keys: object = None) -> Mapping[str, object]:
        return {**await read(), "sse": None}

    monkeypatch.setattr(follower, "read", without_a_serial)
    with pytest.raises(ResponseError):
        await followed.update()
    assert followed.live


class TestTheFormOfTheMessages:
    """A charger was measured to send MessagePack behind a zero byte; others may send JSON text."""

    @pytest.mark.parametrize("binary", [True, False])
    async def test_both_forms_are_read(self, binary: bool) -> None:
        async with SimulatedCharger() as charger, aiohttp.ClientSession() as session:
            charger.password = "secret"
            charger.binary = binary
            live = LiveClient(session, charger.host, "secret")
            heard = Heard()
            live.listen(heard)
            await live.start()
            try:
                assert (await live.read(["amp"]))["amp"] == charger.values["amp"]
                await charger.push({"amp": 7})
                await heard.more(than=1)
                assert (await live.read(["amp"]))["amp"] == 7
                assert live.not_understood == 0
            finally:
                await live.stop()

    def test_the_zero_byte_is_optional(self) -> None:
        packed = msgpack.packb({"type": "hello"})
        assert from_messagepack(b"\x00" + packed) == {"type": "hello"}
        assert from_messagepack(packed) == {"type": "hello"}

    def test_it_gives_what_json_gives(self) -> None:
        packed = msgpack.packb(
            {"a": b"text", "b": [float("nan"), 1.5, {"c": float("inf")}], 3: None},
            use_bin_type=True)
        assert from_messagepack(packed) == {"a": "text", "b": [None, 1.5, {"c": None}], "3": None}

    def test_a_number_is_what_http_writes(self) -> None:
        """HTTP writes 10 digits; the websocket sends the number of 32 or 64 bits itself."""
        narrow = b"\xca" + struct.pack(">f", 71.27127838)
        wide = b"\xcb" + struct.pack(">d", 4522.1609660000004)
        assert from_messagepack(narrow) == 71.27127838
        assert from_messagepack(wide) == 4522.160966
        assert from_messagepack(msgpack.packb([231, 0.5])) == [231, 0.5]
        # Measured: 0.159999996 over HTTP, a number of 32 bits.
        assert from_messagepack(b"\xca" + struct.pack(">f", 0.16)) == 0.159999996
        assert from_messagepack(b"\xcb" + struct.pack(">d", 12345678901.25)) == 12345678901.0

    @pytest.mark.parametrize("frame", [b"", b"\x00", b"\x00\xc1", b"\x00\x81"])
    def test_what_is_no_messagepack_is_a_value_error(self, frame: bytes) -> None:
        with pytest.raises(ValueError):
            from_messagepack(frame)


async def test_the_networks_in_reach_are_not_compared(
    charger: SimulatedCharger, client: GoeClient, follower: LiveClient
) -> None:
    """A charger was measured to give the last of them as an empty object over the websocket."""
    now = [0.0]
    followed = Charger(client, live=follower, clock=lambda: now[0])
    await follower.start()
    await followed.update()
    charger.values["scan"] = [{"ssid": "one"}, {"ssid": "two"}]
    now[0] = charger_module.CROSS_CHECK_EVERY
    await followed.update()
    now[0] += charger_module.CHECK_AGAIN
    await followed.update()
    assert followed.live and followed.live_differs == () and followed.live_fault is None


async def test_a_reading_over_http_has_no_prices_and_a_followed_one_has_those_that_were_sent(
    client: GoeClient, follower: LiveClient, charger: SimulatedCharger
) -> None:
    prices = [{"start": 1798653600, "end": 1798657200, "marketprice": 111.9598007}]
    assert (await Charger(client).update()).prices is None
    followed = Charger(client, live=follower)
    await follower.start()
    await followed.update()
    # Only sent, as a charger does: it does not answer with them over HTTP.
    await charger.send(json.dumps({"type": "deltaStatus", "status": {"awpl": prices}}))
    await until(lambda: "awpl" in follower._values)
    reading = await followed.update()
    assert followed.live and reading.prices is not None
    assert [(price.start.timestamp(), price.end.timestamp(), price.price)
            for price in reading.prices] == [(1798653600, 1798657200, 111.9598007)]

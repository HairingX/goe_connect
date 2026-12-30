"""Read-only tests of a real go-e charger's websocket, which measure what is not known of it.

    Configure it either way:
        set GOE_HOST=<charger-ip> and GOE_PASSWORD=<the charger's password>   (environment)
        GOE_HOST = "<charger-ip>" and GOE_PASSWORD = "<...>"   (in mysecrets.py, which is gitignored)

    Run:
        pytest tests/test_live_websocket.py -v -s

NOTHING HERE CHANGES THE CHARGER: nothing is set. What is printed holds nothing private: the names
of values, and counts.
"""
import asyncio
from collections.abc import AsyncIterator
from time import monotonic

import aiohttp
import pytest

from conftest import live_or_skip, live_setting
from goe_connect import Charger, GoeClient, LiveClient
from goe_connect._live import QUIET
from goe_connect._state import KEYS

HOST = live_setting("GOE_HOST")
PASSWORD = live_setting("GOE_PASSWORD")

pytestmark = live_or_skip("go-e charger with its password", GOE_HOST=HOST, GOE_PASSWORD=PASSWORD)

LISTENS = 60.0
"""Seconds the charger is listened to."""


@pytest.fixture
async def session() -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession() as opened:
        yield opened


@pytest.fixture
async def following(session: aiohttp.ClientSession) -> AsyncIterator[LiveClient]:
    assert HOST is not None   # guarded by the skip above
    started = LiveClient(session, HOST, PASSWORD)
    await started.start()
    yield started
    await started.stop()


async def test_the_websocket_has_every_value_http_has(
    session: aiohttp.ClientSession, following: LiveClient
) -> None:
    assert HOST is not None
    sent, asked = await following.read(), await GoeClient(session, HOST).read()
    print(f"  {len(sent)} values sent, {len(asked)} asked for")
    print(f"  only asked for: {sorted(set(asked) - set(sent))}")
    print(f"  only sent: {sorted(set(sent) - set(asked))}")
    print(f"  frames that could not be read: {following.not_understood}")
    assert following.not_understood == 0
    assert [key for key in KEYS if key not in sent] == []
    assert sorted(set(asked) - set(sent)) == []


async def test_the_followed_charger_is_read_as_the_asked_one(
    session: aiohttp.ClientSession, following: LiveClient
) -> None:
    assert HOST is not None
    sent = await Charger(live=following).update()
    asked = await Charger(GoeClient(session, HOST)).update()
    assert (sent.status, sent.state.car, sent.state.serial) == (
        asked.status, asked.state.car, asked.state.serial)


async def test_the_charger_is_never_silent_for_as_long_as_the_connection_waits(
    following: LiveClient
) -> None:
    heard = [monotonic()]
    following.listen(lambda: heard.append(monotonic()))
    await asyncio.sleep(LISTENS)
    heard.append(monotonic())
    gaps = [later - earlier for earlier, later in zip(heard, heard[1:], strict=False)]
    print(f"  {len(heard) - 2} changes in {LISTENS:g} s, the longest silence {max(gaps):.1f} s")
    assert following.ready
    assert max(gaps) < QUIET

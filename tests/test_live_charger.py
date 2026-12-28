"""Read-only tests against a real go-e charger.

    Configure it either way:
        set GOE_HOST=<charger-ip>        (environment variable)
        GOE_HOST = "<charger-ip>"        (in mysecrets.py, which is gitignored)

    Run:
        pytest tests/test_live_charger.py -v -s

NOTHING HERE CHANGES THE CHARGER: only /api/status is read. What is printed holds nothing private.
"""
from collections.abc import AsyncIterator

import aiohttp
import pytest

from conftest import live_or_skip, live_setting
from goe_connect import DETAILS, Charger, GoeClient, lacking, not_understood, redact, unnamed
from goe_connect._settings import ALL
from goe_connect._state import KEYS

HOST = live_setting("GOE_HOST")

pytestmark = live_or_skip("go-e charger", GOE_HOST=HOST)


@pytest.fixture
async def live() -> AsyncIterator[Charger]:
    assert HOST is not None   # guarded by the skip above
    async with aiohttp.ClientSession() as session:
        yield Charger(GoeClient(session, HOST))


async def test_the_charger_is_read(live: Charger) -> None:
    reading = await live.update()
    state = reading.state
    for name in type(state).__dataclass_fields__:
        if name not in ("serial", "name"):
            print(f"  {name:22} {getattr(state, name)}")
    print(f"  {'status':22} {reading.status}")
    assert reading.status is not None
    assert state.reason is not None, state.reason_number
    assert state.error is not None, state.error_number
    assert state.total_energy is not None and state.total_energy > 0


async def test_every_value_is_known(live: Charger) -> None:
    raw = await live.read_everything()
    print(f"  {len(raw)} values, not named by go-e: {unnamed(raw)}")
    assert [key for key in KEYS if key not in raw] == []
    assert len(redact(raw)) == len(raw)


async def test_every_setting_and_detail_is_understood(live: Charger) -> None:
    values = (await live.update()).values
    lacking = [one.name for one in (*ALL, *DETAILS) if not one.exists(values)]
    print(f"  not on this charger: {lacking}")
    for one in (*ALL, *DETAILS):
        if one.name != "name":
            print(f"  {one.name:34} {one.read(values)}")
    unknown = [one.name for one in ALL if one.exists(values) and one.read(values) is None]
    assert unknown == []


async def test_nothing_is_left_that_is_not_understood(live: Charger) -> None:
    raw = await live.read_everything()
    print(f"  not on this charger: {lacking(raw)}")
    assert not_understood(raw) == {}

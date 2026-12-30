"""Shared test setup: a simulated charger and a client of it, and the live tests' settings -
`live_or_skip` skips those, and the `live` marker excludes them via `pytest -m "not live"`."""
import importlib
import os
from collections.abc import AsyncIterator

import aiohttp
import pytest

from goe_connect import GoeClient, LiveClient
from goe_connect.testing import SimulatedCharger


def live_setting(name: str) -> str | None:
    """A live test's setting: environment first, then mysecrets.py (gitignored)."""
    if value := os.environ.get(name):
        return value
    try:
        mysecrets = importlib.import_module("mysecrets")
    except ImportError:
        return None
    found: object = getattr(mysecrets, name, None)
    return str(found) if found else None


def live_or_skip(what: str, **settings: str | None) -> list[pytest.MarkDecorator]:
    """Marks for a module of live tests: the `live` marker, plus a skip naming what is missing."""
    missing = [name for name, value in settings.items() if not value]
    return [
        pytest.mark.live,
        pytest.mark.skipif(
            bool(missing),
            reason=f"No {what} configured. Set {', '.join(missing)} as environment "
                   f"variables or in a gitignored mysecrets file.",
        ),
    ]


@pytest.fixture
async def charger() -> AsyncIterator[SimulatedCharger]:
    """A started simulated charger, waiting for its cheapest hour."""
    async with SimulatedCharger() as simulated:
        yield simulated


@pytest.fixture
async def session() -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession() as opened:
        yield opened


@pytest.fixture
def client(session: aiohttp.ClientSession, charger: SimulatedCharger) -> GoeClient:
    return GoeClient(session, charger.host, timeout=2.0)


@pytest.fixture
async def follower(
    session: aiohttp.ClientSession, charger: SimulatedCharger
) -> AsyncIterator[LiveClient]:
    """A client of the simulated charger's websocket, not yet started; stopped afterwards."""
    following = LiveClient(session, charger.host, timeout=2.0)
    yield following
    await following.stop()

"""Reading a charger over HTTP."""
import asyncio

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from goe_connect import CannotConnectError, Charger, ChargingStatus, GoeClient, ResponseError
from goe_connect._state import KEYS
from goe_connect.testing import SimulatedCharger


async def test_every_value_is_read_when_none_is_named(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    assert await client.read() == charger.values
    assert charger.asked == [None]


async def test_only_the_named_values_are_asked_for(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    assert await client.read(["car", "wh"]) == {"car": 4, "wh": charger.values["wh"]}
    assert charger.asked == [("car", "wh")]


@pytest.mark.parametrize("host", ["192.0.2.5", " http://192.0.2.5/ ", "http://192.0.2.5"])
async def test_the_address_is_taken_as_it_is_written(
    session: aiohttp.ClientSession, host: str
) -> None:
    client = GoeClient(session, host)
    assert client.host == Charger(client).host == "192.0.2.5"


async def test_a_charger_off_the_network_cannot_be_reached(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    await charger.stop()
    with pytest.raises(CannotConnectError):
        await client.read()


async def test_a_charger_that_does_not_answer_in_time_cannot_be_reached(
    session: aiohttp.ClientSession,
) -> None:
    release = asyncio.Event()

    async def never(_: web.Request) -> web.Response:
        await release.wait()
        return web.Response()

    app = web.Application()
    app.router.add_get("/api/status", never)
    async with TestServer(app) as server:
        with pytest.raises(CannotConnectError, match="within 0.05 s"):
            await GoeClient(session, server.make_url("").authority, timeout=0.05).read()
        release.set()


@pytest.mark.parametrize("answer", [
    (404, "Not found"), (200, "<html></html>"), (200, "[]"), (403, "{}"), (200, "{}"),
    (400, "Bad Request"), (400, "{}"), (500, '{"error": 1}'),
])
async def test_an_answer_without_values_is_told_apart(
    client: GoeClient, charger: SimulatedCharger, answer: tuple[int, str]
) -> None:
    charger.answer = answer
    with pytest.raises(ResponseError, match=str(answer[0])):
        await client.read()


async def test_a_charger_that_lacks_a_value_is_read_all_the_same(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    """It answers 400 with all the other values: a CORE has no button, and a PRO no cable."""
    del charger.values["cbl"]
    charger.refuses_unknown = True
    reading = await Charger(client).update()
    assert reading.state.cable_current is None
    assert reading.status is ChargingStatus.WAITING_FOR_CHEAPER_POWER


async def test_a_controller_is_no_charger(client: GoeClient, charger: SimulatedCharger) -> None:
    del charger.values["car"]
    with pytest.raises(ResponseError, match="not a charger"):
        await Charger(client).update()


async def test_an_update_reads_what_the_state_is_made_of(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    reading = await Charger(client).update()
    assert charger.asked == [KEYS]
    assert reading.state.serial == "123456"
    assert reading.status is ChargingStatus.WAITING_FOR_CHEAPER_POWER
    assert reading.car_connected


async def test_a_device_without_a_serial_number_is_no_charger(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    del charger.values["sse"]
    with pytest.raises(ResponseError, match="serial"):
        await Charger(client).update()


async def test_nothing_old_is_given_after_a_lost_connection(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    """An old meter reading shown as new makes Home Assistant count the whole meter again."""
    followed = Charger(client)
    assert (await followed.update()).state.total_energy == 3041040
    charger.answer = (503, "")
    with pytest.raises(ResponseError):
        await followed.update()
    charger.answer = None
    del charger.values["eto"]
    assert (await followed.update()).state.total_energy is None


async def test_everything_is_read_for_a_file_or_a_mapping(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    assert await Charger(client).read_everything() == charger.values

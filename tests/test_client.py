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


async def test_an_answer_that_is_not_text_is_no_values(session: aiohttp.ClientSession) -> None:
    async def bytes_only(_: web.Request) -> web.Response:
        return web.Response(body=b'{"car": "\xff\xfe"}', content_type="application/json",
                            charset="utf-8")

    app = web.Application()
    app.router.add_get("/api/status", bytes_only)
    async with TestServer(app) as server:
        with pytest.raises(ResponseError, match="not text"):
            await GoeClient(session, server.make_url("").authority).read()


@pytest.mark.parametrize("text", ["[" * 100_000, '{"a": ' + "9" * 5000 + "}"])
async def test_an_answer_that_cannot_be_taken_in_is_no_values(
    client: GoeClient, charger: SimulatedCharger, text: str
) -> None:
    charger.answer = (200, text)
    with pytest.raises(ResponseError):
        await client.read()


async def test_numbers_that_are_none_are_not_given(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    charger.answer = (200, '{"a": NaN, "b": Infinity, "c": 1e999, "d": 1.5}')
    assert await client.read() == {"a": None, "b": None, "c": None, "d": 1.5}


@pytest.mark.parametrize("host", ["exa..mple", "a b", "[", "192.0.2.1:99999"])
async def test_an_address_that_is_none_cannot_be_reached(
    session: aiohttp.ClientSession, host: str
) -> None:
    with pytest.raises(CannotConnectError):
        await GoeClient(session, host, timeout=1).read()


async def test_the_plan_counts_only_with_a_car_that_is_not_done(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    followed = Charger(client)
    assert (await followed.update()).plan is not None
    charger.values["wh"] = 8084
    assert (await followed.update()).plan is None
    charger.values |= {"wh": 0, "car": 1}
    reading = await followed.update()
    assert reading.state.plan is not None and reading.plan is None


async def test_the_plan_stays_while_the_charger_pretends_to_unplug(
    client: GoeClient, charger: SimulatedCharger
) -> None:
    followed = Charger(client)
    await followed.update()
    charger.values |= {"car": 1, "modelStatus": 22}
    assert (await followed.update()).plan is not None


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
    assert charger.asked[0] == KEYS
    assert not {key for keys in charger.asked[1:] for key in keys or ()} & set(KEYS)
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

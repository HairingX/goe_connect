"""The charger's clock: setting it from its time server, and how far it is off."""
from datetime import UTC, datetime, timedelta

import pytest

from goe_connect import DETAILS, CannotConnectError, Charger, GoeClient, NotPossibleError, NotTakenError
from goe_connect import _charger as module
from goe_connect.testing import SimulatedCharger

DETAIL = {one.name: one for one in DETAILS}


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "LOOK_AGAIN", 0.001)
    monkeypatch.setattr(module, "LOOK_FOR_SYNC", 0.001)
    monkeypatch.setattr(module, "TAKES", 0.05)
    monkeypatch.setattr(module, "SYNCHRONISES", 0.05)


async def test_the_time_server_is_turned_off_and_on_to_set_the_clock(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values["tse"] = True
    assert await Charger(client).sync_clock() is True
    assert charger.was_set == [("tse", False), ("tse", True)]
    assert charger.values["tse"] is True


async def test_a_charger_without_internet_time_is_left_without_it(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values["tse"] = False
    assert await Charger(client).sync_clock() is True
    assert charger.values["tse"] is False


async def test_it_is_told_when_the_charger_was_not_seen_to_set_its_clock(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values["tse"], charger.synchronises = True, False
    assert await Charger(client).sync_clock() is False
    assert charger.values["tse"] is True


async def test_the_time_server_is_turned_on_again_when_it_was_not_seen_to_be_off(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values["tse"], charger.ignores = True, {"tse"}
    with pytest.raises(NotTakenError):
        await Charger(client).sync_clock()
    assert charger.was_set == [("tse", False), ("tse", True)]


async def test_a_charger_without_a_time_server_is_not_told_anything(
        client: GoeClient, charger: SimulatedCharger) -> None:
    del charger.values["tse"]
    with pytest.raises(NotPossibleError):
        await Charger(client).sync_clock()
    assert charger.was_set == []


@pytest.mark.parametrize("seconds", [-90.0, 0.0, 12.5])
async def test_how_far_the_clock_is_ahead(
        client: GoeClient, charger: SimulatedCharger, seconds: float) -> None:
    there = datetime.now(UTC) + timedelta(seconds=seconds)
    charger.values["utc"] = there.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
    ahead = await Charger(client).clock_ahead()
    assert ahead is not None
    assert ahead == pytest.approx(seconds, abs=1)


@pytest.mark.parametrize("told", [None, 5, "", "half past nine"])
async def test_what_is_no_time_is_no_clock(
        client: GoeClient, charger: SimulatedCharger, told: object) -> None:
    charger.values["utc"] = told
    assert await Charger(client).clock_ahead() is None


async def test_a_charger_that_does_not_answer_says_nothing_of_its_clock(
        client: GoeClient, charger: SimulatedCharger) -> None:
    await charger.stop()
    with pytest.raises(CannotConnectError):
        await Charger(client).clock_ahead()


def test_the_charger_s_clock_is_shown_to_the_minute() -> None:
    clock = DETAIL["local_time"]
    assert clock.read({"loc": "2026-12-31T11:38:47.296 +01:00"}) == "2026-12-31 11:38"
    assert clock.read({"loc": "now"}) is None
    assert clock.read({"loc": 5}) is None


def test_the_country_and_how_unevenly_the_phases_may_be_loaded() -> None:
    raw = {"cy": "somewhere", "ule": True, "ula": 6, "ulu": True}
    assert DETAIL["country"].read(raw) == "somewhere"
    assert DETAIL["unbalanced_load_limited"].read(raw) is True
    assert DETAIL["unbalanced_load_limit"].read(raw) == 6
    assert DETAIL["unbalanced_load_limit_power"].read(raw) is None
    other = raw | {"ula": 4.6, "ulu": False}
    assert DETAIL["unbalanced_load_limit"].read(other) is None
    assert DETAIL["unbalanced_load_limit_power"].read(other) == 4.6

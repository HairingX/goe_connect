"""Choosing the car."""
from collections import Counter
from dataclasses import replace

import pytest

from goe_connect import (
    CARS,
    Car,
    Charger,
    GoeClient,
    NotPossibleError,
    NotTakenError,
    car,
    redact,
    secrets,
)
from goe_connect import _charger as module
from goe_connect.testing import SimulatedCharger

CAR = {one.name: one for one in CARS}


def test_each_car_is_there_once() -> None:
    assert max(Counter(one.name for one in CARS).values()) == 1
    assert max(Counter(one.own.casefold() for one in CARS).values()) == 1


@pytest.mark.parametrize(("own", "name"), [
    ("SkodaEnyaq", "skoda_enyaq"), ("skodaenyaq", "skoda_enyaq"), ("default", "standard"),
    ("", "standard")])
def test_the_car_is_known_by_the_chargers_name(own: str, name: str) -> None:
    assert car({"ct": own}) == CAR[name]


@pytest.mark.parametrize("raw", [{}, {"ct": None}, {"ct": "a new car"}, {"ct": 5}])
def test_a_car_that_is_not_in_the_list(raw: dict[str, object]) -> None:
    assert car(raw) is None


async def test_what_the_car_needs_is_set_with_it(
        client: GoeClient, charger: SimulatedCharger) -> None:
    """As a V5 was found to have it, with this car chosen in go-e's app."""
    await Charger(client).set_car(CAR["skoda_enyaq"])
    assert dict(charger.was_set) == {
        "ct": "SkodaEnyaq", "mca": 6, "acp": True, "su": True, "mcpd": 120_000}
    await Charger(client).set_car(CAR["vw_id_before_3_2"])
    assert {key: charger.values[key] for key in ("acp", "su", "mcpd")} == {
        "acp": False, "su": False, "mcpd": 0}
    await Charger(client).set_car(CAR["renault_zoe"])
    assert charger.values["mca"] == 10


async def test_the_phases_are_left_alone_but_for_a_car_that_has_one(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client)
    charger.values["psm"] = 2
    await one.set_car(CAR["kia_soul"])
    assert charger.values["psm"] == 2
    await one.set_car(CAR["dacia_spring"])
    assert charger.values["psm"] == 1
    await one.set_car(CAR["dacia_spring"])
    assert charger.values["psm"] == 1
    await one.set_car(CAR["skoda_enyaq"])
    assert charger.values["psm"] == 0


async def test_a_car_that_is_only_half_taken_is_an_error(
        client: GoeClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "TAKES", 0.0)
    charger.values["mcpd"] = 0
    charger.ignores.add("mcpd")
    with pytest.raises(NotTakenError, match="car"):
        await Charger(client).set_car(CAR["skoda_enyaq"])


async def test_a_charger_that_does_not_know_cars(
        client: GoeClient, charger: SimulatedCharger) -> None:
    del charger.values["ct"]
    with pytest.raises(NotPossibleError):
        await Charger(client).set_car(CAR["skoda_enyaq"])
    assert charger.was_set == []


async def test_the_car_shows_in_the_next_reading(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client, clock=lambda: 0.0)
    await one.update()
    await one.set_car(CAR["ford_explorer"])
    assert car((await one.update()).values) == CAR["ford_explorer"]


@pytest.mark.parametrize("other", [
    Car(name="mine", own="Enyaq 2027"), replace(CAR["skoda_enyaq"], own="Enyaq 2027"),
    replace(CAR["skoda_enyaq"], pause=60)])
async def test_only_a_car_of_the_list_is_given_to_the_charger(
        client: GoeClient, charger: SimulatedCharger, other: Car) -> None:
    """go-e's app stops working on a charger whose car has a name the app does not know."""
    with pytest.raises(NotPossibleError) as raised:
        await Charger(client).set_car(other)
    assert raised.value.reason == "no_choice"
    assert charger.was_set == []


async def test_a_car_is_not_given_a_lowest_current_above_what_the_charger_may_give(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values |= {"var": 11, "ama": 8}
    with pytest.raises(NotPossibleError) as raised:
        await Charger(client).set_car(CAR["renault_zoe"])
    assert raised.value.limits == {"low": 6, "high": 8}
    assert charger.was_set == []


def test_a_name_that_is_not_in_the_list_is_not_shared() -> None:
    raw: dict[str, object] = {"ct": "Inas Zoe", "fna": "Charger", "cle": "error for Inas Zoe"}
    assert redact(raw)["ct"] == "**REDACTED**"
    assert "Inas Zoe" in secrets(raw)
    assert redact({"ct": "SkodaEnyaq"})["ct"] == "SkodaEnyaq"
    assert redact({"ct": ""})["ct"] == ""

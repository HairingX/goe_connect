"""Choosing the car."""
from collections import Counter

import pytest

from goe_connect import (
    CARS,
    Charger,
    GoeClient,
    NotPossibleError,
    NotTakenError,
    car,
    fits,
    own_car,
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


def test_an_owner_describes_a_car_of_their_own() -> None:
    mine = own_car("  Enyaq 2027 ", lowest_current=8, pause=60, woken=True)
    assert (mine.name, mine.own, mine.lowest_current, mine.pause, mine.woken) == (
        "Enyaq 2027", "default", 8, 60, True)


def test_a_car_fits_a_charger_that_has_all_of_it() -> None:
    mine = own_car("Enyaq 2027", lowest_current=8, pause=60, woken=True)
    raw: dict[str, object] = {"ct": "default", "mca": 8, "acp": True, "su": True, "mcpd": 60_000, "psm": 2}
    assert fits(mine, raw)
    assert not fits(CAR["standard"], raw)
    assert not fits(mine, raw | {"mcpd": 0})
    assert not fits(mine, raw | {"ct": "SkodaEnyaq"})
    one = own_car("One phase", one_phase=True)
    assert fits(one, {"ct": "default", "mca": 6, "acp": True, "su": False, "mcpd": 0, "psm": 1})
    assert not fits(one, {"ct": "default", "mca": 6, "acp": True, "su": False, "mcpd": 0, "psm": 2})


@pytest.mark.parametrize(("name", "numbers", "field", "reason"), [
    ("", {}, "name", "wrong_form"), ("a\nb", {}, "name", "wrong_form"),
    ("n" * 65, {}, "name", "too_long"), ("skodaenyaq", {}, "name", "name_taken"),
    ("Standard", {}, "name", "name_taken"), ("x", {"lowest_current": 5}, "lowest_current", "out_of_range"),
    ("x", {"lowest_current": 33}, "lowest_current", "out_of_range"),
    ("x", {"pause": -1}, "pause", "out_of_range"), ("x", {"pause": 3601}, "pause", "out_of_range")])
def test_a_car_that_cannot_be(name: str, numbers: dict[str, int], field: str, reason: str) -> None:
    with pytest.raises(NotPossibleError, match=f"^{field}: ") as raised:
        own_car(name, lowest_current=numbers.get("lowest_current", 6), pause=numbers.get("pause", 0))
    assert raised.value.reason == reason


async def test_a_car_of_ones_own_is_the_standard_car_to_the_charger(
        client: GoeClient, charger: SimulatedCharger) -> None:
    """go-e's app stops working on a charger whose car has a name the app does not know."""
    mine = own_car("Enyaq 2027", pause=60, woken=True)
    await Charger(client).set_car(mine)
    assert dict(charger.was_set) == {
        "ct": "default", "mca": 6, "acp": True, "su": True, "mcpd": 60_000}
    assert car(charger.values) == CAR["standard"]
    assert fits(mine, charger.values)


async def test_a_car_is_not_given_a_lowest_current_above_what_the_charger_may_give(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values |= {"var": 11, "ama": 8}
    with pytest.raises(NotPossibleError) as raised:
        await Charger(client).set_car(CAR["renault_zoe"])
    assert raised.value.limits == {"low": 6, "high": 8}
    assert charger.was_set == []


async def test_the_phases_are_set_free_after_a_one_phase_car_of_ones_own(
        client: GoeClient, charger: SimulatedCharger) -> None:
    mine = own_car("My one-phase car", one_phase=True)
    one = Charger(client)
    charger.values["psm"] = 2
    await one.set_car(mine)
    assert charger.values["psm"] == 1
    await one.set_car(CAR["skoda_enyaq"], mine)
    assert charger.values["psm"] == 0


@pytest.mark.parametrize(("elsewhere", "freed"), [
    ({"mcpd": 30_000}, True), ({"ct": "kiaSoul", "su": True}, False), ({"psm": 2}, False)])
async def test_a_car_of_ones_own_from_before_is_only_believed_while_the_charger_can_have_it(
        client: GoeClient, charger: SimulatedCharger, elsewhere: dict[str, object], freed: bool) -> None:
    """Another car or other phases may have been chosen elsewhere since; another pause is still it."""
    mine = own_car("My one-phase car", one_phase=True)
    one = Charger(client)
    await one.set_car(mine)
    charger.values |= elsewhere
    charger.was_set.clear()
    await one.set_car(CAR["skoda_enyaq"], mine)
    assert ("psm" in dict(charger.was_set)) is freed
    assert charger.values["psm"] == (0 if freed else elsewhere.get("psm", 1))


def test_a_name_an_owner_gave_a_car_is_not_shared() -> None:
    raw: dict[str, object] = {"ct": "Inas Zoe", "fna": "Charger", "cle": "error for Inas Zoe"}
    assert redact(raw)["ct"] == "**REDACTED**"
    assert "Inas Zoe" in secrets(raw)
    assert redact({"ct": "SkodaEnyaq"})["ct"] == "SkodaEnyaq"
    assert redact({"ct": ""})["ct"] == ""

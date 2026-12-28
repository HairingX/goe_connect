"""The scheduler of firmware 60."""
from dataclasses import replace
from datetime import time
from typing import Any

import pytest

from goe_connect import Charger, GoeClient, NotPossibleError, Rule, rules
from goe_connect.testing import SimulatedCharger

NIGHT = Rule(enabled=True, days=frozenset({"monday", "sunday"}), begin=time(22), end=time(5, 30),
             control="allow")
RAW: dict[str, object] = {
    "enabled": True, "weekdays": 3, "begin": [22, 0, 0], "end": [5, 30, 0], "control": 1}
DAY = Rule(enabled=False, days=frozenset({"saturday"}), begin=time(8), end=time(9), control="block")


def test_a_rule_is_written_and_read_the_same() -> None:
    assert NIGHT.write() == RAW
    assert rules({"sch_rules": [RAW, DAY.write()]}) == (NIGHT, DAY)
    assert rules({"sch_rules": []}) == ()


def test_a_charger_without_the_scheduler() -> None:
    assert rules({}) is None and rules({"sch_rules": None}) is None


@pytest.mark.parametrize("wrong", [
    5, {}, RAW | {"begin": [22, 0]}, RAW | {"begin": [25, 0, 0]}, RAW | {"end": "5:30"},
    RAW | {"control": 9}, RAW | {"weekdays": None}, RAW | {"begin": [22, "0", 0]}])
def test_a_rule_in_another_form_is_not_known(wrong: object) -> None:
    assert rules({"sch_rules": [RAW, wrong]}) == (NIGHT, None)


@pytest.mark.parametrize("wrong", [
    {"days": frozenset[str]()}, {"days": frozenset({"someday"})}, {"control": "off"},
    {"control": "party"}])
def test_a_rule_that_cannot_be_is_refused(wrong: dict[str, Any]) -> None:
    with pytest.raises(NotPossibleError):
        replace(NIGHT, **wrong).write()


async def test_rules_are_added_changed_and_taken_away(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client, clock=lambda: 0.0)
    charger.values["sch_rules"] = []
    await one.update()
    await one.set_rule(1, DAY)
    await one.set_rule(2, NIGHT)
    assert rules((await one.update()).values) == (DAY, NIGHT)
    await one.set_rule(1, NIGHT)
    assert rules(charger.values) == (NIGHT, NIGHT)
    await one.set_rule(1, None)
    assert rules((await one.update()).values) == (NIGHT,)
    assert await one.read_rules() == (NIGHT,)


@pytest.mark.parametrize(("number", "rule"), [(0, NIGHT), (3, NIGHT), (2, None)])
async def test_a_rule_there_is_no_place_for(
        client: GoeClient, charger: SimulatedCharger, number: int, rule: Rule | None) -> None:
    charger.values["sch_rules"] = [RAW]
    with pytest.raises(NotPossibleError) as raised:
        await Charger(client).set_rule(number, rule)
    assert raised.value.reason == "out_of_range"
    assert charger.was_set == []


async def test_a_third_rule_does_not_fit(client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values["sch_rules"] = [RAW, RAW]
    with pytest.raises(NotPossibleError) as raised:
        await Charger(client).set_rule(3, NIGHT)
    assert raised.value.reason == "too_long"


async def test_an_older_charger_has_no_rules(client: GoeClient) -> None:
    with pytest.raises(NotPossibleError) as raised:
        await Charger(client).set_rule(1, NIGHT)
    assert raised.value.reason == "not_there"

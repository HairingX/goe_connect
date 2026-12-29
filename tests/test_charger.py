"""Setting a charger, and reading what is set, on the simulated charger."""
import asyncio
import json
from collections.abc import Iterable, Mapping
from datetime import time

import aiohttp
import pytest

from goe_connect import (
    ACTIONS,
    CHOICES,
    DETAILS,
    NUMBERS,
    PRIVATE_TEXTS,
    SWITCHES,
    TEXTS,
    TIMES,
    Charger,
    GoeClient,
    NotPossibleError,
    NotTakenError,
    RefusedError,
    ResponseError,
    Setting,
)
from goe_connect import _charger as module
from goe_connect._client import LONGEST_QUERY
from goe_connect._settings import ALL
from goe_connect._state import KEYS
from goe_connect.testing import SimulatedCharger

ACTION = {one.name: one for one in ACTIONS}
NUMBER = {one.name: one for one in NUMBERS}
CURRENT = NUMBER["charging_current"]
ZERO_FEED_IN = next(one for one in SWITCHES if one.name == "zero_feed_in")


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "LOOK_AGAIN", 0.001)
    monkeypatch.setattr(module, "TAKES", 0.05)
    monkeypatch.setattr(module, "LOOK_AFTER_START", 0.001)
    monkeypatch.setattr(module, "INSTALLS", 0.05)
    monkeypatch.setattr(module, "RESTARTS", 0.05)


async def test_what_is_set_is_what_the_charger_then_has(
        client: GoeClient, charger: SimulatedCharger) -> None:
    await Charger(client).set(CURRENT, 10)
    assert charger.was_set == [("amp", 10)]
    assert charger.values["amp"] == 10


@pytest.mark.parametrize("setting", ALL, ids=lambda one: one.name)
async def test_everything_can_be_set_to_what_it_is(
        client: GoeClient, charger: SimulatedCharger, setting: Setting[object]) -> None:
    before = charger.values.get(setting.key)
    value = setting.read(charger.values)
    if value is None:
        pytest.skip("not on this charger")
    await Charger(client).set(setting, value)
    assert [key for key, _ in charger.was_set] == [setting.key]
    assert setting.read(charger.values) == value
    assert type(charger.values[setting.key]) is type(before) or not isinstance(before, (dict, list))


async def test_a_value_the_charger_cannot_have_is_not_sent(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values |= {"var": 11, "ama": 32}
    with pytest.raises(ValueError, match="from 6 to 16"):
        await Charger(client).set(CURRENT, 20)
    assert charger.was_set == []


async def test_a_refusal_is_told_with_the_chargers_words(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.refuses["amp"] = "value out of range"
    with pytest.raises(RefusedError, match="amp: value out of range"):
        await Charger(client).set(CURRENT, 10)


async def test_a_yes_that_changes_nothing_is_an_error(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values["amp"] = 16
    charger.ignores.add("amp")
    with pytest.raises(NotTakenError, match="charging_current"):
        await Charger(client).set(CURRENT, 10)
    assert len(charger.asked) > 2


async def test_a_charger_that_is_slow_to_take_it_is_waited_for(
        client: GoeClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "TAKES", 2.0)
    charger.values["amp"] = 16
    charger.ignores.add("amp")
    setting = asyncio.create_task(Charger(client).set(CURRENT, 10))
    while not charger.was_set or len(charger.asked) < 3:
        await asyncio.sleep(0.001)
    assert not setting.done()
    charger.values["amp"] = 10
    await setting


async def test_two_parts_of_one_value_set_at_once_are_both_kept(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client)
    begin, end = (next(t for t in TIMES if t.name == f"schedule_sunday_1_{edge}") for edge in ("begin", "end"))
    await asyncio.gather(one.set(begin, time(1)), one.set(end, time(4, 30)),
                         one.set(CHOICES[-1], "allow"))
    assert begin.read(charger.values) == time(1)
    assert end.read(charger.values) == time(4, 30)
    assert CHOICES[-1].read(charger.values) == "allow"


async def test_an_action_is_run_once(client: GoeClient, charger: SimulatedCharger) -> None:
    await Charger(client).run(ACTION["activate"])
    assert charger.was_set == [("trx", 0)]


async def test_a_restart_is_over_when_the_charger_has_started_again(
        client: GoeClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "RESTARTS", 5.0)
    restarting = asyncio.create_task(Charger(client).run(ACTION["restart"]))
    while not charger.was_set:
        await asyncio.sleep(0.001)
    assert charger.was_set == [("rst", True)]
    asked = len(charger.asked)
    while len(charger.asked) < asked + 3:
        await asyncio.sleep(0.001)
    assert not restarting.done()
    charger.values["rbt"] = 4000
    await restarting


async def test_a_charger_that_does_not_restart_is_an_error(client: GoeClient) -> None:
    with pytest.raises(NotTakenError, match="restart"):
        await Charger(client).run(ACTION["restart"])


async def test_an_action_can_be_refused(client: GoeClient, charger: SimulatedCharger) -> None:
    charger.refuses["mcpea"] = "no"
    with pytest.raises(RefusedError, match="mcpea: no"):
        await Charger(client).run(ACTION["end_pause"])


async def test_the_house_power_is_sent_with_what_is_known(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client)
    await one.send_power(grid=-1500)
    await one.send_power(grid=0, solar=3000, battery=-200)
    assert charger.was_set == [
        ("ids", {"pGrid": -1500.0}), ("ids", {"pGrid": 0.0, "pPv": 3000.0, "pAkku": -200.0})]


async def test_the_settings_are_read_seldom_and_the_state_each_time(
        client: GoeClient, charger: SimulatedCharger) -> None:
    now = 100.0
    one = Charger(client, clock=lambda: now)
    first = await one.update()
    asked = len(charger.asked)
    assert asked > 1 and charger.asked[0] == tuple(KEYS)
    assert all(keys is not None and len(",".join(keys)) <= LONGEST_QUERY for keys in charger.asked)
    assert ZERO_FEED_IN.read(first.values) is False
    charger.values |= {"fzf": True, "amp": 9}
    now = 129.0
    second = await one.update()
    assert len(charger.asked) == asked + 1
    assert (ZERO_FEED_IN.read(second.values), CURRENT.read(second.values)) == (False, 9)
    now = 130.0
    assert ZERO_FEED_IN.read((await one.update()).values) is True


async def test_what_was_set_shows_in_the_next_reading(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client, clock=lambda: 0.0)
    await one.update()
    await one.set(ZERO_FEED_IN, True)
    assert ZERO_FEED_IN.read((await one.update()).values) is True
    charger.values["fzf"] = False
    await one.run(ACTION["end_pause"])
    assert ZERO_FEED_IN.read((await one.update()).values) is False


async def test_letters_that_take_more_room_in_an_address_are_counted_so(
        client: GoeClient, charger: SimulatedCharger) -> None:
    with pytest.raises(NotPossibleError, match="too long"):
        await client.write({"fna": "æ" * 60})
    assert charger.was_set == []


async def test_a_value_that_is_left_out_of_the_answer_was_not_set(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.answer = (200, "{}")
    with pytest.raises(RefusedError, match="amp: HTTP 200, no answer"):
        await client.write({"amp": 10})


async def test_every_value_has_to_be_taken(client: GoeClient, charger: SimulatedCharger) -> None:
    charger.refuses["b"] = "unknown"
    with pytest.raises(RefusedError, match=r"^b: unknown$"):
        await client.write({"a": 1, "b": 2})


async def test_a_key_is_asked_for_once(client: GoeClient, charger: SimulatedCharger) -> None:
    await client.read(("amp", "alw", "amp"))
    assert charger.asked == [("amp", "alw")]


async def test_the_simulated_charger_refuses_a_long_question(
        client: GoeClient, charger: SimulatedCharger) -> None:
    with pytest.raises(ResponseError, match="HTTP 414"):
        await client.read(("x" * 500,))


async def test_the_longest_schedule_has_room(client: GoeClient, charger: SimulatedCharger) -> None:
    moment = {"hour": 23, "minute": 59, "second": 0}
    charger.values["sch_week"] = {"control": 1, "ranges": [{"begin": moment, "end": moment}] * 2}
    begin = next(one for one in TIMES if one.name == "schedule_weekdays_1_begin")
    await Charger(client).set(begin, time(22, 58))
    assert begin.read(charger.values) == time(22, 58)
    sent = len(charger.was_set)
    with pytest.raises(NotPossibleError, match="sch_week: too long"):
        await client.write({"sch_week": {"control": 1, "ranges": [
            {"begin": moment, "end": moment}] * 2}})
    assert len(charger.was_set) == sent


async def test_the_simulated_charger_has_no_room_for_a_long_value(
        session: aiohttp.ClientSession, charger: SimulatedCharger) -> None:
    async with session.get(f"http://{charger.host}/api/set?fna=%22{'x' * 260}%22&amp=10") as answer:
        assert answer.status == 500
        said = await answer.json()
    assert "ESP_ERR_HTTPD_RESULT_TRUNC" in said["fna"] and said["amp"] is True


async def test_the_simulated_charger_refuses_a_long_address(
        session: aiohttp.ClientSession, charger: SimulatedCharger) -> None:
    async with session.get(f"http://{charger.host}/api/set?fna=%22{'x' * 500}%22") as answer:
        assert answer.status == 414


@pytest.mark.parametrize("text", ["my charger", "#00FF00", "mqtt://me:a%40b@192.0.2.1:1883/x", 'a "b" & c=d + 100 %', "Blåbærgrød"])
async def test_a_text_arrives_as_it_was_written(
        client: GoeClient, charger: SimulatedCharger, text: str) -> None:
    await client.write({"fna": text, "amp": 10})
    assert charger.was_set == [("fna", text), ("amp", 10)]


async def test_a_mode_that_changes_something_else_too_is_shown(
        client: GoeClient, charger: SimulatedCharger) -> None:
    """A charger clears `frc` when `lmo` is set to 3."""
    one = Charger(client, clock=lambda: 0.0)
    charger.values |= {"frc": 1, "lmo": 5}
    await one.set(CHOICES[0], "default")
    charger.values["frc"] = 0
    assert CHOICES[1].read((await one.update()).values) == "neutral"


async def test_the_name_of_a_card_leaves_the_other_cards(
        client: GoeClient, charger: SimulatedCharger) -> None:
    before = json.dumps(charger.values["cards"])
    name = next(one for one in TEXTS if one.name == "card_10_name")
    await Charger(client).set(name, "Neighbour with an electric car")
    assert json.dumps(charger.values["cards"]) == before.replace(
        "Card 10", "Neighbour with an electric car")


async def test_a_card_is_learned_deleted_and_counted_from_0_again(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client)
    for what in ("learn", "delete", "reset_energy"):
        await one.run(ACTION[f"card_1_{what}"])
    assert charger.was_set == [("lrn", 0), ("del", 0), ("cards", [{"energy": 0}])]


async def test_a_password_is_never_told_in_an_error(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.ignores.add("mcu")
    server = PRIVATE_TEXTS[0]
    with pytest.raises(NotTakenError) as raised:
        await Charger(client).set(server, "mqtt://me:hidden@192.0.2.1:1883")
    assert str(raised.value) == "mqtt_server"
    with pytest.raises(ValueError, match="wrong form") as wrong:
        await Charger(client).set(server, "me:hidden")
    assert "hidden" not in str(wrong.value)


async def test_a_firmware_is_installed_when_it_runs(
        client: GoeClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "INSTALLS", 5.0)
    installing = asyncio.create_task(Charger(client).install("60.6"))
    while not charger.was_set:
        await asyncio.sleep(0.001)
    assert charger.was_set == [("oct", "60.6 BETA")]
    charger.answer = (503, "")
    asked = len(charger.asked)
    while len(charger.asked) < asked + 3:
        await asyncio.sleep(0.001)
    assert not installing.done()
    charger.values["fwv"] = "060.6"
    charger.answer = None
    await installing


async def test_a_firmware_that_is_not_offered_is_not_asked_for(
        client: GoeClient, charger: SimulatedCharger) -> None:
    with pytest.raises(ValueError, match="firmware: not there"):
        await Charger(client).install("99.9")
    assert charger.was_set == []


async def test_a_firmware_that_never_runs_is_an_error(
        client: GoeClient, charger: SimulatedCharger) -> None:
    with pytest.raises(NotTakenError, match="firmware"):
        await Charger(client).install("60.6")


async def test_after_a_restart_no_moment_from_before_it_is_kept(
        client: GoeClient, charger: SimulatedCharger) -> None:
    pressed = next(one for one in DETAILS if one.name == "button_pressed")
    one = Charger(client, clock=lambda: 0.0)
    assert pressed.read((await one.update()).values) is not None
    charger.values |= {"rbt": 5000, "lbp": None}
    assert pressed.read((await one.update()).values) is None
    charger.values |= {"rbt": None}
    await one.update()


async def test_what_was_read_while_something_was_set_is_not_kept(
        client: GoeClient, charger: SimulatedCharger, monkeypatch: pytest.MonkeyPatch) -> None:
    one = Charger(client, clock=lambda: 0.0)
    read = client.read
    held, go_on = asyncio.Event(), asyncio.Event()

    async def slow(keys: Iterable[str] | None = None) -> Mapping[str, object]:
        """The answer to the seldom values is on its way while the switch is set."""
        found = await read(keys)
        if keys == module.MORE_KEYS and not held.is_set():
            held.set()
            await go_on.wait()
        return found

    monkeypatch.setattr(client, "read", slow)
    reading = asyncio.create_task(one.update())
    await held.wait()
    await one.set(ZERO_FEED_IN, True)
    go_on.set()
    await reading
    assert ZERO_FEED_IN.read((await one.update()).values) is True


async def test_setting_something_costs_the_charger_few_requests(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client, clock=lambda: 0.0)
    await one.update()
    asked = len(charger.asked)
    await one.set(ZERO_FEED_IN, True)
    assert ZERO_FEED_IN.read((await one.update()).values) is True
    assert charger.asked[asked:] == [("fzf",), KEYS]


async def test_what_the_charger_lacks_is_told_so(
        client: GoeClient, charger: SimulatedCharger) -> None:
    del charger.values["clp"]
    with pytest.raises(NotPossibleError) as raised:
        await Charger(client).set(NUMBER["button_current_1"], 10)
    assert raised.value.reason == "not_there"


async def test_what_was_not_taken_is_read_again(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client)
    await one.update()
    charger.ignores.add("fzf")
    with pytest.raises(NotTakenError):
        await one.set(ZERO_FEED_IN, True)
    charger.values["fzf"] = True
    assert ZERO_FEED_IN.read((await one.update()).values) is True


LOCAL_API = next(one for one in SWITCHES if one.name == "local_api")


async def test_the_local_api_is_off_when_the_charger_answers_no_more(
        client: GoeClient, charger: SimulatedCharger) -> None:
    await Charger(client).set(LOCAL_API, False)
    assert charger.was_set == [("hai", False)]
    with pytest.raises(ResponseError):
        await client.read()
    with pytest.raises(ResponseError):
        await Charger(client).set(LOCAL_API, True)


async def test_a_login_on_the_local_api_locks_us_out(
        client: GoeClient, charger: SimulatedCharger) -> None:
    login = next(one for one in SWITCHES if one.name == "local_api_login")
    charger.values["hsa"] = False
    setting = asyncio.create_task(Charger(client).set(login, True))
    while not charger.was_set:
        await asyncio.sleep(0.001)
    charger.answer = (401, "")
    await setting


async def test_a_local_api_that_stays_on_is_an_error(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.ignores.add("hai")
    with pytest.raises(NotTakenError, match="local_api"):
        await Charger(client).set(LOCAL_API, False)
    await Charger(client).set(LOCAL_API, True)


async def test_a_network_is_set_and_forgotten(
        client: GoeClient, charger: SimulatedCharger) -> None:
    one = Charger(client)
    assert await one.read_networks() == ("Example network", *[""] * 9)
    await one.set_network(3, "Garage", "my password")
    assert (await one.read_networks())[:3] == ("Example network", "", "Garage")
    await one.set_network(3, "")
    assert (await one.read_networks())[:3] == ("Example network", "", "")
    assert charger.was_set == [
        ("wifis", [{}, {}, {"ssid": "Garage", "key": "my password"}]), ("delw", 2)]


async def test_the_longest_network_fits_in_the_last_place(client: GoeClient) -> None:
    await Charger(client).set_network(10, "n" * 32, "p" * 63)


@pytest.mark.parametrize("place", [0, 11])
async def test_there_is_no_such_place_for_a_network(
        client: GoeClient, charger: SimulatedCharger, place: int) -> None:
    with pytest.raises(NotPossibleError):
        await Charger(client).set_network(place, "Garage")
    assert charger.was_set == []


async def test_a_network_that_is_not_kept_is_an_error_without_its_password(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.ignores.add("wifis")
    with pytest.raises(NotTakenError) as raised:
        await Charger(client).set_network(1, "Garage", "my password")
    assert str(raised.value) == "network"


async def test_networks_in_another_form_are_none(
        client: GoeClient, charger: SimulatedCharger) -> None:
    charger.values["wifis"] = [5, {"ssid": None}]
    assert await Charger(client).read_networks() == ("", "")
    charger.values["wifis"] = None
    assert await Charger(client).read_networks() == ()


async def test_a_card_is_given_its_number(client: GoeClient, charger: SimulatedCharger) -> None:
    await Charger(client).set_card_number(2, "04A1B2C3")
    assert charger.was_set == [("cards", [{}, {"rfid": "04A1B2C3"}])]
    del charger.values["cards"]
    charger.values["c1i"] = False
    await Charger(client).set_card_number(2, "04A1B2C3")
    assert charger.was_set[1:] == [("c1i", "04A1B2C3")]


@pytest.mark.parametrize(("card", "number"), [(11, "04A1B2C3"), (0, "04A1B2C3"), (1, "my card"), (1, "")])
async def test_a_card_number_that_cannot_be(
        client: GoeClient, charger: SimulatedCharger, card: int, number: str) -> None:
    with pytest.raises(NotPossibleError):
        await Charger(client).set_card_number(card, number)
    assert charger.was_set == []

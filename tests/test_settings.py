"""What can be set, what form the charger wants it in, and what is refused before it is sent."""
import json
from collections import Counter
from datetime import time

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
    ChoiceSetting,
    Detail,
    Kind,
    NotPossibleError,
    NumberSetting,
    Setting,
    SwitchSetting,
    TextSetting,
    TimeSetting,
    newest,
    offered,
)
from goe_connect._keys import NAMED, PRIVATE
from goe_connect._settings import ALL
from goe_connect.testing import example_values

NUMBER = {one.name: one for one in NUMBERS}
SWITCH = {one.name: one for one in SWITCHES}
CHOICE = {one.name: one for one in CHOICES}
TIME = {one.name: one for one in TIMES}
TEXT = {one.name: one for one in TEXTS}
DETAIL = {one.name: one for one in DETAILS}


def test_every_name_is_used_once() -> None:
    for table in ((*ALL, *PRIVATE_TEXTS, *ACTIONS), DETAILS):
        names = Counter(one.name for one in table)
        assert [name for name, times in names.items() if times > 1] == []


def test_go_e_names_every_value_that_is_used() -> None:
    # Others have seen these on a charger, or they are in go-e's oldest documentation.
    assert {one.key for one in (*ALL, *PRIVATE_TEXTS, *ACTIONS, *DETAILS)} - NAMED == {
        "cae", "hws", "wen", "wan", "wak", "cy", "ule", "ula"}


def test_what_most_owners_use() -> None:
    assert {one.name for one in ALL if one.everyday} == {
        "charging_current", "energy_to_charge", "energy_limit", "price_limit", "flexible_prices",
        "cheap_top_up", "mode", "force", "phases", "cable_lock", "ready_by"}


def test_what_is_for_the_electrician_says_so() -> None:
    assert {one.key for one in ALL if one.installer} == {
        "nmo", "gmtr", "rmaf", "rmav", "rmif", "rmiv", "rsre", "rsrr", "ufa", "ufe", "ufm", "ufs",
        "uve", "uvs", "uvt", "pgr", "pdi"}
    # The networks are set apart, and the last only shows a state.
    assert {one.key for one in (*ALL, *ACTIONS)}.isdisjoint({"wifis", "delw", "fsp"})


def test_the_ground_check_is_on_when_the_charger_calls_norway_mode_off() -> None:
    check = SWITCH["ground_check"]
    assert check.read({"nmo": False}) is True
    assert check.write(False, {}) is True


def test_what_is_private_is_not_among_what_is_shown() -> None:
    assert all(one.private for one in PRIVATE_TEXTS)
    # The charger's and the cards' names, and what a tariff says, are the owner's own to show.
    assert {one.key for one in ALL if one.key in PRIVATE} == {"fna", "cards", "ocpptt", "wan"}
    # Of these only how many, a channel, or an error's text without any user and password is given.
    assert {one.key for one in DETAILS if one.key in PRIVATE} == {
        "cards", "ccw", "scan", "ctrls", "mlr", "ocpple", "cle", "dsrc", "host"}


@pytest.mark.parametrize("setting", ALL, ids=lambda one: one.name)
def test_what_the_charger_has_is_understood_and_written_back_the_same(setting: Setting[object]) -> None:
    raw = example_values()
    if not setting.exists(raw):
        assert setting.read(raw) is None
        return
    value = setting.read(raw)
    assert value is not None
    written = {setting.key: setting.write(value, raw)}
    assert setting.read(written) == value
    # Some numbers have more digits than a charger keeps.
    exact = not isinstance(raw[setting.key], float)
    if exact and not setting.dated and not setting.sparse and setting.key != "loty":
        assert _plain(written[setting.key]) == _plain(raw[setting.key])


def _plain(value: object) -> str:
    """`value` in one form, without the seconds of a schedule."""
    return json.dumps(value, sort_keys=True).replace(', "second": 0', "").replace(".0", "")


@pytest.mark.parametrize(("name", "value", "sent"), [
    ("charging_current", 10, 10),
    ("energy_to_charge", 12.5, 12500),
    ("energy_limit", 0, None),
    ("energy_limit", 3, 3000),
    ("price_limit", -1.25, -1.25),
    ("min_charging_time", 5, 300_000),
    ("phase_switch_pause", 2, 2000),
    ("temporary_current", 0, None),
    ("activation_timeout", 120, 120_000),
    ("solar_start_power", -1350, -1350),
])
def test_a_number_is_sent_in_the_chargers_unit(name: str, value: float, sent: object) -> None:
    assert NUMBER[name].write(value, example_values()) == sent


def test_a_whole_number_is_sent_without_decimals() -> None:
    assert type(NUMBER["charging_current"].write(10.0, {})) is int


@pytest.mark.parametrize("value", [5, 33, float("nan"), float("inf")])
def test_a_number_outside_the_limits_is_refused(value: float) -> None:
    with pytest.raises(ValueError, match="charging_current"):
        NUMBER["charging_current"].write(value, {})


@pytest.mark.parametrize(("raw", "highest"), [
    ({}, 32), ({"var": 11}, 16), ({"var": 22}, 32), ({"var": 22, "ama": 20}, 20),
    ({"var": 11, "ama": 32}, 16), ({"var": 7, "ama": None}, 32), ({"ama": True}, 32)])
def test_the_charger_lowers_the_highest_current(raw: dict[str, object], highest: float) -> None:
    current = NUMBER["charging_current"]
    assert current.highest(raw) == highest
    assert current.write(highest, raw) == highest
    with pytest.raises(ValueError, match="charging_current"):
        current.write(highest + 1, raw)


def test_the_limit_can_be_raised_again_after_it_was_lowered() -> None:
    assert NUMBER["max_current"].write(32, {"var": 22, "ama": 10}) == 32


@pytest.mark.parametrize("value", [None, True, "16"])
def test_a_number_in_another_form_is_not_known(value: object) -> None:
    assert NUMBER["charging_current"].read({"amp": value}) is None


def test_a_limit_that_is_off_is_read_as_its_off_number() -> None:
    assert NUMBER["energy_limit"].read({"dwo": None}) == 0


def test_a_number_the_charger_keeps_with_fewer_digits_is_the_same() -> None:
    price = NUMBER["price_limit"]
    assert price.same(45.12, 45.119998931)
    assert not price.same(45.12, 45.13)
    assert not price.same(45.12, None)


def test_a_switch_is_read_and_sent() -> None:
    switch = SWITCH["flexible_prices"]
    assert (switch.read({"awe": True}), switch.read({"awe": 1})) == (True, None)
    assert (switch.write(True, {}), switch.write(False, {})) == (True, False)


def test_a_switch_that_is_the_other_way_round() -> None:
    switch = SwitchSetting(name="x", key="x", inverted=True)
    assert (switch.read({"x": True}), switch.read({"x": False})) == (False, True)
    assert (switch.write(True, {}), switch.write(False, {})) == (False, True)


def test_a_choice_is_read_and_sent() -> None:
    mode = CHOICE["mode"]
    assert [mode.read({"lmo": number}) for number in (3, 4, 5, 6, None, "3")] == [
        "default", "price", "ready_by", None, None, None]
    assert mode.write("price", {}) == 4
    with pytest.raises(ValueError, match="mode: no choice"):
        mode.write("party", {})


def test_the_load_balancing_type_is_a_number_to_read_and_true_or_false_to_set() -> None:
    kind = CHOICE["load_balancing_type"]
    assert [kind.read({"loty": number}) for number in (0, 1, True)] == ["static", "dynamic", "dynamic"]
    assert kind.write("static", {}) is False


def test_the_ready_by_time_is_seconds_since_midnight() -> None:
    ready = TIME["ready_by"]
    assert ready.read({"att": 21_600}) == time(6)
    assert ready.write(time(7, 30, 15), {}) == 27_015


@pytest.mark.parametrize("value", [None, True, "6", -1, 90_000, {"hour": 6}, {"hour": 25, "minute": 0,
                                                                            "second": 0}])
def test_a_time_in_another_form_is_not_known(value: object) -> None:
    assert TIME["ready_by"].read({"att": value}) is None


def test_the_end_of_the_day_is_a_time_of_day() -> None:
    assert TIME["ready_by"].read({"att": 86_400}) == time(23, 59, 59)


def test_one_part_of_a_schedule_leaves_the_rest() -> None:
    raw = example_values()
    before = repr(raw)
    changed = TIME["schedule_weekdays_2_end"].write(time(5, 45), raw)
    after = {"sch_week": changed}
    assert TIME["schedule_weekdays_2_end"].read(after) == time(5, 45)
    for name, one in TIME.items():
        if name.startswith("schedule_weekdays") and name != "schedule_weekdays_2_end":
            assert one.read(after) == one.read(raw)
    assert CHOICE["schedule_weekdays"].read(after) == CHOICE["schedule_weekdays"].read(raw)
    assert repr(raw) == before


def test_one_current_of_the_button_leaves_the_others() -> None:
    raw: dict[str, object] = {"clp": [6, 10, 12, 14, 16]}
    assert NUMBER["button_current_2"].write(11, raw) == [6, 11, 12, 14, 16]


def test_a_step_of_the_button_can_be_skipped() -> None:
    raw: dict[str, object] = {"clp": [6, 10, 12, 14, 16]}
    assert NUMBER["button_current_3"].write(0, raw) == [6, 10, 0, 14, 16]
    with pytest.raises(NotPossibleError):
        NUMBER["button_current_3"].write(5, raw)


@pytest.mark.parametrize("raw", [{}, {"clp": [6]}, {"clp": None}, {"clp": {"x": 1}}])
def test_a_part_the_charger_does_not_have(raw: dict[str, object]) -> None:
    setting = NUMBER["button_current_2"]
    assert not setting.exists(raw)
    assert setting.read(raw) is None
    with pytest.raises(ValueError, match="not there"):
        setting.write(10, raw)


def test_a_colour_has_one_form() -> None:
    colour = TEXT["colour_charging"]
    assert (colour.read({"cch": "#00FFFF"}), colour.read({"cch": 5})) == ("#00FFFF", None)
    assert colour.write("#a0B1c2", {}) == "#a0B1c2"
    for wrong in ("red", "#12345", "#1234567", "#12345\n"):
        with pytest.raises(ValueError, match="colour_charging"):
            colour.write(wrong, {})


def test_the_base_of_a_setting_has_no_form() -> None:
    bare = Setting[object](name="x", key="x")
    with pytest.raises(NotImplementedError):
        bare.read({"x": 1})
    with pytest.raises(NotImplementedError):
        bare.write(1, {})


def test_the_kinds_of_settings_are_told_apart() -> None:
    kinds = [type(one) for one in (NUMBERS[0], SWITCHES[0], CHOICES[0], TIMES[0], TEXTS[0])]
    assert kinds == [NumberSetting, SwitchSetting, ChoiceSetting, TimeSetting, TextSetting]


@pytest.mark.parametrize("detail", DETAILS, ids=lambda one: one.name)
def test_every_detail_is_read_or_not_given(detail: Detail) -> None:
    raw = example_values()
    value = detail.read(raw)
    if value is None:
        inner = raw.get(detail.key) if not detail.path else None
        # A moment of 0 is never.
        assert inner in (None, 0) or not detail.exists(raw)
    else:
        assert isinstance(value, {Kind.YES_NO: bool, Kind.CHOICE: str, Kind.TEXT: str,
                                   Kind.CLOCK: str}.get(
            detail.kind, float))


@pytest.mark.parametrize(("name", "raw", "value"), [
    ("cable_state", {"cus": 3}, "locked"),
    ("cable_state", {"cus": 9}, None),
    ("cable_state", {}, None),
    ("adapter", {"adi": True}, True),
    ("adapter", {"adi": 1}, None),
    ("highest_power", {"mmp": 11000}, 11000),
    ("highest_power", {"mmp": True}, None),
    ("session_grid_energy", {"whg": 1500}, 1.5),
    ("power_factor_l2", {"nrg": [0] * 13 + [98, 0, 0]}, 98),
    ("card_read", {"lrr": 4000, "rbt": 10_000}, 6),
    ("card_read", {"lrr": 11_000, "rbt": 10_000}, 0),
    ("card_read", {"lrr": 4000}, None),
    ("card_read", {"lrr": None, "rbt": 10_000}, None),
])
def test_a_detail_is_read_as_a_person_does(name: str, raw: dict[str, object], value: object) -> None:
    assert DETAIL[name].read(raw) == value


def test_a_detail_is_only_there_when_the_charger_gives_it() -> None:
    assert DETAIL["card_1_energy"].exists({"cards": [{"energy": 0}]})
    assert not DETAIL["card_1_energy"].exists({"cards": []})


def test_an_action_is_there_when_the_charger_shows_it() -> None:
    actions = {one.name: one for one in ACTIONS}
    assert actions["end_pause"].exists({"mcpea": None})
    assert not actions["end_pause"].exists({})
    assert actions["restart"].exists({"rbt": 5})
    card = {"name": "Card"}
    assert actions["card_2_learn"].exists({"cards": [card, card]})
    assert actions["card_2_learn"].exists({"c1n": "Card"})
    assert not actions["card_2_learn"].exists({"cards": [card]})


def test_the_clock_is_set_in_the_chargers_own_form(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("goe_connect._settings.seconds_since_1970", lambda: 1_798_484_400.25)
    clock = next(one for one in ACTIONS if one.name == "set_clock")
    assert clock.sent() == "2026-12-28T19:00:00.250"
    assert len(str(clock.sent())) == len(str(example_values()["utc"]))


def test_one_cards_name_is_sent_alone() -> None:
    assert TEXT["card_3_name"].write("Guest", example_values()) == [{}, {}, {"name": "Guest"}]


def test_an_empty_topic_is_the_chargers_own() -> None:
    topic = next(one for one in PRIVATE_TEXTS if one.name == "mqtt_topic")
    assert (topic.write("", {}), topic.write("garage/", {})) == (None, "garage/")
    assert topic.same("", "go-eCharger/123456/")
    assert not topic.same("garage/", "go-eCharger/123456/")


def test_the_firmware_offered() -> None:
    raw: dict[str, object] = {"ocu": ["60.6 BETA", "V 059.4", "9.9", "V 057.1 OUTDATED", "V", 5]}
    assert offered(raw) == {"60.6": "60.6 BETA", "59.4": "V 059.4", "9.9": "9.9",
                            "57.1": "V 057.1 OUTDATED"}
    assert newest(raw) == "59.4"


@pytest.mark.parametrize("raw", [{}, {"ocu": None}, {"ocu": ["60.6 BETA"]}])
def test_no_finished_firmware_is_offered(raw: dict[str, object]) -> None:
    assert newest(raw) is None


def test_a_schedule_is_sent_without_seconds_which_the_charger_has_no_room_for() -> None:
    changed = TIME["schedule_weekdays_1_begin"].write(time(22, 15), example_values())
    assert "second" not in json.dumps(changed)
    assert TIME["schedule_weekdays_1_begin"].read({"sch_week": changed}) == time(22, 15)


def test_a_schedule_is_never_rounded_to_whole_minutes_in_silence() -> None:
    with pytest.raises(ValueError, match="whole minutes"):
        TIME["schedule_weekdays_1_begin"].write(time(22, 15, 30), example_values())


def test_what_is_shared_with_go_es_cloud_is_dated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("goe_connect._settings.seconds_since_1970", lambda: 1_798_484_400.9)
    raw: dict[str, object] = {"lot": {"amp": 16, "dyn": 32, "sta": 16, "ts": 0}}
    assert NUMBER["load_balancing_static_limit"].write(25, raw) == {
        "amp": 16, "dyn": 32, "sta": 25, "ts": 1_798_484_400}


@pytest.mark.parametrize("value", [10.5, 10.6, 9.999])
def test_a_part_of_an_ampere_is_refused_and_never_rounded(value: float) -> None:
    with pytest.raises(NotPossibleError) as raised:
        NUMBER["charging_current"].write(value, {})
    assert raised.value.reason == "not_whole"


def test_a_watt_and_a_watt_hour_that_are_ignored_are_noticed() -> None:
    assert not NUMBER["solar_start_power"].same(1404, 1400)
    assert not NUMBER["energy_to_charge"].same(8.05, 8.084)


@pytest.mark.parametrize("name", ["temporary_current", "load_balancing_fallback",
                                  "ocpp_fallback_current"])
def test_a_current_no_car_can_charge_with_is_refused(name: str) -> None:
    for value in (0, 6, 16):
        NUMBER[name].write(value, {})
    with pytest.raises(NotPossibleError) as raised:
        NUMBER[name].write(5, {})
    assert raised.value.limits == {"low": 6, "high": 32}


def test_an_adapter_is_never_allowed_more_than_its_plug_is_made_for() -> None:
    for name in ("adapter_limit_1_phase", "adapter_limit_3_phase"):
        with pytest.raises(NotPossibleError):
            NUMBER[name].write(17, {"var": 22, "ama": 32})


def test_the_order_of_the_phases_is_set_as_one() -> None:
    order = CHOICE["phase_order"]
    assert order.read({"map": [2, 3, 1]}) == "2_3_1"
    assert [order.read({"map": other}) for other in (None, [1, 1, 1], "123")] == [None] * 3
    assert order.write("3_1_2", {}) == [3, 1, 2]
    with pytest.raises(NotPossibleError):
        order.write("1_1_1", {})


def test_a_card_on_a_charger_that_has_each_apart() -> None:
    """As go-e's list for firmware 60 has them."""
    raw: dict[str, object] = {"c1n": "Guest", "c1e": 1500}
    name = TEXT["card_2_name"]
    assert name.exists(raw) and name.read(raw) == "Guest"
    assert (name.on(raw).key, name.write("Ann", raw)) == ("c1n", "Ann")
    assert DETAIL["card_2_energy"].read(raw) == 1.5
    reset = next(one for one in ACTIONS if one.name == "card_2_reset_energy").on(raw)
    assert (reset.key, reset.sent()) == ("c1e", 0)
    assert not TEXT["card_3_name"].exists(raw)


def test_a_server_can_be_taken_away_again() -> None:
    for setting in PRIVATE_TEXTS:
        assert setting.write("", {}) in ("", None)


def test_no_choice_has_a_name_home_assistant_uses_for_itself() -> None:
    names = {name for one in CHOICES for name in one.choices} | {
        name for one in DETAILS for name, _ in one.choices}
    assert names.isdisjoint({"unknown", "unavailable"})


def test_a_detail_that_is_null_is_there_and_waits_for_a_value() -> None:
    assert DETAIL["button_pressed"].exists({"lbp": None})
    assert not DETAIL["button_pressed"].given({"lbp": None})


def test_a_moment_before_the_last_restart_is_not_given() -> None:
    assert DETAIL["button_pressed"].read({"lbp": 6_000_000_000, "rbt": 5000}) is None


def test_the_cards_are_counted_from_1() -> None:
    assert (DETAIL["last_card"].read({"lrc": 0}), DETAIL["activated_by"].read({"trx": 1})) == (1, 1)


def test_null_is_what_a_charger_does_not_have() -> None:
    """Firmware 61 gives a charger with a fixed cable `ust` null instead of leaving it out."""
    lock = CHOICE["cable_lock"]
    assert not lock.exists({"ust": None}) and lock.exists({"ust": 0})
    assert NUMBER["energy_limit"].exists({"dwo": None})
    assert next(one for one in ACTIONS if one.name == "end_pause").exists({"mcpea": None})
    empty: dict[str, object] = {"cards": None, "c0e": 5, "c0n": "Ann"}
    reset = next(one for one in ACTIONS if one.name == "card_1_reset_energy")
    assert reset.exists(empty) and reset.on(empty).key == "c0e"
    assert TEXT["card_1_name"].read(empty) == "Ann"


def test_the_old_schedules_are_not_set_while_the_new_scheduler_has_rules() -> None:
    """The charger would say yes, and nothing would come of it."""
    raw = example_values() | {"sch_rules": [{"enabled": True}]}
    for setting in (CHOICE["schedule_sunday"], TIME["schedule_sunday_1_end"]):
        value = setting.read(raw)
        assert value is not None and setting.needs == ("sch_sund", "sch_rules")
    with pytest.raises(NotPossibleError) as raised:
        CHOICE["schedule_sunday"].write("allow", raw)
    assert raised.value.reason == "overruled"
    CHOICE["schedule_sunday"].write("allow", raw | {"sch_rules": []})


def test_an_mqtt_topic_ends_as_the_charger_needs_it_to() -> None:
    topic = next(one for one in PRIVATE_TEXTS if one.name == "mqtt_topic")
    with pytest.raises(NotPossibleError):
        topic.write("garage", {})


@pytest.mark.parametrize(("value", "seconds"), [
    ({"type": 1, "value": 34_299}, 34.299), ({"type": 0, "value": 4000}, 6), (None, None),
    ({"type": 0, "value": None}, None), ({"type": 2, "value": 5}, None)])
def test_how_long_it_charged(value: object, seconds: float | None) -> None:
    assert DETAIL["charging_time"].read({"cdi": value, "rbt": 10_000}) == seconds


def test_a_number_is_read_as_it_was_set_and_not_as_the_charger_keeps_it() -> None:
    assert NUMBER["reconnection_highest_voltage"].read({"rmav": 250.6999969}) == 250.7
    assert NUMBER["reconnection_lowest_frequency"].read({"rmif": 49.90000153}) == 49.9
    assert NUMBER["price_limit"].read({"awp": 45.119998931}) == 45.12
    # What is really between two steps is left as it is.
    assert NUMBER["energy_to_charge"].read({"ate": 8084}) == 8.084


def test_a_list_is_counted_and_a_text_is_given_when_there_is_one() -> None:
    assert DETAIL["networks_in_reach"].read({"scan": [1, 2, 3]}) == 3
    assert DETAIL["networks_in_reach"].read({"scan": None}) is None
    assert [DETAIL["network_route"].read({"nif": value}) for value in ("st", "", None)] == [
        "st", None, None]
    assert DETAIL["wifi_bandwidth"].read({"wbw": 1}) == 20


def test_an_error_text_never_has_a_user_and_password() -> None:
    text = "connect to mqtts://me:my-password@192.0.2.1:8883 failed"
    assert DETAIL["mqtt_error"].read({"mlr": text}) == "connect to mqtts://192.0.2.1:8883 failed"


def test_a_moment_of_0_is_never() -> None:
    assert DETAIL["controller_searched"].read({"lcs": 0, "rbt": 6_900_742_833}) is None

"""What the charger is doing: waiting for cheaper power is not the same as done.

The nights are a real charger's, 2026-12-18 to 28, change by change, with the times it logged."""
from datetime import datetime, timedelta

import pytest

from goe_connect import ChargingStatus as S
from goe_connect import Reason, StatusTracker, parse_state
from goe_connect._status import MOMENTARY, OFFERS
from goe_connect.testing import example_values

WAIT, REPLUG, PAUSE = 18, 22, 24
AUTO, TEST, LATE, CHEAP = 10, 8, 9, 7
IDLE, CHARGING, WAIT_CAR, COMPLETE = 1, 2, 3, 4


class Night:
    """A charger whose values change at the times given."""

    def __init__(self, *, wanted: float = 8084, **values: object) -> None:
        self.raw = example_values() | {"ate": wanted, "wh": 0.0, "car": IDLE} | values
        self.tracker = StatusTracker()
        self.start = datetime(2026, 12, 18)

    def at(self, clock: str, *, car: int | None = None, reason: int | None = None,
           wh: float | None = None, **values: object) -> S | None:
        """The status right after a change at this time of day, or without one."""
        hour, minute, second = (int(part) for part in clock.split(":"))
        now = int(timedelta(hours=hour, minutes=minute, seconds=second) / timedelta(milliseconds=1))
        self.raw["rbt"] = now + 100
        if reason is not None:
            offered = reason in (AUTO, TEST, LATE, CHEAP)
            self.raw |= {"modelStatus": reason, "lmsc": now, "alw": offered}
        if car is not None:
            self.raw["car"] = car
        if wh is not None:
            self.raw["wh"] = wh
        self.raw |= values
        return self.tracker.status(parse_state(self.raw))


def test_the_night_to_19_december_the_car_is_full_and_the_charger_does_not_know() -> None:
    night = Night(wanted=5774)
    assert night.at("02:59:00", car=COMPLETE, reason=WAIT) is S.WAITING_FOR_CHEAPER_POWER
    assert night.at("03:00:05", reason=REPLUG) is S.WAITING_FOR_CAR
    assert night.at("03:00:16", reason=AUTO) is S.WAITING_FOR_CAR
    assert night.at("03:00:34") is S.WAITING_FOR_CAR
    assert night.at("03:00:35", car=CHARGING) is S.CHARGING
    assert night.at("03:25:12", car=COMPLETE, wh=4152) is S.DONE
    assert night.at("04:00:05", reason=WAIT) is S.DONE
    assert night.at("04:51:11", reason=REPLUG) is S.DONE
    assert night.at("04:51:22", reason=AUTO) is S.DONE
    assert night.at("05:51:11", reason=LATE) is S.DONE
    assert night.at("11:03:06", car=IDLE) is S.NOT_CONNECTED


def test_the_night_to_21_december_a_pause_between_two_blocks() -> None:
    night = Night(wanted=38885)
    assert night.at("19:38:06", car=WAIT_CAR, reason=REPLUG) is S.WAITING_FOR_CAR
    assert night.at("19:38:18", reason=TEST) is S.WAITING_FOR_CAR
    assert night.at("19:38:21", car=CHARGING) is S.CHARGING
    assert night.at("19:38:56", reason=WAIT) is S.CHARGING
    assert night.at("19:38:57", car=COMPLETE, reason=PAUSE, wh=88) is S.WAITING_FOR_CHEAPER_POWER
    assert night.at("19:40:56", reason=WAIT) is S.WAITING_FOR_CHEAPER_POWER
    night.start = datetime(2026, 12, 21)
    assert night.at("00:00:18", reason=AUTO) is S.WAITING_FOR_CAR
    assert night.at("00:00:37", car=CHARGING) is S.CHARGING
    assert night.at("00:41:03", reason=WAIT) is S.CHARGING
    assert night.at("00:41:05", car=COMPLETE, reason=PAUSE, wh=7142) is S.WAITING_FOR_CHEAPER_POWER
    assert night.at("00:43:05", reason=WAIT) is S.WAITING_FOR_CHEAPER_POWER
    assert night.at("01:00:18", reason=AUTO) is S.WAITING_FOR_CAR
    assert night.at("01:00:37", car=CHARGING) is S.CHARGING
    assert night.at("03:54:59", car=COMPLETE, wh=37573) is S.DONE
    assert night.at("04:00:08", reason=WAIT) is S.DONE


def test_the_night_to_26_december_one_second_of_charging_at_the_end() -> None:
    night = Night(wanted=45815)
    assert night.at("05:00:40", car=COMPLETE, reason=PAUSE, wh=45578) is S.WAITING_FOR_CHEAPER_POWER
    assert night.at("06:00:23", reason=CHEAP) is S.WAITING_FOR_CAR
    assert night.at("06:00:43", car=CHARGING) is S.CHARGING
    assert night.at("06:00:44", car=COMPLETE) is S.WAITING_FOR_CAR
    assert night.at("06:01:24") is S.DONE


def test_a_full_car_that_charges_again_is_not_full() -> None:
    night = Night()
    assert night.at("01:00:00", car=COMPLETE, reason=AUTO) is S.WAITING_FOR_CAR
    assert night.at("01:01:00") is S.DONE
    assert night.at("02:00:00", car=CHARGING) is S.CHARGING
    assert night.at("02:30:00", car=COMPLETE, reason=WAIT) is S.WAITING_FOR_CHEAPER_POWER


def test_the_next_car_is_not_taken_for_the_full_one() -> None:
    night = Night()
    assert night.at("01:00:00", car=COMPLETE, reason=AUTO) is S.WAITING_FOR_CAR
    assert night.at("01:01:00") is S.DONE
    assert night.at("08:00:00", car=IDLE, reason=WAIT) is S.NOT_CONNECTED
    assert night.at("19:00:00", car=COMPLETE) is S.WAITING_FOR_CHEAPER_POWER


def test_a_reason_without_an_age_counts_as_old() -> None:
    assert Night(lmsc=None, modelStatus=AUTO, alw=True).at("01:00:00", car=COMPLETE) is S.DONE


def test_the_energy_asked_for_is_delivered() -> None:
    night = Night()
    assert night.at("04:00:00", car=COMPLETE, reason=WAIT, wh=8083.9) is S.WAITING_FOR_CHEAPER_POWER
    assert night.at("04:00:01", wh=8084) is S.DONE
    assert night.at("04:00:02", ate=0) is S.WAITING_FOR_CHEAPER_POWER
    assert night.at("04:00:03", ate=None) is S.WAITING_FOR_CHEAPER_POWER


@pytest.mark.parametrize("reason", [16, 17, PAUSE])
def test_below_the_price_limit_mode(reason: int) -> None:
    assert Night(lmo=4).at("01:00:00", car=COMPLETE, reason=reason, wh=9000) is (
        S.WAITING_FOR_PRICE_LIMIT)


def test_a_minimum_pause_in_the_default_mode_passes_by_itself() -> None:
    assert Night(lmo=3).at("01:00:00", car=COMPLETE, reason=PAUSE) is S.WAITING_FOR_CAR


@pytest.mark.parametrize(("reason", "status"), [
    (4, S.PAUSED), (6, S.DONE), (1, S.BLOCKED), (2, S.WAITING_FOR_ACTIVATION),
    (5, S.WAITING_FOR_SCHEDULE), (27, S.BLOCKED),
    (30, S.BLOCKED), (99, S.BLOCKED), (26, S.ERROR), (23, S.WAITING_FOR_CAR),
    (29, S.WAITING_FOR_CAR), (40, S.WAITING_FOR_CAR), (41, S.BLOCKED), (0, S.BLOCKED),
])
def test_what_else_can_hold_it_back(reason: int, status: S) -> None:
    assert Night().at("01:00:00", car=COMPLETE, reason=reason) is status


@pytest.mark.parametrize(("car", "status"), [
    (0, S.ERROR), (5, S.ERROR), (6, None), (None, None), (77, None),
])
def test_a_car_state_without_a_car(car: int | None, status: S | None) -> None:
    night = Night()
    night.raw["car"] = car
    assert night.at("01:00:00", reason=WAIT) is status


@pytest.mark.parametrize("number", [1, 99])
@pytest.mark.parametrize("car", [IDLE, CHARGING, COMPLETE])
def test_a_fault_is_never_hidden(number: int, car: int) -> None:
    assert Night(err=number).at("01:00:00", car=car, reason=WAIT) is S.ERROR


def test_a_fault_value_that_is_missing_is_no_fault() -> None:
    assert Night(err=None).at("01:00:00", car=CHARGING, reason=AUTO) is S.CHARGING


def test_another_car_that_came_while_nobody_looked_is_not_full() -> None:
    night = Night()
    assert night.at("01:00:00", car=COMPLETE, reason=AUTO, wh=5000) is S.WAITING_FOR_CAR
    assert night.at("01:01:00") is S.DONE
    assert night.at("09:00:00", reason=WAIT, wh=0) is S.WAITING_FOR_CHEAPER_POWER


def test_a_reason_that_changed_while_it_was_read_does_not_end_the_charge() -> None:
    night = Night()
    assert night.at("01:00:00", car=COMPLETE, reason=WAIT) is S.WAITING_FOR_CHEAPER_POWER
    night.raw |= {"modelStatus": AUTO, "alw": True, "lmsc": 3600_105}
    assert night.at("01:00:00") is S.WAITING_FOR_CAR


def test_a_car_that_just_came_gets_time_to_start_though_the_reason_is_old() -> None:
    """Without a mode that waits, the charger offers power all day."""
    night = Night(lmo=3)
    assert night.at("08:00:00", car=IDLE, reason=13, alw=True) is S.NOT_CONNECTED
    assert night.at("18:00:00") is S.NOT_CONNECTED
    assert night.at("18:00:10", car=WAIT_CAR) is S.WAITING_FOR_CAR
    assert night.at("18:00:20", car=COMPLETE) is S.WAITING_FOR_CAR
    assert night.at("18:00:30", car=CHARGING) is S.CHARGING
    assert night.at("18:00:40", car=COMPLETE) is S.DONE


def test_a_full_car_that_came_is_done_after_a_minute() -> None:
    night = Night(lmo=3)
    assert night.at("18:00:00", car=IDLE, reason=13, alw=True) is S.NOT_CONNECTED
    assert night.at("18:00:10", car=COMPLETE) is S.WAITING_FOR_CAR
    assert night.at("18:01:10") is S.DONE


def test_a_charger_that_restarted_has_a_new_clock() -> None:
    night = Night(lmo=3)
    assert night.at("18:00:00", car=IDLE, reason=13, alw=True) is S.NOT_CONNECTED
    night.raw["lmsc"] = 0
    assert night.at("00:00:30", car=COMPLETE) is S.WAITING_FOR_CAR
    assert night.at("00:01:40") is S.DONE


@pytest.mark.parametrize(("reason", "status"), [
    (1, S.BLOCKED), (2, S.WAITING_FOR_ACTIVATION), (4, S.PAUSED), (5, S.WAITING_FOR_SCHEDULE),
    (27, S.BLOCKED)])
def test_a_car_that_is_held_back_is_not_waited_for(reason: int, status: S) -> None:
    assert Night().at("01:00:00", car=WAIT_CAR, reason=reason) is status


def test_a_waiting_car_without_any_reason() -> None:
    night = Night(modelStatus=None)
    assert night.at("01:00:00", car=WAIT_CAR, alw=None) is S.WAITING_FOR_CAR


def test_a_charger_that_does_not_say_whether_it_offers_power() -> None:
    night = Night()
    assert night.at("01:00:00", car=COMPLETE, reason=AUTO, alw=None) is S.WAITING_FOR_CAR
    assert night.at("01:01:00") is S.DONE


def test_a_new_reason_that_offers_power_needs_no_name() -> None:
    night = Night()
    assert night.at("01:00:00", car=COMPLETE, reason=99, alw=True) is S.WAITING_FOR_CAR
    assert night.at("01:01:00") is S.DONE


def test_a_charger_that_pretends_to_unplug_keeps_the_car() -> None:
    """It says for some seconds that no car is connected, as when it changes phases."""
    night = Night()
    assert night.at("01:00:00", car=COMPLETE, reason=AUTO) is S.WAITING_FOR_CAR
    assert night.at("01:01:00") is S.DONE
    assert night.at("01:02:00", car=IDLE, reason=REPLUG) is S.DONE
    assert night.tracker.car_connected
    assert night.at("01:02:10", car=COMPLETE, reason=WAIT) is S.DONE
    assert night.at("01:03:00", car=IDLE) is S.NOT_CONNECTED
    assert night.tracker.car_connected is False


def test_a_charger_without_a_car_that_pretends_to_unplug_has_no_car() -> None:
    """2026-12-27 20:00:14: the price fell below the limit with no car there."""
    night = Night()
    assert night.at("20:00:00", car=IDLE, reason=WAIT) is S.NOT_CONNECTED
    assert night.at("20:00:14", reason=REPLUG) is S.NOT_CONNECTED
    assert night.at("20:00:25", reason=CHEAP) is S.NOT_CONNECTED


@pytest.mark.parametrize("car", [None, 0, 5, 6])
def test_a_car_that_cannot_be_seen_is_not_known_to_be_there(car: int | None) -> None:
    night = Night()
    assert night.tracker.car_connected is None
    assert night.at("01:00:00", car=COMPLETE, reason=WAIT) is S.WAITING_FOR_CHEAPER_POWER
    night.raw["car"] = car
    night.at("01:00:10")
    assert night.tracker.car_connected is None


def test_no_reason_is_two_things() -> None:
    assert not OFFERS & MOMENTARY
    assert {reason for reason in Reason if reason.name.startswith("READY_BY")} - OFFERS == {
        Reason.READY_BY_WAITING}

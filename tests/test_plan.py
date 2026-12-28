"""The charger's plan."""
from datetime import UTC, datetime, timedelta

import pytest

from goe_connect import Block, ChargingPlan
from goe_connect._plan import parse_plan


def _at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, 29, hour, minute, second, tzinfo=UTC)


HOUR, QUARTER = timedelta(hours=1), timedelta(minutes=15)


def _plan(*hours: int, minutes: float = 46, made_at: datetime | None = None,
          slot_length: timedelta = HOUR) -> ChargingPlan:
    return ChargingPlan(deadline=_at(5), charging_time=timedelta(minutes=minutes), enough_time=True,
                        made_at=made_at or _at(0) - 2 * HOUR, slot_length=slot_length,
                        slots=tuple(_at(hour) for hour in hours))


REAL = {"utc": "2026-12-29T05:00:00.000", "local": "2026-12-29T06:00:00.000 +01:00",
        "neededTime": "00:46:36", "remainingTime": "09:47:36", "notEnoughActivated": False,
        "prices": ["2026-12-29T02:00:00.000"]}


def test_one_hour_ends_when_the_charging_time_is_over() -> None:
    plan = parse_plan(REAL)
    assert plan == ChargingPlan(
        deadline=_at(5), enough_time=True, slots=(_at(2),), slot_length=HOUR,
        made_at=datetime(2026, 12, 28, 19, 12, 24, tzinfo=UTC),
        charging_time=timedelta(minutes=46, seconds=36))
    assert plan is not None
    assert (plan.start, plan.end) == (_at(2), _at(2, 46, 36))


def test_hours_in_a_row_are_one_block() -> None:
    plan = _plan(0, 1, 2, 4, minutes=200)
    assert plan.blocks == (Block(start=_at(0), end=_at(3)), Block(start=_at(4), end=_at(5)))
    assert (plan.start, plan.end) == (_at(0), _at(5))


def test_a_single_hour_never_lasts_longer_than_the_hour() -> None:
    assert _plan(3, minutes=90).end == _at(4)


def test_the_end_stays_while_the_charger_charges() -> None:
    """The time needed is what is left, so it is counted from now and not from the start."""
    assert _plan(2, minutes=46).end == _at(2, 46)
    assert _plan(2, minutes=26, made_at=_at(2, 20)).end == _at(2, 46)
    assert _plan(2, minutes=4, made_at=_at(2, 42)).end == _at(2, 46)
    assert _plan(2, minutes=0, made_at=_at(2, 46)).end == _at(2, 46)


def test_hours_stay_hours_when_little_is_left() -> None:
    plan = _plan(1, 2, 3, minutes=10, made_at=_at(3, 50))
    assert plan.blocks == (Block(start=_at(1), end=_at(4)),)


@pytest.mark.parametrize(("starts", "price", "length"), [
    (["02:00", "03:00", "04:00"], None, HOUR),
    (["02:00", "03:15"], None, QUARTER),
    (["02:00", "05:00"], {"start": 1798484400, "end": 1798485300}, QUARTER),
    (["02:00", "05:00"], {"start": 1798484400, "end": 1798488000}, HOUR),
    (["02:00"], {"start": "now", "end": None}, HOUR),
    ([], None, HOUR),
])
def test_how_long_a_slot_is(starts: list[str], price: object, length: timedelta) -> None:
    """Firmware from 60.0 takes a price for each quarter."""
    plan = parse_plan(REAL | {"prices": [f"2026-12-29T{start}:00.000" for start in starts]}, price)
    assert plan is not None and plan.slot_length == length


def test_quarters_in_a_row_are_one_block() -> None:
    plan = parse_plan(REAL | {"prices": [
        f"2026-12-29T{start}:00.000" for start in ("01:45", "02:00", "02:15", "03:30")]})
    assert plan is not None
    assert plan.blocks == (Block(start=_at(1, 45), end=_at(2, 30)),
                           Block(start=_at(3, 30), end=_at(3, 45)))


def test_a_plan_without_hours_has_no_start() -> None:
    plan = _plan()
    assert (plan.start, plan.end, plan.blocks) == (None, None, ())


def test_hours_are_sorted_and_counted_once() -> None:
    plan = parse_plan(REAL | {"prices": ["2026-12-29T03:00:00.000", "2026-12-29T01:00:00.000",
                                         "2026-12-29T03:00:00.000", "nonsense", 7]})
    assert plan is not None
    assert plan.slots == (_at(1), _at(3))


def test_a_moment_with_a_time_zone_is_taken_at_its_word() -> None:
    plan = parse_plan(REAL | {"prices": ["2026-12-29T03:00:00+01:00"]})
    assert plan is not None and plan.slots == (_at(2),)


def test_too_little_time_is_told() -> None:
    plan = parse_plan(REAL | {"notEnoughActivated": True})
    assert plan is not None and not plan.enough_time


def test_more_than_a_day_of_charging() -> None:
    plan = parse_plan(REAL | {"neededTime": "26:00:00"})
    assert plan is not None and plan.charging_time == timedelta(hours=26)


@pytest.mark.parametrize("change", [
    {"utc": None}, {"utc": "soon"}, {"neededTime": None}, {"neededTime": "46 min"},
    {"utc": "0001-01-01T00:00:00+14:00"}, {"utc": "0001-01-01T00:00:00"},
    {"utc": "9999-12-31T23:59:59"}, {"neededTime": "99999:00:00"}, {"neededTime": "9999:00:00"},
    {"remainingTime": None},
])
def test_a_plan_that_cannot_be_read_is_none(change: dict[str, object]) -> None:
    assert parse_plan(REAL | change) is None


@pytest.mark.parametrize("value", [None, [], "plan", 5])
def test_no_plan(value: object) -> None:
    assert parse_plan(value) is None


def test_prices_that_are_no_list_give_no_hours() -> None:
    plan = parse_plan(REAL | {"prices": None})
    assert plan is not None and plan.slots == ()

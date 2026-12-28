"""What the charger's values mean."""
from datetime import UTC, datetime, timedelta

import pytest

from goe_connect import CarState, ChargerError, Force, Mode, Reason, parse_state
from goe_connect._state import KEYS
from goe_connect.testing import example_values


def test_a_real_charger_waiting_for_its_hour() -> None:
    state = parse_state(example_values())
    assert (state.serial, state.name, state.model, state.firmware) == (
        "123456", "Charger", "go-eCharger_V5", "59.4")
    assert (state.car, state.reason, state.reason_number) == (
        CarState.COMPLETE, Reason.READY_BY_WAITING, 18)
    assert (state.error, state.error_number) == (ChargerError.NONE, 0)
    assert (state.mode, state.force, state.offers_power) == (Mode.READY_BY, Force.NEUTRAL, False)
    assert state.power == 0
    assert state.voltages == pytest.approx((228.47, 228.78, 228.78), abs=0.01)
    assert state.currents == state.phase_powers == (0, 0, 0)
    assert state.frequency == pytest.approx(50.009, abs=0.001)
    assert state.session_energy == pytest.approx(87.376, abs=0.001)
    assert (state.total_energy, state.wanted_energy) == (3041040, 8084)
    assert (state.ready_by, state.price_limit) == (timedelta(hours=6), 45)
    assert (state.requested_current, state.max_current, state.allowed_current,
            state.cable_current) == (16, 16, None, 32)
    assert (state.temperatures, state.signal_strength) == ((29.5, 24.5), -47)
    assert (state.uptime, state.restarts) == (timedelta(milliseconds=6900742833), 21)
    assert state.since_reason_changed == timedelta(milliseconds=6900742833 - 6882454346)
    assert state.plan is not None
    assert state.plan.start == datetime(2026, 12, 29, 2, tzinfo=UTC)


def test_everything_it_is_made_of_is_asked_for() -> None:
    """A value missing from the keys would be None in every reading of a real charger."""
    raw = example_values()
    assert parse_state({key: raw[key] for key in KEYS}) == parse_state(raw)
    assert set(KEYS) <= raw.keys()


def test_power_while_charging() -> None:
    raw = example_values() | {"nrg": [230, 231, 229, 1, 15.1, 15.2, 15, 3400, 3500, 3450, 0, 10350,
                                      99, 99, 99, 0]}
    state = parse_state(raw)
    assert state.power == 10350
    assert state.currents == (15.1, 15.2, 15)
    assert state.phase_powers == (3400, 3500, 3450)


def test_no_value_is_made_up() -> None:
    """A charger that gives nothing gives None, never 0."""
    state = parse_state({})
    for name in type(state).__dataclass_fields__:
        value: object = getattr(state, name)
        assert value in (None, (), (None, None, None)), name


@pytest.mark.parametrize("wrong", [None, "4", True, [], {}, 4.5])
def test_a_value_of_the_wrong_kind_is_not_guessed_at(wrong: object) -> None:
    raw = example_values() | {"car": wrong, "amp": wrong, "nrg": wrong, "alw": 1, "sse": 5}
    state = parse_state(raw)
    assert (state.car, state.requested_current, state.power, state.offers_power,
            state.serial) == (None,) * 5


def test_a_short_energy_list_gives_what_it_has() -> None:
    state = parse_state({"nrg": [230.0, 231.0]})
    assert state.voltages == (230.0, 231.0, None)
    assert state.power is None


def test_a_number_nobody_knows_is_kept() -> None:
    state = parse_state({"modelStatus": 99, "car": 42, "err": 99, "fwv": "60.4"})
    assert (state.reason, state.reason_number) == (None, 99)
    assert (state.error, state.error_number, state.car) == (None, 99, None)


@pytest.mark.parametrize(("firmware", "number", "error"), [
    ("59.4", 16, ChargerError.OVER_TEMPERATURE),
    ("60.4", 23, ChargerError.RESIDUAL_CURRENT_SELF_TEST),
    ("57.1", 16, None),
    ("055.8", 13, None),
    ("beta", 13, None),
    (None, 13, None),
    ("57.1", 9, ChargerError.CONTACTOR_STUCK),
])
def test_errors_are_named_only_where_their_numbers_are_certain(
    firmware: str | None, number: int, error: ChargerError | None
) -> None:
    state = parse_state({"fwv": firmware, "err": number})
    assert (state.error, state.error_number) == (error, number)


@pytest.mark.parametrize("change", [
    {"lmo": 4}, {"lmo": 3}, {"frc": 1}, {"frc": 2}, {"atp": None},
])
def test_a_plan_that_does_not_count_is_not_given(change: dict[str, object]) -> None:
    assert parse_state(example_values() | change).plan is None


def test_a_reason_that_changed_while_it_was_read_is_new() -> None:
    assert parse_state({"rbt": 1000, "lmsc": 1003}).since_reason_changed == timedelta(0)
    assert parse_state({"rbt": 1000}).since_reason_changed is None


@pytest.mark.parametrize("impossible", [
    float("nan"), float("inf"), float("-inf"), 10**400, -10**16, 1e300])
def test_a_number_that_is_no_measurement_is_not_given(impossible: float) -> None:
    raw = example_values() | {key: impossible for key in ("rbt", "att", "eto", "wh", "fhz", "lmsc")}
    state = parse_state(raw | {"nrg": [impossible] * 16, "tma": [impossible]})
    assert (state.uptime, state.ready_by, state.total_energy, state.session_energy, state.frequency,
            state.power, state.temperatures) == (None, None, None, None, None, None, (None,))


def test_an_impossible_temperature_is_not_given() -> None:
    assert parse_state({"tma": [-16843.01, None, 24.5]}).temperatures == (None, None, 24.5)


def test_a_frequency_of_zero_is_not_known() -> None:
    assert parse_state({"fhz": 0}).frequency is None

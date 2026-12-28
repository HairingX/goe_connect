"""What the charger's values mean."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import IntEnum
from typing import cast

from ._plan import ChargingPlan, parse_plan


class CarState(IntEnum):
    """What the charger says of the car on its cable.

    `COMPLETE` only says that a connected car takes no power: it may be full, or the charger may
    be holding the power back.
    """

    UNKNOWN = 0
    IDLE = 1
    CHARGING = 2
    WAIT_FOR_CAR = 3
    COMPLETE = 4
    ERROR = 5
    INITIALIZING = 6


class Mode(IntEnum):
    """What decides when the charger offers power."""

    DEFAULT = 3
    """At once; Basic in go-e's app."""
    PRICE = 4
    """While the price is below the limit, or with solar power; Eco in go-e's app."""
    READY_BY = 5
    """In the cheapest hours before a time of day; Daily Trip in go-e's app."""


class Force(IntEnum):
    """Whether a person has overruled the mode."""

    NEUTRAL = 0
    OFF = 1
    ON = 2


class Reason(IntEnum):
    """Why the charger offers power, or does not."""

    NO_CONTROL_DATA = 0
    OVER_TEMPERATURE = 1
    ACCESS_CONTROL = 2
    FORCED_ON = 3
    FORCED_OFF = 4
    SCHEDULE = 5
    ENERGY_LIMIT = 6
    PRICE_LOW = 7
    READY_BY_TEST = 8
    READY_BY_NOT_ENOUGH_TIME = 9
    READY_BY = 10
    READY_BY_NO_CLOCK = 11
    SOLAR_SURPLUS = 12
    DEFAULT = 13
    DEFAULT_SCHEDULE = 14
    DEFAULT_FALLBACK = 15
    PRICE_HIGH_GO_E = 16
    PRICE_HIGH = 17
    READY_BY_WAITING = 18
    KEEP_CAR_AWAKE = 19
    PAUSE_NOT_ALLOWED = 20
    SIMULATED_UNPLUGGING = 22
    PHASE_SWITCH = 23
    MINIMUM_PAUSE = 24
    ERROR = 26
    LOAD_MANAGEMENT = 27
    OCPP = 28
    RECONNECT_DELAY = 29
    ADAPTER = 30
    UNDER_FREQUENCY = 31
    UNBALANCED_LOAD = 32
    DISCHARGING_BATTERY = 33
    GRID_MONITORING = 34
    OCPP_FALLBACK = 35
    FLOOR_DETECTED = 36
    OCPP_INOPERABLE = 37
    UNDER_VOLTAGE = 38
    ZERO_SETPOINT = 39
    INITIALIZING = 40
    FAILSAFE_LIMIT = 41


class ChargerError(IntEnum):
    """A fault the charger reports."""

    NONE = 0
    RESIDUAL_CURRENT_AC = 1
    RESIDUAL_CURRENT_DC = 2
    PHASE = 3
    OVER_VOLTAGE = 4
    OVER_CURRENT = 5
    DIODE = 6
    CABLE_INVALID = 7
    GROUND_INVALID = 8
    CONTACTOR_STUCK = 9
    CONTACTOR_MISSING = 10
    LOCK_STUCK_OPEN = 12
    LOCK_STUCK_LOCKED = 13
    RESIDUAL_CURRENT_UNKNOWN = 14
    UNKNOWN = 15
    OVER_TEMPERATURE = 16
    NO_COMMUNICATION = 17
    CONTROL_PILOT_INVALID = 18
    RESIDUAL_CURRENT_SELF_TEST = 23


ERRORS_AGREED_UNTIL = 10
ERRORS_AGREED_FROM_FIRMWARE = 59
"""go-e's lists number the errors after 10 differently before this firmware."""


POSSIBLE_TEMPERATURES = (-50.0, 150.0)
"""°C. A broken sensor has been seen to say -16843."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class ChargerState:
    """One reading of a charger. A value it did not give, or gave as null, is None."""

    serial: str | None
    name: str | None
    model: str | None
    firmware: str | None

    car: CarState | None
    reason: Reason | None
    reason_number: int | None
    """The number behind `reason`, also when it is one that is not known."""
    error: ChargerError | None
    error_number: int | None
    mode: Mode | None
    force: Force | None
    offers_power: bool | None

    power: float | None
    """W, all phases together."""
    phase_powers: tuple[float | None, float | None, float | None]
    voltages: tuple[float | None, float | None, float | None]
    currents: tuple[float | None, float | None, float | None]
    frequency: float | None

    session_energy: float | None
    """Wh since the car was connected."""
    total_energy: float | None
    """Wh in the charger's whole life."""

    wanted_energy: float | None
    """Wh to deliver before the ready-by time."""
    ready_by: timedelta | None
    """The ready-by time, counted from midnight."""
    price_limit: float | None
    """In the hundredth part of the currency the charger's prices are in."""
    requested_current: int | None
    max_current: int | None
    allowed_current: int | None
    cable_current: int | None

    temperatures: tuple[float | None, ...]
    signal_strength: int | None
    uptime: timedelta | None
    restarts: int | None
    since_reason_changed: timedelta | None
    """How long the reason has been the same."""

    plan: ChargingPlan | None
    """The charger's plan in the ready-by mode while nobody has overruled it. The charger gives
    one without a car too; `Reading.plan` is the one that counts."""


KEYS = (
    "sse", "fna", "typ", "fwv", "car", "modelStatus", "err", "lmo", "frc", "alw", "nrg", "fhz",
    "wh", "eto", "ate", "att", "awp", "amp", "ama", "acu", "cbl", "tma", "rssi", "rbt", "rbc",
    "lmsc", "atp", "awcp",
)
"""The values `ChargerState` is made of."""


LARGEST = 10**15
"""A larger number is no measurement, and would not fit in a length of time."""


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    # Written so that NaN, which compares as false, is refused too.
    return float(value) if -LARGEST <= value <= LARGEST else None


def _whole(value: object) -> int | None:
    return None if isinstance(value, bool) or not isinstance(value, int) else value


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _member[E: IntEnum](kind: type[E], value: object) -> E | None:
    number = _whole(value)
    return kind(number) if number is not None and number in kind.__members__.values() else None


def _list(value: object) -> Sequence[object]:
    return cast(Sequence[object], value) if isinstance(value, list) else ()


def _three(values: Sequence[object], first: int) -> tuple[float | None, float | None, float | None]:
    a, b, c = (_number(values[i]) if i < len(values) else None for i in range(first, first + 3))
    return a, b, c


def _temperature(value: object) -> float | None:
    lowest, highest = POSSIBLE_TEMPERATURES
    number = _number(value)
    return number if number is not None and lowest <= number <= highest else None


def _error(number: int | None, firmware: str | None) -> ChargerError | None:
    if number is not None and number > ERRORS_AGREED_UNTIL:
        major = (firmware or "").split(".")[0]
        if not major.isdecimal() or int(major) < ERRORS_AGREED_FROM_FIRMWARE:
            return None
    return _member(ChargerError, number)


def parse_state(raw: Mapping[str, object]) -> ChargerState:
    """What the charger's own values say."""
    energy, temperatures = _list(raw.get("nrg")), _list(raw.get("tma"))
    firmware, error = _text(raw.get("fwv")), _whole(raw.get("err"))
    car, mode, force = (_member(CarState, raw.get("car")), _member(Mode, raw.get("lmo")),
                        _member(Force, raw.get("frc")))
    uptime, changed, ready_by = (_number(raw.get(key)) for key in ("rbt", "lmsc", "att"))
    planned = mode is Mode.READY_BY and force is Force.NEUTRAL
    return ChargerState(
        serial=_text(raw.get("sse")),
        name=_text(raw.get("fna")),
        model=_text(raw.get("typ")),
        firmware=firmware,
        car=car,
        reason=_member(Reason, raw.get("modelStatus")),
        reason_number=_whole(raw.get("modelStatus")),
        error=_error(error, firmware),
        error_number=error,
        mode=mode,
        force=force,
        offers_power=offered if isinstance(offered := raw.get("alw"), bool) else None,
        power=_number(energy[11]) if len(energy) > 11 else None,
        phase_powers=_three(energy, 7),
        voltages=_three(energy, 0),
        currents=_three(energy, 4),
        frequency=_number(raw.get("fhz")) or None,
        session_energy=_number(raw.get("wh")),
        total_energy=_number(raw.get("eto")),
        wanted_energy=_number(raw.get("ate")),
        ready_by=None if ready_by is None else timedelta(seconds=ready_by),
        price_limit=_number(raw.get("awp")),
        requested_current=_whole(raw.get("amp")),
        max_current=_whole(raw.get("ama")),
        allowed_current=_whole(raw.get("acu")),
        cable_current=_whole(raw.get("cbl")),
        temperatures=tuple(_temperature(value) for value in temperatures),
        signal_strength=_whole(raw.get("rssi")),
        uptime=None if uptime is None else timedelta(milliseconds=uptime),
        restarts=_whole(raw.get("rbc")),
        # The reason can change between the two clocks being read: it is then new.
        since_reason_changed=None if uptime is None or changed is None
        else timedelta(milliseconds=max(0.0, uptime - changed)),
        plan=parse_plan(raw.get("atp"), raw.get("awcp")) if planned else None,
    )

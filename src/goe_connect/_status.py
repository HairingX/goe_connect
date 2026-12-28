"""What the charger is doing, in one word."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from enum import StrEnum

from ._state import CarState, ChargerError, ChargerState, Mode, Reason

STARTS_WITHIN = timedelta(seconds=60)
"""How long a car may take to draw the power it is offered. The longest measured is 22 s."""

OFFERS = frozenset({
    Reason.FORCED_ON, Reason.PRICE_LOW, Reason.READY_BY_TEST, Reason.READY_BY_NOT_ENOUGH_TIME,
    Reason.READY_BY, Reason.READY_BY_NO_CLOCK, Reason.SOLAR_SURPLUS, Reason.DEFAULT,
    Reason.DEFAULT_SCHEDULE, Reason.DEFAULT_FALLBACK, Reason.KEEP_CAR_AWAKE,
    Reason.PAUSE_NOT_ALLOWED, Reason.DISCHARGING_BATTERY,
})
"""The reasons that say power is offered."""

MOMENTARY = frozenset({
    Reason.SIMULATED_UNPLUGGING, Reason.PHASE_SWITCH, Reason.MINIMUM_PAUSE, Reason.RECONNECT_DELAY,
    Reason.INITIALIZING,
})
"""The reasons that pass by themselves within minutes."""

PRETENDS_TO_UNPLUG = frozenset({Reason.SIMULATED_UNPLUGGING, Reason.PHASE_SWITCH})
"""The reasons in which the charger can say for some seconds that no car is connected."""


class ChargingStatus(StrEnum):
    """What the charger is doing."""

    NOT_CONNECTED = "not_connected"
    WAITING_FOR_CAR = "waiting_for_car"
    """Power is offered, or is about to be, and the car has not begun to take it."""
    CHARGING = "charging"
    WAITING_FOR_CHEAPER_POWER = "waiting_for_cheaper_power"
    """The charger waits for the hours it has chosen before the ready-by time."""
    WAITING_FOR_PRICE_LIMIT = "waiting_for_price_limit"
    WAITING_FOR_SCHEDULE = "waiting_for_schedule"
    """The charger's own scheduler does not allow charging now."""
    WAITING_FOR_ACTIVATION = "waiting_for_activation"
    """A person must release the charge, with a card or in go-e's app."""
    PAUSED = "paused"
    """A person has stopped it."""
    DONE = "done"
    """The car takes no more, or has got what it was to have."""
    BLOCKED = "blocked"
    """Something else holds it back; `ChargerState.reason` says what."""
    ERROR = "error"


def offers_power(state: ChargerState) -> bool:
    """Whether the car may take power now: as the charger says, else as its reason does."""
    return state.reason in OFFERS if state.offers_power is None else state.offers_power


HELD_BY: Mapping[Reason | None, ChargingStatus] = {
    Reason.FORCED_OFF: ChargingStatus.PAUSED,
    Reason.SCHEDULE: ChargingStatus.WAITING_FOR_SCHEDULE,
    Reason.ACCESS_CONTROL: ChargingStatus.WAITING_FOR_ACTIVATION,
}
"""The reasons that have a status of their own."""


class StatusTracker:
    """Works out the status from one reading after another.

    The charger does not know when a car is full: it goes on waiting for its next hours. A car
    that stops while power is offered is full, and that is remembered until it charges again or
    leaves.
    """

    def __init__(self) -> None:
        """A tracker that has seen nothing yet."""
        self._full = False
        self._connected: bool | None = None
        self._arrived: timedelta | None = None
        """The charger's uptime when the car was seen to arrive; None when it was there already,
        or has charged since."""
        self._energy = 0.0
        """The energy of the session at the latest reading."""

    @property
    def car_connected(self) -> bool | None:
        """Whether a car was on the cable at the latest reading; None when it is not known."""
        return self._connected

    def status(self, state: ChargerState) -> ChargingStatus | None:
        """The status at this reading, or None when the charger does not tell its car's state."""
        car, reason = state.car, state.reason
        unplugged = car is CarState.IDLE and not (self._connected and reason in PRETENDS_TO_UNPLUG)
        energy = state.session_energy or 0.0
        # The energy starts again with another car, also one that came while nobody looked.
        if unplugged or car is CarState.CHARGING or energy < self._energy:
            self._full = False
        self._energy = energy
        if car is CarState.CHARGING:
            self._arrived = None
        elif unplugged or (self._arrived is not None and state.uptime is not None
                           and state.uptime < self._arrived):
            self._arrived = state.uptime
        if car in (None, CarState.INITIALIZING, CarState.ERROR, CarState.UNKNOWN):
            self._connected = None
        else:
            self._connected = not unplugged
        if (car in (CarState.ERROR, CarState.UNKNOWN) or reason is Reason.ERROR
                or state.error_number not in (None, ChargerError.NONE)):
            return ChargingStatus.ERROR
        if self._connected is None:
            return None
        if unplugged:
            return ChargingStatus.NOT_CONNECTED
        if car is CarState.CHARGING:
            return ChargingStatus.CHARGING
        if car is CarState.COMPLETE and offers_power(state) and self._had_time(state):
            self._full = True
        if self._full or reason is Reason.ENERGY_LIMIT:
            return ChargingStatus.DONE
        return self._waiting(state)

    def _had_time(self, state: ChargerState) -> bool:
        """Whether the car has had the time it takes to draw the power it is offered."""
        offered, there = state.since_reason_changed, None
        if self._arrived is not None and state.uptime is not None:
            there = state.uptime - self._arrived
        return all(length is None or length >= STARTS_WITHIN for length in (offered, there))

    @staticmethod
    def _waiting(state: ChargerState) -> ChargingStatus:
        """The status of a connected car that takes no power and is not known to be full."""
        reason = state.reason
        if reason in HELD_BY and state.offers_power is not True:
            return HELD_BY[reason]
        pause = reason is Reason.MINIMUM_PAUSE
        if reason is Reason.READY_BY_WAITING or (pause and state.mode is Mode.READY_BY):
            delivered = (state.session_energy is not None and state.wanted_energy is not None
                         and 0 < state.wanted_energy <= state.session_energy)
            return ChargingStatus.DONE if delivered else ChargingStatus.WAITING_FOR_CHEAPER_POWER
        if reason in (Reason.PRICE_HIGH, Reason.PRICE_HIGH_GO_E) or (
                pause and state.mode is Mode.PRICE):
            return ChargingStatus.WAITING_FOR_PRICE_LIMIT
        if offers_power(state) or reason in MOMENTARY or (
                state.car is CarState.WAIT_FOR_CAR and state.offers_power is not False):
            return ChargingStatus.WAITING_FOR_CAR
        return ChargingStatus.BLOCKED

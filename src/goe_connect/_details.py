"""What else a charger tells: values shown as they are, each with its place and unit."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from ._settings import Path, Raw, Setting


LATE = 60_000
"""ms a moment can be ahead of the clock it is compared to, as the two are read one after the other."""


CREDENTIALS = re.compile(r"://[^\s/@]*@")
"""The user and password of an address."""


CLOCK = re.compile(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d)")
"""The start of a time as the charger writes it: 2026-12-31T11:38:47.296 +01:00."""


class Kind(StrEnum):
    """What sort of value a detail is."""

    NUMBER = "number"
    YES_NO = "yes_no"
    CHOICE = "choice"
    CHARGING_TIME = "charging_time"
    """How long it charged: a length, or while it charges the moment it started."""
    TEXT = "text"
    COUNT = "count"
    """How many there are in a list."""
    SINCE_START = "since_start"
    """A moment, in milliseconds after the charger started."""
    CLOCK = "clock"
    """The date and the time on the charger's clock, to the minute."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class Detail:
    """One value that can only be read."""

    name: str
    key: str
    kind: Kind = Kind.NUMBER
    path: Path = ()
    unit: str | None = None
    scale: float = 1
    offset: float = 0
    """What is added, as when the charger counts from 0."""
    either: str | None = None
    """The key a charger without this value has it under instead."""
    choices: tuple[tuple[str, int], ...] = ()
    """The names of a choice's numbers."""
    only_when: tuple[str, bool] | None = None
    """Another value and what it is while this one is meant so. Else this one has no value."""

    def _place(self, raw: Raw) -> _Any:
        """Where this charger gives it."""
        place = _Any(name=self.name, key=self.key, path=self.path)
        if self.either is not None and not place.exists(raw):
            return _Any(name=self.name, key=self.either)
        return place

    def exists(self, raw: Raw) -> bool:
        """Whether this charger gives it."""
        return self._place(raw).exists(raw)

    def given(self, raw: Raw) -> bool:
        """Whether this charger gives it a value that is not null."""
        return self._place(raw).given(raw)

    def read(self, raw: Raw) -> float | bool | str | None:
        """The value as a person reads it, a moment as seconds since it; None when it is not
        given or not in a form that is known."""
        if self.only_when is not None and raw.get(self.only_when[0]) is not self.only_when[1]:
            return None
        value = self._place(raw).read(raw)
        if self.kind is Kind.CLOCK:
            return f"{found[1]} {found[2]}" if isinstance(value, str) and (
                found := CLOCK.match(value)) else None
        if self.kind is Kind.CHARGING_TIME:
            return _charging_time(value, raw.get("rbt"))
        if self.kind is Kind.YES_NO:
            return value if isinstance(value, bool) else None
        if self.kind is Kind.TEXT:
            # An error can quote the address it failed at, with the user and password in it.
            return CREDENTIALS.sub("://", value) if isinstance(value, str) and value else None
        if self.kind is Kind.COUNT:
            return float(len(cast(list[object], value))) if isinstance(value, list) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if self.kind is Kind.CHOICE:
            return next((name for name, number in self.choices if number == value), None)
        if self.kind is Kind.SINCE_START:
            now = raw.get("rbt")
            # A moment that is to come was before the charger last started, and 0 is never.
            if not isinstance(now, (int, float)) or value > now + LATE or value == 0:
                return None
            return max(0.0, now - value) / 1000
        return round(value / self.scale + self.offset, 6)


def _charging_time(value: object, now: object) -> float | None:
    """Seconds, from an object with a `type`, 0 for a start and 1 for a length, and a `value`."""
    if not isinstance(value, dict):
        return None
    parts = cast(Mapping[str, object], value)
    kind, number = parts.get("type"), parts.get("value")
    if not isinstance(number, (int, float)):
        return None
    if kind == 1:
        return number / 1000
    return max(0.0, now - number) / 1000 if kind == 0 and isinstance(now, (int, float)) else None


class _Any(Setting[object]):
    """A value in whatever form it has."""

    def exists(self, raw: Raw) -> bool:
        """Whether the charger gives it, also as null: many are null until there is something."""
        return self._found(raw)

    def _of(self, inner: object) -> object:
        return inner


def _numbers(unit: str | None, **keys: str) -> tuple[Detail, ...]:
    return tuple(Detail(name=name, key=key, unit=unit) for name, key in keys.items())


def _yes_no(**keys: str) -> tuple[Detail, ...]:
    return tuple(Detail(name=name, key=key, kind=Kind.YES_NO) for name, key in keys.items())


def _since(**keys: str) -> tuple[Detail, ...]:
    return tuple(Detail(name=name, key=key, kind=Kind.SINCE_START) for name, key in keys.items())


DETAILS: tuple[Detail, ...] = (
    Detail(name="cable_state", key="cus", kind=Kind.CHOICE, choices=(
        ("unlocked", 1), ("unlock_failed", 2), ("locked", 3), ("lock_failed", 4),
        ("power_out", 5))),
    Detail(name="lock_problem", key="ffb", kind=Kind.CHOICE, choices=(
        ("none", 0), ("locking", 1), ("unlocking", 2))),
    Detail(name="lock_in_use", key="lck", kind=Kind.CHOICE, choices=(
        ("normal", 0), ("automatic", 1), ("always", 2), ("forced_open", 3))),
    Detail(name="wifi", key="wst", kind=Kind.CHOICE, choices=(
        ("idle", 0), ("not_found", 1), ("searched", 2), ("connected", 3), ("failed", 4),
        ("lost", 5), ("disconnected", 6), ("connecting", 7), ("disconnecting", 8),
        ("no_module", 9), ("waiting_for_address", 10))),
    Detail(name="solar_phase_wish", key="pwm", kind=Kind.CHOICE, choices=(
        ("three", 0), ("wish_one", 1), ("wish_three", 2))),
    Detail(name="ocpp_status", key="ocppcs", kind=Kind.CHOICE, choices=(
        ("available", 0), ("preparing", 1), ("charging", 2), ("suspended_by_charger", 3),
        ("suspended_by_car", 4), ("finishing", 5), ("reserved", 6), ("out_of_service", 7),
        ("faulted", 8))),
    Detail(name="wifi_connecting", key="wsms", kind=Kind.CHOICE, choices=(
        ("idle", 0), ("scanning", 1), ("connecting", 2), ("connected", 3))),
    Detail(name="internet_time_status", key="tsss", kind=Kind.CHOICE, choices=(
        ("not_set", 0), ("set", 1), ("setting", 2))),
    Detail(name="wifi_channel", key="ccw", path=("channel",)),
    Detail(name="wifi_bandwidth", key="wbw", unit="MHz", scale=0.05),
    Detail(name="networks_in_reach", key="scan", kind=Kind.COUNT),
    Detail(name="controllers_found", key="ctrls", kind=Kind.COUNT),
    *(Detail(name=name, key=key, kind=Kind.TEXT) for name, key in {
        "network_route": "nif", "solar_data_source": "dsrc", "mqtt_error": "mlr",
        "ocpp_error": "ocpple", "cloud_error": "cle"}.items()),
    Detail(name="host_name", key="host", either="hsta", kind=Kind.TEXT),
    Detail(name="local_time", key="loc", kind=Kind.CLOCK),
    # The country chosen in go-e's app, and how unevenly it may load the phases there. go-e names
    # these four in its app and not in its lists, and a go-eCharger_V5 with firmware 59.4 only
    # gives them over the live connection (seen 2026-12-31).
    Detail(name="country", key="cy", kind=Kind.TEXT),
    Detail(name="unbalanced_load_limited", key="ule", kind=Kind.YES_NO),
    Detail(name="unbalanced_load_limit", key="ula", unit="A", only_when=("ulu", True)),
    Detail(name="unbalanced_load_limit_power", key="ula", only_when=("ulu", False)),
    *_numbers("A", temperature_current_limit="amt", load_balancing_current="loa",
              solar_current_change="deltaa"),
    Detail(name="size", key="var", unit="kW"),
    *_numbers("W", solar_power_change="deltap", highest_power="mmp", average_power="tpa", grid_power="pgrid", solar_power="ppv",
              battery_power="pakku", average_grid_power="pvopt_averagePGrid",
              average_solar_power="pvopt_averagePPv", average_battery_power="pvopt_averagePAkku"),
    *_numbers(None, phases_in_use="pnp", activated_by="trx", digital_input_states="din", wifi_errors="wsc",
              relay_feedback="rfb"),
    Detail(name="last_card", key="lrc", offset=1),
    Detail(name="charging_time", key="cdi", kind=Kind.CHARGING_TIME, unit="s"),
    *(Detail(name=name, key="cll", path=(inside,), unit="A") for name, inside in (
        ("adapter_current_limit", "adapterCurrentLimit"),
        ("unbalance_current_limit", "unsymetryCurrentLimit"),
        ("solar_current_limit", "pvSurplus"))),
    Detail(name="total_calibrated_energy", key="eto_mid", unit="kWh", scale=1000),
    Detail(name="session_calibrated_energy", key="wh_mid", unit="kWh", scale=1000),
    Detail(name="session_solar_energy", key="whs", unit="kWh", scale=1000),
    Detail(name="session_battery_energy", key="whb", unit="kWh", scale=1000),
    Detail(name="session_grid_energy", key="whg", unit="kWh", scale=1000),
    Detail(name="session_other_energy", key="who", unit="kWh", scale=1000),
    Detail(name="present_price", key="awcp", path=("marketprice",)),
    Detail(name="voltage_n", key="nrg", path=(3,), unit="V"),
    Detail(name="power_n", key="nrg", path=(10,), unit="W"),
    *(Detail(name=f"power_factor_{phase}", key="nrg", path=(12 + index,), unit="%")
      for index, phase in enumerate(("l1", "l2", "l3", "n"))),
    *(Detail(name=f"card_{number + 1}_energy", key="cards", path=(number, "energy"), unit="kWh",
             scale=1000, either=f"c{number}e") for number in range(10)),
    *_yes_no(adapter="adi", one_phase="fsp", test_charging_done="tlf", mqtt_started="mcs", mqtt_connected="mcc", ocpp_started="ocpps",
             ocpp_connected="ocppc",
             ocpp_accepted="ocppa", grid_protected="pgr", input_protected="pdi",
             under_frequency_control="ufe", under_voltage_control="uve", slow_start="rsre"),
    *(Detail(name=f"phase_l{phase}_{side}_contactor", key="pha", kind=Kind.YES_NO, path=(place,))
      for side, first in (("after", 0), ("before", 3))
      for phase, place in enumerate(range(first, first + 3), 1)),
    *_since(charging_started="lcctc", charging_stopped="lccfc", test_charging_started="tls", car_arrived="lccfi",
            reason_changed="lmsc", button_pressed="lbp", phase_switched="lfspt", card_read="lrr",
            wifi_failed="lwf", cloud_failed="clea", wifi_searched="scaa", solar_calculated="lpc",
            solar_surplus_calculated="lpsc", solar_data_received="inva",
            phase_switch_wished="fsptws", mqtt_connected_since="mcca", mqtt_failed="mlra",
            ocpp_connected_since="ocppca", ocpp_accepted_since="ocppaa",
            ocpp_transaction_ended="ocppte", ocpp_failed="ocpplea", controller_searched="lcs"),
    Detail(name="failsafe", key="fse", kind=Kind.YES_NO),
    *_numbers("A", failsafe_current="fsi"),
    *_numbers(None, failsafe_countdown="fsc"),
    # For the electrician: also settings, which not everyone is shown.
    Detail(name="ground_check_off", key="nmo", kind=Kind.YES_NO),
    Detail(name="under_frequency_mode", key="ufm", kind=Kind.CHOICE, choices=(
        ("nominal", 0), ("actual", 1))),
    *_numbers("Hz", reconnection_highest_frequency="rmaf", reconnection_lowest_frequency="rmif",
              under_frequency_start="ufa", under_frequency_stop="ufs"),
    *_numbers("V", reconnection_highest_voltage="rmav", reconnection_lowest_voltage="rmiv",
              under_voltage_threshold="uvt"),
    *_numbers("s", reconnection_time="gmtr"),
    *_numbers("ms", under_voltage_time="uvs"),
    *_numbers("%/s", slow_start_rate="rsrr"),
)

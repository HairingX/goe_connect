"""What can be set on a charger: each setting's place, form and limits.

A setting turns the charger's own value into the one a person sets, and back. Nothing here talks
to a charger.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, time
from itertools import permutations
from math import isclose, isfinite
from time import time as seconds_since_1970
from typing import cast, override

type Raw = Mapping[str, object]


class NotPossibleError(ValueError):
    """This charger cannot be set to that. Nothing was sent."""

    def __init__(self, name: str, reason: str, **limits: float) -> None:
        """What is wrong with a value for the setting `name`.

        Args:
            reason: `out_of_range`, `not_whole`, `no_choice`, `whole_minutes`, `wrong_form`,
                `too_long`, `not_there` or `overruled`, when another setting makes it count for
                nothing.
            limits: `low` and `high` when it is out of range.
        """
        text = reason.replace("_", " ")
        if limits:
            text += f", it is from {limits['low']:g} to {limits['high']:g}"
        super().__init__(f"{name}: {text}")
        self.reason = reason
        self.limits = limits


type Path = tuple[str | int, ...]


def only(place: int, change: dict[str, object]) -> list[dict[str, object]]:
    """A list that changes the entry at `place`, counted from 0, and leaves those before it."""
    return [*({} for _ in range(place)), change]


def _without_seconds(value: object) -> object:
    """`value` with every time in it as an hour and a minute.

    A charger gives a schedule with seconds, and then finds it too long when it is sent back so.
    """
    if isinstance(value, dict):
        inner = cast(dict[str, object], value)
        timed = {"hour", "minute"} <= inner.keys()
        return {key: _without_seconds(each) for key, each in inner.items()
                if not (timed and key == "second")}
    if isinstance(value, list):
        return [_without_seconds(each) for each in cast(list[object], value)]
    return value


@dataclass(frozen=True, kw_only=True, match_args=False)
class Setting[T]:
    """One thing that can be set."""

    name: str
    key: str
    """The charger's value it is in."""
    path: Path = ()
    """Where in the value it is, when the value is a list or an object."""
    everyday: bool = False
    """Whether most owners use it. What needs solar panels, a server or a second charger is not."""
    dated: bool = False
    """Whether the whole value has a `ts` of when it was set, which go-e's cloud goes by to tell the
    newest from an older one."""
    sparse: bool = False
    """Whether the whole value is a list that is sent with nothing but the change in it."""
    private: bool = False
    """Whether it can hold a password or give access, so that it must not be shown or kept."""
    either: Setting[T] | None = None
    """Where a charger without this value has it instead."""
    installer: bool = False
    """Whether it is for the electrician only: it protects lives, or the rules of the grid set it."""
    silences: T | None = None
    """The value after which the charger no longer answers here."""
    overruled_by: str | None = None
    """A value that makes this one count for nothing while it holds something."""

    def _of(self, inner: object) -> T | None:
        raise NotImplementedError

    def _to(self, value: T) -> object:
        raise NotImplementedError

    def _check(self, value: T, raw: Raw) -> None:
        """Raise NotPossibleError for a value this charger cannot have."""

    @property
    def needs(self) -> tuple[str, ...]:
        """The charger's values `write` has to know."""
        own = (self.key,) if self.path or self.either else ()
        return (*own, *((self.either.key,) if self.either else ()),
                *((self.overruled_by,) if self.overruled_by else ()))

    def on(self, raw: Raw) -> Setting[T]:
        """The setting as this charger has it."""
        return self.either if self.either and not self._found(raw) else self

    def same(self, one: T, other: T | None) -> bool:
        """Whether a charger that was given `one` and says `other` has taken it."""
        return one == other

    def exists(self, raw: Raw) -> bool:
        """Whether this charger has it. From firmware 61 one gives null for what it does not have."""
        there = self.on(raw)
        return there._found(raw) and (there._null_counts() or there._inner(raw) is not None)

    def _null_counts(self) -> bool:
        """Whether null is something it can be set to."""
        return False

    def _inner(self, raw: Raw) -> object:
        inner: object = raw
        for step in (self.key, *self.path):
            inner = cast(Mapping[str | int, object], inner)[step]
        return inner

    def _found(self, raw: Raw) -> bool:
        inner: object = raw
        for step in (self.key, *self.path):
            if isinstance(inner, dict) and step in inner:
                inner = cast(dict[str | int, object], inner)[step]
            elif isinstance(inner, list) and isinstance(step, int) and step < len(
                    cast(list[object], inner)):
                inner = cast(list[object], inner)[step]
            else:
                return False
        return True

    def given(self, raw: Raw) -> bool:
        """Whether this charger gives it a value that is not null."""
        there = self.on(raw)
        return there._found(raw) and there._inner(raw) is not None

    def read(self, raw: Raw) -> T | None:
        """What it is set to; None when it is not set, or not in a form that is known."""
        if (there := self.on(raw)) is not self:
            return there.read(raw)
        return self._of(self._inner(raw)) if self._found(raw) else None

    def write(self, value: T, raw: Raw) -> object:
        """The charger's whole value with this set to `value`.

        Args:
            raw: the charger's present values, for what else is in the same value.

        Raises:
            NotPossibleError: `value` is not one it can have.
        """
        if (there := self.on(raw)) is not self:
            return there.write(value, raw)
        if self.overruled_by is not None and raw.get(self.overruled_by):
            raise NotPossibleError(self.name, "overruled")
        self._check(value, raw)
        wanted = self._to(value)
        if not self.path:
            return wanted
        if not self.exists(raw):
            raise NotPossibleError(self.name, "not_there")
        if self.sparse:
            place, inside = cast(tuple[int, str], self.path)
            return only(place, {inside: wanted})
        whole = deepcopy(raw[self.key])
        inner = whole
        for step in self.path[:-1]:
            inner = cast(dict[str | int, object], inner)[step]
        cast(dict[str | int, object], inner)[self.path[-1]] = wanted
        if self.dated:
            cast(dict[str, object], whole)["ts"] = int(seconds_since_1970())
        return _without_seconds(whole)


@dataclass(frozen=True, kw_only=True, match_args=False)
class NumberSetting(Setting[float]):
    """A number between two limits."""

    low: float
    high: float
    step: float = 1
    unit: str | None = None
    scale: float = 1
    """The charger's number is this many times the one a person sets."""
    whole: bool = True
    """Whether the charger's number has no decimals."""
    off: float | None = None
    """The number that means it is not set, which the charger calls null."""
    capped_by: tuple[str, ...] = ()
    """The charger's values that can lower the highest one: `var`, its size, and `ama`, the
    highest current it is set to allow."""

    lowest_on: float = 0
    """The lowest number but 0, where 0 is something of its own."""

    @property
    @override
    def needs(self) -> tuple[str, ...]:
        return (*super().needs, *self.capped_by)

    @override
    def _null_counts(self) -> bool:
        return self.off is not None

    def highest(self, raw: Raw) -> float:
        """The highest this charger can be set to."""
        found = self.high
        for key in self.capped_by:
            value = raw.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                own = HIGHEST_CURRENT.get(value, self.high) if key == "var" else value
                found = min(found, own)
        return found

    @override
    def same(self, one: float, other: float | None) -> bool:
        # The charger keeps some numbers with only seven digits.
        return other is not None and isclose(one, other, rel_tol=1e-6, abs_tol=1e-6)

    @override
    def _check(self, value: float, raw: Raw) -> None:
        highest = self.highest(raw)
        if not isfinite(value) or not self.low <= value <= highest or 0 < value < self.lowest_on:
            raise NotPossibleError(
                self.name, "out_of_range", low=self.lowest_on or self.low, high=highest)
        if self.whole and not isclose(value * self.scale, round(value * self.scale), abs_tol=1e-6):
            raise NotPossibleError(self.name, "not_whole")

    @override
    def _of(self, inner: object) -> float | None:
        if inner is None:
            return self.off
        if isinstance(inner, bool) or not isinstance(inner, (int, float)):
            return None
        value = round(inner / self.scale, 6)
        # The charger keeps some numbers with seven digits: 250.7 comes back as 250.6999969.
        near = round(float(round(value / self.step) * self.step), 6)
        return near if self.same(near, value) else value

    @override
    def _to(self, value: float) -> object:
        if self.off is not None and value == self.off:
            return None
        return round(value * self.scale) if self.whole else round(value * self.scale, 6)


@dataclass(frozen=True, kw_only=True, match_args=False)
class SwitchSetting(Setting[bool]):
    """Something that is on or off."""

    inverted: bool = False
    """Whether the charger says true for off."""

    @override
    def _of(self, inner: object) -> bool | None:
        return inner is not self.inverted if isinstance(inner, bool) else None

    @override
    def _to(self, value: bool) -> object:
        return value is not self.inverted


@dataclass(frozen=True, kw_only=True, match_args=False)
class ChoiceSetting(Setting[str]):
    """One of some named choices."""

    choices: Mapping[str, int | bool]
    """What the charger calls each of them when it is set."""

    @override
    def _of(self, inner: object) -> str | None:
        # A charger can take true for a choice and give 1 for it.
        number = int(inner) if isinstance(inner, (int, bool)) else None
        return next((name for name, own in self.choices.items() if int(own) == number), None)

    @override
    def _to(self, value: str) -> object:
        if value not in self.choices:
            raise NotPossibleError(self.name, "no_choice")
        return self.choices[value]


@dataclass(frozen=True, kw_only=True, match_args=False)
class OrderSetting(ChoiceSetting):
    """The order of some numbers, named as they are with `_` between."""

    @override
    def _of(self, inner: object) -> str | None:
        if not isinstance(inner, list):
            return None
        name = "_".join(str(each) for each in cast(list[object], inner))
        return name if name in self.choices else None

    @override
    def _to(self, value: str) -> object:
        super()._to(value)
        return [int(each) for each in value.split("_")]


@dataclass(frozen=True, kw_only=True, match_args=False)
class TimeSetting(Setting[time]):
    """A time of day: seconds since midnight, or an hour and a minute in a schedule."""

    @override
    def _of(self, inner: object) -> time | None:
        if isinstance(inner, dict):
            parts = cast(Mapping[str, object], inner)
            found = [parts.get("hour"), parts.get("minute"), parts.get("second", 0)]
        elif isinstance(inner, int) and not isinstance(inner, bool):
            found = [inner // 3600, inner // 60 % 60, inner % 60]
        else:
            return None
        if not all(isinstance(part, int) for part in found):
            return None
        hour, minute, second = cast(list[int], found)
        # The end of the day is 24:00 to the charger, which is no time of day.
        if (hour, minute, second) == (24, 0, 0):
            return time(23, 59, 59)
        return time(hour, minute, second) if (
            0 <= hour < 24 and 0 <= minute < 60 and 0 <= second < 60) else None

    @override
    def _to(self, value: time) -> object:
        if self.path:
            if value.second:
                raise NotPossibleError(self.name, "whole_minutes")
            return {"hour": value.hour, "minute": value.minute}
        return value.hour * 3600 + value.minute * 60 + value.second


@dataclass(frozen=True, kw_only=True, match_args=False)
class TextSetting(Setting[str]):
    """A text of a certain form."""

    pattern: str = r"[^\x00-\x1f]*"
    longest: int = 64
    resets: bool = False
    """Whether an empty text means the charger's own, which it calls null."""

    @override
    def same(self, one: str, other: str | None) -> bool:
        # What the charger's own is, only the charger knows.
        return one == other or (self.resets and not one)

    @override
    def _of(self, inner: object) -> str | None:
        return inner if isinstance(inner, str) else None

    @override
    def _to(self, value: str) -> object:
        if self.resets and not value:
            return None
        if len(value) > self.longest:
            raise NotPossibleError(self.name, "too_long")
        if not re.fullmatch(self.pattern, value):
            raise NotPossibleError(self.name, "wrong_form")
        return value


@dataclass(frozen=True, kw_only=True, match_args=False)
class Action:
    """Something a charger can be told to do."""

    name: str
    key: str
    value: object
    known_by: tuple[Path, ...] = ()
    """The places one of which a charger that has it gives, when that is not the value itself."""
    either: Action | None = None
    """What to do on a charger without the value of this one."""
    restarts: bool = False
    """Whether the charger starts again."""

    def on(self, raw: Raw) -> Action:
        """The action as this charger has it."""
        return self.either if self.either and raw.get(self.key) is None else self

    def exists(self, raw: Raw) -> bool:
        """Whether this charger has it."""
        if not self.known_by:
            return self.key in raw
        return any(Setting[object](name=self.name, key=str(key), path=path).exists(raw)
                   for key, *rest in self.known_by for path in (tuple(rest),))

    def sent(self) -> object:
        """What the charger is sent."""
        return self.value


@dataclass(frozen=True, kw_only=True, match_args=False)
class ClockAction(Action):
    """Set the charger's clock."""

    @override
    def sent(self) -> object:
        now = datetime.fromtimestamp(seconds_since_1970(), UTC)
        return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03}"


HIGHEST_CURRENT = {11: 16, 22: 32}
"""A, by the kilowatts a charger is made for, its value `var`."""

ADAPTER = 16
"""A, what the plug of an adapter is made for. A higher limit could set it on fire."""

SIZE, SIZE_AND_LIMIT = ("var",), ("var", "ama")


def _currents() -> tuple[NumberSetting, ...]:
    return (
        NumberSetting(name="charging_current", key="amp", low=6, high=32, unit="A",
                      capped_by=SIZE_AND_LIMIT, everyday=True),
        NumberSetting(name="max_current", key="ama", low=6, high=32, unit="A", capped_by=SIZE),
        NumberSetting(name="min_current", key="mca", low=6, high=32, unit="A",
                      capped_by=SIZE_AND_LIMIT),
        NumberSetting(name="temporary_current", key="tcl", low=0, high=32, unit="A", lowest_on=6, off=0,
                      capped_by=SIZE_AND_LIMIT),
        *(NumberSetting(name=f"button_current_{index + 1}", key="clp", path=(index,), low=0,
                        high=32, unit="A", lowest_on=6, capped_by=SIZE) for index in range(5)),
        NumberSetting(name="adapter_limit_1_phase", key="la1", low=6, high=ADAPTER, unit="A"),
        NumberSetting(name="adapter_limit_3_phase", key="la3", low=6, high=ADAPTER, unit="A"),
        NumberSetting(name="load_balancing_fallback", key="lof", low=0, high=32, unit="A", lowest_on=6),
        NumberSetting(name="load_balancing_static_limit", key="lot", path=("sta",), low=0, high=4000,
                      unit="A", dated=True),
        NumberSetting(name="load_balancing_dynamic_limit", key="lot", path=("dyn",), low=0,
                      high=4000, unit="A", dated=True),
        NumberSetting(name="ocpp_fallback_current", key="ocppf", low=0, high=32, unit="A", lowest_on=6, off=0),
    )


def _lengths() -> tuple[NumberSetting, ...]:
    minutes = {
        "min_charging_time": "fmt", "min_pause": "mcpd", "min_charging_interval": "mci",
        "phase_switch_interval": "mptwt", "phase_switch_wish_time": "mpwst",
    }
    seconds = {
        "phase_switch_pause": "psmd", "simulated_unplugging_time": "sumd", "energy_mix_afterglow": "emx",
        "activation_timeout": "txt",
    }
    delays = {
        "delay_scheduler_start": "rdbs", "delay_scheduler_stop": "rdes",
        "delay_price_start": "rdbf", "delay_price_stop": "rdef", "delay_after_outage": "rdre",
        "delay_after_plugging": "rdpl", "ocpp_heartbeat": "ocpph",
        "ocpp_meter_interval": "ocppi", "ocpp_clock_interval": "ocppai",
    }
    return (
        *(NumberSetting(name=name, key=key, low=0, high=1440, unit="min", scale=60_000)
          for name, key in minutes.items()),
        *(NumberSetting(name=name, key=key, low=0, high=3600, unit="s", scale=1000)
          for name, key in seconds.items()),
        *(NumberSetting(name=name, key=key, low=0, high=86_400, unit="s")
          for name, key in delays.items()),
        NumberSetting(name="time_zone_offset", key="tof", low=-720, high=840, unit="min"),
    )


def _powers() -> tuple[NumberSetting, ...]:
    return tuple(
        NumberSetting(name=name, key=key, low=low, high=50_000, step=10, unit="W", whole=False)
        for name, key, low in (
            ("solar_start_power", "fst", -50_000), ("solar_grid_target", "pgt", -50_000),
            ("solar_priority_offset", "po", -50_000), ("solar_stop_hysteresis", "sh", 0),
            ("solar_phase_hysteresis", "psh", 0), ("solar_three_phase_level", "spl3", 0),
            ("zero_feed_in_offset", "zfo", -50_000),
        ))


def _grid() -> tuple[NumberSetting, ...]:
    """What the rules of the grid decide."""
    volt = {"reconnection_highest_voltage": "rmav", "reconnection_lowest_voltage": "rmiv",
            "under_voltage_threshold": "uvt"}
    hertz = {"reconnection_highest_frequency": "rmaf", "reconnection_lowest_frequency": "rmif",
             "under_frequency_start": "ufa", "under_frequency_stop": "ufs"}
    return (
        *(NumberSetting(name=name, key=key, low=100, high=300, step=0.1, unit="V", whole=False,
                        installer=True) for name, key in volt.items()),
        *(NumberSetting(name=name, key=key, low=45, high=65, step=0.01, unit="Hz", whole=False,
                        installer=True) for name, key in hertz.items()),
        NumberSetting(name="reconnection_time", key="gmtr", low=0, high=3600, unit="s", installer=True),
        NumberSetting(name="under_voltage_time", key="uvs", low=0, high=60_000, unit="ms",
                      installer=True),
        NumberSetting(name="slow_start_rate", key="rsrr", low=0, high=100, step=0.01, unit="%/s",
                      whole=False, installer=True),
    )


NUMBERS: tuple[NumberSetting, ...] = (
    NumberSetting(name="energy_to_charge", key="ate", low=0, high=200, step=0.1, unit="kWh",
                  scale=1000, whole=False, everyday=True),
    NumberSetting(name="energy_limit", key="dwo", low=0, high=1000, step=0.1, unit="kWh",
                  scale=1000, whole=False, off=0, everyday=True),
    NumberSetting(name="price_limit", key="awp", low=-1000, high=1000, step=0.01, whole=False,
                  everyday=True),
    NumberSetting(name="car_consumption", key="cco", low=0, high=100, step=0.1, unit="kWh/100km",
                  whole=False),
    NumberSetting(name="led_brightness", key="lbr", low=0, high=255),
    NumberSetting(name="load_balancing_priority", key="lop", low=0, high=99),
    NumberSetting(name="price_area", key="awc", low=0, high=65_535),
    NumberSetting(name="modbus_port", key="msp", low=1, high=65_535),
    *_currents(), *_lengths(), *_powers(), *_grid(),
)

SWITCHES: tuple[SwitchSetting, ...] = (
    SwitchSetting(name="flexible_prices", key="awe", everyday=True),
    SwitchSetting(name="cheap_top_up", key="ara", everyday=True),
    *(SwitchSetting(name=name, key=key) for name, key in {
        "solar_surplus": "fup", "zero_feed_in": "fzf", "clear_solar_data": "csd", "charge_pause_allowed": "acp",
        "simulate_unplugging": "su", "always_simulate_unplugging": "sua",
        "unlock_at_power_outage": "upo", "led_energy_saving": "lse", "load_balancing": "loe",
        "load_balancing_protected": "lopr", "cloud": "cwe", "hotspot_off_with_cloud": "wda",
        "internet_time": "tse", "energy_set_in_kwh": "esk", "digital_input": "die",
        "digital_input_inverted": "dii", "digital_input_one_phase": "di1", "tamper_protection": "ten", "send_card_numbers": "rde",
        "mqtt_skip_verification": "mqss", "mqtt_skip_name_check": "mqcn",
        "mqtt_known_authorities": "mqg", "ocpp_skip_verification": "ocppss",
        "ocpp_skip_name_check": "ocppcn", "ocpp_known_authorities": "ocppg",
        "mqtt": "mce", "mqtt_read_only": "mcr", "mqtt_discovery": "mhe", "modbus": "men",
        "modbus_swap_bytes": "msb", "modbus_swap_registers": "msr", "ocpp": "ocppe",
        "ocpp_rotate_phases": "ocppr", "ocpp_local_list": "ocppla",
        "ocpp_authorize_offline": "ocpplo", "ocpp_unknown_offline": "ocppao",
        "ocpp_same_card_stops": "orsch", "ocpp_stop_at_restart": "osr", "ocpp_remote_log": "ocpprl",
        "old_http_api": "hla", "cloud_api": "cae", "controller_search": "cmse",
    }.items()),
    SwitchSetting(name="local_api", key="hai", silences=False),
    # Only some chargers give these.
    SwitchSetting(name="local_api_over_wifi", key="hws", silences=False),
    SwitchSetting(name="local_api_login", key="hsa", silences=True),
    SwitchSetting(name="wifi_enabled", key="wen", silences=False),
    SwitchSetting(name="ground_check", key="nmo", inverted=True, installer=True),
    *(SwitchSetting(name=name, key=key, installer=True) for name, key in {
        "under_frequency_control": "ufe", "under_voltage_control": "uve", "slow_start": "rsre",
        "grid_protected": "pgr", "input_protected": "pdi"}.items()),
)

LOCK_WHEN = {"always_locked": 0, "locked_with_car": 1, "locked_while_charging": 2,
             "never_locked": 3}
SCHEDULE = {"off": 0, "allow": 1, "block": 2, "allow_from_grid": 3, "block_from_grid": 4}
RULES = "sch_rules"
"""The scheduler of firmware 60. The three schedules count while it has no rules."""
DAYS = {"weekdays": "sch_week", "saturday": "sch_satur", "sunday": "sch_sund"}

ISO_15118 = {"off": 0, "optional": 1, "forced": 2}

CHOICES: tuple[ChoiceSetting, ...] = (
    ChoiceSetting(name="mode", key="lmo", choices={"default": 3, "price": 4, "ready_by": 5},
                  everyday=True),
    ChoiceSetting(name="force", key="frc", choices={"neutral": 0, "off": 1, "on": 2},
                  everyday=True),
    ChoiceSetting(name="phases", key="psm", choices={"automatic": 0, "one": 1, "three": 2},
                  everyday=True),
    ChoiceSetting(name="cable_lock", key="ust", everyday=True, choices={
        "until_car_unplugged": 0, "until_charged": 1, "always": 2}),
    ChoiceSetting(name="access", key="acs", choices={"open": 0, "card_or_app": 1, "evcms": 2}),
    ChoiceSetting(name="button_changes_current", key="bac", choices=LOCK_WHEN),
    ChoiceSetting(name="button_starts_charging", key="sdp", choices=LOCK_WHEN),
    ChoiceSetting(name="button_resets_hotspot", key="bar", choices=LOCK_WHEN),
    ChoiceSetting(name="solar_rounding", key="frm", choices={
        "prefer_from_grid": 0, "default": 1, "prefer_to_grid": 2}),
    ChoiceSetting(name="load_balancing_type", key="loty", choices={
        "static": False, "dynamic": True}),
    ChoiceSetting(name="summer_time", key="tds", choices={
        "none": 0, "european": 1, "us": 2, "australian": 3}),
    ChoiceSetting(name="ocpp_meter_values", key="ocppcm", choices={
        "with_transaction": 0, "while_charging": 1}),
    ChoiceSetting(name="under_frequency_mode", key="ufm", choices={"nominal": 0, "actual": 1},
                  installer=True),
    # go-e's list and another project have two names for it.
    ChoiceSetting(name="iso_15118", key="iso2en", choices=ISO_15118, either=ChoiceSetting(
        name="iso_15118", key="iso2ena", choices=ISO_15118)),
    OrderSetting(name="phase_order", key="map", choices={
        "_".join(order): 0 for order in permutations("123")}),
    *(ChoiceSetting(name=f"schedule_{day}", key=key, path=("control",), choices=SCHEDULE,
                    overruled_by=RULES)
      for day, key in DAYS.items()),
)

TIMES: tuple[TimeSetting, ...] = (
    TimeSetting(name="ready_by", key="att", everyday=True),
    *(TimeSetting(name=f"schedule_{day}_{number + 1}_{edge}", key=key, path=("ranges", number, edge),
                  overruled_by=RULES)
      for day, key in DAYS.items() for number in range(2) for edge in ("begin", "end")),
)

COLOUR = r"#[0-9A-Fa-f]{6}"

CARDS = 10

TEXTS: tuple[TextSetting, ...] = (
    TextSetting(name="name", key="fna", pattern=r"[^\x00-\x1f]+"),
    TextSetting(name="car_type", key="ct"),
    TextSetting(name="time_zone_name", key="tzt"),
    TextSetting(name="hotspot_name", key="wan", pattern=r"[^\x00-\x1f]+", longest=32),
    TextSetting(name="ocpp_tariff_text", key="ocpptt", longest=200),
    *(TextSetting(name=name, key=key, pattern=COLOUR, longest=7) for name, key in {
        "colour_idle": "cid", "colour_waiting": "cwc", "colour_charging": "cch",
        "colour_finished": "cfi"}.items()),
    *(TextSetting(name=f"card_{number + 1}_name", key="cards", path=(number, "name"), sparse=True,
                  either=TextSetting(name=f"card_{number + 1}_name", key=f"c{number}n"))
      for number in range(CARDS)),
)

ADDRESS = r"([a-z]+://[^\s\x00-\x1f]+)?"
"""An address, or nothing to have none."""

PRIVATE_TEXTS: tuple[TextSetting, ...] = (
    TextSetting(name="mqtt_server", key="mcu", pattern=ADDRESS, longest=200, private=True),
    TextSetting(name="mqtt_topic", key="mtp", resets=True, pattern=r"[^\x00-\x1f]+/", longest=100, private=True),
    TextSetting(name="mqtt_discovery_topic", key="mht", resets=True, longest=100, private=True),
    TextSetting(name="ocpp_server", key="ocppu", pattern=ADDRESS, longest=200, private=True),
    TextSetting(name="ocpp_card", key="ocppd", private=True),
    TextSetting(name="load_balancing_group", key="log", private=True),
    TextSetting(name="hotspot_password", key="wak", longest=63, private=True),
)
"""Texts that can hold a password, a card or the serial number, or join a group of chargers."""


def _card_actions(number: int) -> tuple[Action, ...]:
    name, card = f"card_{number + 1}", (("cards", number), (f"c{number}n",))
    return (
        Action(name=f"{name}_activate", key="trx", value=number + 1, known_by=card),
        Action(name=f"{name}_learn", key="lrn", value=number, known_by=card),
        Action(name=f"{name}_delete", key="del", value=number, known_by=card),
        Action(name=f"{name}_reset_energy", key="cards", value=only(number, {"energy": 0}), known_by=card,
               either=Action(name=f"{name}_reset_energy", key=f"c{number}e", value=0)),
    )


ACTIONS: tuple[Action, ...] = (
    Action(name="activate", key="trx", value=0),
    Action(name="end_activation", key="trx", value=None),
    *(Action(name=name, key=key, value=None) for name, key in {
        "end_pause": "mcpea", "end_delay_scheduler_start": "rdbse",
        "end_delay_scheduler_stop": "rdese", "end_delay_price_start": "rdbfe",
        "end_delay_price_stop": "rdefe", "end_delay_after_outage": "rdree",
        "end_delay_after_plugging": "rdple"}.items()),
    ClockAction(name="set_clock", key="utc", value=None),
    *(action for number in range(CARDS) for action in _card_actions(number)),
    Action(name="restart", key="rst", value=True, known_by=(("rbt",),), restarts=True),
)

ALL: Sequence[Setting[float] | Setting[bool] | Setting[str] | Setting[time]] = (
    *NUMBERS, *SWITCHES, *CHOICES, *TIMES, *TEXTS)

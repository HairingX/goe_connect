"""The cars a charger knows, and what is set with each of them."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from ._settings import NotPossibleError

KEY = "ct"
PHASES = "psm"


@dataclass(frozen=True, kw_only=True, match_args=False)
class Car:
    """What one kind of car needs. A car that is not in the list is `standard`."""

    name: str
    own: str
    """The charger's name for it."""
    lowest_current: int = 6
    """A; below it the car does not charge."""
    can_pause: bool = True
    """Whether it charges again after the charger has held it back."""
    woken: bool = True
    """Whether it has to be woken after a pause, as if it was unplugged for a moment."""
    pause: int = 0
    """Seconds a pause has to last."""
    one_phase: bool = False
    """Whether it can charge on one phase only."""


STANDARD = "default"
"""The charger's name for a car that is not in the list."""

CARS: tuple[Car, ...] = (
    Car(name="standard", own=STANDARD, woken=False),
    Car(name="citroen_c_zero", own="citroenCZero"),
    Car(name="cupra_born", own="cupraBornStandard"),
    Car(name="cupra_born_alternative", own="cupraBornAlternative", pause=120),
    Car(name="dacia_spring", own="daciaSpring", woken=False, one_phase=True),
    Car(name="ford_explorer", own="fordExplorer", pause=120),
    Car(name="kia_soul", own="kiaSoul"),
    Car(name="mercedes", own="mercedes"),
    Car(name="mitsubishi_i_miev", own="MitsubishiImiev"),
    Car(name="opel_corsa_e", own="ecorsa"),
    Car(name="peugeot_ion", own="peugeotIon"),
    Car(name="porsche_taycan", own="porscheTaycan", pause=120),
    Car(name="renault_zoe", own="renaultZoe", lowest_current=10),
    Car(name="skoda_enyaq", own="SkodaEnyaq", pause=120),
    Car(name="ssangyong", own="ssangyong", woken=False),
    Car(name="vw_id_before_3_2", own="vwID3_2", can_pause=False, woken=False),
    Car(name="vw_id_3_2", own="vwID3_4"),
    Car(name="vw_id_5", own="vwID5"),
)


LONGEST_NAME = 64
"""Characters, as go-e says of the charger's name for a car."""
LONGEST_PAUSE = 3600
"""Seconds."""


def own_car(
    name: str, *, lowest_current: int = 6, can_pause: bool = True, woken: bool = False,
    pause: int = 0, one_phase: bool = False,
) -> Car:
    """A car its owner describes, for one that is not in the list or behaves otherwise.

    To the charger it is the standard car with other values: go-e's app stops working on a
    charger whose car has a name the app does not know. The name is the owner's alone.

    Raises:
        NotPossibleError: the name is empty, too long or that of a car in the list, or a number is
            outside what a charger takes.
    """
    name = name.strip()
    if not name or re.search(r"[\x00-\x1f]", name):
        raise NotPossibleError("name", "wrong_form")
    if len(name) > LONGEST_NAME:
        raise NotPossibleError("name", "too_long")
    if any(name.casefold() in (each.name.casefold(), each.own.casefold()) for each in CARS):
        raise NotPossibleError("name", "name_taken")
    if not 6 <= lowest_current <= 32:
        raise NotPossibleError("lowest_current", "out_of_range", low=6, high=32)
    if not 0 <= pause <= LONGEST_PAUSE:
        raise NotPossibleError("pause", "out_of_range", low=0, high=LONGEST_PAUSE)
    return Car(name=name, own=STANDARD, lowest_current=lowest_current, can_pause=can_pause,
               woken=woken, pause=pause, one_phase=one_phase)


def is_own(raw: Mapping[str, object]) -> bool:
    """Whether the car that is chosen has a name its owner gave it, which can be private."""
    own = raw.get(KEY)
    return isinstance(own, str) and bool(own) and car(raw) is None


def car(raw: Mapping[str, object]) -> Car | None:
    """The car of go-e's list that is chosen; None for a name that is not in it."""
    own = raw.get(KEY)
    if own == "":
        return CARS[0]
    return next((each for each in CARS
                 if isinstance(own, str) and own.casefold() == each.own.casefold()), None)


def fits(wanted: Car, raw: Mapping[str, object]) -> bool:
    """Whether the charger has the name and every value of this car, as after it was chosen."""
    return all(raw.get(key) == value for key, value in with_it(wanted, wanted).items())


def still(before: Car, raw: Mapping[str, object]) -> bool:
    """Whether a car of the owner's own that was chosen can still be the one the charger has.

    To the charger it is the standard car, on one phase when the car has only one. Its other values
    may have been changed since, as in go-e's app, without another car being chosen.
    """
    return car(raw) is CARS[0] and (not before.one_phase or raw.get(PHASES) == 1)


def with_it(wanted: Car, before: Car | None) -> dict[str, object]:
    """The charger's values to set for a car.

    The phases are the owner's own choice, so they are changed only for a car that has one phase,
    and left for the charger to choose after such a car.
    """
    values: dict[str, object] = {
        KEY: wanted.own, "mca": wanted.lowest_current, "acp": wanted.can_pause, "su": wanted.woken,
        "mcpd": wanted.pause * 1000}
    if wanted.one_phase:
        values[PHASES] = 1
    elif before is not None and before.one_phase:
        values[PHASES] = 0
    return values

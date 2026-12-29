"""The cars a charger knows, and what is set with each of them."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

KEY = "ct"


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


CARS: tuple[Car, ...] = (
    Car(name="standard", own="default", woken=False),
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


def car(raw: Mapping[str, object]) -> Car | None:
    """The car that is chosen; None for one that is not in the list."""
    own = raw.get(KEY)
    if own == "":
        return CARS[0]
    return next((each for each in CARS if isinstance(own, str) and own.casefold() == each.own.casefold()),
                None)


def with_it(wanted: Car, before: Car | None) -> dict[str, object]:
    """The charger's values to set for a car.

    The phases are the owner's own choice, so they are changed only for a car that has one phase,
    and set free again after it.
    """
    values: dict[str, object] = {
        KEY: wanted.own, "mca": wanted.lowest_current, "acp": wanted.can_pause, "su": wanted.woken,
        "mcpd": wanted.pause * 1000}
    if wanted.one_phase:
        values["psm"] = 1
    elif before is not None and before.one_phase:
        values["psm"] = 0
    return values

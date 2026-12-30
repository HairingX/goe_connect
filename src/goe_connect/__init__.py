"""go-e EV chargers, over their local HTTP API and their local websocket.

`Charger` reads a charger, says what it is doing and when it means to charge, and sets it. With a
`LiveClient` it has every value the moment the charger sends it, without asking. What can
be set is in `NUMBERS`, `SWITCHES`, `CHOICES`, `TIMES`, `TEXTS` and `PRIVATE_TEXTS`, what it can be
told to do in `ACTIONS`, and what else it tells in `DETAILS`. Which country, supplier and tariff a
price area is, and the unit of its prices, is in go-e's list of tariffs: `bundled_tariffs`.
"""
from importlib.metadata import version as _installed_version

from ._cars import CARS, Car, car
from ._charger import Charger, Reading
from ._client import (
    CannotConnectError,
    GoeClient,
    GoeError,
    NotAChargerError,
    NotTakenError,
    RefusedError,
    ResponseError,
)
from ._details import DETAILS, Detail, Kind
from ._firmware import newest, offered
from ._keys import redact, scrub, secrets, unnamed
from ._live import LiveClient, WrongPasswordError
from ._mapping import ValueChange, ValueMatch, changes, flatten, matches, restless
from ._plan import Block, ChargingPlan
from ._prices import Price
from ._rules import WEEKDAYS, Rule, rules
from ._settings import (
    ACTIONS,
    CHOICES,
    NUMBERS,
    PRIVATE_TEXTS,
    SWITCHES,
    TEXTS,
    TIMES,
    Action,
    ChoiceSetting,
    NotPossibleError,
    NumberSetting,
    OrderSetting,
    Setting,
    SwitchSetting,
    TextSetting,
    TimeSetting,
)
from ._state import CarState, ChargerError, ChargerState, Force, Mode, Reason, parse_state
from ._status import ChargingStatus, StatusTracker
from ._tariffs import (
    TARIFFS_URL,
    NotATariffListError,
    Tariff,
    Tariffs,
    bundled_tariffs,
    fetch_tariffs,
    parse_tariffs,
)
from ._survey import compare_forms, forms, lacking, not_understood

__version__ = _installed_version("goe_connect")
__all__ = [
    "ACTIONS",
    "CARS",
    "CHOICES",
    "DETAILS",
    "NUMBERS",
    "PRIVATE_TEXTS",
    "SWITCHES",
    "TEXTS",
    "TIMES",
    "WEEKDAYS",
    "Action",
    "Block",
    "CannotConnectError",
    "CarState",
    "Car",
    "Charger",
    "ChargerError",
    "ChargerState",
    "ChargingPlan",
    "ChargingStatus",
    "ChoiceSetting",
    "Detail",
    "Force",
    "GoeClient",
    "GoeError",
    "Kind",
    "LiveClient",
    "Mode",
    "NotAChargerError",
    "NotATariffListError",
    "NotPossibleError",
    "NotTakenError",
    "NumberSetting",
    "OrderSetting",
    "Price",
    "Reading",
    "Reason",
    "RefusedError",
    "Rule",
    "ResponseError",
    "Setting",
    "StatusTracker",
    "SwitchSetting",
    "TARIFFS_URL",
    "Tariff",
    "Tariffs",
    "TextSetting",
    "TimeSetting",
    "ValueChange",
    "ValueMatch",
    "WrongPasswordError",
    "bundled_tariffs",
    "car",
    "changes",
    "compare_forms",
    "fetch_tariffs",
    "flatten",
    "forms",
    "lacking",
    "matches",
    "newest",
    "not_understood",
    "offered",
    "parse_state",
    "parse_tariffs",
    "redact",
    "restless",
    "rules",
    "scrub",
    "secrets",
    "unnamed",
]

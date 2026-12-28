"""go-e EV chargers, over their local HTTP API.

`Charger` reads a charger, says what it is doing and when it means to charge, and sets it. What can
be set is in `NUMBERS`, `SWITCHES`, `CHOICES`, `TIMES` and `TEXTS`, what it can be told to do in
`ACTIONS`, and what else it tells in `DETAILS`.
"""
from importlib.metadata import version as _installed_version

from ._charger import Charger, Reading
from ._client import (
    CannotConnectError,
    GoeClient,
    GoeError,
    NotTakenError,
    RefusedError,
    ResponseError,
)
from ._details import DETAILS, Detail, Kind
from ._keys import redact, scrub, secrets, unnamed
from ._mapping import ValueChange, ValueMatch, changes, flatten, matches, restless
from ._plan import Block, ChargingPlan
from ._settings import (
    ACTIONS,
    CHOICES,
    NUMBERS,
    SWITCHES,
    TEXTS,
    TIMES,
    Action,
    ChoiceSetting,
    NumberSetting,
    Setting,
    SwitchSetting,
    TextSetting,
    TimeSetting,
)
from ._state import CarState, ChargerError, ChargerState, Force, Mode, Reason, parse_state
from ._status import ChargingStatus, StatusTracker

__version__ = _installed_version("goe_connect")
__all__ = [
    "ACTIONS",
    "CHOICES",
    "DETAILS",
    "NUMBERS",
    "SWITCHES",
    "TEXTS",
    "TIMES",
    "Action",
    "Block",
    "CannotConnectError",
    "CarState",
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
    "Mode",
    "NotTakenError",
    "NumberSetting",
    "Reading",
    "Reason",
    "RefusedError",
    "ResponseError",
    "Setting",
    "StatusTracker",
    "SwitchSetting",
    "TextSetting",
    "TimeSetting",
    "ValueChange",
    "ValueMatch",
    "changes",
    "flatten",
    "matches",
    "parse_state",
    "redact",
    "restless",
    "scrub",
    "secrets",
    "unnamed",
]

"""go-e EV chargers, over their local HTTP API.

`Charger` reads a charger and says what it is doing, and when it means to charge. It never
changes anything on the charger.
"""
from importlib.metadata import version as _installed_version

from ._charger import Charger, Reading
from ._client import CannotConnectError, GoeClient, GoeError, ResponseError
from ._keys import redact, scrub, secrets, unnamed
from ._mapping import ValueChange, ValueMatch, changes, flatten, matches, restless
from ._plan import Block, ChargingPlan
from ._state import CarState, ChargerError, ChargerState, Force, Mode, Reason, parse_state
from ._status import ChargingStatus, StatusTracker

__version__ = _installed_version("goe_connect")
__all__ = [
    "Block",
    "CannotConnectError",
    "CarState",
    "Charger",
    "ChargerError",
    "ChargerState",
    "ChargingPlan",
    "ChargingStatus",
    "Force",
    "GoeClient",
    "GoeError",
    "Mode",
    "Reading",
    "Reason",
    "ResponseError",
    "StatusTracker",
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

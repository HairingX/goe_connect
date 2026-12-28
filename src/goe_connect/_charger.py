"""One charger, followed from reading to reading."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ._client import GoeClient, ResponseError
from ._plan import ChargingPlan
from ._state import KEYS, ChargerState, parse_state
from ._status import ChargingStatus, StatusTracker


@dataclass(frozen=True, kw_only=True, match_args=False)
class Reading:
    """A charger at one moment. Every value in it comes from the same answer."""

    state: ChargerState
    status: ChargingStatus | None
    car_connected: bool | None
    """Whether a car is on the cable, also while the charger pretends to unplug it."""

    @property
    def plan(self) -> ChargingPlan | None:
        """The charger's plan while it counts: with a car on the cable that is not done."""
        counts = self.car_connected and self.status is not ChargingStatus.DONE
        return self.state.plan if counts else None


class Charger:
    """Reads a charger, and works out what it is doing."""

    def __init__(self, client: GoeClient) -> None:
        """The charger the client reaches."""
        self._client = client
        self._tracker = StatusTracker()

    @property
    def host(self) -> str:
        """The charger's address, as it is reached."""
        return self._client.host

    async def update(self) -> Reading:
        """The charger as it is now.

        Raises:
            CannotConnectError: the charger could not be reached. Nothing older is given instead.
            ResponseError: what answered did not give a charger's values.
        """
        raw = await self._client.read(KEYS)
        state = parse_state(raw)
        if state.serial is None:
            raise ResponseError("the answer has no serial number")
        if "car" not in raw:
            raise ResponseError("it is another device of go-e's, not a charger")
        status = self._tracker.status(state)
        return Reading(state=state, status=status, car_connected=self._tracker.car_connected)

    async def read_everything(self) -> Mapping[str, object]:
        """Every value the charger has, also those not known here, in the charger's own form."""
        return await self._client.read()

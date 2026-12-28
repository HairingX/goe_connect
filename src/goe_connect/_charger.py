"""One charger, followed from reading to reading."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from time import monotonic

from ._client import CannotConnectError, GoeClient, NotTakenError, ResponseError
from ._details import DETAILS
from ._firmware import KEY as FIRMWARE_KEY
from ._firmware import offered
from ._plan import ChargingPlan
from ._settings import ACTIONS, ALL, Action, Setting
from ._state import KEYS, ChargerState, parse_state
from ._status import ChargingStatus, StatusTracker

MORE_KEYS = tuple(sorted(
    {FIRMWARE_KEY, *(one.key for one in (*ALL, *DETAILS)),
     *(str(one.known_by[0]) if one.known_by else one.key for one in ACTIONS)} - set(KEYS)))
"""What the settings, the actions and the details are read from, and the state is not."""

MORE_EVERY = 30.0
"""Seconds between readings of them: they seldom change, and every value loads the charger."""

TAKES = 5.0
"""Seconds a charger gets to show that it has taken a setting."""

LOOK_AGAIN = 0.5
"""Seconds between looking whether it has."""

INSTALLS = 900.0
"""Seconds a charger gets to download and install a firmware, and to start again."""

LOOK_AFTER_INSTALL = 10.0
"""Seconds between looking whether it has."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class Reading:
    """A charger at one moment. Its state, status and plan come from the same answer."""

    state: ChargerState
    status: ChargingStatus | None
    car_connected: bool | None
    """Whether a car is on the cable, also while the charger pretends to unplug it."""
    values: Mapping[str, object]
    """The charger's own values, for a setting or a detail to read. Those the state does not use
    are up to half a minute older."""

    @property
    def plan(self) -> ChargingPlan | None:
        """The charger's plan while it counts: with a car on the cable that is not done."""
        counts = self.car_connected and self.status is not ChargingStatus.DONE
        return self.state.plan if counts else None


class Charger:
    """Reads a charger, works out what it is doing, and sets it."""

    def __init__(self, client: GoeClient, *, clock: Callable[[], float] = monotonic) -> None:
        """The charger the client reaches; `clock` counts seconds."""
        self._client = client
        self._clock = clock
        self._tracker = StatusTracker()
        self._more: Mapping[str, object] = {}
        self._more_at: float | None = None
        self._setting = asyncio.Lock()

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
        now = self._clock()
        if self._more_at is None or now - self._more_at >= MORE_EVERY:
            self._more = await self._client.read(MORE_KEYS)
            self._more_at = now
        status = self._tracker.status(state)
        return Reading(state=state, status=status, car_connected=self._tracker.car_connected,
                       values={**self._more, **raw})

    async def set[T](self, setting: Setting[T], value: T) -> None:
        """Set one thing, and see that the charger has it.

        The next `update` reads every setting again.

        Raises:
            ValueError: this charger cannot be set to `value`. Nothing was sent.
            RefusedError: the charger said no.
            NotTakenError: it said yes, and some seconds later still has another value.
            CannotConnectError, ResponseError: as for `update`. Whether it was set is not known.
        """
        # What else is in the same value is read first, so two at once would undo each other.
        async with self._setting:
            raw: Mapping[str, object] = {}
            if setting.needs:
                raw = await self._client.read(setting.needs)
            wanted = setting.write(value, raw)
            self._more_at = None
            await self._client.write({setting.key: wanted})
            until = self._clock() + TAKES
            while not setting.same(value, now := setting.read(
                    await self._client.read((setting.key,)))):
                if self._clock() >= until:
                    raise NotTakenError(setting.name if setting.private else
                                        f"{setting.name}: set to {value}, and it is {now}")
                await asyncio.sleep(LOOK_AGAIN)

    async def run(self, action: Action) -> None:
        """Tell the charger to do something. That it said yes is all that is known afterwards.

        Raises:
            RefusedError: the charger said no.
        """
        self._more_at = None
        await self._client.write({action.key: action.sent()})

    async def install(self, version: str) -> None:
        """Install a firmware the charger offers, and wait until it runs it.

        Args:
            version: its number, such as `59.4`.

        Raises:
            ValueError: the charger does not offer it. Nothing was sent.
            RefusedError: the charger said no.
            NotTakenError: a quarter of an hour later it does not run it.
        """
        name = offered(await self._client.read((FIRMWARE_KEY,))).get(version)
        if name is None:
            raise ValueError(f"firmware {version} is not offered")
        await self._client.write({"oct": name})
        self._more_at = None
        until = self._clock() + INSTALLS
        while self._clock() < until:
            await asyncio.sleep(LOOK_AFTER_INSTALL)
            # It is off the network while it starts again.
            with suppress(CannotConnectError, ResponseError):
                if (await self._client.read(("fwv",))).get("fwv") == version:
                    return
        raise NotTakenError(f"firmware {version} is not running")

    async def send_power(
        self, *, grid: float, solar: float | None = None, battery: float | None = None
    ) -> None:
        """Tell the charger the house's power now, in W, for charging with surplus solar power.

        It has to be sent about every 5 seconds: the charger forgets it after about 10.

        Args:
            grid: taken from the grid; below 0 when power is fed in.
            solar: made by the panels.
            battery: given by the house's battery; below 0 while it charges.
        """
        power = {"pGrid": grid, "pPv": solar, "pAkku": battery}
        await self._client.write({
            "ids": {key: float(value) for key, value in power.items() if value is not None}})

    async def read_everything(self) -> Mapping[str, object]:
        """Every value the charger has, also those not known here, in the charger's own form."""
        return await self._client.read()

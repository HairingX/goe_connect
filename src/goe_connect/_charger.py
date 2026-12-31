"""One charger, followed from reading to reading."""
from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from time import time as seconds_since_1970
from typing import cast

from ._cars import KEY as CAR_KEY
from ._cars import CARS, Car, car, with_it
from ._client import (
    CannotConnectError,
    GoeClient,
    GoeError,
    NotAChargerError,
    NotTakenError,
    ResponseError,
)
from ._details import DETAILS
from ._firmware import KEY as FIRMWARE_KEY
from ._firmware import number, offered
from ._live import LiveClient
from ._plan import ChargingPlan
from ._prices import PRICE_LIST, Price, parse_prices
from ._rules import MOST_RULES, Rule, rules
from ._settings import (
    ACTIONS,
    ALL,
    NUMBERS,
    RULES,
    SWITCHES,
    Action,
    NotPossibleError,
    Setting,
    only,
)
from ._state import KEYS, ChargerState, parse_state
from ._status import ChargingStatus, StatusTracker

MORE_KEYS = tuple(sorted(
    {CAR_KEY, FIRMWARE_KEY, RULES, *(one.key for one in (*ALL, *DETAILS)),
     *(one.only_when[0] for one in DETAILS if one.only_when),
     *(one.either.key for one in ALL if one.either),
     *(one.either for one in DETAILS if one.either),
     *(str(place[0]) for one in ACTIONS for place in one.known_by or ((one.key,),))} - set(KEYS)))
"""What the settings, the actions and the details are read from, and the state is not."""

MORE_EVERY = 30.0
"""Seconds between readings of them: they seldom change, and every value loads the charger."""

NOT_COMPARED = frozenset({"scan"})
"""Values the websocket gives in another form than HTTP, so that the two never agree. `scan`, the
networks in reach: the websocket gave the last of 14 as an empty object (measured 2026-12-30 on a
go-eCharger_V5 with firmware 59.4), which is most likely a message that is cut short. Only their
number is read, and that was the same."""

EVERY_CHARGER = "rbt"
"""Asked for along with what a charger can lack, as an answer without any value is an error."""

NETWORKS = "wifis"

INTERNET_TIME = next(one for one in SWITCHES if one.name == "internet_time")
"""Whether the charger sets its clock from a time server."""

LOWEST_CURRENT = next(one for one in NUMBERS if one.name == "min_current")

TAKES = 5.0
"""Seconds a charger gets to show that it has taken a setting."""

LOOK_FOR_SYNC = 0.1
"""Seconds between looking whether it says that its clock is set, which it does only shortly."""

LOOK_AGAIN = 0.5
"""Seconds between looking whether it has."""

CROSS_CHECK_EVERY = 300.0
"""Seconds between comparing what the live connection has with what the charger answers over HTTP.
A live connection is not known to send every change, and one it did not send would stay old for as
long as the connection lasts."""

CHECK_AGAIN = 5.0
"""Seconds until values that differed are compared once more: the live ones may only be newer."""

NOT_PUSHED_AT_MOST = 5
"""How many values the live connection may leave out the changes of and still be read from. Those
are asked for over HTTP instead. A connection that leaves out more is taken to be broken, and the
charger is then asked for everything. `mmp`, the highest power measured, is one a go-eCharger_V5
with firmware 59.4 did not send while it charged (seen 2026-12-30)."""

CHECK_LATER = 30.0
"""Seconds until a comparison that got no answer over HTTP is tried again."""

SYNCHRONISES = 6.0
"""Seconds a charger gets to set its clock from a time server. It took 0.5 to 3.6 seconds on a
go-eCharger_V5 with firmware 59.4 (measured 2026-12-31)."""

SYNCHRONISED = 1
"""What the charger says for part of a second when it has set its clock."""

RESTARTS = 120.0
"""Seconds a charger gets to start again."""

INSTALLS = 900.0
"""Seconds a charger gets to download and install a firmware, and to start again."""

LOOK_AFTER_START = 5.0
"""Seconds between looking whether it has started again."""


@dataclass(frozen=True, kw_only=True, match_args=False)
class Reading:
    """A charger at one moment. Its state, status and plan come from the same answer, or from the
    values as the live connection had them at that moment."""

    state: ChargerState
    status: ChargingStatus | None
    car_connected: bool | None
    """Whether a car is on the cable, also while the charger pretends to unplug it."""
    values: Mapping[str, object]
    """The charger's own values, for a setting or a detail to read. Read over HTTP, those the
    state does not use are up to half a minute older."""

    @property
    def plan(self) -> ChargingPlan | None:
        """The charger's plan while it counts: with a car on the cable that is not done."""
        counts = self.car_connected and self.status is not ChargingStatus.DONE
        return self.state.plan if counts else None

    @property
    def prices(self) -> tuple[Price, ...] | None:
        """The prices the charger has now and plans by, the earliest first. Those that are over
        are not among them. None in a reading over HTTP: the charger only sends them over the
        live connection."""
        return parse_prices(self.values.get(PRICE_LIST))


class Charger:
    """Reads a charger, works out what it is doing, and sets it."""

    def __init__(
        self,
        client: GoeClient | None = None,
        *,
        live: LiveClient | None = None,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        """The charger the clients reach; `clock` counts seconds.

        Args:
            client: asks the charger over HTTP. It is set through it when there is one.
            live: follows the charger. While it has the charger's values they are read from it,
                and the charger is not asked. A charger without the HTTP API is set through it.

        Raises:
            ValueError: neither is given.
        """
        if client is not None:
            self._sets: GoeClient | LiveClient = client
        elif live is not None:
            self._sets = live
        else:
            raise ValueError("a charger needs a client")
        self._asks = client is not None
        """Whether the charger is set, and read without a live connection, over HTTP."""
        self._live = live
        self._judged = 0
        """The live connection, by its number, that was compared with what HTTP gives."""
        self.live_lacks: tuple[str, ...] = ()
        """The names of the values HTTP gave and the live connection did not have, when the two
        were compared last. With any, the live connection is not read from."""
        self.live_fault: str | None = None
        """Why the live connection is not read from though it lacks nothing: what it gave could
        not be read as a charger's values, or it did not have a change the charger had. Until the
        connection is made anew."""
        self.live_differs: tuple[str, ...] = ()
        """The names of the values whose changes this live connection was found not to send: they
        stayed the same over HTTP and stayed another over the live connection, or a setting was
        taken and not sent. They are asked for over HTTP every `MORE_EVERY` seconds, and all the
        others are still read from the connection. With more than `NOT_PUSHED_AT_MOST` of them the
        connection is not read from at all."""
        self._asked: Mapping[str, object] = {}
        """What HTTP gave last for the values the live connection does not send the changes of."""
        self._asked_at: float | None = None
        """When they were asked for, on the clock."""
        self.live_behind: tuple[str, ...] = ()
        """The names of the values that changed over HTTP between two looks and did not over the
        live connection. They may only be sent less often, so the connection is still read from."""
        self._distrusted = False
        """Whether a live connection was found unfit, and none was found fit since."""
        self._check_at = 0.0
        """When the live values are compared with HTTP next, on the clock."""
        self._looked: tuple[Mapping[str, object], Mapping[str, object]] | None = None
        """What HTTP and the live connection gave when values differed, until they are compared
        once more."""
        self._clock = clock
        self._tracker = StatusTracker()
        self._more: Mapping[str, object] = {}
        self._more_at: float | None = None
        self._sure_at: float | None = None
        self._ran = 0.0
        """ms the charger had run at the last reading."""
        self._changes = 0
        """How many times it was told to change, so that what was read meanwhile is not kept."""
        self._setting = asyncio.Lock()

    @property
    def host(self) -> str:
        """The charger's address, as it is reached."""
        return self._sets.host

    @property
    def live(self) -> bool:
        """Whether readings come from the live connection now, and so are not asked for.

        Beside an HTTP client a live connection is first compared with it, by the next `update`:
        it is read from only when it has every value HTTP gives.
        """
        live = self._live
        if live is None or not live.ready:
            return False
        return not self._asks or (
            self._judged == live.connections and not self.live_lacks and self.live_fault is None)

    def listen(self, heard: Callable[[], None]) -> Callable[[], None]:
        """Call `heard` when the live connection has a new value, and when it comes or is lost.

        `update` then gives the charger as it is, without asking it. Without a live client
        nothing is ever heard.

        Returns:
            What takes it away again.
        """
        return (lambda: None) if self._live is None else self._live.listen(heard)

    def _reads(self) -> GoeClient | LiveClient:
        """Where values are read now: the live connection while it has them."""
        return self._live if self._live is not None and self.live else self._sets

    async def _compare(self, asked: Mapping[str, object]) -> None:
        """See whether a live connection that is new has what HTTP gave."""
        live = self._live
        if live is None or not live.ready or self._judged == live.connections:
            return
        number, followed = live.connections, await live.read()
        self.live_lacks = tuple(sorted(set(asked) - set(followed)))
        self.live_fault, self.live_differs, self.live_behind = None, (), ()
        self._asked, self._asked_at = {}, None
        self._judged, self._distrusted = number, bool(self.live_lacks)
        self._looked, self._check_at = None, self._clock() + CROSS_CHECK_EVERY

    def _unfit(self, live: LiveClient, why: str) -> None:
        """Read no more from this live connection, beside HTTP."""
        self.live_fault = why
        self._judged, self._distrusted = live.connections, True

    def _not_pushed(
        self, live: LiveClient, keys: Iterable[str], asked: Mapping[str, object]
    ) -> None:
        """The connection did not send a change of `keys`, which HTTP gave as `asked`.

        They are asked for over HTTP from now on, and the rest is still read from the connection.
        One that leaves out more than a few is not read from any more.
        """
        self.live_differs = tuple(sorted({*self.live_differs, *keys}))
        if len(self.live_differs) > NOT_PUSHED_AT_MOST:
            self._unfit(live, f"did not have a change of: {', '.join(self.live_differs)}")
            return
        self._asked = {**self._asked, **{key: asked[key] for key in keys if key in asked}}
        self._asked_at = self._clock()

    async def _ask_for_what_is_not_pushed(self) -> None:
        """Ask over HTTP for the values the live connection does not send the changes of, when
        what was asked last is old enough. When HTTP does not answer, they have no value until it
        does: an older one is not given as the present one."""
        now = self._clock()
        if not self.live_differs or not self.live or (
                self._asked_at is not None and now - self._asked_at < MORE_EVERY):
            return
        self._asked_at = now
        try:
            answer = await self._sets.read((*self.live_differs, EVERY_CHARGER))
        except (CannotConnectError, ResponseError):
            self._asked = {}
            return
        self._asked = {key: answer[key] for key in self.live_differs if key in answer}

    def distrust_live(self, why: str) -> None:
        """Read no more from the live connection there is now, beside an HTTP client.

        For the one who reads the charger and finds a live reading wrong in a way this class
        cannot see. `live_fault` then tells `why`, which is to hold no value of the charger. The
        charger is asked over HTTP until the connection is made anew and has what HTTP gives.
        Without a live connection it does nothing.
        """
        if self._live is not None:
            self._unfit(self._live, why)

    def _misread(self, live: LiveClient, err: GoeError) -> None:
        """What the live connection gave was not a charger's values."""
        self._unfit(live, f"{type(err).__name__}: {err}")

    def _untried(self) -> LiveClient | None:
        """A live connection that has the charger's values and is not compared with HTTP yet, for
        when HTTP does not answer. None once a connection was found unfit: then only a comparison
        tells whether one can be read from."""
        live = self._live
        return None if live is None or not live.ready or self._distrusted else live

    async def _cross_check(self, live: LiveClient) -> None:
        """Compare the live values with what the charger answers over HTTP, when it is time.

        A value that is the same in two answers over HTTP, and another one in the live values both
        times, is a change the connection did not send: that value is asked for over HTTP from
        then on. Nothing else that was asked for is kept.
        """
        now = self._clock()
        if now < self._check_at:
            return
        try:
            asked = await self._sets.read((*KEYS, *MORE_KEYS))
            followed = await live.read()
        except (CannotConnectError, ResponseError):
            self._looked, self._check_at = None, now + CHECK_LATER
            return
        looked, self._looked = self._looked, None
        # What the connection is known not to send is asked for anyway, and was just now.
        skipped = NOT_COMPARED | set(self.live_differs)
        if self.live_differs:
            self._asked = {key: asked[key] for key in self.live_differs if key in asked}
            self._asked_at = now
        if looked is None:
            if any(key in followed and followed[key] != value for key, value in asked.items()
                   if key not in skipped):
                self._looked, self._check_at = (asked, followed), now + CHECK_AGAIN
            else:
                self.live_behind, self._check_at = (), now + CROSS_CHECK_EVERY
            return
        asked_before, followed_before = looked
        self._check_at = now + CROSS_CHECK_EVERY
        # Not sent: the live value is as it was, and HTTP gave another one both times.
        still = {key for key, value in asked.items()
                 if key not in skipped
                 and key in followed and key in followed_before and key in asked_before
                 and followed[key] == followed_before[key] != asked_before[key]
                 and followed[key] != value}
        differs = tuple(sorted(key for key in still if asked[key] == asked_before[key]))
        self.live_behind = tuple(sorted(still - set(differs)))
        if differs:
            self._not_pushed(live, differs, asked)

    async def update(self) -> Reading:
        """The charger as it is now.

        Raises:
            CannotConnectError: the charger could not be reached. Nothing older is given instead.
            ResponseError: what answered did not give a charger's values.
            WrongPasswordError: the live connection is the only one, and its password is not taken.
        """
        reads = self._reads()
        if isinstance(reads, LiveClient):
            if self._asks:
                await self._cross_check(reads)
                await self._ask_for_what_is_not_pushed()
            if not self._asks or self.live:
                try:
                    return await self._followed(reads)
                except (CannotConnectError, ResponseError) as err:
                    if not self._asks:
                        raise
                    # The charger is asked instead, now and until the connection is made anew.
                    self._misread(reads, err)
            reads = self._sets
        try:
            raw = await reads.read(KEYS)
        except (CannotConnectError, ResponseError):
            untried = self._untried()
            if untried is None:
                raise
            # Only for now: HTTP is asked first again, until the two have been compared.
            return await self._followed(untried)
        state = self._state(raw)
        now, changes = self._clock(), self._changes
        ran = raw.get("rbt")
        # After a restart the moments that were read before are on another clock.
        restarted = isinstance(ran, (int, float)) and ran < self._ran
        self._ran = ran if isinstance(ran, (int, float)) else 0.0
        if restarted or self._more_at is None or now - self._more_at >= MORE_EVERY:
            self._more = await reads.read(MORE_KEYS)
            self._more_at = now if changes == self._changes else None
        values = {**self._more, **raw}
        await self._compare(values)
        if self._live is not None and self.live:
            # The live connection came meanwhile, and what it has is newer than what was asked for.
            try:
                return await self._followed(self._live)
            except (CannotConnectError, ResponseError) as err:
                self._misread(self._live, err)
        return self._reading(state, values)

    async def _followed(self, live: LiveClient) -> Reading:
        """The charger as the live connection has it: every value from the same moment, and none
        of them asked for."""
        values = await live.read()
        if self._asks and self.live_differs:
            # The connection's own value of them is old.
            values = {**{key: value for key, value in values.items()
                         if key not in self.live_differs}, **self._asked}
        # What was asked for before is older than what a later reading over HTTP may show.
        # Nor is an age from before a change still the age of anything.
        self._more_at = self._sure_at = None
        return self._reading(self._state(values), values)

    def _reading(self, state: ChargerState, values: Mapping[str, object]) -> Reading:
        status = self._tracker.status(state)
        return Reading(state=state, status=status, car_connected=self._tracker.car_connected,
                       values=values)

    @staticmethod
    def _state(raw: Mapping[str, object]) -> ChargerState:
        state = parse_state(raw)
        if state.serial is None:
            raise NotAChargerError("the answer has no serial number, sse")
        if "car" not in raw:
            raise NotAChargerError("the answer has no car, as from another device of go-e's")
        return state

    async def set[T](self, setting: Setting[T], value: T) -> None:
        """Set one thing, and see that the charger has it.

        The next `update` has it. What else changed with it can take half a minute to show.

        Raises:
            NotPossibleError: this charger cannot be set to `value`. Nothing was sent.
            RefusedError: the charger said no.
            NotTakenError: it said yes, and some seconds later still has another value.
            CannotConnectError, ResponseError: as for `update`. Whether it was set is not known.
        """
        # What else is in the same value is read first, so two at once would undo each other.
        async with self._setting:
            raw: Mapping[str, object] = {}
            if setting.needs:
                raw = await self._sets.read((*setting.needs, EVERY_CHARGER))
            there, wanted = setting.on(raw), setting.write(value, raw)
            # Over the live connection it goes on answering, and is seen to have taken it.
            if setting.silences is not None and value == setting.silences and self._asks:
                # It can stop answering before it has said yes.
                with suppress(CannotConnectError):
                    await self._write(there.key, wanted)
                await self._silent(setting.name)
                return
            await self._write(there.key, wanted)
            await self._taken((there.key,), lambda now: setting.same(value, there.read(now)),
                              setting.name)

    async def read_rules(self) -> tuple[Rule | None, ...] | None:
        """The rules of the scheduler of firmware 60 as they are now; None without the scheduler."""
        return rules(await self._reads().read((RULES, EVERY_CHARGER)))

    async def set_car(self, wanted: Car) -> None:
        """Choose a car of `CARS`, and set what it needs: its lowest current, and how it is paused.

        Raises:
            NotPossibleError: the car is not one of `CARS`, whose names go-e's app knows; this
                charger does not know cars, or may not go as low as the car's lowest current.
                Nothing was sent.
            RefusedError: the charger said no to some of it, and may have taken the rest.
            NotTakenError: it said yes, and some seconds later still has other values.
        """
        if wanted not in CARS:
            raise NotPossibleError("car", "no_choice")
        async with self._setting:
            raw = await self._sets.read((CAR_KEY, *LOWEST_CURRENT.needs, EVERY_CHARGER))
            if CAR_KEY not in raw:
                raise NotPossibleError("car", "not_there")
            LOWEST_CURRENT.write(wanted.lowest_current, raw)
            values = with_it(wanted, car(raw))
            self._changes += 1
            self._sure_at, self._more_at = self._more_at, None
            await self._sets.write(values)
            await self._taken(tuple(values), lambda now: all(
                now.get(key) == value for key, value in values.items()), "car")

    async def sync_clock(self) -> bool:
        """Let the charger set its clock from its time server now, which needs the internet.

        It does so when the time server is turned on, so it is turned off and on again. A charger
        that had it off has it off afterwards too.

        Returns:
            Whether the charger was seen to say that its clock is set. It says so for part of a
            second, which is missed about one time in four, so False does not mean that it failed.

        Raises:
            NotPossibleError: the charger has no time server to set its clock from.
            RefusedError, NotTakenError, CannotConnectError, ResponseError: as for `set`.
        """
        before = INTERNET_TIME.read(await self._sets.read((INTERNET_TIME.key, EVERY_CHARGER)))
        if before is None:
            raise NotPossibleError(INTERNET_TIME.name, "not_there")
        try:
            await self.set(INTERNET_TIME, False)
        finally:
            # Also when it was not seen to be off: it is not left without its time server.
            await self.set(INTERNET_TIME, True)
        try:
            return await self._synchronised()
        finally:
            if not before:
                await self.set(INTERNET_TIME, False)

    async def _synchronised(self) -> bool:
        """Look for the charger to say that its clock is set."""
        until = self._clock() + SYNCHRONISES
        while self._clock() < until:
            with suppress(CannotConnectError, ResponseError):
                if (await self._sets.read(("tsss", EVERY_CHARGER))).get("tsss") == SYNCHRONISED:
                    return True
            await asyncio.sleep(LOOK_FOR_SYNC)
        return False

    async def clock_ahead(self) -> float | None:
        """How many seconds the charger's clock is ahead of this computer's; below 0 when it is
        behind. None when it does not tell its time.

        The charger is asked, also while it is followed live, so that this also tells whether its
        HTTP API answers. Its clock is compared with the middle of the time the answer took.

        Raises:
            CannotConnectError, ResponseError: as for `update`.
        """
        asked = seconds_since_1970()
        told = (await self._sets.read(("utc", EVERY_CHARGER))).get("utc")
        middle = (asked + seconds_since_1970()) / 2
        try:
            clock = datetime.fromisoformat(told) if isinstance(told, str) else None
        except ValueError:
            return None
        return None if clock is None else clock.replace(tzinfo=UTC).timestamp() - middle

    async def _silent(self, what: str) -> None:
        """Wait until the charger no longer answers with its values."""
        until = self._clock() + TAKES
        while True:
            try:
                await self._sets.read((EVERY_CHARGER,))
            except (CannotConnectError, ResponseError):
                return
            if self._clock() >= until:
                raise NotTakenError(what)
            await asyncio.sleep(LOOK_AGAIN)

    async def read_networks(self) -> tuple[str, ...]:
        """The name of the Wi-Fi network in each of the charger's places, empty for none."""
        found = (await self._reads().read((NETWORKS, EVERY_CHARGER))).get(NETWORKS)
        places = cast(list[object], found) if isinstance(found, list) else []
        names = [cast(Mapping[str, object], place).get("ssid") if isinstance(place, dict) else None
                 for place in places]
        return tuple(name if isinstance(name, str) else "" for name in names)

    async def set_network(self, place: int, name: str, password: str = "") -> None:
        """Let the charger use a Wi-Fi network, or forget the one in a place.

        A charger that loses its network can only be reached at the charger itself, by its hotspot.

        Args:
            place: which of the places, from 1.
            name: the network's name; empty to forget it.

        Raises:
            NotPossibleError: there is no such place, or the two are too long. Nothing was sent.
            RefusedError: the charger said no.
            NotTakenError: it said yes, and some seconds later has another name there.
            CannotConnectError: it no longer answers. It may be changing to the new network.
        """
        async with self._setting:
            places = len(await self.read_networks())
            if not 1 <= place <= places:
                raise NotPossibleError("network", "out_of_range", low=1, high=places)
            if name:
                await self._write(NETWORKS, only(place - 1, {"ssid": name, "key": password}))
            else:
                await self._write("delw", place - 1)
            until = self._clock() + TAKES
            while (await self.read_networks())[place - 1] != name:
                if self._clock() >= until:
                    raise NotTakenError("network")
                await asyncio.sleep(LOOK_AGAIN)

    async def set_card_number(self, card: int, number: str) -> None:
        """Give a card its number, for a card that is not there to be learned.

        That the charger said yes is all that is known afterwards. Over the live connection alone, a yes to the signed message around it is taken as a yes
        when the charger says nothing of the value itself, and it is not read back.

        Args:
            card: which of the charger's cards, from 1.
            number: the number the card gives when it is read.

        Raises:
            NotPossibleError: there is no such card, or it is no number. Nothing was sent.
            RefusedError: the charger said no.
        """
        if not re.fullmatch(r"[0-9A-Fa-f]{4,32}", number):
            raise NotPossibleError("card", "wrong_form")
        async with self._setting:
            single = f"c{card - 1}i"
            raw = await self._sets.read(("cards", single, EVERY_CHARGER))
            cards = raw.get("cards")
            if isinstance(cards, list) and 1 <= card <= len(cast(list[object], cards)):
                await self._write("cards", only(card - 1, {"rfid": number}))
            elif raw.get(single) is not None:
                await self._write(single, number)
            else:
                raise NotPossibleError("card", "not_there")

    async def set_rule(self, number: int, rule: Rule | None) -> None:
        """Set one rule of the scheduler of firmware 60, or take it away.

        Args:
            number: which one, from 1. One more than there are adds it.
            rule: None takes it away, and those after it move one up.

        Raises:
            NotPossibleError: the charger has no such scheduler or no such rule, or its rules
                together are longer than a request has room for. Nothing was sent.
            RefusedError: the charger said no.
            NotTakenError: it said yes, and some seconds later still has other rules.
        """
        async with self._setting:
            found = (await self._sets.read((RULES, EVERY_CHARGER))).get(RULES)
            if not isinstance(found, list):
                raise NotPossibleError("schedule", "not_there")
            wanted = list(cast(list[object], found))
            last = len(wanted) if rule is None else min(len(wanted) + 1, MOST_RULES)
            if not 1 <= number <= last:
                raise NotPossibleError("schedule", "out_of_range", low=1, high=last)
            wanted[number - 1:number] = [] if rule is None else [rule.write()]
            await self._write(RULES, wanted)
            await self._taken((RULES,), lambda now: now.get(RULES) == wanted, "schedule")

    async def _taken(
        self, keys: tuple[str, ...], done: Callable[[Mapping[str, object]], bool], what: str
    ) -> None:
        """Wait until the charger has what it was set to, and keep that for the next reading."""
        until = self._clock() + TAKES
        # What the live connection is known not to send is looked for where it is.
        asked = self._asks and not set(keys).isdisjoint(self.live_differs)
        while not done(now := await (reads := self._sets if asked else self._reads()).read(keys)):
            if self._clock() >= until:
                # A live connection is not known to send every change, so the charger is asked.
                live = reads if self._asks and isinstance(reads, LiveClient) else None
                if live is None or not done(now := await self._sets.read(keys)):
                    raise NotTakenError(what)
                # It did not send this one: it is asked for from now on.
                self._not_pushed(live, keys, now)
                break
            await asyncio.sleep(LOOK_AGAIN)
        if asked:
            self._asked = {**self._asked,
                           **{key: now[key] for key in keys if key in self.live_differs and key in now}}
        self._changes += 1
        self._more, self._more_at = {**self._more, **now}, self._sure_at

    async def _write(self, key: str, value: object) -> None:
        self._changes += 1
        # Until it is seen to be taken, nothing that was read before is sure.
        self._sure_at, self._more_at = self._more_at, None
        await self._sets.write({key: value})

    async def run(self, action: Action) -> None:
        """Tell the charger to do something.

        That it said yes is all that is known afterwards, but for a restart, which is waited for.
        Over the live connection alone, a yes to the signed message around it is taken as a yes
        when the charger says nothing of the value itself, and it is not read back.

        Raises:
            RefusedError: the charger said no.
            NotTakenError: it did not start again within two minutes.
        """
        raw = await self._reads().read((action.key, "rbt"))
        there = action.on(raw)
        if not action.restarts:
            await self._write(there.key, there.sent())
            return
        # It may start again before it has answered.
        with suppress(CannotConnectError):
            await self._write(there.key, there.sent())
        ran = raw.get("rbt")
        await self._started(RESTARTS, "rbt", lambda now: isinstance(now, int) and isinstance(ran, int)
                            and now < ran, action.name)

    async def _started(
        self, seconds: float, key: str, done: Callable[[object], bool], what: str
    ) -> None:
        """Wait until a charger that starts again gives a `key` that is `done`."""
        until = self._clock() + seconds
        while self._clock() < until:
            await asyncio.sleep(LOOK_AFTER_START)
            # It is off the network meanwhile.
            with suppress(CannotConnectError, ResponseError):
                if done((await self._reads().read((key,))).get(key)):
                    return
        raise NotTakenError(what)

    async def install(self, version: str) -> None:
        """Install a firmware the charger offers, and wait until it runs it.

        Args:
            version: its number, such as `59.4`.

        Raises:
            NotPossibleError: the charger does not offer it. Nothing was sent.
            RefusedError: the charger said no.
            NotTakenError: a quarter of an hour later it does not run it.
        """
        name = offered(await self._reads().read((FIRMWARE_KEY,))).get(version)
        if name is None:
            raise NotPossibleError("firmware", "not_there")
        await self._write("oct", name)
        await self._started(INSTALLS, "fwv", lambda now: number(str(now)) == version, "firmware")

    async def send_power(
        self, *, grid: float, solar: float | None = None, battery: float | None = None
    ) -> None:
        """Tell the charger the house's power now, in W, for charging with surplus solar power.

        It has to be sent about every 5 seconds. Send a `grid` of 0 when no more will come, as the
        charger may go on with the last numbers.
        Over the live connection alone, a yes to the signed message around it is taken as a yes
        when the charger says nothing of the value itself, and it is not read back.

        Args:
            grid: taken from the grid; below 0 when power is fed in.
            solar: made by the panels.
            battery: given by the house's battery; below 0 while it charges.
        """
        power = {"pGrid": grid, "pPv": solar, "pAkku": battery}
        await self._sets.write({
            "ids": {key: float(value) for key, value in power.items() if value is not None}})

    async def read_everything(self) -> Mapping[str, object]:
        """Every value the charger has, also those not known here, in the charger's own form."""
        return await self._reads().read()

# goe_connect

An async Python library for go-e EV chargers, over the charger's local HTTP API and its local
websocket. It says what the charger is doing, when it means to charge, and every value it has, the
moment it changes, and it sets the charger.

It is what the Home Assistant integration
[go-e Connect](https://github.com/HairingX/ha_goe_connect) is built on.

## Chargers

| Charger | Tested on a real one |
|---|---|
| Gemini 2.0 and Gemini flex 2.0 (V5) | yes, with firmware 59.4 |
| Gemini and Gemini flex (V4) | no |
| HOME+ and HOMEfix (V3) | no |
| CORE and PRO | no |

The local HTTP API is off until it is switched on in go-e's app. The websocket is tested on the
simulated charger only: go-e does not document it, and
[what is known of it](https://github.com/HairingX/goe_connect/blob/main/docs/protocol.md) comes from
other projects.

## Use

```python
import asyncio

import aiohttp

from goe_connect import Charger, GoeClient


async def main() -> None:
    async with aiohttp.ClientSession() as session:
        charger = Charger(GoeClient(session, "192.0.2.10"))
        reading = await charger.update()
        print(reading.status, reading.state.power, "W")
        if (plan := reading.plan) is not None:
            print("charges from", plan.start, "for", plan.charging_time)


asyncio.run(main())
```

Keep one `Charger` and call `update()` again and again: it remembers that a car is full, which the
charger itself does not.

- `Reading.status` tells waiting for cheaper power from done. The charger's own car state says
  "complete" for both.
- `Reading.prices` is the charger's own list of prices, which it plans by: a `Price` with
  `start`, `end` and `price` for each hour or quarter that is not over, in the unit of the tariff.
  The charger only sends it over the live connection, so it is None in a reading over HTTP. When
  the last one ends tells whether the charger has the next day's prices yet.
- `Reading.plan` is the charger's own plan in the ready-by mode, Daily Trip in go-e's app: the
  hours it has chosen, how long it means to charge, and the deadline.
- A value the charger did not give is `None`. Nothing from an earlier reading is filled in.

## Following the charger

Asked over HTTP, a charger is as new as the last question. Over its websocket it sends every value
once and then each change, about once a second:

```python
from goe_connect import Charger, GoeClient, LiveClient


async def follow(session: aiohttp.ClientSession) -> None:
    live = LiveClient(session, "192.0.2.10", "the charger's password")
    charger = Charger(GoeClient(session, "192.0.2.10"), live=live)
    await live.start()

    def changed() -> None:
        print("something changed, live" if charger.live else "the connection is lost")

    charger.listen(changed)
    reading = await charger.update()   # asked once, to see that the connection lacks nothing
    reading = await charger.update()   # from what the charger sent; it is not asked
    ...
    await live.stop()
```

- The password is the charger's own, the one that is set in go-e's app. A charger without one is
  followed without.
- Beside a `GoeClient`, the first `update()` of each connection asks over HTTP and compares: a
  connection that lacks a value HTTP gives is not read from, and `charger.live_lacks` names them.
  A live reading that fails is asked for over HTTP instead; `charger.live_fault` tells why.
  Until it is compared, a connection is read from only in an `update()` that HTTP does not answer,
  and not at all once one was found unfit.
- Beside a `GoeClient`, the live values are compared with HTTP every 5 minutes, at an `update()`.
  A value that stays one thing over HTTP and another over the connection was not sent: that value
  is then asked for over HTTP every 30 seconds, until the connection is made anew, and
  `charger.live_differs` names such values. Everything else is still read from the connection.
  The same holds for a setting that was taken and did not show in the live values. A connection
  that leaves out more than 5 values is not read from at all: the charger is then asked for
  everything over HTTP. A value that is asked for has no value while HTTP does not answer.
  `charger.live_behind` names values that only came late. `charger.distrust_live(why)` stops the
  reading from a connection for a reader that finds a live reading wrong itself. Apart from the
  values in `live_differs`, nothing asked for is put into a live reading, and what `set()` writes
  back is always asked for first.
- `start()` returns when every value is there, or raises: `CannotConnectError`, `WrongPasswordError`,
  or `ResponseError` for a charger that connects and does not send its values.
- A connection that is lost, or silent for 15 seconds, is made again by itself: after 5 seconds, and
  after twice as long each time until one has held for a minute, up to 5 minutes. Its values are
  thrown away at once: `update()` then asks over HTTP, as without a `LiveClient`, and with a
  `LiveClient` alone it raises `CannotConnectError`. Nothing old is ever given as new.
- A password that is no longer taken ends the following; `update()` and `set()` go on over HTTP.
- What a charger does on the websocket can be read from the client: `longest_silence`,
  `not_understood`, `writes_answered`, `writes_answered_around`, `writes_unanswered` and
  `full_status_keys`. None of them holds a value of the charger.
- With a `GoeClient` the charger is set over HTTP, and the change is seen on the websocket. With a
  `LiveClient` alone, as for a charger without the HTTP API, it is set over the websocket.

## Setting the charger

```python
from goe_connect import NUMBERS, Charger

CURRENT = next(setting for setting in NUMBERS if setting.name == "charging_current")


async def slower(charger: Charger) -> None:
    reading = await charger.update()
    print("now", CURRENT.read(reading.values), "of", CURRENT.highest(reading.values), "A")
    await charger.set(CURRENT, 10)
```

- What can be set is in `NUMBERS`, `SWITCHES`, `CHOICES`, `TIMES` and `TEXTS`, each with its limits
  and unit. `exists()` tells whether a charger has it.
- `Charger.set()` returns when the charger has the new value. A value the charger cannot have is a
  `NotPossibleError` and is not sent; `RefusedError` has the charger's own words, and `NotTakenError` is a
  charger that said yes and changed nothing.
- `PRIVATE_TEXTS` are set the same way. They can hold a password or join a group of chargers, so
  they are apart from what can be shown.
- `Charger.run()` does one of `ACTIONS`, such as ending a pause or learning a card.
- `Charger.install()` installs a firmware from `offered()`; `newest()` is the newest finished one.
- `Charger.send_power()` tells the charger the house's power, for charging with surplus solar power.
- `Charger.set_car()` chooses one of `CARS`, and sets what that car needs; `car()` tells which it is.
  It takes no other car: go-e's app stops working on a charger whose car has a name the app does not know.
- `Charger.set_network()` and `set_card_number()` set a Wi-Fi network and the number of a card.
- A setting with `installer` protects lives or is set by the rules of the grid, such as the ground check.
  Show it to electricians only.
- `DETAILS` are the values to be read.

## The price area

A charger with flexible prices has only a number for where its prices come from: the setting
`price_area`. go-e's app shows it as a country, a supplier and a tariff, from a list go-e publishes.
A copy of that list comes with this package, so it is there without the internet:

```python
from goe_connect import bundled_tariffs, fetch_tariffs

known = bundled_tariffs()
tariff = known.get(240)   # country "DK", supplier, name, and unit "øre/kWh"
known = known.with_newer(await fetch_tariffs(session))   # go-e's present list, on top
```

- `Tariff.unit` is what the charger's price limit and present price are counted in. go-e writes the
  Swedish öre for Denmark and Norway too; here it is øre for those two.
- `Tariffs.countries()`, `suppliers()` and `of()` are the three steps of choosing one; set its `id`
  as `price_area`.
- `fetch_tariffs()` raises when go-e's server does not answer with its list. Put what it gives on
  those already known with `with_newer()`: a tariff go-e has taken off its list stays, as a charger
  can still be set to it.

## The charger's clock

The charger plans the cheap hours by its own clock.

- `Charger.clock_ahead()` asks how many seconds it is ahead of this computer's. It always asks over
  HTTP when there is a `GoeClient`, so it also tells whether the HTTP API answers.
- `Charger.sync_clock()` lets the charger set it from its time server now, which needs the internet.
  It returns whether the charger was seen to say so, which it does for part of a second only: False
  does not mean that it failed.
- The action `set_clock` writes this computer's time to it, without the internet.

## Finding out what a value means

A charger has more values than are understood here. `Charger.read_everything()` gives them all, and:

- `unnamed()` lists those that go-e's lists do not name.
- `matches()` finds the values that can be what go-e's app shows, such as `"8.1 kWh"` or `"06:00"`.
- `changes()` shows what is different after one thing was changed in go-e's app; `restless()` finds
  the clocks that change by themselves.
- `not_understood()` lists what this library should know and could not read, and `lacking()` what the
  charger does not have. `forms()` and `compare_forms()` show what a new firmware changed.
- `redact()` takes out what is private, such as networks, cards and the serial number, before the
  values are shared. `scrub()` does the same to a text its owner wrote, with `secrets()`.

## Tests

`goe_connect.testing` has a simulated charger that answers over HTTP as a real one was measured to,
and speaks the websocket as it is reported to.

```bash
pip install -e . -r requirements-test.txt
pyright
python -m pytest --cov
```

## License

MIT, see [LICENSE](https://github.com/HairingX/goe_connect/blob/main/LICENSE).

This project is not affiliated with go-e.

# goe_connect

An async Python library for go-e EV chargers, over the charger's local HTTP API. It says what the
charger is doing, when it means to charge, and every value it has, and it sets the charger.

It is what the Home Assistant integration
[go-e Connect](https://github.com/HairingX/ha_goe_connect) is built on.

## Chargers

| Charger | Tested on a real one |
|---|---|
| Gemini 2.0 and Gemini flex 2.0 (V5) | yes, with firmware 59.4 |
| Gemini and Gemini flex (V4) | no |
| HOME+ and HOMEfix (V3) | no |
| CORE and PRO | no |

The local HTTP API is off until it is switched on in go-e's app.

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
- `Reading.plan` is the charger's own plan in the ready-by mode, Daily Trip in go-e's app: the
  hours it has chosen, how long it means to charge, and the deadline.
- A value the charger did not give is `None`. Nothing from an earlier reading is filled in.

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
- `Charger.set_car()` chooses one of `CARS`, and sets what that car needs. `car()` tells which it is,
  and `own_car()` describes one that is not in the list. To the charger that is the standard car with
  other values, as go-e's app stops working with a name it does not know; `fits()` tells whether the
  charger has a car's values.
- `Charger.set_network()` and `set_card_number()` set a Wi-Fi network and the number of a card.
- A setting with `installer` protects lives or is set by the rules of the grid, such as the ground check.
  Show it to electricians only.
- `DETAILS` are the values to be read.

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

`goe_connect.testing` has a simulated charger that answers as a real one was measured to.

```bash
pip install -e . -r requirements-test.txt
pyright
python -m pytest --cov
```

## License

MIT, see [LICENSE](https://github.com/HairingX/goe_connect/blob/main/LICENSE).

This project is not affiliated with go-e.

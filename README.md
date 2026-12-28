# goe_connect

An async Python library for go-e EV chargers, over the charger's local HTTP API. It says what the
charger is doing, when it means to charge, and every value it has.

It only reads: nothing is ever changed on the charger.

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

## Finding out what a value means

A charger has more values than are understood here. `Charger.read_everything()` gives them all, and:

- `unnamed()` lists those that go-e's lists do not name.
- `matches()` finds the values that can be what go-e's app shows, such as `"8.1 kWh"` or `"06:00"`.
- `changes()` shows what is different after one thing was changed in go-e's app; `restless()` finds
  the clocks that change by themselves.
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

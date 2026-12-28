# What is known of the charger

For each point: **measured** on a go-eCharger V5 with firmware 59.4, **stated** by go-e in its lists
of values or by its staff in the issues of
[go-eCharger-API-v2](https://github.com/goecharger/go-eCharger-API-v2), **reported** by an owner of
another charger there or in another project, or **assumed**. *Manual* is go-e's installation and
operating manual for Gemini and Gemini 2.0, version 1.2, which names V5 the Gemini 2.0 series. Numbers such as #121 are issues of
go-eCharger-API-v2.

## Reading

- `GET /api/status` gives every value by its key; `?filter=a,b` only those named. A V5 gives 265
  values in under half a second (measured). go-e advises to name the values, as all of them load the
  charger (stated).
- The API is off until it is switched on in go-e's app; then it answers 404 (stated, #294). With
  firmware 60.1 to 60.3 it has also stopped answering after minutes or hours (reported, #287).
- A charger that lacks a value it is asked for answers **400 with all the others** in the body: a
  CORE has no `lbp`, a PRO had no `cbl`, and asking a PRO for everything did it too (reported, #312).
- A charger with a mobile connection only has no address on the local network (stated, manual: Modbus
  and MQTT need Wi-Fi for that reason).
- Before firmware 51.4 the filter had another form (stated).

## What the charger is doing

- `car` 4, complete, only says that a connected car takes no power. With `alw` false the charger has
  stopped it; with `alw` true the car is finished (stated, #121). Measured the same.
- The manual's lights are the same states: green is completed, blinking blue is waiting for the
  scheduler or for cheaper power, blue with two moving white lights is activation required, and
  yellow is waiting for the car (stated).
- `modelStatus` is the reason. The numbers 36 to 41 came with firmware 60.3 and 60.4 (stated).
- A car takes up to 22 s to draw the power it is offered (measured, nine starts). Within 60 s after
  the reason changed, a car that takes nothing is therefore taken to be starting.
- The charger does not know that a car is full. It goes on waiting for its next hour, offers power
  again, and the car takes none (measured 2026-12-19 and 21; reported, #260).
- The charger can say for about 10 s that no car is connected while it pretends to unplug it, as when
  it changes phases (reported, #248). It gives the same reason for some seconds with no car at all
  (measured 2026-12-27).
- `lmsc` is when the reason last changed, in ms on the clock of `rbt`, the time since the charger
  started (measured).
- `err` above 10 is numbered differently in go-e's older list. The lists from 59.4 on agree. In which
  version it changed is not known; 59 is assumed.

## The plan, `atp`

go-e calls it `nextTripPlanData` and explains none of it.

- In Daily Trip the charger selects the cheapest hours until the energy set is reached within the time
  set, without a price limit; it can then go on below a price limit (stated, manual).
- `utc` is the ready-by time in UTC: it is `local` with its time zone, and the charger's clock plus
  `remainingTime` (measured).
- `neededTime` is how long it expects to charge: what is left of `ate` after `wh`, at the highest
  power it has measured, `mmp`. 7,997 Wh at 10,293 W is the 46 min 36 s it said (measured once).
- `prices` are the starts of the slots it has chosen, in UTC. With one slot, 02:00, it was the
  cheapest hour before the ready-by time in UTC and not in local time (measured once).
- A slot is an hour. Firmware from 60.0 also takes prices per quarter (stated, #293 and the change log of 60.3). It is taken to
  be a quarter when a slot starts off the hour, when two are less than an hour apart, or when the
  present price, `awcp`, lasts a quarter (assumed).
- With several slots it does not say which one it uses only a part of. On 2026-12-21 it was the
  first and dearest (measured).
- The charger works its decision out again every second and does not promise the plan (stated, #260).
- It is given in other modes and without a car too, but only counts in the ready-by mode.

## Energy

- `nrg` is volt, ampere, watt and percent: U L1-L3, N; I L1-L3; P L1-L3, N, total; power factors
  (stated; measured against the charger's meter).
- `eto` and `wh` are Wh. `eto` once fell by 49 kWh, most likely at a restart (reported). `wh` can
  start again when the charger changes phases (reported, #198), and is then too low for "delivered".

## Price limit

`awp` is in the hundredth part of the currency of the prices the charger is given: øre in Denmark,
where `awcp.marketprice` was the spot price without tariffs and VAT (measured).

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
- The address of a request has a longest length, which go-e does not document: 456 characters after the question mark
  were answered and 592 gave HTTP 414 (measured). An owner got 414 for a certificate (#125), and
  go-e's staff says the length only has room for the prices of two hours (#152). The library asks
  for 400 at once.

## Setting

- `GET /api/set?key=value`, each value as JSON (stated). The answer is an object with `true` for
  each key that was taken and a text for each that was not. With one that was not, it is HTTP 500,
  and the others in it are taken all the same (reported with the answers, #4, #27, #86).
- Each value has room for about 250 characters as it is written in the address: 232 work and 260 give
  `httpd_query_key_value() failed with ESP_ERR_HTTPD_RESULT_TRUNC`. A schedule sent back as it was
  given, with seconds, is too long (reported by two owners with the answers, #303 and discussion 298);
  without them, as 232 characters, it is taken (measured). The longest schedule is 241, which is
  assumed to fit.
- `#` starts another part of an address and has to be written `%23` (stated, #20). A space is
  written `%20`, as in go-e's own examples; another project found that the charger does not take
  the spaces its web library wrote as `+` (reported).
- Setting often does not wear the charger out: from V3 on the memory has no such limit (stated, #23,
  #112).
- Setting `lmo` to 3 sets `frc` to 0 (reported by two owners, #306 and ha-goecharger-api2#82). `frc`
  also goes back to 0 when the car is unplugged (stated, #6).
- `amp` above `ama` was taken by a charger through go-e's cloud (reported, #341), so the library
  checks it before it sends.
- `lot` has a `ts`, the unix time it was set. go-e's cloud compares it to tell the newest from an
  older one, so it is set along (stated, #111).
- `tcl`, the temporary current, is null again about 10 minutes after it was last set; setting the
  same value again counts (stated; reported as measured on 59.4, ha-goecharger-api2#177).
- `loty` is read as 0 or 1 and set as false or true (stated).
- `rst` restarts when it is `true` (reported, #165) or 1 (reported, #53, #81).
- `ids` takes the house's power. Each of its three numbers can be left out (stated); it has to come
  about every 5 seconds, and can be read back for 10 (stated in go-e's older list). Whether the charger
  forgets the last numbers when no more come is reported both ways.
- `awpl` takes a price list, but only about two hours of it fit in an address, so it is not
  supported.
- Each `la1` and `la3`, the limits with an adapter, is set to 16 A at most: that is what the plug of
  an adapter is made for, and `adi` says the same (stated).
- `cards` is a list. With empty objects before it, one card is changed alone (stated). `lrn` 0 to 9
  learns the card that was read last into that place, and `del` clears a place (stated).
  go-e's older list says that `cards` was removed with firmware 60.0 for `c0n`, `c0e` and `c0i`, and
  its list for 60.4 has both. It was gone in 60.0 and 60.1 and is back from 60.2 (reported, #305).
  Whichever a charger gives is used.
- `ocu` lists the firmware the charger offers, with `BETA` or `OUTDATED` after those that are so
  (measured). `oct` installs one, by the name it has in `ocu` (stated in the older list). Not tried here.
- A charger is taken to have started again when `rbt` is lower than before (assumed).
- `utc` can be set (stated). The form is taken to be the one it is read in (assumed).
- `mcu`, the MQTT server, holds the user and the password, and is read back with both (reported,
  #296). A password with an `@` in it does not work: it is
  refused as it is, and written `%40` the login fails (stated, #258). `mtp`, the topic, has to end with
  `/`, or the server drops the connection (stated, #231).
- `fsp` is called writable in go-e's list, but the charger says itself that it only shows the state
  and that `psm` is the one to set (reported with its answer, #31).
- From firmware 60 go-e's app has another scheduler, `sch_rules`, which go-e does not document: up to
  ten of `{"enabled", "weekdays", "begin": [h, m, s], "end": [h, m, s], "control"}`, with bit 1 for
  Sunday and on to 64 for Saturday (reported by two with such chargers, ha-goecharger-api2#195).
  The three older schedules count only while it is empty (the same two). Two rules fit in a request.
- `trx` 0 starts without a card and 1 to 10 books the energy on that card (stated, #118); null ends
  it (stated, discussion 195). While a card is required and none was used, `frc` does nothing (stated,
  #218).
- For surplus solar power the mode has to be Eco or Daily Trip (stated, #207) and `acp` on, or the
  charger never stops for a cloud (stated, #171, #226).
- `txt` is in ms, though go-e does not say so: a charger that waits 120 s gives 120000 (reported by
  two, #116 and a V4 with 60.6).
- From firmware 61.0 a charger gives null for what its model does not have, where it left it out
  before (reported with a table, #359).
- The local API has stopped answering when it was asked for much and often (reported by several,
  #287, #299). After a setting only that value and the state are read again.
- The moments, such as `lccfc`, `lbp`, `lwf` and `clea`, are milliseconds on the clock of `rbt`. For
  `lwf` and `clea`, which go-e calls ages, that fits a connection lost at the same moment (measured once).

- `nmo` is Norway mode: `true` switches the ground check off (stated). It counts after a restart
  (reported, #165). It and the limits of the grid are marked as the electrician's.
- `ct` is the car, by names of go-e's app. The app sets `mca`, `acp`, `su`, `mcpd` and `psm` with it
  (reported by one who watched it, ha-goecharger-api2; the values for `SkodaEnyaq` measured the same on
  a V5, but for `psm`, which its owner had set). Here `psm`, the phases, is changed only for the car
  that has one phase. Firmware 54 refused some of the names (reported, #86). go-e calls `ct` a free text of at most 64
  characters (stated), and the charger takes any name. **go-e's app stops working on the car's page
  when the name is one it does not know** (measured 2026-12-29 on a V5 with 59.4; it worked again with a
  name of the list). So only the cars of the list can be chosen; one that is not in it is `default`,
  with its values set one by one.
- `hai` `false` switches off the API this is sent over; then the charger answers 404 (stated, #294).
  It can only be switched on again in go-e's app.
- `wifis` takes `[{}, {"ssid": "", "key": ""}]` for the second network, and `delw` 0 to 9 forgets one
  (stated). `key` is read back as whether there is a password. Not tried here.
- The number of a card is set as `rfid` in `cards`, or as `c0i` (stated). It is read back as whether
  there is one. Not tried here.
- `hws`, `wen`, `wan` and `wak` (this API over Wi-Fi, Wi-Fi itself, and the hotspot's name and password)
  are in go-e's oldest documentation, and `hsa`, a login on this API, in all. A V5 gives none of them.
  They are settings for the chargers that do. This library cannot log in.
- `cmse` is called read-only in go-e's lists, which also say what setting it does; another integration
  sets it.

### The clock (measured 2026-12-31, go-eCharger_V5, firmware 59.4)

- With `tse` true the charger sets its clock from a time server once an hour. `tsss` is then 1 for
  part of a second and 0 all the rest of the time, so 0 does not say that it failed. The websocket
  sent the 1 in 14 of 14 of the charger's own hourly and app-started times, and in none of 3 that
  were started as below: it can be left out.
- Writing `tse` false, and true once it is read back as false, makes it do so within 0.5 to 3.6
  seconds: `tsss` was seen as 1 in 8 of 10 tries when it was read about six times a second. Writing `tse` true
  when it is true already does nothing, nor does writing `utc`. What go-e's app sends is not known.

### The country (go-e's app 2026-12, not in go-e's lists)

- The app calls `cy` the country, `ule` whether the uneven load of the phases is limited, `ula` the
  limit, and `ulu` whether that is in ampere. Choosing a country in the app shows its limit beside
  it, such as 6 A for Denmark. A go-eCharger_V5 with firmware 59.4 gives the four over the websocket
  and not over HTTP. The unit of `ula` when `ulu` is false is not known yet.
- `cy` is a word in small letters: that charger gives `denmark` (measured). The app has the words
  `austria`, `belgium`, `bulgaria`, `croatia`, `cyprus`, `czech_republic`, `denmark`, `finland`,
  `france`, `germany`, `greece`, `hungary`, `ireland`, `italy`, `luxembourg`, `netherlands`,
  `new_zealand`, `northern_ireland`, `norway`, `poland`, `portugal`, `romania`, `slovakia`,
  `slovenia`, `spain`, `sweden`, `switzerland`, `turkiye`, `uk` and `default` (by its texts).
  `australia` is in one of its lists only, and its choice of a country lacks `northern_ireland` and
  `default`. Which of them a firmware takes is not known.
- **`cy` is only read here, as it is not the whole of a country.** The app says "Select a country to
  pre-configure the appropriate grid settings", and has presets by country for the uneven load, the
  delays and the reconnection to the grid. Set alone, it could leave the limits of the grid at
  another country's. Not known: whether `cy` can be set over the local API, which values the app
  sets with it and to what, and whether that takes the technician's password.
- The app's "Maximum 1-phase charging current" is `la1`: the most a single-phase adapter gets (by
  its description; not seen being sent). Its "Cable Type" is a fixed text, "Type-2".

### Not set, and why

| Values | Why |
|---|---|
| `awpl` | A price list for a day is about ten times longer than a request has room for (stated, #152), and go-e has not described its new form (`v2`, an object). |
| `mck`, `mqcc`, `msc`, `ocppck`, `ocppcc`, `ocppsc` | Certificates do not fit in a request either. |
| `pco`, `gsa`, `rsa`, `ocppti`, `ocppfai` | The charger, its controller or the factory writes them for itself. |
| `smd` | Nobody has said what form it takes (discussion 290). |
| `fsp` | It only shows a state. |

## The websocket

go-e documents HTTP, MQTT, Modbus, OCPP and its cloud, and **not** the websocket at `ws://<charger>/ws`
that its own app speaks. Nothing here is stated by go-e, and only the form of the charger's messages
(the first point) was measured by this library on a real charger. What the library leans on was found independently by at least two of three other
projects: *A* is [ha-goecharger-api2](https://github.com/marq24/ha-goecharger-api2), *B*
[wattpilot](https://github.com/joscha82/wattpilot) and *C*
[wattpilot-api](https://github.com/tinkerologie/wattpilot-api); a Fronius Wattpilot is a go-e charger
inside. What only one of them reports is named so.

- Every message is an object with a `type`. **The charger sends each as a binary frame: one zero
  byte and then the object in MessagePack** (measured 2026-12-30 on a go-eCharger_V5 with firmware
  59.4, whose `hello` also says `protocol` 2 and `proto` 3; A reads the same, and also frames without
  the zero byte). What is sent to the charger is JSON text (A, on that same charger; B and C write
  JSON text too). The library reads binary frames as MessagePack, with or without the zero byte, and
  text frames as JSON. Version 0.4.0rc1 read only JSON and could not connect to that charger.
- **A number with decimals is not the same number over the websocket as over HTTP.** HTTP writes it
  in 10 digits, those before the point counted too (measured on that charger: all 13 such numbers of
  `GET /api/status`, 11 of them numbers of 32 bits: 71.27127838, 4522.160966, 0.159999996); the
  websocket sends the number itself (71.27127838134766). The library rounds what the websocket sends
  in the same way. Version 0.4.0rc2 did not, found ten values to differ from HTTP, and read from
  HTTP only; 0.4.0rc3 rounded to 10 digits without those before the point, and `rsrr` still differed.
- **`scan` is not the same over the websocket as over HTTP:** the last of 14 networks came as an empty
  object (measured on that charger; most likely a message cut short). The library reads only how
  many there are, and does not compare `scan` between the two.
- The charger starts with `hello`: `serial`, `devicetype`, `version`, and `secured`, whether what is
  set has to be signed (A, B, C). A charger with a password then sends `authRequired` with `token1`,
  `token2` and, on newer firmware, `hash`, the kind of password hash: `pbkdf2` or `bcrypt` (A, C).
- Without a `hash`, it is `pbkdf2`. A says bcrypt for a device type with Phoenix, CORE or PRO in it, and
  C for a Wattpilot Flex: each is **reported by one**, and the library follows both.
- `pbkdf2`: PBKDF2 with HMAC-SHA512 over the password, salted with the serial number, 100,000 rounds,
  256 bytes; the first 32 characters of its base64 (A, B, C).
- `bcrypt`: the SHA-256 of the password as hex, hashed by bcrypt with cost 8. The salt is the serial
  number's digits, each as one byte of that value, with zero bytes before them up to 16 bytes, in
  bcrypt's own base64; the hash is what follows the salt (A, C).
- The answer is `{"type": "auth", "token3": <32 hex characters of the client's own>, "hash": ...}`:
  the SHA-256 hex of `token1` and the hashed password, and then the SHA-256 hex of `token3`, `token2`
  and that (A, B, C). The charger says `authSuccess`, or `authError` (B, C).
- It then sends every value as `fullStatus`, in several messages: `partial` is true in all but the
  last (B, C; A takes them together too). From then on it sends each change as `deltaStatus`, with
  the whole new value by its key (A, B, C). A V5 with firmware 59.4 was seen to send its values in six
  parts within half a second, and a change about once a second (seen through another integration, not
  measured by this library).
- A value is set with `{"type": "setValue", "requestId": <a number>, "key": ..., "value": ...}`. When
  `hello` said `secured`, that message goes as text inside `{"type": "securedMsg", "data": <the text>,
  "requestId": "<the number>sm", "hmac": ...}`, signed by HMAC-SHA256 with the hashed password as the
  key (A, B, C). The charger answers `{"type": "response", "requestId": ..., "success": ...}`, with
  `status` holding the new value or `message` saying why not (A, B, C).

The library reads the values only once the last part of `fullStatus` has come, and throws them all
away when the connection ends or nothing was sent for 15 seconds. The other projects wait 30 to 50
seconds; 15 was chosen so that a connection that hangs does not show old values for long.

A lost connection is made again after 5 seconds, and after twice as long each time it fails, up to
5 minutes. The pause starts over only after a connection that held its values for a minute, so a
charger that takes the login and ends the connection is asked less and less often. Both numbers are
this library's own choice.

**Not known, and to be measured on a real charger before the websocket is relied on:**

- Whether every value of `GET /api/status` is in `fullStatus`. Beside an HTTP client, `Charger`
  therefore compares each new connection with what HTTP gives, and reads from it only when it lacks
  none of those values; `Charger.live_lacks` names what it lacked. `LiveClient.full_status_keys`
  names what the last full status had. A connection whose values cannot be read as a charger's is
  not read from either, until it is made anew; `Charger.live_fault` tells why.
- Whether every change of every value is sent as `deltaStatus`, also the counters that run all the
  time, such as `rbt` and `lmsc`. The status, the moments worked out from those counters and the
  wait for a restart lean on it. The library guards against it beside an HTTP client, as its own
  choice:
  - A setting that is not seen to be taken over the websocket within 5 seconds is asked for once
    over HTTP before it counts as not taken. When HTTP has it, the connection did not send a
    change: it is not read from any more, until it is made anew.
  - Every 5 minutes (`CROSS_CHECK_EVERY`), at an `update()`, the values `Charger` uses are asked
    for over HTTP and compared with the live ones. When any differ, both are looked at once more
    5 seconds later, since the live ones may only be newer. A value whose live copy did not move
    between the two looks, and that HTTP gave as one other value both times, was not sent: the
    connection is not read from any more, and `Charger.live_differs` names the values. A value
    HTTP gave differently each time (a counter, the energy) may only be sent less often than it
    changes: `Charger.live_behind` names it, and the connection is still read from. A look HTTP
    does not answer changes nothing and is made again half a minute later.
  - What was asked for at a comparison is never put into a live reading, so every value of a
    reading is from the same moment.
  - What a setting writes back with its own value - the other parts of a list or an object - is
    asked for over HTTP first, never taken from the live values.
  - A connection that is not yet compared with HTTP, because HTTP did not answer, is read from
    only in that `update()`; HTTP is asked first every time until the two are compared. Once a
    connection was found unfit, none is read from before a comparison finds it fit.
- The longest silence of a healthy charger, with and without a car. If it is longer than 15 seconds,
  the library reconnects needlessly. `LiveClient.longest_silence` keeps it.
- Which `requestId` the answer to a signed message carries. B's description shows the number
  itself, A found that an answer with `<number>sm` can come first and says nothing of the value, and
  C takes either. The library waits for the number itself; a yes with `sm` alone counts after 3
  seconds, and `Charger.set`, `set_car` and `set_rule` then still read the value back. What is not
  read back - `Charger.run`, `set_card_number` and `send_power` - is then taken as done on that yes
  alone, which matters only for a charger that is set over the websocket, without an HTTP client. `LiveClient.writes_answered`,
  `writes_answered_around` and `writes_unanswered` count which of them a charger does.
- Binary frames. A reads them as MessagePack and C as JSON; B knows only text. The library reads a
  binary frame as JSON and counts what it cannot read in `LiveClient.not_understood`: a charger
  that sends its values another way never becomes ready, and the error says how many frames
  were not read.
- How long a value may be. The limits of a request's address do not apply here.
- What several clients at once do. C reports that a second connection can upset the charger, and
  go-e's app and another integration may hold one each.
- Whether `hsa`, the login of the HTTP API, has anything to do with this password. The password
  the websocket takes is the charger's own, as it is set in go-e's app (A, B, C).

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
  again, and the car takes none (measured 2026-12-19, 21 and 29; reported, #260). With energy left to
  charge it offers power again in later hours, and from when the time only just suffices it goes on
  with reason 9 (measured 2026-12-29).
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
  cheapest hour before the ready-by time in UTC and not in local time, and the charger offered power
  at 02:00:05 UTC (measured 2026-12-29).
- The slot stays in `prices` while it lasts, also after the car has stopped, and is gone when the
  hour is over. `neededTime` counts down with what is left of `ate` (measured 2026-12-29).
- A slot is an hour. Firmware from 60.0 also takes prices per quarter (stated, #293 and the change log of 60.3). It is taken to
  be a quarter when a slot starts off the hour, when two are less than an hour apart, or when the
  present price, `awcp`, lasts a quarter (assumed).
- With several slots it does not say which one it uses only a part of. On 2026-12-21 it was the
  first and dearest (measured).
- The charger works its decision out again every second and does not promise the plan (stated, #260).
- It is given in other modes and without a car too, but only counts in the ready-by mode.

- `inva`, `mcca`, `mlra`, `ocppca`, `ocppaa`, `ocpplea`, `scaa` and `lcs`, which go-e calls ages, are taken
  to be moments on the clock of `rbt`, as `lwf` and `clea` were measured to be (assumed).

## Where go-e's lists disagree

The lists for 59.4 and 60.4 are followed, not the older one:

- `wst` has connecting 7, disconnecting 8, no module 9 and waiting for an address 10. In the older
  list there is no 7, and they are 8, 9 and 10.
- `tls` is the moment the test charging started. In the older list it is true or false.
- `lrc` is a card's index, which counts from 0, while `trx` is the index and 1.

## Energy

- `nrg` is volt, ampere, watt and percent: U L1-L3, N; I L1-L3; P L1-L3, N, total; power factors
  (stated; measured against the charger's meter).
- `eto` and `wh` are Wh. `eto` once fell by 49 kWh, most likely at a restart (reported). `wh` can
  start again when the charger changes phases (reported, #198), and is then too low for "delivered".

## Price limit

`awp` is in the hundredth part of the currency of the prices the charger is given: øre in Denmark,
where `awcp.marketprice` was the spot price without tariffs and VAT (measured).

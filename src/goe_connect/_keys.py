"""The names of the charger's values, and which of them are private."""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import cast

from ._cars import is_own

NAMED = frozenset("""
    acp acs acu adi alw alwt ama amp amt ara ate atp att aus avgfhz awc awcp awe awp awpl
    bac bar c0e c0i c0n c1e c1i c1n c2e c2i c2n c3e c3i c3n c4e c4i c4n c5e c5i c5n c6e c6i
    c6n c7e c7i c7n c8e c8i c8n c9e c9i c9n car cards cbl ccd cce cch cco ccrv ccu ccw cdi
    cert cfi cid cle clea cll clp cmmr cmp cms cmse csa csd ct ctrls cus cwc cwe data del
    deltaa deltap delw dfam di1 die dii din dll dns dsrc dwo emx err esk eto eto_mid evt
    facacs ferm ffb fhz fmt fna frc frm fsc fse fsi fsp fsptws fst fup fwc fwv fzf gmtr gsa
    hai hla host hsa ido ids inva isgo iso2en la1 la3 lbl lbp lbr lccfc lccfi lcctc lck lcs
    led lfspt lmo lmsc loa loc loe lof log lop lopr lot loty lpc lpsc lrc lri lrn lrr lse
    lto lwf map mca mcc mcca mce mci mcpd mcpea mcr mcs mcu men mfw mhe mht mia mlr mlra mmp
    modelStatus mptwt mpwst mqcn mqg mqss msb msp msr mstr mstw mtp nif nld nmo nrg ocppa
    ocppaa ocppai ocppao ocppc ocppca ocppcc ocppck ocppcm ocppcn ocppcs ocppd ocppdp ocppe
    ocppf ocppfai ocppff ocppg ocpph ocppi ocppla ocpple ocpplea ocpplo ocppmp ocppr ocpprl
    ocpps ocppsc ocppss ocppte ocppti ocpptp ocpptt ocppu oct ocu oem orsch osr pakku pco
    pdi pgr pgrid pgt pha pnp po ppv psh psm psmd pvopt_averagePAkku pvopt_averagePGrid
    pvopt_averagePPv pwm rbc rbt rdbf rdbfe rdbs rdbse rde rdef rdefe rdes rdese rdpl rdple
    rdre rdree rev rfb rmaf rmav rmif rmiv rsa rsre rsrr rssi rst scaa scan sch_rules
    sch_satur sch_sund sch_week sdp sh shut simo smd sock spl3 sse styp su sua sumd t0h t0l t1h t1l
    tab tcl tds ten tlf tls tma tof tpa trx tse tsi tsss txt typ tzt ufa ufe ufm ufs upo ust
    utc uve uvs uvt var wat wb wbw wcb wda wfb wg wh wh_mid whb whg who whs wifis wo wpb ws
    wsc wsl wsm wsms wst zfo
""".split())
"""Every value go-e names: in its lists for firmware 59.4 to 60.4, in its older list, and in its
Modbus description (`psm`); and `sch_rules`, which it does not name and whose form is known."""

PRIVATE = frozenset("""
    c0i c0n c1i c1n c2i c2n c3i c3n c4i c4n c5i c5n c6i c6n c7i c7n c8i c8n c9i c9n cak
    cards ccd cce ccw cert cle ctrls data dll dns dsrc evt fna gsa host hsta iccid imei imsi log
    lri mcu mht mia mlr mtp ocppcc ocppck ocppd ocpple ocppsc ocppti ocpptt ocppu pass pco
    scan smd sock sse tsi wak wan wcb wfb wifis wpb wsl wsm
""".split())
"""Values that name a person, a place, a network, a card or the charger itself, or give access."""

REDACTED = "**REDACTED**"


LONG_NUMBER = 10**8
"""From here on a number can be a phone's, a card's or a device's."""

SHORTEST_SECRET = 3
"""Shorter private texts are in too many words to be looked for in other texts."""

PRODUCT = ("typ", "oem", "dfam")
"""What the charger is. An owner who kept its first name has it here too."""


def unnamed(raw: Mapping[str, object]) -> tuple[str, ...]:
    """The values a charger has that go-e's lists do not name, sorted."""
    return tuple(sorted(raw.keys() - NAMED))


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for item in cast(dict[str, object], value).values():
            yield from _texts(item)
    elif isinstance(value, list):
        for item in cast(list[object], value):
            yield from _texts(item)
    elif isinstance(value, str) or (isinstance(value, int) and abs(value) >= LONG_NUMBER):
        yield str(value)


OWN = "ct"
"""The car: a name of go-e's list, or one another program gave it."""


def _own(raw: Mapping[str, object]) -> tuple[str, ...]:
    """The keys that are private in this charger because of what they hold."""
    return (OWN,) if is_own(raw) else ()


def secrets(raw: Mapping[str, object]) -> tuple[str, ...]:
    """Each private text of the charger that can be looked for in other texts, the longest first."""
    product = " ".join(str(raw.get(key, "")) for key in PRODUCT).casefold()
    found = {text for key in (*PRIVATE, *_own(raw)) for text in _texts(raw.get(key))
             if len(text) >= SHORTEST_SECRET and text.casefold() not in product}
    return tuple(sorted(found, key=lambda text: (-len(text), text)))


def scrub(text: str, private: Iterable[str]) -> str:
    """`text` without any of the `private` texts, in whatever case they are written."""
    for secret in private:
        text = re.sub(re.escape(secret), REDACTED, text, flags=re.IGNORECASE)
    return text


def _unknown(value: object, private: Sequence[str]) -> object:
    """A value nobody knows, without what could be private in it: texts and long numbers by their
    length, other numbers without decimals, as those can be a position."""
    if isinstance(value, bool) or value in (None, ""):
        return value
    if isinstance(value, str):
        return f"text of {len(value)} characters"
    if isinstance(value, (int, float)):
        whole = str(abs(round(value)))
        if len(whole) > len(str(LONG_NUMBER)) - 1 or whole in private:
            return f"number of {len(whole)} digits"
        return round(value)
    if isinstance(value, list):
        return [_unknown(item, private) for item in cast(list[object], value)]
    return {f"key {number} of {len(key)} characters": _unknown(item, private)
            for number, (key, item) in enumerate(cast(dict[str, object], value).items(), 1)}


def _known(value: object, private: Sequence[str]) -> object:
    if isinstance(value, str):
        return scrub(value, private)
    if isinstance(value, list):
        return [_known(item, private) for item in cast(list[object], value)]
    if isinstance(value, dict):
        return {key: _known(item, private) for key, item in cast(dict[str, object], value).items()}
    return value


def redact(raw: Mapping[str, object]) -> dict[str, object]:
    """The values without what is private, for a file its owner shares.

    An empty private value is kept, as it tells that nothing is set. Private texts are also taken
    out of the other values. Of a value go-e does not name, only its shape is kept, and its
    numbers without decimals.
    """
    private, hidden = secrets(raw), PRIVATE | set(_own(raw))
    return {
        key: (REDACTED if value not in (None, "", [], {}) else value) if key in hidden
        else _known(value, private) if key in NAMED else _unknown(value, private)
        for key, value in raw.items()
    }

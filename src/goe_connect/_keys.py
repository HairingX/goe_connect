"""The names of the charger's values, and which of them are private."""
from __future__ import annotations

from collections.abc import Mapping
from typing import cast

NAMED = frozenset("""
    acp acs acu adi alw alwt ama amp amt ara ate atp att aus avgfhz awc awcp awe awp awpl
    bac bar c0e c0i c0n c1e c1i c1n c2e c2i c2n c3e c3i c3n c4e c4i c4n c5e c5i c5n c6e c6i
    c6n c7e c7i c7n c8e c8i c8n c9e c9i c9n car cards cbl ccd cce cch cco ccrv ccu ccw cdi
    cert cfi cid cle clea cll clp cmmr cmp cms cmse csa csd ct ctrls cus cwc cwe data del
    deltaa deltap delw dfam di1 die dii din dll dns dsrc dwo emx err esk eto eto_mid evt
    facacs ferm ffb fhz fmt fna frc frm fsc fse fsi fsp fsptws fst fup fwc fwv fzf gmtr gsa
    hai hla host hsa ido ids inva isgo iso2en la1 la3 lbl lbp lbr lccfc lccfi lcctc lck lcs
    led lfspt lmo lmsc loa loc loe lof log lop lopr lot loty lpc lpsc lrc lri lrn lrr lse
    lto lwf map mca mcc mcca mce mci mcpd mcpea mcr mcs mcu men mhe mht mia mlr mlra mmp
    modelStatus mptwt mpwst mqcn mqg mqss msb msp msr mstr mstw mtp nif nld nmo nrg ocppa
    ocppaa ocppai ocppao ocppc ocppca ocppcc ocppck ocppcm ocppcn ocppcs ocppd ocppdp ocppe
    ocppf ocppfai ocppff ocppg ocpph ocppi ocppla ocpple ocpplea ocpplo ocppmp ocppr ocpprl
    ocpps ocppsc ocppss ocppte ocppti ocpptp ocpptt ocppu oct ocu oem orsch osr pakku pco
    pdi pgr pgrid pgt pha pnp po ppv psh psm psmd pvopt_averagePAkku pvopt_averagePGrid
    pvopt_averagePPv pwm rbc rbt rdbf rdbfe rdbs rdbse rde rdef rdefe rdes rdese rdpl rdple
    rdre rdree rev rfb rmaf rmav rmif rmiv rsa rsre rsrr rssi rst scaa scan sch_satur
    sch_sund sch_week sdp sh shut simo smd sock spl3 sse styp su sua sumd t0h t0l t1h t1l
    tab tcl tds ten tlf tls tma tof tpa trx tse tsi tsss txt typ tzt ufa ufe ufm ufs upo ust
    utc uve uvs uvt var wat wb wbw wcb wda wfb wg wh wh_mid whb whg who whs wifis wo wpb ws
    wsc wsl wsm wsms wst zfo
""".split())
"""Every value go-e names: in its lists for firmware 59.4 to 60.4, in its older list, and in its
Modbus description (`psm`)."""

PRIVATE = frozenset("""
    c0i c0n c1i c1n c2i c2n c3i c3n c4i c4n c5i c5n c6i c6n c7i c7n c8i c8n c9i c9n cak
    cards ccd cce ccw cert cle ctrls data dll dns dsrc evt fna gsa host iccid imei imsi log
    lri mcu mht mia mlr mtp ocppcc ocppck ocppd ocpple ocppsc ocppti ocpptt ocppu pass pco
    scan smd sock sse tsi txt wcb wfb wifis wpb wsl wsm
""".split())
"""Values that name a person, a place, a network, a card or the charger itself, or give access."""

REDACTED = "**REDACTED**"


def unnamed(raw: Mapping[str, object]) -> tuple[str, ...]:
    """The values a charger has that go-e's lists do not name, sorted."""
    return tuple(sorted(raw.keys() - NAMED))


LONG_NUMBER = 10**8
"""From here on a number can be a phone's, a card's or a device's."""


def _without_texts(value: object) -> object:
    """An unnamed value without what could be private in it."""
    if isinstance(value, str):
        return f"text of {len(value)} characters" if value else value
    if isinstance(value, int) and abs(value) >= LONG_NUMBER:
        return f"number of {len(str(abs(value)))} digits"
    if isinstance(value, list):
        return [_without_texts(item) for item in cast(list[object], value)]
    if isinstance(value, dict):
        return {key: _without_texts(item) for key, item in cast(dict[str, object], value).items()}
    return value


def _without(secret: str, value: object) -> object:
    """`value` with `secret` taken out of every text in it."""
    if isinstance(value, str):
        return value.replace(secret, REDACTED)
    if isinstance(value, list):
        return [_without(secret, item) for item in cast(list[object], value)]
    if isinstance(value, dict):
        return {key: _without(secret, item) for key, item in cast(dict[str, object], value).items()}
    return value


def redact(raw: Mapping[str, object]) -> dict[str, object]:
    """The values without what is private, for a file its owner shares.

    An empty private value is kept, as it tells that nothing is set. What an unnamed value holds
    is not known, so its texts and long numbers are replaced by their length. The serial number is
    also taken out of the texts it is part of.
    """
    shared = {
        key: (REDACTED if value not in (None, "", [], {}) else value) if key in PRIVATE
        else value if key in NAMED else _without_texts(value)
        for key, value in raw.items()
    }
    serial = raw.get("sse")
    if not isinstance(serial, str) or not serial:
        return shared
    return {key: _without(serial, value) for key, value in shared.items()}

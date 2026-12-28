"""Finding out what a value means."""
import json

import pytest

from goe_connect import changes, flatten, matches, redact, restless, unnamed
from goe_connect._keys import NAMED, PRIVATE, REDACTED
from goe_connect.testing import example_values


def test_every_single_value_has_a_path() -> None:
    flat = flatten({"car": 4, "nrg": [230, 231], "atp": {"utc": "x", "prices": ["y"]}, "loa": None})
    assert flat == {"car": 4, "nrg[0]": 230, "nrg[1]": 231, "atp.utc": "x", "atp.prices[0]": "y",
                    "loa": None}


def test_a_change_made_in_the_app_is_found_among_the_clocks() -> None:
    first = example_values()
    second = first | {"rbt": 6900752833, "utc": "2026-12-28T19:12:34.197"}
    after = second | {"rbt": 6900802833, "utc": "2026-12-28T19:13:24.197", "amp": 10,
                      "new": True}
    found = changes(second, after, restless(first, second))
    assert [(change.path, change.before, change.after) for change in found] == [
        ("amp", 16, 10), ("new", None, True)]


def test_true_and_one_are_different() -> None:
    assert [change.path for change in changes({"a": 1}, {"a": True})] == ["a"]


@pytest.mark.parametrize(("shown", "path", "scale"), [
    ("3041 kWh", "eto", 1000), ("3041,0", "eto", 1000), ("8.1 kWh", "ate", 1000),
    ("06:00", "att", 60), ("16 A", "amp", 1), ("-47 dBm", "rssi", 1), ("5 min", "fmt", 60_000),
    ("50.0 Hz", "fhz", 1), ("228.5", "nrg[0]", 1), ("go-echarger_v5", "typ", 1),
])
def test_what_the_app_shows_is_found(shown: str, path: str, scale: float) -> None:
    assert (path, scale) in {(match.path, match.scale)
                             for match in matches(example_values(), shown)}


def test_the_plainest_match_comes_first() -> None:
    found = matches({"a": 16_000, "b": 16}, "16")
    assert [(match.path, match.scale) for match in found] == [("b", 1), ("a", 1000)]


def test_zero_is_not_found_at_every_scale() -> None:
    assert [match.scale for match in matches({"a": 0, "b": False}, "0")] == [1]


@pytest.mark.parametrize("shown", ["", "  ", "no such text"])
def test_nothing_is_found(shown: str) -> None:
    assert matches({"a": "", "b": "x"}, shown) == ()


def test_a_value_go_e_does_not_name_is_pointed_out() -> None:
    assert unnamed(example_values() | {"zzz": 1}) == ("zzz",)


def test_what_is_private_never_leaves() -> None:
    secret = "a-secret-text"
    shared = redact({key: secret for key in PRIVATE} | {"zzz": [secret, {"a": secret, "b": 7}],
                                                        "car": 4, "typ": "go-eCharger_V5"})
    assert secret not in json.dumps(shared)
    assert shared["car"] == 4 and shared["typ"] == "go-eCharger_V5"
    assert shared["zzz"] == ["text of 13 characters", {"a": "text of 13 characters", "b": 7}]
    assert shared["wifis"] == REDACTED


@pytest.mark.parametrize("empty", [None, "", [], {}])
def test_an_empty_private_value_says_that_nothing_is_set(empty: object) -> None:
    assert redact({"wifis": empty, "zzz": ""}) == {"wifis": empty, "zzz": ""}


def test_a_private_zero_is_hidden_too() -> None:
    assert redact({"lri": 0}) == {"lri": REDACTED}


def test_the_serial_number_is_taken_out_of_other_texts_too() -> None:
    shared = redact({"sse": "123456", "cms": "charger-123456", "zfo": 123456,
                     "ocu": ["123456", {"a": "x123456x", "b": 1}]})
    assert shared == {"sse": REDACTED, "cms": f"charger-{REDACTED}", "zfo": 123456,
                      "ocu": [REDACTED, {"a": f"x{REDACTED}x", "b": 1}]}


def test_a_long_number_nobody_knows_is_hidden() -> None:
    assert redact({"zzz": 310150123456789, "yyy": 12345678, "xxx": True}) == {
        "zzz": "number of 15 digits", "yyy": 12345678, "xxx": True}


def test_a_private_value_go_e_does_not_name_is_still_pointed_out() -> None:
    assert unnamed({"imei": 1}) == ("imei",)
    assert "psm" in NAMED

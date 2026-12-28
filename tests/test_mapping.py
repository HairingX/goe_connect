"""Finding out what a value means."""
import json

import pytest

from goe_connect import changes, flatten, matches, redact, restless, scrub, secrets, unnamed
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


def test_a_number_that_is_no_measurement_matches_nothing() -> None:
    assert matches({"a": 10**400}, "1") == ()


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
    shared = redact({key: secret for key in PRIVATE} | {
        "zzz": [secret, {secret: secret, "b": 7}], "car": 4, "typ": "go-eCharger_V5",
        "cms": f"_{secret.upper()}_", "ocu": [{"a": secret}]})
    assert secret not in json.dumps(shared).casefold()
    assert shared["car"] == 4 and shared["typ"] == "go-eCharger_V5"
    assert shared["zzz"] == ["text of 13 characters", {
        "key 1 of 13 characters": "text of 13 characters", "key 2 of 1 characters": 7}]
    assert (shared["wifis"], shared["cms"]) == (REDACTED, f"_{REDACTED}_")
    assert shared["ocu"] == [{"a": REDACTED}]


def test_what_a_charger_is_called_from_the_factory_is_no_secret() -> None:
    """An owner who never named it would else lose the model from the file."""
    shared = redact({"fna": "go-eCharger", "typ": "go-eCharger_V5", "sse": "123456"})
    assert shared == {"fna": REDACTED, "typ": "go-eCharger_V5", "sse": REDACTED}


def test_secrets_are_looked_for_in_everything_private() -> None:
    raw: dict[str, object] = {"wifis": [{"ssid": "Home", "key": "pass word"}], "sse": "123456",
                              "cards": [{"cardId": 9876543210, "energy": 12}], "nif": "st",
                              "log": "ab"}
    assert secrets(raw) == ("9876543210", "pass word", "123456", "Home")
    assert scrub("HOME is 123456, PASS WORD", secrets(raw)) == (
        f"{REDACTED} is {REDACTED}, {REDACTED}")


def test_an_unknown_number_keeps_only_its_size() -> None:
    """It can be the serial number, a card, a phone or a position."""
    shared = redact({"sse": "123456", "zzz": [123456, 55.6761, 12.5683, 7, 1.5e20, True, None]})
    assert shared["zzz"] == ["number of 6 digits", 56, 13, 7, "number of 21 digits", True, None]


@pytest.mark.parametrize("empty", [None, "", [], {}])
def test_an_empty_private_value_says_that_nothing_is_set(empty: object) -> None:
    assert redact({"wifis": empty, "zzz": ""}) == {"wifis": empty, "zzz": ""}


def test_a_private_zero_is_hidden_too() -> None:
    assert redact({"lri": 0}) == {"lri": REDACTED}


def test_a_waiting_time_is_not_private() -> None:
    """`txt` is how long the charger waits for a car after a card was shown."""
    assert redact({"txt": 60}) == {"txt": 60}


def test_a_private_value_go_e_does_not_name_is_still_pointed_out() -> None:
    assert unnamed({"imei": 1}) == ("imei",)
    assert "psm" in NAMED

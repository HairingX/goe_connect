"""What is told of a charger or a firmware nobody has seen before."""
from goe_connect import compare_forms, forms, lacking, not_understood, redact, unnamed
from goe_connect.testing import example_values


def test_all_of_a_known_charger_is_understood() -> None:
    assert not_understood(example_values()) == {}
    assert lacking(example_values()) == (
        "activation_timeout", "tamper_protection", "ocpp_stop_at_restart", "iso_15118",
        "ocpp_tariff_text", "adapter_current_limit", "solar_current_limit", "total_calibrated_energy",
        "session_calibrated_energy", "failsafe", "failsafe_current", "failsafe_countdown")


def test_new_numbers_and_forms_are_told_by_name() -> None:
    raw = example_values() | {
        "lmo": 7, "ust": "locked", "cus": 9, "modelStatus": 99, "err": 77, "awe": 1, "lbp": 10**15}
    assert not_understood(raw) == {
        "mode": "lmo", "cable_lock": "ust", "cable_state": "cus", "reason": "modelStatus",
        "error": "err", "flexible_prices": "awe"}


def test_null_is_not_a_fault() -> None:
    assert not_understood(example_values() | {"ust": None, "cus": None}) == {}


def test_what_a_new_firmware_changed() -> None:
    before = forms({"amp": 16, "ust": 1, "old": "x", "att": 5, "atp": {"utc": "", "local": ""},
                    "tls": None, "awe": True, "clp": [6]})
    after = forms({"amp": "16", "ust": 1, "new": {"Home": 1}, "att": 6, "atp": {"utc": ""},
                   "tls": 5, "awe": False, "clp": [6, 7]})
    assert after["new"] == "object of 1"
    assert compare_forms(before, after) == {
        "new": ["new"], "gone": ["old"],
        "changed": {"amp": "number -> text", "atp": "object of local, utc -> object of utc"}}


def test_the_new_scheduler_is_shown_as_it_is() -> None:
    raw: dict[str, object] = {"sch_rules": [{"weekdays": 3}]}
    assert unnamed(raw) == ()
    assert redact(raw) == raw

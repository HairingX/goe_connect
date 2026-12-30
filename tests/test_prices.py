"""The charger's list of prices."""
import math
from datetime import UTC, datetime

import pytest

from goe_connect import Price
from goe_connect._prices import parse_prices

REAL = [{"start": 1798653600, "end": 1798657200, "marketprice": 111.9598007},
        {"start": 1798657200, "end": 1798660800, "marketprice": 102.9920273}]


def test_the_chargers_own_form_is_read() -> None:
    assert parse_prices(REAL) == (
        Price(start=datetime(2026, 12, 30, 18, tzinfo=UTC), end=datetime(2026, 12, 30, 19, tzinfo=UTC),
              price=111.9598007),
        Price(start=datetime(2026, 12, 30, 19, tzinfo=UTC), end=datetime(2026, 12, 30, 20, tzinfo=UTC),
              price=102.9920273))


def test_the_earliest_is_first_and_a_whole_number_is_a_price() -> None:
    prices = parse_prices([{"start": 7200, "end": 10800, "marketprice": 5},
                           {"start": 3600, "end": 7200, "marketprice": -1.5}])
    assert prices is not None
    assert [price.price for price in prices] == [-1.5, 5.0]


@pytest.mark.parametrize("value", [None, "", 5, {"start": 1}, True])
def test_what_is_no_list_is_no_list_of_prices(value: object) -> None:
    assert parse_prices(value) is None


@pytest.mark.parametrize("item", [
    None, 5, "text", [], {},
    {"start": 3600, "end": 7200},
    {"start": "3600", "end": 7200, "marketprice": 1.0},
    {"start": 3600, "end": 7200.5, "marketprice": 1.0},
    {"start": True, "end": 7200, "marketprice": 1.0},
    {"start": 3600, "end": True, "marketprice": 1.0},
    {"start": 3600, "end": 7200, "marketprice": True},
    {"start": 3600, "end": 7200, "marketprice": "1"},
    {"start": 3600, "end": 7200, "marketprice": math.nan},
    {"start": 3600, "end": 7200, "marketprice": math.inf},
    {"start": 7200, "end": 3600, "marketprice": 1.0},
    {"start": -1, "end": 3600, "marketprice": 1.0},
    {"start": 3600, "end": 10**12, "marketprice": 1.0},
])
def test_what_cannot_be_read_as_a_price_is_left_out(item: object) -> None:
    assert parse_prices([item, REAL[0]]) == parse_prices(REAL[:1])

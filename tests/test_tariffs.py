"""go-e's list of electricity tariffs."""
import json
from collections.abc import AsyncIterator, Awaitable, Callable

import aiohttp
import pytest
from aiohttp import web

from goe_connect import (
    NUMBERS,
    CannotConnectError,
    NotATariffListError,
    Tariff,
    Tariffs,
    bundled_tariffs,
    fetch_tariffs,
    parse_tariffs,
)
from goe_connect import _tariffs as module

WEST = {"id": 240, "country": "DK", "companyname": "Modstrøm Danmark", "name": "spotEL Vest",
        "unit": "öre/kWh"}
EAST = WEST | {"id": 241, "name": "spotEL Ost"}
HOURLY = {"id": 0, "country": "AT", "companyname": "aWATTar", "name": "HOURLY AT",
          "unit": "ct/kWh"}


class TestTheListThatComesWithThePackage:
    def test_it_has_the_tariffs_of_go_es_list(self) -> None:
        assert len(bundled_tariffs()) > 1000

    def test_a_price_area_is_a_country_a_supplier_a_tariff_and_a_unit(self) -> None:
        assert bundled_tariffs().get(240) == Tariff(
            id=240, country="DK", supplier="Modstrøm Danmark", name="spotEL Vest", unit="øre/kWh")

    def test_every_tariff_can_be_set_as_the_price_area(self) -> None:
        area = next(each for each in NUMBERS if each.name == "price_area")
        assert all(area.low <= each.id <= area.high for each in bundled_tariffs())

    def test_it_is_read_once(self) -> None:
        assert bundled_tariffs() is bundled_tariffs()

    def test_it_is_kept_as_it_is_read(self) -> None:
        assert parse_tariffs(bundled_tariffs().stored()) == bundled_tariffs()


class TestReadingAList:
    def test_what_go_e_says_besides_is_left(self) -> None:
        found = parse_tariffs([WEST | {"p": [1.5, 2], "p_interval": 3600, "link": "https://x"}])
        assert found.get(240) == Tariff(
            id=240, country="DK", supplier="Modstrøm Danmark", name="spotEL Vest", unit="øre/kWh")

    def test_the_country_is_in_capital_letters_and_texts_have_no_spaces_around(self) -> None:
        found = parse_tariffs([WEST | {"country": "dk", "name": " spotEL Vest "}]).get(240)
        assert found is not None and (found.country, found.name) == ("DK", "spotEL Vest")

    @pytest.mark.parametrize(("country", "written", "unit"), [
        ("DK", "öre/kWh", "øre/kWh"), ("NO", "öre/kWh", "øre/kWh"), ("no", "Öre/kWh", "Øre/kWh"),
        ("SE", "öre/kWh", "öre/kWh"), ("FI", "öre/kWh", "öre/kWh"), ("DK", "ct/kWh", "ct/kWh"),
        ("DK", "øre/kWh", "øre/kWh")])
    def test_the_unit_is_written_as_in_the_tariffs_country(
        self, country: str, written: str, unit: str
    ) -> None:
        """go-e writes the Swedish öre for Denmark and Norway too, where it is øre."""
        found = parse_tariffs([WEST | {"country": country, "unit": written}]).get(240)
        assert found is not None and found.unit == unit

    def test_the_list_that_comes_with_the_package_has_the_units_of_each_country(self) -> None:
        units = {(each.country, each.unit) for each in bundled_tariffs()}
        assert {("DK", "øre/kWh"), ("NO", "øre/kWh"), ("SE", "öre/kWh")} <= units
        assert not {("DK", "öre/kWh"), ("NO", "öre/kWh")} & units

    @pytest.mark.parametrize("entry", [
        "text", None, 5, [WEST], {},
        WEST | {"id": "240"}, WEST | {"id": True}, WEST | {"id": -1}, WEST | {"id": 65_536},
        WEST | {"id": 2.5},
        WEST | {"country": "DNK"}, WEST | {"country": "D1"}, WEST | {"country": None},
        WEST | {"companyname": ""}, WEST | {"companyname": 5},
        WEST | {"name": "  "}, WEST | {"unit": None},
    ])
    def test_an_entry_that_is_not_complete_is_left_out(self, entry: object) -> None:
        assert list(parse_tariffs([entry, EAST])) == [parse_tariffs([EAST]).get(241)]

    @pytest.mark.parametrize("raw", [[], {}, None, "list", [{}], [WEST | {"id": None}], {"0": WEST}])
    def test_what_has_no_tariff_in_it_is_not_a_list(self, raw: object) -> None:
        with pytest.raises(NotATariffListError):
            parse_tariffs(raw)

    @pytest.mark.parametrize("number", ["240", 240.0, True, None, 9999])
    def test_a_price_area_that_is_not_known(self, number: object) -> None:
        assert parse_tariffs([WEST]).get(number) is None


class TestChoosingATariff:
    KNOWN = parse_tariffs([
        EAST, WEST, HOURLY,
        WEST | {"id": 300, "companyname": "aura Energi", "name": "Flex"},
        WEST | {"id": 301, "companyname": "Norlys", "name": "Flex"},
        WEST | {"id": 302, "companyname": "Norlys", "name": "Flex"},
        WEST | {"id": 303, "companyname": "Norlys", "name": "alfa"},
    ])

    def test_the_countries(self) -> None:
        assert self.KNOWN.countries() == ["AT", "DK"]

    def test_the_suppliers_of_a_country_by_name(self) -> None:
        assert self.KNOWN.suppliers("DK") == ["aura Energi", "Modstrøm Danmark", "Norlys"]
        assert self.KNOWN.suppliers("SE") == []

    def test_the_tariffs_of_a_supplier_by_name_and_then_by_number(self) -> None:
        assert [each.id for each in self.KNOWN.of("DK", "Norlys")] == [303, 301, 302]
        assert self.KNOWN.of("AT", "Norlys") == []

    def test_they_are_gone_through_by_number(self) -> None:
        assert [each.id for each in self.KNOWN] == [0, 240, 241, 300, 301, 302, 303]


class TestANewerList:
    def test_a_tariff_of_the_newer_one_takes_the_place_of_the_same_one(self) -> None:
        newer = parse_tariffs([WEST | {"name": "spotEL West"}])
        found = parse_tariffs([WEST, EAST]).with_newer(newer)
        assert [each.name for each in found] == ["spotEL West", "spotEL Ost"]

    def test_a_tariff_go_e_has_taken_off_its_list_stays(self) -> None:
        found = parse_tariffs([WEST, EAST]).with_newer(parse_tariffs([HOURLY]))
        assert found.get(240) is not None and len(found) == 3

    def test_neither_of_the_two_is_changed(self) -> None:
        older, newer = parse_tariffs([WEST]), parse_tariffs([EAST])
        older.with_newer(newer)
        assert (len(older), len(newer)) == (1, 1)


type Answer = Callable[[web.Request], Awaitable[web.StreamResponse]]


@pytest.fixture
async def serve() -> AsyncIterator[Callable[[Answer], Awaitable[str]]]:
    """Starts a server that answers with what it is given, and says where it is."""
    runners: list[web.AppRunner] = []

    async def start(answer: Answer) -> str:
        app = web.Application()
        app.router.add_get("/list", answer)
        runner = web.AppRunner(app)
        await runner.setup()
        runners.append(runner)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        return f"http://127.0.0.1:{port}/list"

    yield start
    for runner in runners:
        await runner.cleanup()


def _answers(body: str | bytes, status: int = 200) -> Answer:
    async def answer(_: web.Request) -> web.StreamResponse:
        raw = body if isinstance(body, bytes) else body.encode()
        return web.Response(body=raw, status=status)
    return answer


class TestReadingGoEsPresentList:
    def test_it_is_read_from_go_e(self) -> None:
        assert module.TARIFFS_URL.startswith("https://data.v3.go-e.io/")

    async def test_the_list_is_read(
        self, session: aiohttp.ClientSession, serve: Callable[[Answer], Awaitable[str]]
    ) -> None:
        url = await serve(_answers(json.dumps([WEST, EAST])))
        found = await fetch_tariffs(session, url=url)
        assert isinstance(found, Tariffs) and [each.id for each in found] == [240, 241]

    async def test_a_list_that_comes_in_many_pieces_is_read_whole(
        self, session: aiohttp.ClientSession, serve: Callable[[Answer], Awaitable[str]]
    ) -> None:
        """go-e's list is 1 MB, which a server does not send in one piece."""
        many = [WEST | {"id": number, "p": [1.5] * 200} for number in range(3000)]

        async def in_pieces(request: web.Request) -> web.StreamResponse:
            body = json.dumps(many).encode()
            assert len(body) > 3_000_000
            response = web.StreamResponse()
            await response.prepare(request)
            for start in range(0, len(body), 10_000):
                await response.write(body[start:start + 10_000])
            await response.write_eof()
            return response

        found = await fetch_tariffs(session, url=await serve(in_pieces))
        assert len(found) == 3000

    @pytest.mark.parametrize(("body", "status", "why"), [
        ("[]", 200, "no tariff"), ("<html>Sign in</html>", 200, "not JSON"),
        ("", 200, "not JSON"), (b"\xff\xfe", 200, "not JSON"), ('{"id": 240}', 200, "not a list"),
        (json.dumps([WEST]), 404, "HTTP 404"), (json.dumps([WEST]), 500, "HTTP 500"),
        ("[" * 100_000, 200, "not JSON"),
    ])
    async def test_what_is_not_the_list_is_not_used(
        self, session: aiohttp.ClientSession, serve: Callable[[Answer], Awaitable[str]],
        body: str | bytes, status: int, why: str,
    ) -> None:
        url = await serve(_answers(body, status))
        with pytest.raises(NotATariffListError, match=why):
            await fetch_tariffs(session, url=url)

    async def test_a_list_that_is_too_large_is_not_used(
        self, session: aiohttp.ClientSession, serve: Callable[[Answer], Awaitable[str]],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(module, "LARGEST_LIST", 10)
        url = await serve(_answers(json.dumps([WEST])))
        with pytest.raises(NotATariffListError, match="too large"):
            await fetch_tariffs(session, url=url)

    async def test_a_server_that_does_not_answer_in_time(
        self, session: aiohttp.ClientSession, serve: Callable[[Answer], Awaitable[str]]
    ) -> None:
        import asyncio

        async def slow(_: web.Request) -> web.StreamResponse:
            await asyncio.sleep(1)
            return web.Response(text="[]")

        url = await serve(slow)
        with pytest.raises(CannotConnectError, match="no answer within"):
            await fetch_tariffs(session, url=url, timeout=0.2)

    async def test_a_server_that_cannot_be_reached(self, session: aiohttp.ClientSession) -> None:
        with pytest.raises(CannotConnectError):
            await fetch_tariffs(session, url="http://127.0.0.1:1/list", timeout=2)

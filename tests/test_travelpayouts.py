import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

from deals.config import AppConfig, HttpConfig
from deals.db import init_db
from deals.http import CachedHttp
from deals.models import SearchQuery
from deals.providers.flights.base import FlightProvider, merge_results, safe_search
from deals.providers.flights.travelpayouts import (
    BASE_URL,
    LATEST_URL,
    TravelpayoutsProvider,
    build_deep_link,
    map_latest,
    map_offer,
    months_in_window,
    parse_link_legs,
)
from deals.rules.pipeline import process

EMPTY = {"success": True, "currency": "eur", "data": []}
LATEST_FIXTURE = Path(__file__).parent / "fixtures" / "travelpayouts_get_latest_prices_ias.json"

FIXTURE = Path(__file__).parent / "fixtures" / "travelpayouts_prices_for_dates_synthetic.json"


@pytest.fixture
def payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def http():
    engine = create_engine("sqlite://", poolclass=StaticPool)  # fresh cache per test
    init_db(engine)
    return CachedHttp(engine, HttpConfig(retries=2, backoff_base_s=0))


def march_query(**kw) -> SearchQuery:
    base = dict(
        origins=["IAS"],
        destination="BCN",
        depart_from=date(2027, 3, 1),
        depart_to=date(2027, 3, 31),
        min_nights=3,
        max_nights=6,
        adults=2,
        max_stops=1,
    )
    return SearchQuery(**(base | kw))


def test_map_offer_converts_to_utc_and_totals_all_adults(payload):
    it = map_offer(payload["data"][0], adults=2, currency="eur", marker="12345")
    assert it.departure_at == datetime(2027, 3, 5, 4, 10, tzinfo=UTC)
    assert it.price_total_eur == Decimal("178.00")
    assert it.price_per_person_eur == Decimal("89.00")
    assert it.outbound[0].carrier == "W6"
    assert it.deep_link.startswith("https://www.aviasales.com/search/IAS0503BCN09031?")
    assert it.deep_link.endswith("&marker=12345")


def test_deep_link_fallback_without_api_link():
    url = build_deep_link("IAS", "BCN", date(2027, 3, 12), date(2027, 3, 16), 2, None)
    assert url == "https://www.aviasales.com/search/IAS1203BCN16032"


def test_months_in_window_crosses_year():
    assert months_in_window(date(2026, 12, 20), date(2027, 2, 1)) == [
        "2026-12",
        "2027-01",
        "2027-02",
    ]


@respx.mock
async def test_search_then_rules_filter_nights_and_stops(http, payload):
    route = respx.get(BASE_URL).mock(return_value=httpx.Response(200, json=payload))
    respx.get(LATEST_URL).mock(return_value=httpx.Response(200, json=EMPTY))
    raw = await TravelpayoutsProvider(http, "secret-token", None).search(march_query())
    assert len(raw) == 4  # the provider only maps; deals.rules filters
    out = process([raw], march_query(), AppConfig())
    # 0: ok (4 nights, direct); 1: ok (1 stop); 2: 14 nights -> out; 3: 2 stops -> out
    assert sorted(r.price_total_eur for r in out.results) == [Decimal("178.00"), Decimal("285.00")]
    assert out.out_of_query == 2
    sent = route.calls.last.request
    assert sent.headers["X-Access-Token"] == "secret-token"
    assert "secret-token" not in str(sent.url)
    assert sent.url.params["currency"] == "eur"


@respx.mock
async def test_search_uses_cache_on_second_call(http, payload):
    route = respx.get(BASE_URL).mock(return_value=httpx.Response(200, json=payload))
    respx.get(LATEST_URL).mock(return_value=httpx.Response(200, json=EMPTY))
    provider = TravelpayoutsProvider(http, "t", None)
    await provider.search(march_query())
    await provider.search(march_query())
    assert route.call_count == 1


@respx.mock
async def test_retries_then_succeeds(http, payload):
    respx.get(BASE_URL).mock(side_effect=[httpx.Response(503), httpx.Response(200, json=payload)])
    respx.get(LATEST_URL).mock(return_value=httpx.Response(200, json=EMPTY))
    results = await TravelpayoutsProvider(http, "t", None).search(march_query())
    assert len(results) == 4


@respx.mock
async def test_failing_provider_returns_empty_list(http, caplog):
    respx.get(BASE_URL).mock(return_value=httpx.Response(401, json={"error": "bad token"}))
    results = await safe_search(TravelpayoutsProvider(http, "very-secret", None), march_query())
    assert results == []
    assert "travelpayouts" in caplog.text
    assert "very-secret" not in caplog.text


async def test_safe_search_catches_any_exception():
    class Broken(FlightProvider):
        name = "broken"

        async def search(self, query):
            raise ValueError("boom")

    assert await safe_search(Broken(), march_query()) == []


def test_merge_keeps_cheapest_duplicate(payload):
    a = map_offer(payload["data"][0], 1, "eur", None)
    b = a.model_copy(update={"provider": "other", "price_total_eur": Decimal("80.00")})
    merged = merge_results([[a], [b]])
    assert len(merged) == 1
    assert merged[0].provider == "other"


REAL_FIXTURE = (
    Path(__file__).parent / "fixtures" / "travelpayouts_prices_for_dates_ias_anywhere_2027-03.json"
)


@respx.mock
async def test_real_recorded_response_maps(http):
    """Recorded 2026-12-01: IAS to anywhere, March 2027, return trips."""
    payload = json.loads(REAL_FIXTURE.read_text(encoding="utf-8"))
    respx.get(BASE_URL).mock(return_value=httpx.Response(200, json=payload))
    respx.get(LATEST_URL).mock(return_value=httpx.Response(200, json=EMPTY))
    query = march_query(destination=None, min_nights=None, max_nights=None, adults=1, max_stops=2)
    raw = await TravelpayoutsProvider(http, "t", "12345").search(query)
    results = [r for r in raw if r.stops_out <= 2]
    # 9 recorded fares; the two IAS-CAN ones have 3 stops
    assert len(payload["data"]) == 9
    assert len(results) == 7
    cheapest = min(results, key=lambda r: r.price_total_eur)
    assert cheapest.price_total_eur == Decimal("61.00")
    assert cheapest.destination == "BVA"
    assert all(r.deep_link.startswith("https://www.aviasales.com/search/") for r in results)
    assert all(r.deep_link.endswith("&marker=12345") for r in results)
    assert all(r.departure_at.tzinfo == UTC for r in results)


def test_parse_link_legs_real_chain_with_airport_change():
    link = (
        "/search/IAS0603PAR08031?t=FR18043743001804436700001100IASBGYMXPCDG"
        "18044856001804547100000965BVABGYIAS_6aa1_14764&search_date=01122026"
    )
    out, back = parse_link_legs(link, 240, 225)
    assert out.airports == ["IAS", "BGY", "MXP", "CDG"]
    assert out.total_min == 1100 and out.flight_min == 240
    assert out.layover_total_min == 860
    assert out.crosses_midnight is True  # 23:05 departure, arrives next day
    assert back.airports == ["BVA", "BGY", "IAS"]


@pytest.mark.parametrize(
    "link",
    [
        None,
        "/search/X",
        "/search/X?t=garbage",
        "/search/IAS0503BCN09031?t=W617886198001789052000135BCNIAS_abc",
    ],
)
def test_parse_link_legs_bad_input_gives_none(link):
    assert parse_link_legs(link) == (None, None)


def test_map_offer_drops_chain_that_does_not_fit():
    raw = json.loads(REAL_FIXTURE.read_text(encoding="utf-8"))["data"][0] | {
        "origin_airport": "OTP"
    }
    assert map_offer(raw, 1, "eur", None).leg_out is None


def test_map_latest_builds_search_link():
    raw = json.loads(LATEST_FIXTURE.read_text(encoding="utf-8"))["data"][0]
    it = map_latest(raw, adults=2, marker="m")
    assert it.destination == "MIL" and it.destination_city == "MIL"
    assert it.price_total_eur == Decimal("70.00")
    assert it.local_depart_date == date(2027, 1, 21)
    assert it.deep_link == "https://www.aviasales.com/search/IAS2101MIL25012?marker=m"


@respx.mock
async def test_latest_prices_fill_gaps_without_duplicates(http):
    dated = json.loads(REAL_FIXTURE.read_text(encoding="utf-8"))
    latest = json.loads(LATEST_FIXTURE.read_text(encoding="utf-8"))
    respx.get(BASE_URL).mock(return_value=httpx.Response(200, json=dated))
    route = respx.get(LATEST_URL).mock(return_value=httpx.Response(200, json=latest))
    query = march_query(destination=None, depart_from=date(2027, 3, 1), depart_to=date(2027, 3, 31))
    raw = await TravelpayoutsProvider(http, "t", None).search(query)
    # the 9 March latest-price fares are the same trips as the 9 dated ones -> dropped
    assert len(raw) == 9 + 191 - 9
    assert route.calls.last.request.url.params["beginning_of_period"] == "2027-03-01"


def test_map_latest_date_only_and_naive_found_at():
    """Live /v2/prices/latest with period_type=month sends plain dates (seen 2026-12-01)."""
    raw = {
        "origin": "IAS",
        "destination": "PAR",
        "depart_date": "2027-03-14",
        "return_date": "2027-03-16",
        "found_at": "2026-12-01T16:36:39",
        "value": 61,
        "number_of_changes": 0,
    }
    it = map_latest(raw | {"origin": "BUH"}, adults=1, marker=None, origin="OTP")
    assert it.origin == "OTP"
    assert not it.times_known
    assert (it.local_depart_date, it.local_return_date) == (date(2027, 3, 14), date(2027, 3, 16))
    assert it.found_at == datetime(2026, 12, 1, 16, 36, 39, tzinfo=UTC)


@respx.mock
async def test_one_malformed_fare_is_skipped_not_fatal(http, payload, caplog):
    payload["data"][1].pop("departure_at")
    respx.get(BASE_URL).mock(return_value=httpx.Response(200, json=payload))
    respx.get(LATEST_URL).mock(return_value=httpx.Response(200, json=EMPTY))
    results = await TravelpayoutsProvider(http, "t", None).search(march_query())
    assert len(results) == 3
    assert "skipped 1 malformed" in caplog.text

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

from deals.config import HttpConfig
from deals.db import init_db
from deals.http import CachedHttp
from deals.models import SearchQuery
from deals.providers.flights.base import FlightProvider, merge_results, safe_search
from deals.providers.flights.travelpayouts import (
    BASE_URL,
    TravelpayoutsProvider,
    build_deep_link,
    map_offer,
    months_in_window,
)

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
async def test_search_filters_nights_and_stops(http, payload):
    route = respx.get(BASE_URL).mock(return_value=httpx.Response(200, json=payload))
    results = await TravelpayoutsProvider(http, "secret-token", None).search(march_query())
    # 0: ok (4 nights, direct); 1: ok (1 stop); 2: 14 nights -> out; 3: 2 stops -> out
    assert sorted(r.price_total_eur for r in results) == [Decimal("178.00"), Decimal("285.00")]
    sent = route.calls.last.request
    assert sent.headers["X-Access-Token"] == "secret-token"
    assert "secret-token" not in str(sent.url)
    assert sent.url.params["currency"] == "eur"


@respx.mock
async def test_search_uses_cache_on_second_call(http, payload):
    route = respx.get(BASE_URL).mock(return_value=httpx.Response(200, json=payload))
    provider = TravelpayoutsProvider(http, "t", None)
    await provider.search(march_query())
    await provider.search(march_query())
    assert route.call_count == 1


@respx.mock
async def test_retries_then_succeeds(http, payload):
    respx.get(BASE_URL).mock(side_effect=[httpx.Response(503), httpx.Response(200, json=payload)])
    results = await TravelpayoutsProvider(http, "t", None).search(march_query())
    assert len(results) == 2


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
    query = march_query(destination=None, min_nights=None, max_nights=None, adults=1, max_stops=2)
    results = await TravelpayoutsProvider(http, "t", "12345").search(query)
    # 9 recorded fares; the two IAS-CAN ones have 3 stops and are filtered out
    assert len(payload["data"]) == 9
    assert len(results) == 7
    cheapest = min(results, key=lambda r: r.price_total_eur)
    assert cheapest.price_total_eur == Decimal("61.00")
    assert cheapest.destination == "BVA"
    assert all(r.deep_link.startswith("https://www.aviasales.com/search/") for r in results)
    assert all(r.deep_link.endswith("&marker=12345") for r in results)
    assert all(r.departure_at.tzinfo == UTC for r in results)

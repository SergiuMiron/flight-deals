import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from deals.config import AppConfig, OriginsConfig
from deals.models import Itinerary, SearchQuery, TripType
from deals.providers.flights.travelpayouts import map_offer
from deals.rules.dates import date_pairs, dates_match, parse_weekdays
from deals.rules.pipeline import process
from deals.rules.ranking import ground_cost_per_trip, rank_by_origin, with_ground_cost

FIXTURES = Path(__file__).parent / "fixtures"
ORIGINS = OriginsConfig()


def q(**kw) -> SearchQuery:
    base = dict(depart_from=date(2027, 3, 1), depart_to=date(2027, 3, 31))
    return SearchQuery(**(base | kw))


# ---- dates ----


def test_parse_weekdays():
    assert parse_weekdays("Fri, sat,4") == [4, 5]
    assert parse_weekdays("") is None
    with pytest.raises(ValueError):
        parse_weekdays("funday")


def test_dates_match_nights_boundaries():
    query = q(min_nights=3, max_nights=6)
    assert dates_match(date(2027, 3, 5), date(2027, 3, 8), query)  # 3 nights
    assert dates_match(date(2027, 3, 5), date(2027, 3, 11), query)  # 6 nights
    assert not dates_match(date(2027, 3, 5), date(2027, 3, 7), query)
    assert not dates_match(date(2027, 3, 5), date(2027, 3, 12), query)
    assert not dates_match(date(2027, 3, 5), None, query)  # return trip needs a return
    assert not dates_match(date(2027, 4, 1), date(2027, 4, 4), query)  # outside window


def test_dates_match_weekdays():
    query = q(weekdays=[3, 4], return_weekdays=[6])  # Thu/Fri out, Sun back
    assert dates_match(date(2027, 3, 4), date(2027, 3, 7), query)  # Thu -> Sun
    assert not dates_match(date(2027, 3, 6), date(2027, 3, 7), query)  # Sat out
    assert not dates_match(date(2027, 3, 4), date(2027, 3, 8), query)  # Mon back


def test_one_way_ignores_return():
    assert dates_match(date(2027, 3, 5), None, q(trip_type=TripType.ONE_WAY))


def test_date_pairs_respects_rules_and_cap():
    pairs = date_pairs(q(depart_to=date(2027, 3, 7), min_nights=3, max_nights=4, weekdays=[4]))
    assert pairs == [(date(2027, 3, 5), date(2027, 3, 8)), (date(2027, 3, 5), date(2027, 3, 9))]
    assert len(date_pairs(q(min_nights=1, max_nights=14), max_pairs=20)) == 20


# ---- ranking ----


def trip(origin: str, dest: str, price: str, adults: int = 1, **kw) -> Itinerary:
    return Itinerary(
        provider="test",
        origin=origin,
        destination=dest,
        departure_at=datetime(2027, 3, 5, 6, tzinfo=UTC),
        return_at=datetime(2027, 3, 9, 18, tzinfo=UTC),
        adults=adults,
        price_total_eur=Decimal(price),
        deep_link="https://example.test",
        **kw,
    )


def test_ground_cost_per_person_both_ways():
    assert ground_cost_per_trip("IAS", ORIGINS) == 0
    assert with_ground_cost(trip("OTP", "BCN", "100", adults=2), ORIGINS).ground_cost_eur == 100
    one_way = trip("OTP", "BCN", "100").model_copy(update={"return_at": None})
    assert with_ground_cost(one_way, ORIGINS).ground_cost_eur == 25
    assert ground_cost_per_trip("SCV", ORIGINS) == Decimal("20")
    assert ground_cost_per_trip("BUH", ORIGINS) == Decimal("25")  # city code for OTP


def ranked(*its: Itinerary) -> list[Itinerary]:
    return rank_by_origin([with_ground_cost(i, ORIGINS) for i in its], ORIGINS)


def test_otp_shown_only_when_saving_at_least_threshold():
    # IAS 200; OTP 110 + 50 ground = 160 -> saves exactly 40 -> shown
    out = ranked(trip("IAS", "BCN", "200"), trip("OTP", "BCN", "110"))
    assert [i.origin for i in out] == ["IAS", "OTP"]
    assert "saves EUR 40.00 vs IAS" in out[1].notes[-1]
    # OTP 111 + 50 = 161 -> saves 39 -> hidden
    out = ranked(trip("IAS", "BCN", "200"), trip("OTP", "BCN", "111"))
    assert [i.origin for i in out] == ["IAS"]


def test_iasi_first_even_when_otp_is_cheaper():
    out = ranked(trip("OTP", "BCN", "20"), trip("IAS", "MIL", "300"), trip("IAS", "BCN", "250"))
    assert [(i.origin, i.destination) for i in out] == [
        ("IAS", "BCN"),
        ("IAS", "MIL"),
        ("OTP", "BCN"),
    ]


def test_otp_compared_by_city_and_kept_when_no_iasi_option():
    # BVA and CDG are both Paris: OTP->CDG must beat IAS->BVA
    out = ranked(trip("IAS", "BVA", "100"), trip("OTP", "CDG", "80"), trip("OTP", "TYO", "500"))
    assert [(i.origin, i.destination) for i in out] == [("IAS", "BVA"), ("OTP", "TYO")]
    assert "no IAS option found" in out[1].notes[-1]


# ---- pipeline on the real recording ----


def test_pipeline_on_real_ias_march_recording():
    data = json.loads(
        (FIXTURES / "travelpayouts_prices_for_dates_ias_anywhere_2027-03.json").read_text()
    )
    raw = [map_offer(r, 1, "eur", None) for r in data["data"]]
    out = process([raw], q(max_stops=2), AppConfig())
    # kept: PAR(BVA) 61, VLC 107, BRU(CRL) 127. CAN x2: 3 stops. The rest break rules:
    # IST 11h layover at OTP, PAR via BGY->MXP, STO via OTP->BBU, AMS via BGY->MXP.
    assert [str(i.price_total_eur) for i in out.results] == ["61.00", "107.00", "127.00"]
    assert out.out_of_query == 2
    reasons = {str(i.price_total_eur): r for i, r in out.rejected}
    assert "airport change BGY->MXP" in reasons["165.00"]
    assert "airport change OTP->BBU" in reasons["179.00"]
    assert any("660 min at OTP > 600" in r for r in reasons["164.00"])


def test_pipeline_budget_counts_ground_cost():
    out = process([[trip("OTP", "BCN", "100")]], q(max_price_eur=Decimal("140")), AppConfig())
    assert out.results == []
    assert out.rejected[0][1] == ["over budget EUR 140"]


def test_pipeline_drops_home_area_destinations():
    out = process([[trip("OTP", "RMO", "47"), trip("IAS", "BBU", "30")]], q(), AppConfig())
    assert out.results == []
    assert out.out_of_query == 2

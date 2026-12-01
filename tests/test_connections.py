from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from deals.config import ConnectionsConfig
from deals.models import Itinerary, LegSummary, Segment
from deals.rules.airports import city_of, same_city
from deals.rules.connections import (
    CHECK_NOTE,
    SELF_TRANSFER_NOTE,
    apply_connection_rules,
    check_itinerary,
    is_overnight,
    layovers_from_chain,
)

TZ = ZoneInfo("Europe/Bucharest")
CFG = ConnectionsConfig()


def seg(o: str, d: str, dep: datetime, minutes: int = 120, n: str = "1") -> Segment:
    return Segment(
        origin=o,
        destination=d,
        departure_at=dep,
        arrival_at=dep + timedelta(minutes=minutes),
        carrier="W4",
        flight_number=n,
    )


def two_legs(layover_min: int, *, start_h: int = 6, second_from: str = "BUD") -> list[Segment]:
    """IAS->BUD 2h, then BUD (or another airport) -> BCN after the layover."""
    first = seg("IAS", "BUD", datetime(2027, 3, 5, start_h, 0, tzinfo=UTC))
    assert first.arrival_at is not None
    second_dep = first.arrival_at + timedelta(minutes=layover_min)
    return [first, seg(second_from, "BCN", second_dep, n="2")]


def itin(**kw) -> Itinerary:
    base = dict(
        provider="test",
        origin="IAS",
        destination="BCN",
        departure_at=datetime(2027, 3, 5, 6, 0, tzinfo=UTC),
        price_total_eur=Decimal("100"),
        deep_link="https://example.test",
        stops_out=1,
    )
    return Itinerary(**(base | kw))


def test_airport_city_map():
    assert city_of("bgy") == "MIL"
    assert same_city("OTP", "BBU")
    assert not same_city("VIE", "BTS")
    assert city_of("XYZ") == "XYZ"


# ---- exact segments ----


def test_layover_exactly_at_minimum_is_ok():
    v = check_itinerary(itin(outbound=two_legs(90)), CFG, TZ)
    assert v.ok, v.reasons
    assert CHECK_NOTE not in v.notes  # exact times: nothing to double-check


def test_layover_one_minute_short_is_rejected():
    v = check_itinerary(itin(outbound=two_legs(89)), CFG, TZ)
    assert not v.ok
    assert "89 min at BUD < 90" in v.reasons[0]


def test_self_transfer_needs_three_hours():
    assert not check_itinerary(itin(outbound=two_legs(179), self_transfer=True), CFG, TZ).ok
    v = check_itinerary(itin(outbound=two_legs(180), self_transfer=True), CFG, TZ)
    assert v.ok
    assert SELF_TRANSFER_NOTE in v.notes


def test_max_layover_boundary():
    assert check_itinerary(itin(outbound=two_legs(600)), CFG, TZ).ok
    assert not check_itinerary(itin(outbound=two_legs(601)), CFG, TZ).ok


def test_overnight_layover_rejected_unless_opted_in():
    # lands BUD 22:00 UTC (00:00 Bucharest), leaves 6h later
    legs = two_legs(360, start_h=20)
    assert "overnight layover at BUD" in check_itinerary(itin(outbound=legs), CFG, TZ).reasons
    allow = CFG.model_copy(update={"allow_overnight": True})
    v = check_itinerary(itin(outbound=legs), allow, TZ)
    assert v.ok
    assert "overnight layover at BUD" in v.notes


def test_is_overnight_edges():
    eve = datetime(2027, 3, 5, 18, 0, tzinfo=UTC)  # 20:00 local
    assert not is_overnight(eve, eve + timedelta(hours=1), TZ)  # 20:00-21:00
    assert is_overnight(eve, eve + timedelta(hours=5), TZ)  # crosses midnight
    early = datetime(2027, 3, 5, 2, 30, tzinfo=UTC)  # 04:30 local
    assert is_overnight(early, early + timedelta(hours=2), TZ)
    assert not is_overnight(early + timedelta(minutes=30), early + timedelta(hours=2), TZ)


def test_airport_change_rejected_unless_opted_in():
    legs = two_legs(240, second_from="BUH")  # arrive BUD, leave from another airport
    v = check_itinerary(itin(outbound=legs), CFG, TZ)
    assert "airport change BUD->BUH" in v.reasons
    allow = CFG.model_copy(update={"allow_airport_change": True})
    v = check_itinerary(itin(outbound=legs), allow, TZ)
    assert v.ok and v.self_transfer


def test_airport_change_uses_self_transfer_minimum():
    allow = CFG.model_copy(update={"allow_airport_change": True})
    legs = two_legs(150, second_from="BUH")
    assert "150 min at BUD < 180" in check_itinerary(itin(outbound=legs), allow, TZ).reasons[0]


# ---- Travelpayouts-style chains ----


def leg(airports: list[str], total: int | None, flight: int | None, midnight=False) -> LegSummary:
    return LegSummary(
        airports=airports, total_min=total, flight_min=flight, crosses_midnight=midnight
    )


def test_chain_ground_transfer_is_one_connection():
    points = layovers_from_chain(leg(["IAS", "BGY", "MXP", "CDG"], 1100, 240))
    assert len(points) == 1
    assert (points[0].arrive_airport, points[0].depart_airport) == ("BGY", "MXP")
    assert points[0].minutes == 860
    assert layovers_from_chain(leg(["IAS", "BVA"], 190, 190)) == []


def test_chain_airport_change_rejected_like_real_bgy_mxp():
    it = itin(destination="CDG", leg_out=leg(["IAS", "BGY", "MXP", "CDG"], 500, 240))
    v = check_itinerary(it, CFG, TZ)
    assert v.reasons == ["airport change BGY->MXP"]


def test_chain_single_connection_layover_is_checked():
    ok = itin(leg_out=leg(["IAS", "OTP", "BCN"], 400, 310))  # 90 min layover
    assert check_itinerary(ok, CFG, TZ).ok
    short = itin(leg_out=leg(["IAS", "OTP", "BCN"], 399, 310))
    assert not check_itinerary(short, CFG, TZ).ok


def test_chain_overnight_needs_midnight_and_long_wait():
    late = itin(leg_out=leg(["IAS", "OTP", "BCN"], 610, 310, midnight=True))  # 300 min
    assert "overnight layover at OTP" in check_itinerary(late, CFG, TZ).reasons
    short_late = itin(leg_out=leg(["IAS", "OTP", "BCN"], 450, 310, midnight=True))  # 140 min
    assert check_itinerary(short_late, CFG, TZ).ok


def test_chain_multi_stop_uses_sum_bounds():
    chain = ["IAS", "OTP", "IST", "BCN"]
    fine = check_itinerary(itin(stops_out=2, leg_out=leg(chain, 900, 500)), CFG, TZ)
    assert fine.ok and CHECK_NOTE in fine.notes
    too_short = check_itinerary(itin(stops_out=2, leg_out=leg(chain, 650, 500)), CFG, TZ)
    assert "at least one is too short" in too_short.reasons[0]
    too_long = check_itinerary(itin(stops_out=2, leg_out=leg(chain, 1801, 500)), CFG, TZ)
    assert any("too long" in r for r in too_long.reasons)


def test_chain_journey_too_long():
    it = itin(stops_out=2, leg_out=leg(["IAS", "OTP", "IST", "BKK"], 1500, 1000))
    assert "journey 1500 min > 1440 min" in check_itinerary(it, CFG, TZ).reasons


def test_unknown_layovers_are_noted_not_rejected():
    v = check_itinerary(itin(stops_out=1), CFG, TZ)
    assert v.ok
    assert v.notes == [CHECK_NOTE]


def test_open_jaw_is_a_note():
    it = itin(
        destination="ARN",
        stops_out=0,
        leg_out=leg(["IAS", "ARN"], 200, 200),
        leg_back=leg(["VST", "OTP"], 200, 200),
    )
    v = check_itinerary(it, CFG, TZ)
    assert v.ok
    assert "returns from VST (arrives at ARN)" in v.notes
    assert "returns to OTP" in v.notes


@pytest.mark.parametrize("stops", [0, None])
def test_direct_has_no_notes(stops):
    assert check_itinerary(itin(stops_out=0, stops_back=stops), CFG, TZ).notes == []


def test_apply_connection_rules_splits_and_annotates():
    good = itin(stops_out=1)
    bad = itin(outbound=two_legs(30))
    kept, rejected = apply_connection_rules([good, bad], CFG, TZ)
    assert kept[0].notes == [CHECK_NOTE]
    assert rejected[0][0] is bad

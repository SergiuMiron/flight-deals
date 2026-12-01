"""Turn raw provider results into the list the user sees (pure).

merge -> query filters (dates, weekdays, nights, stops) -> connection rules
-> ground cost -> budget -> Iasi-first ranking.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from zoneinfo import ZoneInfo

from deals.config import AppConfig
from deals.models import Itinerary, SearchQuery
from deals.providers.flights.base import merge_results
from deals.rules.airports import city_of
from deals.rules.connections import apply_connection_rules
from deals.rules.dates import dates_match
from deals.rules.ranking import rank_by_origin, with_ground_cost


@dataclass
class SearchOutcome:
    results: list[Itinerary]
    rejected: list[tuple[Itinerary, list[str]]] = field(default_factory=list)  # broke a rule
    out_of_query: int = 0  # fares for other dates/stops than asked (normal for month calls)


def local_dates(it: Itinerary, tz: ZoneInfo) -> tuple[date, date | None]:
    dep = it.local_depart_date or it.departure_at.astimezone(tz).date()
    ret = it.local_return_date
    if ret is None and it.return_at is not None:
        ret = it.return_at.astimezone(tz).date()
    return dep, ret


def query_reasons(
    it: Itinerary, q: SearchQuery, tz: ZoneInfo, home_area: frozenset[str] = frozenset()
) -> list[str]:
    """Why an itinerary doesn't match the query (empty = it matches). Price is checked later."""
    reasons: list[str] = []
    if city_of(it.destination) in home_area or (it.destination_city or "") in home_area:
        reasons.append("destination is in the home area")
    dep, ret = local_dates(it, tz)
    if not dates_match(dep, ret, q):
        reasons.append("outside dates/nights/weekdays")
    if it.stops_out > q.max_stops or (it.stops_back or 0) > q.max_stops:
        reasons.append(f"more than {q.max_stops} stops")
    return reasons


def process(batches: list[list[Itinerary]], q: SearchQuery, cfg: AppConfig) -> SearchOutcome:
    tz = ZoneInfo(cfg.display_tz)
    rejected: list[tuple[Itinerary, list[str]]] = []
    home = frozenset(city_of(a) for a in cfg.origins.home_area) | set(cfg.origins.home_area)
    merged = merge_results(batches)
    matching = [it for it in merged if not query_reasons(it, q, tz, home)]
    kept, bad = apply_connection_rules(matching, cfg.connections, tz)
    rejected.extend(bad)
    priced: list[Itinerary] = []
    for it in kept:
        it = with_ground_cost(it, cfg.origins)
        if q.max_price_eur is not None and it.effective_total_eur > q.max_price_eur:
            rejected.append((it, [f"over budget EUR {q.max_price_eur}"]))
        else:
            priced.append(it)
    return SearchOutcome(rank_by_origin(priced, cfg.origins), rejected, len(merged) - len(matching))

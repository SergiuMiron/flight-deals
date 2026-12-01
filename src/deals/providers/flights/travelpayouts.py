"""Travelpayouts / Aviasales Data API (cached prices).

Docs: https://travelpayouts.github.io/slate/  (v3 endpoint: /aviasales/v3/prices_for_dates)
Prices come from Aviasales' cache of recent user searches, so they can be stale.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

from deals.http import CachedHttp
from deals.models import Itinerary, SearchQuery, Segment, TripType
from deals.providers.flights.base import FlightProvider

BASE_URL = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"
SITE = "https://www.aviasales.com"


def months_in_window(start: date, end: date) -> list[str]:
    """'YYYY-MM' strings covering the window, so we make one call per month, not per day."""
    months: list[str] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def build_deep_link(
    origin: str,
    destination: str,
    depart: date,
    ret: date | None,
    adults: int,
    marker: str | None,
    link: str | None = None,
) -> str:
    """Use the API's own `link` if present, else build an Aviasales search URL."""
    if link:
        url = SITE + link
    else:
        path = f"{origin}{depart:%d%m}{destination}"
        if ret:
            path += f"{ret:%d%m}"
        url = f"{SITE}/search/{path}{adults}"
    if marker:
        url += ("&" if "?" in url else "?") + urlencode({"marker": marker})
    return url


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def map_offer(raw: dict[str, Any], adults: int, currency: str, marker: str | None) -> Itinerary:
    """Map one prices_for_dates entry to an Itinerary. Prices are per adult."""
    dep = _parse_dt(raw["departure_at"])
    ret = _parse_dt(raw["return_at"]) if raw.get("return_at") else None
    origin = raw.get("origin_airport") or raw["origin"]
    dest = raw.get("destination_airport") or raw["destination"]
    carrier = raw.get("airline", "")
    flight_no = str(raw.get("flight_number", ""))
    outbound = (
        [
            Segment(
                origin=origin,
                destination=dest,
                departure_at=dep,
                carrier=carrier,
                flight_number=flight_no,
            )
        ]
        if carrier and flight_no
        else []
    )
    per_adult = Decimal(str(raw["price"]))
    return Itinerary(
        provider="travelpayouts",
        origin=origin,
        destination=dest,
        departure_at=dep,
        return_at=ret,
        outbound=outbound,
        stops_out=int(raw.get("transfers", 0)),
        stops_back=raw.get("return_transfers"),
        duration_min=raw.get("duration"),
        adults=adults,
        price_total_eur=(per_adult * adults).quantize(Decimal("0.01")),
        source_currency=currency.upper(),
        fx_rate_to_eur=Decimal("1"),
        bag_note="cached fare, usually without bags; check on the booking site",
        deep_link=build_deep_link(
            origin, dest, dep.date(), ret.date() if ret else None, adults, marker, raw.get("link")
        ),
    )


def _in_window(it: Itinerary, q: SearchQuery) -> bool:
    if not q.depart_from <= it.departure_at.date() <= q.depart_to:
        return False
    if it.stops_out > q.max_stops:
        return False
    if q.trip_type is TripType.RETURN:
        if it.return_at is None:
            return False
        nights = (it.return_at.date() - it.departure_at.date()).days
        if q.min_nights is not None and nights < q.min_nights:
            return False
        if q.max_nights is not None and nights > q.max_nights:
            return False
    return q.max_price_eur is None or it.price_total_eur <= q.max_price_eur


class TravelpayoutsProvider(FlightProvider):
    name = "travelpayouts"

    def __init__(
        self, http: CachedHttp, token: str, marker: str | None, ttl_s: int = 43200
    ) -> None:
        self._http = http
        self._token = token
        self._marker = marker
        self._ttl = ttl_s

    async def search(self, query: SearchQuery) -> list[Itinerary]:
        results: list[Itinerary] = []
        for origin in query.origins:
            for month in months_in_window(query.depart_from, query.depart_to):
                params: dict[str, Any] = {
                    "origin": origin,
                    "departure_at": month,
                    "one_way": str(query.trip_type is TripType.ONE_WAY).lower(),
                    "direct": str(query.max_stops == 0).lower(),
                    "currency": "eur",
                    "sorting": "price",
                    "limit": 1000,
                }
                if query.destination:
                    params["destination"] = query.destination
                data = await self._http.get_json(
                    BASE_URL,
                    params=params,
                    headers={"X-Access-Token": self._token},
                    ttl_s=self._ttl,
                )
                if not data.get("success", True):
                    raise RuntimeError(f"travelpayouts error: {data.get('error')}")
                currency = data.get("currency", "eur")
                if currency.lower() != "eur":
                    raise RuntimeError(f"unexpected currency {currency}")
                for raw in data.get("data", []):
                    it = map_offer(raw, query.adults, currency, self._marker)
                    if _in_window(it, query):
                        results.append(it)
        return results

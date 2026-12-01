"""Travelpayouts / Aviasales Data API (cached prices).

Docs: https://travelpayouts.github.io/slate/
- /aviasales/v3/prices_for_dates: flight number, airline and a deep `link`. Thin for IAS.
- /v2/prices/latest: broad (many destinations and dates) but no link or flight details.
Both are called once per origin per month. Latest-price fares already covered by a
prices_for_dates fare (same origin, city and dates) are dropped.
Prices come from Aviasales' cache of recent user searches, so they can be stale.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from deals.http import CachedHttp
from deals.models import Itinerary, LegSummary, SearchQuery, Segment, TripType
from deals.providers.flights.base import FlightProvider
from deals.rules.dates import months_in_window

__all__ = ["BASE_URL", "LATEST_URL", "TravelpayoutsProvider", "months_in_window"]

log = logging.getLogger(__name__)

BASE_URL = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"
LATEST_URL = "https://api.travelpayouts.com/v2/prices/latest"
SITE = "https://www.aviasales.com"
CACHED_BAG_NOTE = "cached fare, usually without bags; check on the booking site"

# Undocumented `t=` value of the deep link: 2-char carrier, then per direction a 10-digit
# local start (written as a unix timestamp), 10-digit local end, 6-digit door-to-door
# minutes and the airport chain. Example: W4 1805003100 1805010900 000190 IASBVA ...
_T_HEAD = re.compile(r"^[A-Z0-9]{2}((?:\d{26}(?:[A-Z]{3})+)+)$")
_T_DIR = re.compile(r"(\d{10})(\d{10})(\d{6})((?:[A-Z]{3})+)")


def parse_link_legs(
    link: str | None, flight_out: int | None = None, flight_back: int | None = None
) -> tuple[LegSummary | None, LegSummary | None]:
    """Decode the airport chain per direction. Anything unexpected -> (None, None)."""
    if not link:
        return None, None
    t = parse_qs(urlsplit(link).query).get("t", [""])[0].split("_")[0]
    head = _T_HEAD.match(t)
    if not head:
        return None, None
    parts = _T_DIR.findall(head.group(1))
    if not 1 <= len(parts) <= 2:
        return None, None
    legs: list[LegSummary] = []
    for (start, end, minutes, chain), flight in zip(parts, (flight_out, flight_back), strict=False):
        s = datetime.fromtimestamp(int(start), UTC).date()
        e = datetime.fromtimestamp(int(end), UTC).date()
        legs.append(
            LegSummary(
                airports=[chain[i : i + 3] for i in range(0, len(chain), 3)],
                total_min=int(minutes),
                flight_min=flight,
                crosses_midnight=e > s,
            )
        )
    return legs[0], legs[1] if len(legs) > 1 else None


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
    """ISO datetime; a value without an offset (e.g. latest `found_at`) is taken as UTC."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def map_offer(raw: dict[str, Any], adults: int, currency: str, marker: str | None) -> Itinerary:
    """Map one prices_for_dates entry to an Itinerary. Prices are per adult."""
    dep = _parse_dt(raw["departure_at"])
    ret = _parse_dt(raw["return_at"]) if raw.get("return_at") else None
    origin = raw.get("origin_airport") or raw["origin"]
    dest = raw.get("destination_airport") or raw["destination"]
    leg_out, leg_back = parse_link_legs(
        raw.get("link"), raw.get("duration_to"), raw.get("duration_back")
    )
    if leg_out and (leg_out.airports[0] != origin or leg_out.airports[-1] != dest):
        leg_out, leg_back = None, None  # chain doesn't fit the fare: ignore it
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
        destination_city=raw.get("destination"),
        departure_at=dep,
        return_at=ret,
        local_depart_date=dep.date(),
        local_return_date=ret.date() if ret else None,
        outbound=outbound,
        stops_out=int(raw.get("transfers", 0)),
        stops_back=raw.get("return_transfers"),
        duration_min=raw.get("duration"),
        adults=adults,
        price_total_eur=(per_adult * adults).quantize(Decimal("0.01")),
        source_currency=currency.upper(),
        fx_rate_to_eur=Decimal("1"),
        bag_note=CACHED_BAG_NOTE,
        leg_out=leg_out,
        leg_back=leg_back,
        deep_link=build_deep_link(
            origin, dest, dep.date(), ret.date() if ret else None, adults, marker, raw.get("link")
        ),
    )


def _parse_dt_or_date(value: str) -> tuple[datetime, date, bool]:
    """(UTC-able datetime, local date, times_known). Date-only values get a noon-UTC placeholder."""
    if len(value) == 10:
        d = date.fromisoformat(value)
        return datetime.combine(d, time(12), UTC), d, False
    dt = _parse_dt(value)
    return dt, dt.date(), True


def map_latest(
    raw: dict[str, Any], adults: int, marker: str | None, origin: str | None = None
) -> Itinerary:
    """Map one /v2/prices/latest entry. Destination is a city; stops = max of both ways.

    With period_type=month the API sends plain dates ('2027-03-14'), not times, and the
    origin as a city (BUH for an OTP query), so the queried `origin` overrides it.
    """
    dep, dep_date, known = _parse_dt_or_date(raw["depart_date"])
    ret, ret_date = None, None
    if raw.get("return_date"):
        ret, ret_date, ret_known = _parse_dt_or_date(raw["return_date"])
        known = known and ret_known
    origin, dest = origin or raw["origin"], raw["destination"]
    per_adult = Decimal(str(raw["value"]))
    return Itinerary(
        provider="travelpayouts",
        origin=origin,
        destination=dest,
        destination_city=dest,
        departure_at=dep,
        return_at=ret,
        local_depart_date=dep_date,
        local_return_date=ret_date,
        times_known=known,
        stops_out=int(raw.get("number_of_changes", 0)),
        duration_min=raw.get("duration"),
        adults=adults,
        price_total_eur=(per_adult * adults).quantize(Decimal("0.01")),
        bag_note=CACHED_BAG_NOTE,
        notes=["exact flights shown on the booking site"],
        deep_link=build_deep_link(origin, dest, dep_date, ret_date, adults, marker),
        found_at=_parse_dt(raw["found_at"]) if raw.get("found_at") else None,
    )


def _map_all(rows: list[dict[str, Any]], mapper: Any, *args: Any) -> list[Itinerary]:
    """Map rows; a malformed row is logged and skipped instead of failing the provider."""
    out: list[Itinerary] = []
    errors: set[str] = set()
    for raw in rows:
        try:
            out.append(mapper(raw, *args))
        except (KeyError, ValueError, TypeError) as exc:
            errors.add(type(exc).__name__)
    if errors:
        skipped = len(rows) - len(out)
        log.warning("travelpayouts: skipped %d malformed fares (%s)", skipped, ", ".join(errors))
    return out


def _trip_key(it: Itinerary) -> tuple[str, str, date | None, date | None]:
    city = it.destination_city or it.destination
    return (it.origin, city, it.local_depart_date, it.local_return_date)


def combine(detailed: list[Itinerary], latest: list[Itinerary]) -> list[Itinerary]:
    """Detailed fares plus latest-price fares for trips the detailed ones don't cover."""
    seen = {_trip_key(it) for it in detailed}
    return detailed + [it for it in latest if _trip_key(it) not in seen]


class TravelpayoutsProvider(FlightProvider):
    name = "travelpayouts"

    def __init__(
        self, http: CachedHttp, token: str, marker: str | None, ttl_s: int = 43200
    ) -> None:
        self._http = http
        self._token = token
        self._marker = marker
        self._ttl = ttl_s

    async def _get(self, url: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        data = await self._http.get_json(
            url, params=params, headers={"X-Access-Token": self._token}, ttl_s=self._ttl
        )
        if not data.get("success", True):
            raise RuntimeError(f"travelpayouts error: {data.get('error')}")
        currency = str(data.get("currency", "eur"))
        if currency.lower() != "eur":
            raise RuntimeError(f"unexpected currency {currency}")
        return list(data.get("data", []))

    async def search(self, query: SearchQuery) -> list[Itinerary]:
        """Raw fares for every month in the window. Filtering happens in deals.rules."""
        one_way = str(query.trip_type is TripType.ONE_WAY).lower()
        detailed: list[Itinerary] = []
        latest: list[Itinerary] = []
        for origin in query.origins:
            for month in months_in_window(query.depart_from, query.depart_to):
                common: dict[str, Any] = {"origin": origin, "currency": "eur", "one_way": one_way}
                if query.destination:
                    common["destination"] = query.destination
                dated = common | {
                    "departure_at": month,
                    "direct": str(query.max_stops == 0).lower(),
                    "sorting": "price",
                    "limit": 1000,
                }
                rows = await self._get(BASE_URL, dated)
                detailed += _map_all(rows, map_offer, query.adults, "eur", self._marker)
                recent = common | {
                    "period_type": "month",
                    "beginning_of_period": f"{month}-01",
                    "show_to_affiliates": "true",
                    "sorting": "price",
                    "limit": 1000,
                }
                rows = await self._get(LATEST_URL, recent)
                latest += _map_all(rows, map_latest, query.adults, self._marker, origin)
        return combine(detailed, latest)

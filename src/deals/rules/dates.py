"""Flexible-date helpers (pure).

Providers with a calendar/month endpoint call it once per month (`months_in_window`).
Providers that need exact dates use `date_pairs`, which is capped so a wide window
can't burn the API quota.
"""

from __future__ import annotations

from datetime import date, timedelta

from deals.models import SearchQuery, TripType

WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def months_in_window(start: date, end: date) -> list[str]:
    """'YYYY-MM' strings covering the window, so we make one call per month, not per day."""
    months: list[str] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def parse_weekdays(value: str | None) -> list[int] | None:
    """'fri,sat' or '4,5' -> [4, 5]. None/empty means any day."""
    if not value:
        return None
    days: list[int] = []
    for part in value.split(","):
        p = part.strip().lower()[:3]
        if not p:
            continue
        day = int(p) if p.isdigit() else WEEKDAYS.get(p)
        if day is None or not 0 <= day <= 6:
            raise ValueError(f"unknown weekday: {part!r}")
        days.append(day)
    return sorted(set(days)) or None


def dates_match(depart: date, ret: date | None, q: SearchQuery) -> bool:
    """Departure window, weekdays and trip length."""
    if not q.depart_from <= depart <= q.depart_to:
        return False
    if q.weekdays and depart.weekday() not in q.weekdays:
        return False
    if q.trip_type is TripType.ONE_WAY:
        return True
    if ret is None:
        return False
    if q.return_weekdays and ret.weekday() not in q.return_weekdays:
        return False
    if q.return_from and ret < q.return_from:
        return False
    if q.return_to and ret > q.return_to:
        return False
    nights = (ret - depart).days
    if nights < 0:
        return False
    if q.min_nights is not None and nights < q.min_nights:
        return False
    return q.max_nights is None or nights <= q.max_nights


def date_pairs(q: SearchQuery, max_pairs: int = 60) -> list[tuple[date, date | None]]:
    """Every (depart, return) pair the query allows, earliest first, capped at max_pairs."""
    pairs: list[tuple[date, date | None]] = []
    lo = q.min_nights if q.min_nights is not None else 1
    hi = q.max_nights if q.max_nights is not None else max(lo, 14)
    d = q.depart_from
    while d <= q.depart_to and len(pairs) < max_pairs:
        if q.trip_type is TripType.ONE_WAY:
            if dates_match(d, None, q):
                pairs.append((d, None))
        else:
            for n in range(lo, hi + 1):
                r = d + timedelta(days=n)
                if dates_match(d, r, q):
                    pairs.append((d, r))
                    if len(pairs) >= max_pairs:
                        break
        d += timedelta(days=1)
    return pairs

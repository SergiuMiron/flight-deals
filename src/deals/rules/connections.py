"""Connection safety rules (pure functions).

Two data sources:
- Segments with times (live providers): exact layovers, checked one by one.
- LegSummary (Travelpayouts deep link): airport chain + door-to-door and in-air minutes.
  With one connection the layover is exact (total - flight). With more, only the sum is
  known, so we reject when the sum proves a rule is broken and otherwise just warn.
Unknown data never rejects a trip; it adds a "check on the booking site" note instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time
from itertools import pairwise
from zoneinfo import ZoneInfo

from deals.config import ConnectionsConfig
from deals.models import Itinerary, LegSummary, Segment
from deals.rules.airports import same_city

CHECK_NOTE = "connection: check layovers on the booking site"
SELF_TRANSFER_NOTE = "self-transfer, not protected: separate tickets, no checked bag through"
OVERNIGHT_MIN = 240  # a midnight-crossing connection this long counts as an overnight layover
NIGHT_END = time(5, 0)


@dataclass(frozen=True)
class Layover:
    arrive_airport: str
    depart_airport: str
    minutes: int | None = None
    overnight: bool | None = None

    @property
    def airport_change(self) -> bool:
        return self.arrive_airport != self.depart_airport


@dataclass
class Verdict:
    ok: bool = True
    reasons: list[str] = field(default_factory=list)  # why it was rejected
    notes: list[str] = field(default_factory=list)
    self_transfer: bool = False

    def reject(self, reason: str) -> None:
        self.ok = False
        self.reasons.append(reason)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)


def is_overnight(arrive: datetime, depart: datetime, tz: ZoneInfo) -> bool:
    """True if the layover touches 00:00-05:00 local time (approximated by `tz`)."""
    a, d = arrive.astimezone(tz), depart.astimezone(tz)
    if d.date() > a.date():
        return True
    return a.time() < NIGHT_END


def layovers_from_segments(segments: list[Segment], tz: ZoneInfo) -> list[Layover] | None:
    """Exact layovers, or None if any arrival time is missing."""
    out: list[Layover] = []
    for prev, nxt in pairwise(segments):
        if prev.arrival_at is None:
            return None
        minutes = int((nxt.departure_at - prev.arrival_at).total_seconds() // 60)
        overnight = is_overnight(prev.arrival_at, nxt.departure_at, tz)
        out.append(Layover(prev.destination, nxt.origin, minutes, overnight))
    return out


def layovers_from_chain(leg: LegSummary) -> list[Layover]:
    """Connection points of an airport chain. Same-city neighbours = ground transfer."""
    chain = leg.airports
    points: list[Layover] = []
    i, last = 1, len(chain) - 1
    while i < last:
        arr = chain[i]
        if i + 1 < last and chain[i + 1] != arr and same_city(arr, chain[i + 1]):
            points.append(Layover(arr, chain[i + 1]))
            i += 2
        else:
            points.append(Layover(arr, arr))
            i += 1
    if len(points) == 1 and leg.layover_total_min is not None:
        minutes = leg.layover_total_min
        overnight = None
        if leg.crosses_midnight is not None:
            overnight = leg.crosses_midnight and minutes >= OVERNIGHT_MIN
        points = [Layover(points[0].arrive_airport, points[0].depart_airport, minutes, overnight)]
    return points


def _min_for(lay: Layover, self_transfer: bool, cfg: ConnectionsConfig) -> int:
    if self_transfer or lay.airport_change:
        return cfg.self_transfer_min
    return cfg.min_connection_min


def check_layovers(
    layovers: list[Layover],
    v: Verdict,
    cfg: ConnectionsConfig,
    self_transfer: bool,
    exact: bool,
    layover_sum: int | None = None,
) -> None:
    """Apply the rules to one direction's connections, writing into the verdict."""
    for lay in layovers:
        where = lay.arrive_airport
        if lay.airport_change:
            v.self_transfer = True
            if not cfg.allow_airport_change:
                v.reject(f"airport change {lay.arrive_airport}->{lay.depart_airport}")
            else:
                v.note(f"airport change {lay.arrive_airport}->{lay.depart_airport}")
        if lay.minutes is not None:
            need = _min_for(lay, self_transfer, cfg)
            if lay.minutes < need:
                v.reject(f"layover {lay.minutes} min at {where} < {need} min")
            if lay.minutes > cfg.max_layover_min:
                v.reject(f"layover {lay.minutes} min at {where} > {cfg.max_layover_min} min")
        if lay.overnight and not cfg.allow_overnight:
            v.reject(f"overnight layover at {where}")
        elif lay.overnight:
            v.note(f"overnight layover at {where}")
    if len(layovers) > 1 and layover_sum is not None:
        # Only the total is known. If every layover met the rules, the sum would be in range.
        n = len(layovers)
        need = max(_min_for(lay, self_transfer, cfg) for lay in layovers)
        if layover_sum < n * cfg.min_connection_min:
            v.reject(f"{n} layovers total {layover_sum} min: at least one is too short")
        elif layover_sum < n * need:
            v.note(f"{n} layovers total {layover_sum} min: may be tight for a self-transfer")
        if layover_sum > n * cfg.max_layover_min:
            v.reject(f"{n} layovers total {layover_sum} min: at least one is too long")
    if layovers and not exact:
        v.note(CHECK_NOTE)


def _check_direction(
    segments: list[Segment],
    leg: LegSummary | None,
    stops: int | None,
    v: Verdict,
    cfg: ConnectionsConfig,
    self_transfer: bool,
    tz: ZoneInfo,
) -> None:
    if len(segments) >= 2:
        exact = layovers_from_segments(segments, tz)
        if exact is not None:
            check_layovers(exact, v, cfg, self_transfer, exact=True)
            return
    if leg is not None and len(leg.airports) >= 2:
        if leg.total_min is not None and leg.total_min > cfg.max_direction_min:
            v.reject(f"journey {leg.total_min} min > {cfg.max_direction_min} min")
        lays = layovers_from_chain(leg)
        check_layovers(lays, v, cfg, self_transfer, exact=False, layover_sum=leg.layover_total_min)
        return
    if stops:
        v.note(CHECK_NOTE)


def check_itinerary(it: Itinerary, cfg: ConnectionsConfig, tz: ZoneInfo) -> Verdict:
    v = Verdict(self_transfer=it.self_transfer)
    _check_direction(it.outbound, it.leg_out, it.stops_out, v, cfg, it.self_transfer, tz)
    _check_direction(it.inbound, it.leg_back, it.stops_back, v, cfg, it.self_transfer, tz)
    if it.duration_min is not None and not (it.leg_out or it.leg_back):
        limit = cfg.max_direction_min * (2 if it.return_at else 1)
        if it.duration_min > limit:
            v.reject(f"journey {it.duration_min} min > {limit} min")
    if it.leg_out and it.leg_back:
        arrived, leaves = it.leg_out.airports[-1], it.leg_back.airports[0]
        if arrived != leaves:
            v.note(f"returns from {leaves} (arrives at {arrived})")
        if it.leg_back.airports[-1] != it.leg_out.airports[0]:
            v.note(f"returns to {it.leg_back.airports[-1]}")
    if v.self_transfer:
        v.note(SELF_TRANSFER_NOTE)
    return v


def apply_connection_rules(
    its: list[Itinerary], cfg: ConnectionsConfig, tz: ZoneInfo
) -> tuple[list[Itinerary], list[tuple[Itinerary, list[str]]]]:
    """Split into (kept with notes, rejected with reasons)."""
    kept: list[Itinerary] = []
    rejected: list[tuple[Itinerary, list[str]]] = []
    for it in its:
        v = check_itinerary(it, cfg, tz)
        if not v.ok:
            rejected.append((it, v.reasons))
            continue
        notes = it.notes + [n for n in v.notes if n not in it.notes]
        kept.append(it.model_copy(update={"notes": notes, "self_transfer": v.self_transfer}))
    return kept, rejected

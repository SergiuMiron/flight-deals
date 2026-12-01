"""Origin ranking: Iasi first, Bucharest (and extras) only when clearly cheaper.

A secondary origin pays ground transport (per person, per direction). Its result is kept
only if, after that cost, it beats the best primary-origin fare to the same city by at
least `otp_min_saving_eur`, or if no primary origin flies there at all.
"""

from __future__ import annotations

from decimal import Decimal

from deals.config import OriginsConfig
from deals.models import Itinerary
from deals.rules.airports import city_of


def ground_cost_per_trip(origin: str, cfg: OriginsConfig) -> Decimal:
    """Per person, per direction. Zero for primary origins. Matches airport or city code."""
    city = city_of(origin)
    if city in {city_of(o) for o in cfg.primary}:
        return Decimal("0")
    if city in {city_of(o) for o in cfg.secondary}:
        return cfg.ground_cost_ias_otp_eur
    return cfg.ground_cost_extra_eur


def with_ground_cost(it: Itinerary, cfg: OriginsConfig) -> Itinerary:
    directions = 2 if it.return_at else 1
    cost = ground_cost_per_trip(it.origin, cfg) * directions * it.adults
    return it.model_copy(update={"ground_cost_eur": cost.quantize(Decimal("0.01"))})


def dest_key(it: Itinerary) -> str:
    return city_of(it.destination_city or it.destination)


def rank_by_origin(its: list[Itinerary], cfg: OriginsConfig) -> list[Itinerary]:
    """Primary-origin results first (cheapest first), then secondary ones that pass the bar."""
    home = {city_of(o) for o in cfg.primary}
    primary = [it for it in its if city_of(it.origin) in home]
    others = [it for it in its if city_of(it.origin) not in home]
    best: dict[str, Decimal] = {}
    for it in primary:
        key = dest_key(it)
        if key not in best or it.effective_total_eur < best[key]:
            best[key] = it.effective_total_eur
    shown: list[Itinerary] = []
    label = "/".join(cfg.primary)
    for it in others:
        ground = f"+EUR {it.ground_cost_eur} ground transport {label}-{it.origin}"
        ref = best.get(dest_key(it))
        if ref is None:
            note = f"{ground}; no {label} option found"
        else:
            saving = ref - it.effective_total_eur
            if saving < cfg.otp_min_saving_eur:
                continue
            note = f"{ground}; saves EUR {saving} vs {label}"
        shown.append(it.model_copy(update={"notes": [*it.notes, note]}))
    primary.sort(key=lambda i: (i.effective_total_eur, i.departure_at))
    shown.sort(key=lambda i: (i.effective_total_eur, i.departure_at))
    return primary + shown

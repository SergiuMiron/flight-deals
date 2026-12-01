"""Flight provider interface. Providers only fetch and map data. Rules live in deals.rules."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from deals.models import Itinerary, SearchQuery

log = logging.getLogger(__name__)


class FlightProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def search(self, query: SearchQuery) -> list[Itinerary]:
        """Return itineraries for the query. May raise; use safe_search to call it."""


async def safe_search(provider: FlightProvider, query: SearchQuery) -> list[Itinerary]:
    """Call a provider without letting it break the run: log the error and return []."""
    try:
        return await provider.search(query)
    except Exception as exc:
        log.error("provider %s failed: %s", provider.name, type(exc).__name__)
        return []


def merge_results(results: list[list[Itinerary]]) -> list[Itinerary]:
    """Flatten provider results, keep the cheapest per dedupe key, sort by price."""
    best: dict[str, Itinerary] = {}
    for batch in results:
        for it in batch:
            current = best.get(it.dedupe_key)
            if current is None or it.price_total_eur < current.price_total_eur:
                best[it.dedupe_key] = it
    return sorted(best.values(), key=lambda i: i.price_total_eur)

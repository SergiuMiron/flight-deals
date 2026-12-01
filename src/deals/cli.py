"""Command line interface: `deals search ...`."""

from __future__ import annotations

import asyncio
import calendar
import json
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import typer
from rich.console import Console
from rich.table import Table

from deals.config import get_config, get_secrets
from deals.db import get_engine, init_db
from deals.http import CachedHttp
from deals.models import Itinerary, SearchQuery, TripType
from deals.providers.flights.base import merge_results, safe_search
from deals.providers.flights.travelpayouts import TravelpayoutsProvider

app = typer.Typer(help="Cheap flights from Iasi first.", no_args_is_help=True)
console = Console()


@app.callback()
def main(verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )


def parse_window(value: str) -> tuple[date, date]:
    """'2027-03' (whole month), '2027-03-05' (one day) or '2027-03-01..2027-04-15'."""
    if ".." in value:
        a, b = value.split("..", 1)
        return date.fromisoformat(a), date.fromisoformat(b)
    if len(value) == 7:
        y, m = map(int, value.split("-"))
        return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
    d = date.fromisoformat(value)
    return d, d


def parse_nights(value: str | None) -> tuple[int | None, int | None]:
    if not value:
        return None, None
    if "-" in value:
        a, b = value.split("-", 1)
        return int(a), int(b)
    return int(value), int(value)


class FixtureHttp:
    """Dev-only stand-in for CachedHttp that returns a recorded JSON file."""

    def __init__(self, path: Path) -> None:
        self._data = json.loads(path.read_text(encoding="utf-8"))

    async def get_json(self, url: str, **_: Any) -> Any:
        return self._data

    async def aclose(self) -> None:
        return None


def render(results: list[Itinerary], tz_name: str) -> None:
    tz = ZoneInfo(tz_name)
    table = Table(title=f"{len(results)} results (times {tz_name})")
    for col in ("Price EUR", "Per person", "Route", "Depart", "Return", "Stops", "Airline", "Link"):
        table.add_column(col, overflow="fold")
    for it in results:
        ret = it.return_at.astimezone(tz).strftime("%a %d %b %H:%M") if it.return_at else "-"
        stops = str(it.stops_out) + (f"/{it.stops_back}" if it.stops_back is not None else "")
        airline = ",".join(sorted({s.carrier for s in it.outbound})) or "?"
        table.add_row(
            f"{it.price_total_eur}",
            f"{it.price_per_person_eur}",
            f"{it.origin}-{it.destination}",
            it.departure_at.astimezone(tz).strftime("%a %d %b %H:%M"),
            ret,
            stops,
            airline,
            it.deep_link,
        )
    console.print(table)


async def _run_search(query: SearchQuery, fixture: Path | None) -> list[Itinerary]:
    cfg = get_config()
    secrets = get_secrets()
    if fixture is not None:
        http: Any = FixtureHttp(fixture)
        token = "fixture"
    else:
        if secrets.travelpayouts_token is None:
            raise typer.BadParameter("TRAVELPAYOUTS_TOKEN missing in .env (see docs/PROVIDERS.md)")
        engine = get_engine(cfg.db_path)
        init_db(engine)
        http = CachedHttp(engine, cfg.http)
        token = secrets.travelpayouts_token.get_secret_value()
    provider = TravelpayoutsProvider(
        http, token, secrets.travelpayouts_marker, cfg.http.cache_ttl_cached_s
    )
    try:
        batches = await asyncio.gather(safe_search(provider, query))
    finally:
        await http.aclose()
    return merge_results(list(batches))


@app.command()
def search(
    origin: Annotated[
        str, typer.Option("--from", help="Origin IATA codes, comma-separated")
    ] = "IAS",
    to: Annotated[
        str | None, typer.Option("--to", help="Destination IATA; omit = anywhere")
    ] = None,
    depart: Annotated[str, typer.Option(help="YYYY-MM, YYYY-MM-DD or A..B")] = ...,
    nights: Annotated[str | None, typer.Option(help="e.g. 3-6")] = None,
    one_way: Annotated[bool, typer.Option("--one-way")] = False,
    adults: Annotated[int, typer.Option(min=1, max=9)] = 1,
    max_stops: Annotated[int, typer.Option(min=0, max=2)] = 1,
    max_price: Annotated[float | None, typer.Option(help="Max total EUR")] = None,
    fixture: Annotated[
        Path | None, typer.Option(help="Dev only: read a recorded JSON instead of the API")
    ] = None,
) -> None:
    """Search flights and print them sorted by total price."""
    d_from, d_to = parse_window(depart)
    n_min, n_max = parse_nights(nights)
    query = SearchQuery(
        origins=[o.strip() for o in origin.split(",") if o.strip()],
        destination=to,
        depart_from=d_from,
        depart_to=d_to,
        trip_type=TripType.ONE_WAY if one_way else TripType.RETURN,
        min_nights=n_min,
        max_nights=n_max,
        adults=adults,
        max_stops=max_stops,
        max_price_eur=Decimal(str(max_price)) if max_price is not None else None,
    )
    results = asyncio.run(_run_search(query, fixture))
    render(results, get_config().display_tz)

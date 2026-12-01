"""Command line interface: `deals search ...`."""

from __future__ import annotations

import asyncio
import calendar
import json
import logging
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import typer
from rich.console import Console
from rich.table import Table

from deals.config import AppConfig, get_config, get_secrets
from deals.db import get_engine, init_db
from deals.http import CachedHttp
from deals.models import Itinerary, SearchQuery, TripType
from deals.providers.flights.base import safe_search
from deals.providers.flights.travelpayouts import LATEST_URL, TravelpayoutsProvider
from deals.rules.dates import parse_weekdays
from deals.rules.pipeline import SearchOutcome, process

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
    """Dev-only stand-in for CachedHttp that returns recorded JSON files.

    `latest` answers /v2/prices/latest; every other URL gets `dated`.
    """

    def __init__(self, dated: Path, latest: Path | None = None) -> None:
        self._dated = json.loads(dated.read_text(encoding="utf-8"))
        self._latest = json.loads(latest.read_text(encoding="utf-8")) if latest else {"data": []}

    async def get_json(self, url: str, **_: Any) -> Any:
        return self._latest if url == LATEST_URL else self._dated

    async def aclose(self) -> None:
        return None


def _stops(it: Itinerary) -> str:
    return str(it.stops_out) + (f"/{it.stops_back}" if it.stops_back is not None else "")


def _route(it: Itinerary) -> str:
    if it.leg_out:
        out = "-".join(it.leg_out.airports)
        back = "-".join(it.leg_back.airports) if it.leg_back else ""
        return f"{out} / {back}" if back else out
    return f"{it.origin}-{it.destination}"


def _when(dt: datetime | None, tz: ZoneInfo, times_known: bool) -> str:
    if dt is None:
        return "-"
    return dt.astimezone(tz).strftime("%a %d %b %H:%M" if times_known else "%a %d %b")


def render(outcome: SearchOutcome, tz_name: str, show_rejected: bool) -> None:
    tz = ZoneInfo(tz_name)
    results = outcome.results
    table = Table(title=f"{len(results)} results (times {tz_name}, EUR, all passengers)")
    for col in ("#", "Total", "Per pers.", "Route", "Depart", "Return", "Stops", "Notes"):
        table.add_column(col, overflow="fold")
    for n, it in enumerate(results, 1):
        ret = _when(it.return_at, tz, it.times_known)
        total = f"{it.effective_total_eur}"
        if it.ground_cost_eur:
            total += f"\n(fare {it.price_total_eur})"
        table.add_row(
            str(n),
            total,
            f"{it.effective_per_person_eur}",
            _route(it),
            _when(it.departure_at, tz, it.times_known),
            ret,
            _stops(it),
            "; ".join(it.notes) or "-",
        )
    console.print(table)
    for n, it in enumerate(results, 1):
        console.print(f"[{n}] {it.deep_link}", soft_wrap=True, highlight=False)
    console.print(
        f"{outcome.out_of_query} fares outside your dates/stops, "
        f"{len(outcome.rejected)} rejected by connection/budget rules"
        + ("" if show_rejected else " (--show-rejected to list them)"),
        highlight=False,
    )
    if show_rejected and outcome.rejected:
        console.print(f"\nRejected ({len(outcome.rejected)}):")
        for it, reasons in outcome.rejected:
            dep = it.departure_at.astimezone(tz).strftime("%d %b")
            console.print(
                f"  {it.price_total_eur:>8} {_route(it)} {dep}: {'; '.join(reasons)}",
                highlight=False,
            )


async def _run_search(
    query: SearchQuery, cfg: AppConfig, fixture: Path | None, latest_fixture: Path | None
) -> SearchOutcome:
    secrets = get_secrets()
    if fixture is not None:
        http: Any = FixtureHttp(fixture, latest_fixture)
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
    return process(list(batches), query, cfg)


@app.command()
def search(
    origin: Annotated[
        str | None,
        typer.Option("--from", help="Origin IATA codes, comma-separated [default: IAS,OTP]"),
    ] = None,
    to: Annotated[
        str | None, typer.Option("--to", help="Destination IATA; omit = anywhere")
    ] = None,
    depart: Annotated[str, typer.Option(help="YYYY-MM, YYYY-MM-DD or A..B")] = ...,
    nights: Annotated[str | None, typer.Option(help="e.g. 3-6")] = None,
    weekdays: Annotated[str | None, typer.Option(help="Departure days, e.g. thu,fri")] = None,
    return_weekdays: Annotated[str | None, typer.Option(help="Return days, e.g. sun,mon")] = None,
    one_way: Annotated[bool, typer.Option("--one-way")] = False,
    adults: Annotated[int, typer.Option(min=1, max=9)] = 1,
    max_stops: Annotated[int, typer.Option(min=0, max=2)] = 1,
    max_price: Annotated[float | None, typer.Option(help="Max total EUR")] = None,
    allow_overnight: Annotated[bool, typer.Option(help="Allow overnight layovers")] = False,
    allow_airport_change: Annotated[
        bool, typer.Option(help="Allow changing airport on a connection")
    ] = False,
    show_rejected: Annotated[bool, typer.Option(help="List filtered-out fares")] = False,
    fixture: Annotated[
        Path | None, typer.Option(help="Dev only: recorded prices_for_dates JSON")
    ] = None,
    latest_fixture: Annotated[
        Path | None, typer.Option(help="Dev only: recorded prices/latest JSON")
    ] = None,
) -> None:
    """Search flights. Iasi results first; Bucharest only when clearly cheaper."""
    cfg = get_config()
    conn = cfg.connections.model_copy(
        update={
            "allow_overnight": allow_overnight or cfg.connections.allow_overnight,
            "allow_airport_change": allow_airport_change or cfg.connections.allow_airport_change,
        }
    )
    cfg = cfg.model_copy(update={"connections": conn})
    origins = (
        [o.strip() for o in origin.split(",") if o.strip()]
        if origin
        else cfg.origins.primary + cfg.origins.secondary
    )
    d_from, d_to = parse_window(depart)
    n_min, n_max = parse_nights(nights)
    try:
        dep_days, ret_days = parse_weekdays(weekdays), parse_weekdays(return_weekdays)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    query = SearchQuery(
        origins=origins,
        destination=to,
        depart_from=d_from,
        depart_to=d_to,
        trip_type=TripType.ONE_WAY if one_way else TripType.RETURN,
        min_nights=n_min,
        max_nights=n_max,
        weekdays=dep_days,
        return_weekdays=ret_days,
        adults=adults,
        max_stops=max_stops,
        max_price_eur=Decimal(str(max_price)) if max_price is not None else None,
    )
    outcome = asyncio.run(_run_search(query, cfg, fixture, latest_fixture))
    render(outcome, cfg.display_tz, show_rejected)

# Progress

## Phase 1: research + skeleton — DONE (2026-12-01)

### Done
- `docs/PROVIDERS.md`: provider check as of 2026-12-01. Amadeus Self-Service is shut down, Kiwi Tequila is
  invite-only, Duffel is pay-per-search, Ryanair's ToS bans scraping.
- Project: `pyproject.toml` (uv, Python 3.12), `config.toml`, `.env.example`, `.gitignore`.
- `config.py` (TOML + `.env`, secrets as `SecretStr`), `models.py` (SearchQuery, Segment, Itinerary, Stay,
  WatchItem, PriceObservation, HttpCacheEntry), `db.py` (SQLite/SQLModel).
- `http.py`: timeout, 3 retries with exponential backoff on 429/5xx/transport errors, and a SQLite response
  cache. The token goes in a header, and secret query params are dropped from the cache key.
- `providers/flights/base.py`: `FlightProvider`, `safe_search` (log the error and return `[]`), and
  `merge_results` (dedupe by flight numbers + dates, keep the cheapest).
- `providers/flights/travelpayouts.py`: `/aviasales/v3/prices_for_dates`, one call per origin per month. Maps
  to UTC and Decimal EUR × adults, builds the deep link with the marker, and applies basic window/nights/stops/price filters.
- CLI: `deals search`. 18 tests, all offline (respx). ruff is clean.

### Demo
```powershell
uv run deals search --from IAS --to BCN --depart 2027-03 --nights 3-6 --adults 2 --fixture tests/fixtures/travelpayouts_prices_for_dates.json
```
With a real token in `.env`, run the same command without `--fixture`.

### Decisions
- **Zero-risk start (agreed with the user 2026-12-01):** Travelpayouts is the only price source. There's no live
  provider. Alerts carry prefilled Google Flights / Skyscanner / Kayak links for checking by hand. This differs from
  PROMPT.md, which asks for 2+ flight providers. Review after ~2 weeks of real alerts; the criteria are in
  PROVIDERS.md. If they're met, add SerpApi (then Ignav) as a deal verifier behind `FlightProvider`.
- Travelpayouts prices are treated as per adult and multiplied by `adults`. The bag note says "cached fare,
  usually without bags".
- Fixtures: `*_synthetic.json` is hand-made for edge cases. Real responses recorded 2026-12-01 are in
  `*_ias_anywhere_2027-03.json` and `travelpayouts_get_latest_prices_ias.json` (no token or marker in them).
- CLI output is ASCII-only, because the Windows cp1252 console crashed on `→`.
- The filters in `travelpayouts._in_window` are temporary. Phase 2 moves them into `rules/`.

### Live check (2026-12-01) — done
The token and marker are in `.env`. `deals search --from IAS --depart 2027-03` returns real fares. Findings are in
PROVIDERS.md under "Verified with a real token". In short: 600/min, EUR is fine, links work, **coverage
for a specific IAS route and month is thin**, and **no layover times** (the airport chain can be read from the link).

## Next: Phase 2 (rules)
- `rules/connections.py`: MCT ≥ 90 min, self-transfer ≥ 3h, max layover 10h, overnight opt-in, airport change.
- IAS-first ranking with the OTP ground-cost adjustment (€25 each way, ≥ €40 saving).
- Flexible dates through the calendar/month-matrix endpoints. Move the `_in_window` filters into `rules/`.
- No layover times from Travelpayouts. Connection rules: airport change from the `link` `t=` airport chain
  (undocumented; if parsing fails, leave the trip unflagged rather than dropping it), plus stops count and max total
  duration. Label any trip with stops as "connection: check layovers on the booking site".
  Seen in real data: IAS→BGY, MXP→CDG (an airport change, which must be rejected by default).
- Coverage: use `get_latest_prices` (broad, 60 IAS destinations) for explore/"anywhere" and to find dates, then
  `prices_for_dates` for links/details. Also query OTP (much denser) with the ground-cost adjustment.

## Later phases (changed by the zero-risk decision)
- Phase 3: no second flight provider. Instead build flight deep-link builders (Google Flights, Skyscanner, Kayak)
  next to the stay provider and stay links (Booking/Airbnb/Agoda).
- Phase 4: alerts include those links. Review the live-provider question after ~2 weeks of alerts.
- Phase 5 (user request 2026-12-01): the web UI must be **modern and easy to use**, not just functional.
  It stays within the spec (FastAPI + Jinja2 + HTMX, no SPA build step):
  - clean responsive layout that works on a phone, with light/dark mode
  - one simple search form with sensible defaults (IAS, flexible dates, nights range)
  - results as readable cards/table: total and per-person price, stops, connection warnings, "Book" and
    "Check live price" buttons
  - watchlist add/remove in one click, and a price-history chart per watch item
  Design it before coding: show the user a mock-up first and agree on it.

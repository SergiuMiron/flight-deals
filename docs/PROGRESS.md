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

## Phase 2: rules — DONE (2026-12-01)

### Done
- `rules/connections.py`: protected connection ≥ 90 min, self-transfer ≥ 3h, max layover 10h, max 24h door-to-door
  per direction, overnight layovers only if allowed, airport changes rejected unless allowed. It works on exact segments
  (for a future live provider) and on Travelpayouts airport chains. Unknown data never rejects a trip; it adds the
  note "connection: check layovers on the booking site". Open-jaw (e.g. arrive ARN, return from VST) is a note.
- `rules/airports.py`: multi-airport cities (MIL = MXP/LIN/BGY, BUH = OTP/BBU, IST = IST/SAW, ...) to spot airport
  changes and compare by city.
- `rules/ranking.py`: IAS results first. OTP pays ground transport (€25 per person per direction) and is shown only if it
  beats the best IAS fare to the same city by ≥ €40, or if IAS has no fare there. The note says which.
- `rules/dates.py`: month list, weekday parsing, `dates_match` (window, departure/return weekdays, nights) and
  `date_pairs` (capped, for a future per-date provider). The `_in_window` filter moved here out of the provider.
- `rules/pipeline.py`: merge, query filters, connection rules, ground cost, budget (counts ground cost), ranking.
  Fares to the home area (IAS/OTP/BBU/SCV/BCM/RMO) are dropped.
- Travelpayouts: decodes the link's `t=` airport chain per direction, and also calls `/v2/prices/latest` once per origin
  per month. Latest fares already covered by a detailed fare are dropped. A malformed fare is skipped with one
  log line instead of failing the provider.
- CLI: default origins IAS,OTP from config; `--weekdays`, `--return-weekdays`, `--allow-overnight`,
  `--allow-airport-change`, `--show-rejected`, `--latest-fixture`. Links are printed under the table.
- 61 tests (offline), ruff clean.

### Demo
```powershell
uv run deals search --depart 2027-03 --max-stops 2 --show-rejected --fixture tests/fixtures/travelpayouts_prices_for_dates_ias_anywhere_2027-03.json --latest-fixture tests/fixtures/travelpayouts_get_latest_prices_ias.json
```
Live: `uv run deals search --depart 2027-03 --nights 2-7 --show-rejected`. On 2026-12-01 this returned 23 results
(3 IAS, 20 OTP) and rejected 21 for connection rules (airport changes BGY/MXP, LGW/LTN, SAW/IST; 10h+ layovers;
overnights).

### Decisions
- **Layovers from Travelpayouts (undocumented, checked on real data):** `t=` holds per direction the door-to-door
  minutes and the airport chain. `duration_to`/`duration_back` hold only time in the air. So
  layover = door-to-door − in-air. With one connection that's exact. With 2+, only the sum is known: reject if
  the sum proves a rule is broken (sum < n × 90 or > n × 600), else note it.
- **Overnight from a chain:** the direction arrives on a later local date and the layover is ≥ 4h. For exact
  segments: the layover touches 00:00–05:00 Europe/Bucharest time. This is an approximation for airports in other
  timezones.
- **Airport change** is treated as a self-transfer (needs ≥ 3h if allowed). Same-city airports next to each other in a
  chain are a ground transfer, not a flight.
- **Ground cost** is per person per direction (bus ticket). Extra origins (SCV/BCM/RMO) use €20. The OTP comparison is
  per destination **city** across the whole search window, not per date.
- **`/v2/prices/latest` quirks (live 2026-12-01):** with `period_type=month` it returns dates without times, and
  the origin as a city (`BUH` for OTP). The queried origin is used, and times show as dates only (`times_known=False`).
  `found_at` has no offset, so it is taken as UTC. `number_of_changes` is the max of both directions.
- Not done: "destination = a country". Travelpayouts takes city/airport codes only; "anywhere" covers it for now.

## Next: Phase 3 (no second flight provider, per the zero-risk decision)
- Flight deep-link builders: Google Flights, Skyscanner, Kayak ("check live price").
- One stay provider (research legal options first, add to PROVIDERS.md) plus prefilled Booking/Airbnb/Agoda links.
- Trip total = flight (effective, incl. ground) + stay, total and per person.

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

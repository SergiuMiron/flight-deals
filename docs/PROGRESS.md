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
- **The fixture is hand-written** from the documented schema, because there's no token yet. Replace it with
  a recorded response (token removed) once `TRAVELPAYOUTS_TOKEN` exists.
- CLI output is ASCII-only, because the Windows cp1252 console crashed on `→`.
- The filters in `travelpayouts._in_window` are temporary. Phase 2 moves them into `rules/`.

### Open (needs the user)
- Sign up for Travelpayouts and put the token and marker in `.env` (steps in PROVIDERS.md).
- Then check: the rpm limit, that `currency=eur` works, the `link` field, **whether there are per-leg
  details** for connections, and how well IAS is covered. Record a real fixture.

## Next: Phase 2 (rules)
- `rules/connections.py`: MCT ≥ 90 min, self-transfer ≥ 3h, max layover 10h, overnight opt-in, airport change.
- IAS-first ranking with the OTP ground-cost adjustment (€25 each way, ≥ €40 saving).
- Flexible dates through the calendar/month-matrix endpoints. Move the `_in_window` filters into `rules/`.
- If Travelpayouts has no per-leg data, connection rules fall back to stops count + max total duration.

## Later phases (changed by the zero-risk decision)
- Phase 3: no second flight provider. Instead build flight deep-link builders (Google Flights, Skyscanner, Kayak)
  next to the stay provider and stay links (Booking/Airbnb/Agoda).
- Phase 4: alerts include those links. Review the live-provider question after ~2 weeks of alerts.

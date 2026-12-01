# Build prompt: Flight & Stay Deal Finder (Iasi-first)

> How to use: start each phase in a **fresh session** (`/clear`) and paste only:
> "Read PROMPT.md and docs/PROGRESS.md, then do Phase N." The agent reads `CLAUDE.md` automatically.
> Don't paste the whole prompt into chat. Keeping it as a file saves tokens every session.

---

## 1. Goal

A personal tool that finds **cheap flights from Iasi (IAS) first, Bucharest (OTP) second**, plus
**affordable stays** at the destination. It watches the destinations I care about and **notifies me when a
good deal appears**. It's for one user (me) and runs on my Windows PC or a small free host. Keep it simple.

## 2. Functional requirements

### 2.1 Search input (from me)
- Origins: `IAS` (primary) and `OTP` (secondary). Optional extra origins, off by default: `SCV` Suceava,
  `BCM` Bacau, `RMO` Chisinau (about 2.5h from Iasi by road). Show results from IAS first. Show OTP results only
  if they are cheaper by at least a configurable amount (default €40), counting ground transport IAS→OTP
  (config value, default €25 per direction).
- Destinations: a specific airport or city, a country, or **"anywhere"** (explore mode).
- **Flexible dates**: a departure window (e.g. 2027-03-01..2027-04-15), a trip length range
  (e.g. 3–6 nights), optional allowed weekdays, and one-way or return.
- Passengers (adults), max budget, max stops (0/1/2), cabin bag required yes/no.

### 2.2 Flights
- Direct and connecting itineraries.
- **Connection safety rules** (all configurable):
  - Same ticket / protected connection: layover ≥ the airport's minimum connection time, default **≥ 90 min**.
  - **Self-transfer** (separate tickets, common with Wizz/Ryanair combos): layover **≥ 3h** and no checked-bag
    assumption. Label it clearly as "self-transfer, not protected".
  - Max layover default 10h. Overnight layovers are allowed only if I opt in.
  - Reject connections that change airport (e.g. BGY→MXP), unless I opt in.
- The price shown must be the **total price for all passengers in EUR**, with the bag policy noted.
  Store the currency conversion rate used.
- Each result has a deep link to book. **The app never books or pays.**

### 2.3 Accommodation
- For each flight result or saved destination: the cheapest well-rated stays for the exact trip dates
  (filters: min rating, default 8.0/10 or 4.2/5; max price/night; entire place vs room).
- Sources, in order of preference (use legal APIs or affiliate feeds, **no scraping that breaks a site's ToS**):
  1. An official or affiliate API, where I can get access (Booking.com Demand/affiliate API, Agoda affiliate
     feed, Amadeus Hotel API, Travelpayouts hotels).
  2. A paid aggregator API with a free tier (e.g. SerpApi Google Hotels).
  3. Otherwise a **prefilled deep link** (Booking, Airbnb, Agoda, Hostelworld) with dates, guests and price
     filter set, so I can check in one click. Airbnb has no public API, so for Airbnb use deep links only.
- Show **trip total = flight + stay**, and per person.

### 2.4 Watchlist and deal notifications
- Watchlist items: `{origin set, destination, date window, trip length, pax, max price (optional)}`.
- A scheduler checks every watch item (default every 6h, with jitter, and respecting provider rate limits/quotas).
- **What counts as a deal** (per route and month, at least one must be true):
  - price ≤ my max price, or
  - price ≤ **X% below the rolling 30-day median** of observed prices for that route (default X = 25), or
  - a new all-time low for that watch item.
- Before 30 data points exist, use only the absolute threshold.
- **No spam**: notify once per (watch item, itinerary). Notify again only if the price drops another ≥ 10%.
  Batch several deals into one message. Quiet hours 23:00–08:00 Europe/Bucharest.
- Channel: **Telegram bot** (main: free, instant on my phone). Email (SMTP) is optional. Keep channels
  behind an interface so I can add ntfy/Discord later.
- Message content: route, dates, price vs median (−%), stops, layover info, airline, cheapest matching stay +
  trip total, and the booking links.

### 2.5 UI
- A minimal local web UI: search form, results table (sortable by total price), a watchlist editor, and a
  price-history chart per watch item. Server-rendered (FastAPI + Jinja2 + HTMX), **no SPA build step**.
- A CLI too: `deals search ...`, `deals watch add/list/rm`, `deals check-now`.

## 3. Data providers (check current availability first: these APIs change often)

At the start of Phase 1, **check each one with a quick web search** and write the results to
`docs/PROVIDERS.md` (status, free quota, auth, terms). Then pick at least 2 flight providers. Candidates:

| Provider | Use | Notes to verify |
|---|---|---|
| Travelpayouts / Aviasales Data API | cheap-price calendar, "anywhere" explore | free, cached prices, affiliate token |
| SerpApi (Google Flights / Google Hotels) | live flights + hotels | paid, small free monthly quota |
| Amadeus Self-Service | flights, hotels | check whether self-service is still open or retired |
| Kiwi Tequila | virtual interlining, self-transfer | public signups were closed; check |
| Duffel | live airline offers | needs an account; search may be free |
| Ryanair / Wizz Air public fare endpoints | IAS/OTP low-cost routes | unofficial; only if ToS allows, keep behind a flag |

Each provider goes behind one interface (`FlightProvider.search(query) -> list[Itinerary]`,
`StayProvider.search(query) -> list[Stay]`). Merge results and remove duplicates
(key: flight numbers + dates). A failing provider must not break the run: log it and continue.

## 4. Technical constraints

- **Python 3.12**, `uv` for dependencies, `httpx` (async), `pydantic` v2 models, **SQLite** via SQLModel,
  APScheduler for the scheduler, `typer` for the CLI, FastAPI + Jinja2 + HTMX for the UI.
- Config: `config.toml` (non-secret defaults) and `.env` (API keys, Telegram token). Commit `.env.example`,
  never `.env`.
- Every network call: timeout, retries with backoff, and a response cache
  (default TTL 1h for live search, 12h for cached-price APIs) **to save API quota**.
- Store every observed price (`price_observations` table) so medians and the history chart work.
- Times: store UTC, display Europe/Bucharest. Money: `Decimal`, EUR.
- Can run as a background service on Windows (Task Scheduler or `deals serve`) or in Docker.

### Layout
```
src/deals/
  models.py          # pydantic/SQLModel: Query, Itinerary, Segment, Stay, WatchItem, PriceObservation
  providers/flights/ # one file per provider + base.py
  providers/stays/
  rules/connections.py  # layover/self-transfer validation (pure functions)
  rules/deals.py        # deal detection + dedupe (pure functions)
  notify/            # base.py, telegram.py, email.py
  scheduler.py  cli.py  web/  db.py  config.py
tests/  fixtures/    # recorded provider JSON responses
docs/PROGRESS.md  docs/PROVIDERS.md
```

## 5. Quality bar

- `rules/` holds pure logic with **unit tests that cover the edge cases**: a layover exactly at the threshold,
  an overnight layover, an airport change, a self-transfer, medians with too few data points,
  re-notification after a further price drop, and quiet hours.
- Provider tests use **recorded fixtures only. No live API calls in tests.**
- `ruff check` + `ruff format` + `pytest` must pass before a phase is done.
- No secrets in logs. Type hints everywhere. Keep files under about 300 lines.

## 6. Phases (one session each; update `docs/PROGRESS.md` at the end of each)

1. **Research + skeleton**: check providers → `docs/PROVIDERS.md`; set up the project, models, config, DB,
   and the `FlightProvider` interface with 1 provider + fixtures; CLI `search` prints results.
2. **Rules**: connection validation, IAS-first ranking with the OTP ground-cost adjustment, flexible-date
   expansion (search the provider's calendar or date-range endpoint first; don't make one call per date pair).
3. **Second flight provider + stays**: one stay provider plus deep-link builders for Booking/Airbnb/Agoda;
   trip total.
4. **Watchlist + deal detection + Telegram**: scheduler, price observations, dedupe, quiet hours.
5. **Web UI**: search, results, watchlist, price chart.
6. **Hardening**: Docker/Task Scheduler setup, README with setup steps (how to get each API key and how to
   create the Telegram bot).

**Done for each phase** = tests green, lint clean, a demo command that works, and PROGRESS.md updated
(what's done, decisions made, what's next). Ask me only when a decision needs my input (API signups,
paid tiers). Otherwise choose the simplest option and write it down.

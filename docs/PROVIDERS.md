# Data providers

Checked on **2026-12-01**. These APIs change often, so re-check before relying on a figure.

## Flights

| Provider | Status | Free quota | Auth | Verdict |
|---|---|---|---|---|
| **Travelpayouts / Aviasales Data API** | Open, free affiliate signup | Free. Per-endpoint per-minute limits (third parties report 30–600 rpm). Prices are **cached** from recent user searches (`found_at`, `expires_at`) | Token in the `X-Access-Token` header (or `token=` query param) | **Chosen #1.** Used for routine scans and date calendars |
| **SerpApi, Google Flights engine** | Open | **250 searches/month, 50/hour**, $0. Starter is $25/mo for 1,000 | `api_key` query param | **Chosen #2 (Phase 3).** Live prices, used only to re-check candidate deals |
| Amadeus Self-Service | **Shut down on 2026-07-17.** Keys disabled, SDKs archived. Enterprise only, unpublished pricing | none | — | Dropped |
| Kiwi Tequila | Invite-only B2B since May 2024 | none | — | Dropped |
| Duffel | Open, but it's a booking API: $3/order, $0.005/search beyond 1,500 searches per order. No Ryanair content | With 0 orders every search is paid | Bearer token | Dropped for now |
| Ryanair / Wizz Air public endpoints | Ryanair's terms of use ban automated data extraction (enforced in Irish High Court). Wizz terms not verified | — | — | Dropped. Deep links only |

### Why these two
- **Travelpayouts** is free and cached, and it has calendar and month-matrix endpoints. That fits frequent
  watchlist scans and flexible dates without one call per date pair (Phase 2). Aviasales data includes
  low-cost carriers such as Wizz Air.
- **SerpApi** is live, but 250 searches a month is about 8 a day, and a return trip costs 2 calls
  (the second uses a `departure_token`). **Rule:** never use it for routine scans. Use it only to verify a
  few candidate deals per run, with a 1h cache. Only successful searches count, and cached ones are free.

### To verify once a real token exists
- The exact rpm for `/aviasales/v3/prices_for_dates`. Check the `X-Rate-Limit*` response headers.
- That `currency=eur` is accepted (the default is RUB).
- Whether the v3 response has a `link` field. If it does, the deep link is `https://www.aviasales.com` + `link`
  + `&marker=...`. If it doesn't, build an Aviasales search URL.
- Whether SerpApi's Google Flights engine works on the free plan.

## Sign-up (you do these; the app never creates accounts)
1. **Travelpayouts**: create an account at <https://www.travelpayouts.com/> → join the **Aviasales**
   program → open Tools → API and copy the **API token**. Your **marker** (partner ID) is in your profile.
   Put both in `.env`:
   `TRAVELPAYOUTS_TOKEN=...` and `TRAVELPAYOUTS_MARKER=...`
2. **SerpApi** (needed from Phase 3): register at <https://serpapi.com/> → Free plan → Dashboard →
   copy the API key into `.env` as `SERPAPI_KEY=...`

## Stays
Researched in Phase 3.

## Sources
- [PhocusWire: Amadeus to shut down self-service APIs](https://www.phocuswire.com/amadeus-shut-down-self-service-apis-portal-developers)
- [Amadeus Self-Service shut down on July 17 (DEV)](https://dev.to/ishemah/amadeus-self-service-shut-down-on-july-17-heres-a-drop-in-replacement-for-flight-prices-1npn)
- [Travelpayouts Data API docs](https://travelpayouts.github.io/slate/)
- [Travelpayouts API rate limits](https://support.travelpayouts.com/hc/en-us/articles/4402565416594-API-rate-limits)
- [Thunderbit: best flight APIs with free tiers](https://thunderbit.com/blog/best-flight-api-with-free-tiers)
- [SerpApi pricing](https://serpapi.com/pricing)
- [SerpApi Google Flights API](https://serpapi.com/google-flights-api)
- [Kiwi Tequila overview (Vervotech)](https://www.vervotech.com/hub/integrations/tequila-api/)
- [Duffel pricing summary (FlightPowers)](https://flightpowers.com/compare/duffel)
- [Ryanair terms of use](https://www.ryanair.com/ie/en/lp/legal/terms-of-use)
- [Ryanair: High Court ruling on screenscraping](https://corporate.ryanair.com/news/ryanair-welcomes-high-court-ruling-confirming-screenscraping-is-unlawful/?market=lt)

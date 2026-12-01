# Data providers

Checked on **2026-12-01**. These APIs change often, so re-check before relying on a figure.

## Flights

| Provider | Status | Free quota | Auth | Verdict |
|---|---|---|---|---|
| **Travelpayouts / Aviasales Data API** | Open, free affiliate signup | Free. Per-endpoint per-minute limits (third parties report 30–600 rpm). Prices are **cached** from recent user searches (`found_at`, `expires_at`) | Token in the `X-Access-Token` header (or `token=` query param) | **Chosen: the only price source for now** |
| **SerpApi, Google Flights engine** | Open | **250 searches/month, 50/hour**, $0. Starter is $25/mo for 1,000 | `api_key` query param | **On hold.** First choice if a live check is needed after the trial (it scrapes Google: a grey area) |
| Amadeus Self-Service | **Shut down on 2026-07-17.** Keys disabled, SDKs archived. Enterprise only, unpublished pricing | none | — | Dropped |
| Kiwi Tequila | Invite-only B2B since May 2024 | none | — | Dropped |
| Duffel | Open, but it's a booking API: $3/order, $0.005/search beyond 1,500 searches per order. No Ryanair content | With 0 orders every search is paid | Bearer token | Dropped for now |
| Ryanair / Wizz Air public endpoints | Ryanair's terms of use ban automated data extraction (enforced in Irish High Court). Wizz terms not verified | — | — | Dropped. Deep links only |

### Decision (2026-12-01): zero-risk start
- **Travelpayouts only.** It's free and official (affiliate), and it has calendar and month-matrix endpoints.
  That fits frequent watchlist scans and flexible dates without one call per date pair (Phase 2). Aviasales
  data includes low-cost carriers such as Wizz Air.
- **No live price provider yet.** Every alert carries prefilled **Google Flights, Skyscanner and Kayak** links,
  so you check the live price yourself in one click. An alert is a lead, not a confirmed price.
- **Known trade-offs:** cached prices can be stale or gone. If the data has no per-leg details, the
  connection safety rules can only be approximated (stops count, total duration).

### Review after ~2 weeks of real alerts
Add a live provider, used only to verify candidate deals before alerting, if any of these hold:
- more than about 1 in 3 alerts show a price that's gone or clearly higher when clicked
- per-leg details are missing and connecting flights matter
- IAS routes are too thin in the cached data

Then start with **SerpApi** (free 250/month; a return trip costs 2 calls; 1h cache). If that's not enough,
**Ignav** ($2 per 1,000) is the cheapest paid option. Either one plugs into `FlightProvider`.

### To verify once a real token exists
- The exact rpm for `/aviasales/v3/prices_for_dates`. Check the `X-Rate-Limit*` response headers.
- That `currency=eur` is accepted (the default is RUB).
- Whether the v3 response has a `link` field. If it does, the deep link is `https://www.aviasales.com` + `link`
  + `&marker=...`. If it doesn't, build an Aviasales search URL.
- **Whether responses include per-leg details** (layover airports and times) for connecting flights.
- How well IAS routes are covered.

### Other options checked (2026-12-01)
Official sources are closed to a personal project:
- **Skyscanner Travel API:** commercial agreement, about 100K monthly users.
- **Travelpayouts live Flight Search API:** 50K monthly users.
- **Amadeus Enterprise, Sabre, Travelport and airline NDC:** contracts and certification.
- **Tripgic:** sales-gated.

Google Flights scraper APIs are all open but in the same grey area as SerpApi. The figures come from vendor comparison pages; check them before use.

| Service | Free | Paid |
|---|---|---|
| SerpApi | 250/month | $25 for 1,000 |
| HasData | ~66/month (1,000 credits) | $59/mo |
| Ignav | 1,000 one-time | $2 per 1,000 |
| SearchApi.io | 100 one-time | $40/mo for 10,000 |
| FlightPowers (RapidAPI) | 50/month | $10 for 2,500 |
| Scrapingdog | ~40 one-time | from $40/mo |
| flight-mcp.com | 300 uncached/month | $19 for 10,000 |
| FlightAPI.io | 20 calls | paid only |

## Sign-up (you do these; the app never creates accounts)
1. **Travelpayouts**: create an account at <https://www.travelpayouts.com/> → join the **Aviasales**
   program → open Tools → API and copy the **API token**. Your **marker** (partner ID) is in your profile.
   Put both in `.env`:
   `TRAVELPAYOUTS_TOKEN=...` and `TRAVELPAYOUTS_MARKER=...`
2. **SerpApi** (only if the review above calls for it): register at <https://serpapi.com/> → Free plan → Dashboard →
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
- [FlightPowers: Amadeus alternatives](https://flightpowers.com/guides/amadeus-self-service-alternatives)
- [Tripgic: Amadeus migration](https://www.tripgic.com/playbook/amadeus-api-shutdown-migration/)
- [Skyscanner: Travel API access](https://skyscannerpartnersupport.zendesk.com/hc/en-us/articles/10881129136029-How-do-I-get-access-to-the-Travel-API)
- [Ryanair: High Court ruling on screenscraping](https://corporate.ryanair.com/news/ryanair-welcomes-high-court-ruling-confirming-screenscraping-is-unlawful/?market=lt)

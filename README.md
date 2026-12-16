# Torn item prices

Hourly price history for the Torn Stock Helper's item market tab. A GitHub Actions job runs every hour,
and the results live on the `data` branch:

- `hourly.json`: watchlist items, last 14 days (market value, cheapest item market listing and units, cheapest bazaar)
- `daily.json`: watchlist items, last 400 days
- `daily-all.json`: every item's market value and cheapest bazaar per day (archive for research)
- `meta.json`: when the last run happened and whether it worked

Edit `watchlist.json` to change which items are collected hourly.

## Setup
1. Repository must be **public** (so the userscript can read the data without a token).
2. Settings, Secrets and variables, Actions: add `TORN_API_KEY` with a **Public** access Torn API key.
   Without it the job still runs, but only bazaar prices and market values are collected.
3. Actions tab: enable workflows, then run "Collect item prices" once by hand.

## API key use (Torn API ToS)
| Data stored | Data shared | Purpose | Key storage | Key access level |
|---|---|---|---|---|
| Public item prices only | Public on this repo | Price history for your own trading helper | GitHub encrypted secret, never written to files | Public |

Sources: Torn API, [weav3r.dev](https://weav3r.dev) marketplace API (one call per hour).

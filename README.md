# mm-market-data

Automated collector for **real market** prices in Myanmar — updated by GitHub Actions and
committed back to this repo, so the `data/` folder doubles as a free JSON API via
`raw.githubusercontent.com`.

## At a glance

[![Open the Myanmar market dashboard, with exchange rates and fuel trends](dashboard/market-trends.svg)](dashboard/market-trends.svg)

[Open the latest JSON snapshot](data/latest.json) · The graphic compares the latest P2P observation
with the CBM reference and shows fuel and retail-cash context at a glance.

The dashboard is regenerated from the committed JSON snapshots and CSV history after
every scheduled pull. Fuel includes a source-backed 30-day Max Energy backfill; the P2P
FX trend begins with this repository's first actual observation because no equivalent
public historical P2P series exists.

| Dataset | What you get | Update cadence |
| --- | --- | --- |
| **MMK market FX** | USD/MMK proxy from USDT/MMK ads and a THB/MMK cross, with an aggregate fallback when the Bybit THB book is empty | every 6 h |
| **THB retail cash FX** | OH! RiCH Superrich Thailand buy/sell quotes for USD, GBP, EUR, JPY, and CNY banknotes | daily |
| **Official vs market spread** | CBM fixed rate next to the market rate, with spread % | every 6 h |
| **Fuel** | Max Energy gasoline (octane-95) & diesel median station prices in MMK/litre, + USD equivalents | daily |

## Data sources

| Source | Used for | Notes |
| --- | --- | --- |
| [Bybit P2P](https://www.bybit.com/en/p2p/buy/USDT/MMK) | Primary USD/MMK proxy and preferred THB/MMK cross | Reads up to 20 ads per USDT/MMK side, removes quotes more than 3% from that side's median, then averages the highest remaining buy and lowest remaining sell. The THB cross uses the lowest remaining MMK sell over the median USDT/THB sell price |
| `superrich.tech/api/p2p-rates` | USD/MMK and USD/THB market-rate fallback | Legacy Binance P2P aggregator. Its THB/MMK cross refreshes independently when Bybit has no THB sell ads |
| [OH! RiCH Superrich Thailand](https://www.ohrich.com/rate/) | USD/THB, GBP/THB, EUR/THB, JPY/THB, CNY/THB retail cash quotes | Sindhorn Tower head-office rates for the primary published banknote denomination |
| Binance P2P API (direct) | USD/MMK fallback | Median of top 10 USDT-sell ads; skipped automatically when geo-blocked |
| Central Bank of Myanmar API | official reference rate | For the spread calculation only |
| Frankfurter (ECB reference) | interbank USD/THB, USD/EUR | Context for the P2P THB rate |
| [Max Energy Myanmar](https://www.maxenergy.com.mm/fuel-prices-list/) | gasoline & diesel prices | Median of the non-zero daily prices shown across Max Energy stations |

## Using the data

Once this repo is on GitHub, the latest snapshot is available at:

```
https://raw.githubusercontent.com/<you>/<repo>/master/data/latest.json
```

Per-topic files: `data/exchange_rates.json` and `data/fuel.json`.
Append-only change history (great for charts): `data/history/*.csv`. SuperRich cash quote
changes are stored separately in `data/history/superrich_thailand.csv` so they cannot be
confused with the P2P USD/THB proxy. An unchanged denomination/buy/sell set does not add a
duplicate row.

The previous gold snapshot and history remain in the repository for backwards
compatibility, but they are no longer displayed or refreshed automatically.

`latest.json` shape:

```jsonc
{
  "updated_at_utc": "…",
  "fx": {
    "market": {
      "USD_MMK": 4250.0,
      "collected_at_utc": "…",
      "source": "Bybit P2P USDT/MMK midpoint (filtered best bid/ask)",
      "usdt_mmk_bid": 4240.0,
      "usdt_mmk_ask": 4260.0,
      "USD_THB": 36.5,
      "THB_MMK": 116.7123,
      "thb_collected_at_utc": "…",
      "thb_source": "Bybit P2P USDT sell-ad medians"
    },
    "official_reference":{ "USD_MMK": 2100.0, "source": "Central Bank of Myanmar …" },
    "interbank":         { "USD_THB": 33.565, "USD_EUR": 0.872, "…": "…" },
    "retail_cash": {
      "quote_currency": "THB",
      "quotes": {
        "USD": {
          "pair": "USD/THB",
          "denomination": "100",
          "buy_thb_per_unit": 33.50,
          "sell_thb_per_unit": 33.58,
          "midpoint_thb_per_unit": 33.54
        },
        "GBP": { "pair": "GBP/THB", "…": "…" },
        "EUR": { "pair": "EUR/THB", "…": "…" },
        "JPY": { "pair": "JPY/THB", "…": "…" },
        "CNY": { "pair": "CNY/THB", "…": "…" }
      },
      "collected_at_utc": "…",
      "source_updated_at_raw": "…",
      "source_updated_at_utc": "…",
      "source": "SuperRich Thailand retail cash exchange"
    },
    "market_vs_official_spread_pct": 102.38
  },
  "fuel": { "gasoline_95_usd_per_litre": 0.7894, "diesel_mmk_per_litre_market": 3140.0, "as_of": "2026-07-17" },
  "errors": [],          // non-fatal failures from the most recent attempt per topic
  "errors_by_topic": {}  // e.g. "fx" or "cash-fx", present when that topic reports errors
}
```

## Setup

1. Create a new GitHub repo and push this code:

   ```bash
   git remote add origin git@github.com:<you>/<repo>.git
   git push -u origin master
   ```

2. That's it. Market FX runs every 6 hours (`cron: "23 */6 * * *"`). One daily batch
   refreshes both Max Energy fuel and SuperRich cash FX at 08:00 Myanmar time
   (`cron: "30 1 * * *"`). Both workflows update the data, history, and README dashboard,
   and can also be triggered manually.

> Scheduled workflows can be delayed under GitHub load, and GitHub disables schedules
> after 60 days of repo inactivity — the bot commits usually keep it alive, but a manual
> run now and then doesn't hurt.

## Running locally

```bash
pip install -r requirements.txt
python update.py
```

Selective refreshes and the reproducible fuel backfill:

```bash
python update.py --topics fx
python update.py --topics cash-fx
python update.py --topics fuel
python backfill_fuel.py --days 30
```

## Caveats

- **USD/MMK is indicative.** The USDT/MMK order-book midpoint is a proxy for the
  parallel-market dollar rate. Its two-sided book calculation follows the approach
  [YGN Meet documents for its USDT/MMK rate](https://rate.ygnmeet.com/methodology/).
  YGN Meet publishes a separate USD/MMK index from ETCurrency. Check `source` for
  the method used on each observation, including fallback sources.
- **USD/MMK and THB/MMK can refresh independently.** `collected_at_utc` dates the
  USD/MMK observation. `thb_collected_at_utc` dates both THB fields and can be older
  when the THB book is empty. CSV rows include prices observed in that refresh.
- **SuperRich buy/sell direction matters.** `buy_thb_per_unit` is the THB SuperRich pays
  when buying one unit of foreign cash; `sell_thb_per_unit` is the THB it charges when
  selling one unit. Quotes use the primary banknote denomination advertised by the site,
  recorded in each quote because smaller notes can receive different rates.
- **SuperRich quote freshness follows publication time.** The current OH! RiCH feed
  publishes a Bangkok wall-clock timestamp. The collector preserves it in
  `source_updated_at_raw` and converts it to `source_updated_at_utc`. The dashboard
  uses collection time for older snapshots that lack the normalized publication time.
- **Fuel** figures are medians across the non-zero daily prices published for Max Energy's
  station network. They are direct MMK pump prices; USD equivalents are computed using the
  collected market FX rate. Actual prices vary by station and day.
- Historical fuel rows are labelled `backfill` or `scheduled` in the CSV. Backfilled MMK
  pump prices are genuine Max Energy observations; historical USD equivalents are left
  blank because no matching historical market-FX series is available. For backfilled
  rows, `as_of` is the API's source date and `ts_utc` is the archive retrieval time, not a
  historical observation timestamp.
- Third-party endpoints can change or go down. Failed requests are logged in `errors`.
  When collection fails, the previous committed data stays in place until a source recovers.
  A refresh of a different topic preserves those errors. Check the source observation dates
  before using the rates.

## License

MIT — data belongs to the respective sources; check their terms before commercial use.

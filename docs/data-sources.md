# Data sources

Every source here is free. None of them get called directly by the backtest
engine, though — an ingestion pipeline (see `packages/data-pipeline/`) fills
the local Parquet warehouse, and that's the only thing the backtest engine
ever reads from.

| Source | Used for | Key needed | Limit | Status |
|---|---|---|---|---|
| [yfinance](https://github.com/ranaroussi/yfinance) | Stocks, indices, ETFs, forex, commodities — deep daily history, limited intraday | No | Throttling isn't officially documented, the pipeline just has to handle it | Active |
| [Binance public data](https://data.binance.vision) | Crypto, full history since 2017, all granularities | No | No practical limit | Active |
| [Alpha Vantage](https://www.alphavantage.co) | Backup / fundamentals | Yes | 25 req/day, 5/min | Active |
| [Twelve Data](https://twelvedata.com) | Backup for stocks/forex/crypto | Yes | 800 credits/day, 8/min | Active |
| [FRED](https://fred.stlouisfed.org) | Macro (rates, inflation, GDP) | Yes | Generous | Active |
| [Stooq.com](https://stooq.com) | Daily cross-check — **inactive** | No | Now blocks non-browser clients (Cloudflare anti-bot challenge) | Optional, disabled by default |
| [SEC EDGAR](https://www.sec.gov/edgar) | US fundamentals | No | None, but requires an identifiable User-Agent | Active |

## Disclaimers to show in the app

- **Survivorship bias** — the stock lists (S&P 500, CAC 40) reflect current
  index composition. Delisted or removed tickers aren't available through
  the free sources used here, so long-period backtests can end up
  overstating actual historical performance.
- **Limited intraday depth** — outside of crypto (Binance), the intraday
  history you can get from free sources is short, anywhere from a few weeks
  to a few months depending on the source. Long-period intraday backtests
  are really only reliable on crypto.
- **Personal/research use only** — Yahoo/yfinance data is used within their
  terms of service. No commercial redistribution of the raw data happens
  anywhere in this repo.

## Built-in universe

Static lists in `packages/data-pipeline/universe.py`:

- **S&P 500** — 503 rows (2 share classes each for Alphabet, Fox
  Corporation, and News Corp). Composition is fixed as of when I put this
  together, worth cross-checking periodically since S&P Dow Jones rebalances
  quarterly.
- **CAC 40** — 40 names, Euronext Paris tickers (`.PA`).
- **Indices** — S&P 500 (`^GSPC`), Nasdaq Composite (`^IXIC`), CAC 40 (`^FCHI`).
- **Forex** — 6 major pairs (`EURUSD=X`, etc.).
- **Commodities** — Gold, WTI Crude, Silver (futures tickers, `=F`).
- **Crypto** — 28 USDT pairs on Binance.

## Daily ingestion pipeline

`packages/data-pipeline/ingest_yfinance.py` pulls the full available daily
history (`period="max"`) for every stock/index/forex/commodity symbol and
writes it to the Parquet warehouse through
`packages/data-pipeline/parquet_writer.py`, which partitions by year and
dedupes on `timestamp` (latest `ingested_at` wins, so re-running it is
always safe).

`packages/data-pipeline/verify_cross_check_stooq.py` used to compare the
warehouse's latest close against Stooq for a sample of 5 US stocks, with a
1% tolerance to account for small dividend/split-adjustment differences
between sources.

**Update**: Stooq now blocks non-browser HTTP clients with a Cloudflare
anti-bot challenge (you get a "verifying you are human" page instead of the
CSV you asked for), no matter what User-Agent you send. It's just not a
reliable source for an automated pipeline anymore. Daily cross-checking now
runs through `packages/data-pipeline/verify_cross_check_twelvedata.py`
instead — same logic, same sample, same 1% tolerance, just against Twelve
Data, which was already wired up as a backup source so this didn't add a
new dependency. `verify_cross_check_stooq.py` and `test_connection_stooq.py`
are still in the repo for reference, but Stooq itself is now optional
(non-blocking) in `test_all_connections.py`.

## Crypto ingestion pipeline

`packages/data-pipeline/ingest_binance.py` pulls the full available history
from data.binance.vision for every pair in `universe.CRYPTO_PAIRS`, and
writes to the Parquet warehouse through `parquet_writer.py` (same
dedup-on-timestamp idempotency as the other pipelines).

A few things worth knowing:

- **Monthly + daily archives**, not the regular REST API
  (`api.binance.com`) — data.binance.vision is just a static file store of
  pre-computed klines with no documented rate limit. Most of the history
  (2017 through last full month) comes from the monthly archives, roughly
  one file per pair per month. The current month gets filled in from the
  daily archives.
- Downloads are **parallelized** (10 workers) per pair, which fits with
  "no practical limit" for this source — unlike Alpha Vantage/Twelve Data,
  which stay strictly sequential and throttled.
- A **404** on a month before a pair even existed is expected (e.g.
  `TIAUSDT`, `SUIUSDT` weren't around in 2018) and isn't treated as a
  failure. Only a pair with zero data at all gets flagged as failed.
- **Timestamp normalization** — older archives encode `open_time` in
  milliseconds, but Binance switched some of the newer archives to
  microseconds. The script detects the unit by order of magnitude and
  always normalizes to milliseconds before writing.
- **CSV format** — handles both the old headerless archive format and the
  newer one with an explicit header row.
- Default timeframe is `1d`, matching the rest of the warehouse. The script
  takes `--interval` if you want other granularities Binance offers (`1h`,
  for instance) without touching any code — useful groundwork for intraday
  down the line.

## Macro ingestion pipeline

`packages/data-pipeline/ingest_fred.py` pulls the full history for 19 FRED
series (`universe.MACRO_SERIES`) covering policy/bond rates, inflation,
GDP, employment, money supply, housing, consumer sentiment, and volatility
(VIX).

**Design choice**: FRED returns scalar series (one value per date), not
OHLCV candles. Rather than build a separate schema for that, the value just
gets duplicated into `open/high/low/close` with `volume=0`, which lets it
reuse the existing Parquet warehouse and `parquet_writer.write_ohlcv`
as-is. That keeps one single DuckDB access point for every time series in
the project, market or macro, which comes in handy for correlation work
later. `asset_class="macro"`.

The partitioning `timeframe` isn't hardcoded to `1d` like the other
pipelines — it's derived from each FRED series' native frequency
(`frequency_short` from the API: monthly for CPIAUCSL, daily for DGS10,
quarterly for GDP, etc.) via `FREQUENCY_MAP` in the script.

## Fundamentals ingestion pipeline

Two sources here, both limited to the **S&P 500 only** — CAC 40 (Euronext
Paris) is out of scope, since SEC EDGAR only covers issuers filing with the
US regulator, and Alpha Vantage's free fundamentals coverage on Euronext
names just isn't reliable.

- **`ingest_secedgar.py`** — pulls raw US-GAAP metrics (revenue, net income,
  assets/liabilities, equity, EPS, shares outstanding) through the
  `companyconcept` endpoint, falling back to alternate XBRL tags when the
  primary one isn't reported (e.g. the revenue tag changed after companies
  adopted ASC 606). No rate limit, but you need an identifiable User-Agent
  (`SEC_EDGAR_USER_AGENT`) and the script deliberately keeps its pace down
  (~7 req/s) to be safe, since the SEC actively watches for abuse, unlike
  data.binance.vision.
- **`ingest_alphavantage.py`** — fills in the price-derived valuation ratios
  a raw SEC filing doesn't give you (PE, PEG, Beta, margins...) via the
  `OVERVIEW` endpoint. Strict limit of 25 requests/day, 5/min, so covering
  all 503 tickers in one run just isn't possible. The script processes a
  capped batch (20 by default) and keeps track of where it left off in a
  JSON cursor file (`data/raw/alphavantage_fundamentals_cursor.json`), so
  it can roll through the whole S&P 500 over multiple daily runs (about 26
  days per full cycle), then start over — which lines up fine with how
  often fundamentals actually get published anyway (quarterly).

**Design choice**: the base SQLite schema doesn't have a table for this
kind of data, so a `fundamentals` table was added
(`packages/data-pipeline/fundamentals_db.py`, also run by `init_db.py`)
instead of stuffing it into the Parquet warehouse. The metrics are pretty
inconsistent depending on the source and get reported at irregular
intervals, which doesn't fit well with the `{symbol}/{timeframe}/{year}`
partitioning built for uniform OHLCV series. It's a long format table (one
row per metric), with idempotent upserts keyed on
`(instrument_id, source, metric, period_end)`.

## Connection test scripts

Every source has a `test_connection_<source>.py` script in
`packages/data-pipeline/`. Run all of them at once with:

```bash
python packages/data-pipeline/test_all_connections.py
```

## Warehouse health check

The connection tests only check that the APIs respond, not that the data
you actually ingested is complete and sane. Before you start backtesting
against it (remember, the engine only ever reads the warehouse), run:

```bash
python packages/data-pipeline/check_warehouse_health.py
```

It compares the Parquet warehouse and `data/app.db` against the expected
universe (`universe.py`): symbol coverage, date ranges, missing OHLC
values. Check the script's docstring for how to read the output.
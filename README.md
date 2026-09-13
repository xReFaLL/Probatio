# Probatio

I built this to backtest trading strategies on stocks, crypto, forex,
commodities and macro data without paying for an API. 20-30 years of
history depending on the asset class, multiple timeframes. MIT licensed.

Two things worth knowing before you rely on this for anything serious:
survivorship bias on the equities side (delisted tickers just don't show up
in free sources), and pretty limited intraday depth outside of crypto. More
on that in `docs/data-sources.md`.

## Stack

| Component | Choice |
|---|---|
| Backend | Python 3.11+, FastAPI |
| Market warehouse | Parquet, queried through DuckDB |
| App metadata | SQLite (`data/app.db`) |
| Frontend | Next.js 14 (App Router), TypeScript, TailwindCSS, shadcn/ui |
| Price charts | TradingView Lightweight Charts |
| Performance charts | Recharts |
| Technical indicators | pandas-ta-classic |
| Backtest engine | Homemade (pandas/numpy/numba), vectorized + event-driven |
| Ingestion scheduling | APScheduler |
| Custom strategies | Monaco editor + isolated subprocess sandbox |
| Containerization | Docker Compose |

Nothing fancy here, honestly. The main goal was just to avoid paying for
market data before the rest of the project was even worth it.

## Getting started

**Do this first** — nothing runs without it, Docker or not:

```bash
cp .env.example .env
```

Open the file and fill in your Alpha Vantage / Twelve Data / FRED keys (see
`.env.example` for the full list). All free, takes like two minutes to grab
them from each site.

### With Docker (easiest)

```bash
docker compose up --build
```

- API: http://localhost:8000 (`/docs` for the generated OpenAPI docs)
- Web: http://localhost:3000

### Running it locally, no Docker

```bash
# Backend
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
python packages/data-pipeline/init_db.py        # creates data/app.db
python -m uvicorn apps.api.main:app --reload --app-dir .

# Frontend, in another terminal
cd apps/web
npm install
npm run dev
```

Virtualenv isn't required but I'd still do it, saves you from messing up
your system Python later.

## Pulling in data

The backtest engine never hits any API directly — ingestion runs as
separate scripts that fill the local Parquet warehouse:

```bash
python packages/data-pipeline/ingest_yfinance.py       # stocks, indices, forex, commodities
python packages/data-pipeline/ingest_binance.py        # crypto, full history
python packages/data-pipeline/ingest_fred.py           # macro
python packages/data-pipeline/ingest_alphavantage.py   # backup / fundamentals
```

First run takes a while, especially yfinance across the whole S&P 500 + CAC
40. There's an APScheduler-based scheduler if you want this running
automatically after that — see `packages/data-pipeline/scheduler.py`.

Rate limits and usage terms for each source are in `docs/data-sources.md`.

## What it actually does

- **Backtesting** — vectorized mode for fast iteration, event-driven mode
  when you want something closer to realistic (slippage, commissions,
  sizing). Two reference strategies included (moving average crossover, RSI
  mean reversion) just to sanity-check the engine works.
- **Walk-forward** — in-sample optimization, out-of-sample validation.
- **Screener** — run one strategy across a whole universe of instruments,
  rank the results.
- **Comparison** — multiple strategies or instruments side by side.
- **Multi-asset portfolio** — weighted legs with rebalancing (rebalancing
  cost itself isn't modeled yet, there's a TODO for it in `portfolio.py`).
- **Custom strategies** — Monaco editor built into the UI, write your own
  Python (`generate_signals(df, params)` or `on_bar(context, bar)`
  depending on the engine), quick-test it on a small sample before running
  a full backtest. Your code runs in an isolated sandbox (separate
  subprocess, imports limited to pandas/numpy/pandas-ta-classic, no network
  or disk access, resource limits enforced). Details in
  `packages/backtest-engine/sandbox/`.

## Repo layout

```
probatio/
├── apps/
│   ├── web/                # Next.js
│   └── api/                # FastAPI
├── packages/
│   ├── data-pipeline/       # ingestion + SQLite schema
│   └── backtest-engine/     # engines, indicators, metrics, sandbox
├── data/
│   ├── raw/                # gitignored
│   ├── warehouse/          # Parquet, partitioned by asset_class/symbol/timeframe/year
│   └── app.db              # SQLite
├── docs/
│   └── data-sources.md
├── .env.example
├── docker-compose.yml
└── LICENSE
```

## Dev stuff

```bash
# Frontend type-check
cd apps/web && npx tsc --noEmit

# Make sure the Python actually compiles (no unit tests yet, I know)
python -m py_compile packages/backtest-engine/**/*.py apps/api/*.py
```

## License

MIT, see `LICENSE`. Yahoo/yfinance data comes with its own usage terms
(personal/research use only) though — no commercial redistribution of the
raw data pulled through this repo.
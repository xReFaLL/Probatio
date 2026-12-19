"""
First backtest: 50/200-day SMA crossover vs. buy-and-hold, on MASI and the
three CSE stocks (ATW, IAM, BCP). This is a first pipeline check, not a
rigorous result yet — no out-of-sample split and only a plain t-test.

Place this file at: packages/backtest-engine/run_cse_backtest.py
Run ingest_cse.py first.

Usage (from the repo root, with the venv activated):
    python packages/backtest-engine/run_cse_backtest.py
"""
import sys
from pathlib import Path

import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from warehouse_reader import load_ohlcv  # noqa: E402
from strategies import sma_crossover  # noqa: E402
from engine_vectorized import run_backtest  # noqa: E402
from metrics import compute_metrics  # noqa: E402

INSTRUMENTS = [
    ("MASI", "index"),
    ("ATW", "equity"),
    ("IAM", "equity"),
    ("BCP", "equity"),
]

INITIAL_CAPITAL = 10_000.0


def cagr(final_equity, equity_curve):
    n_days = (equity_curve["timestamp"].iloc[-1] - equity_curve["timestamp"].iloc[0]).days
    years = n_days / 365.25
    if years <= 0:
        return float("nan")
    return (final_equity / INITIAL_CAPITAL) ** (1 / years) - 1


def run_one(symbol, asset_class):
    df = load_ohlcv(symbol, asset_class, timeframe="1d")

    # Strategy: 50/200-day SMA crossover, long-only (state, not just the
    # crossover instant — matches the standard golden/death cross definition)
    strategy_positions = sma_crossover(df, fast=50, slow=200)
    strat_result = run_backtest(df, strategy_positions)

    # Benchmark: buy-and-hold (always long, same engine so costs match)
    bh_positions = pd.Series(1, index=df.index)
    bh_result = run_backtest(df, bh_positions)

    strat_metrics = compute_metrics(strat_result["equity_curve"], strat_result["trades"], INITIAL_CAPITAL)
    bh_metrics = compute_metrics(bh_result["equity_curve"], bh_result["trades"], INITIAL_CAPITAL)

    strat_metrics["cagr"] = cagr(strat_metrics["final_equity"], strat_result["equity_curve"])
    bh_metrics["cagr"] = cagr(bh_metrics["final_equity"], bh_result["equity_curve"])

    # Baseline significance test — plain t-test on daily strategy vs.
    # benchmark returns. Likely overstates significance (autocorrelation,
    # fat tails) — report alongside a Newey-West or bootstrap test later.
    strat_returns = strat_result["equity_curve"]["equity"].pct_change().dropna()
    bh_returns = bh_result["equity_curve"]["equity"].pct_change().dropna()
    t_stat, p_value = stats.ttest_ind(strat_returns, bh_returns)

    print(f"\n=== {symbol} ({asset_class}) ===")
    print(f"Data: {df['timestamp'].min().date()} to {df['timestamp'].max().date()}, {len(df)} bars")
    print(f"{'Metric':<16}{'Strategy':>14}{'Buy & Hold':>14}")
    for key, fmt in [("cagr", ".2%"), ("sharpe", ".3f"), ("max_drawdown", ".2%"),
                      ("win_rate", ".2%"), ("total_trades", "d")]:
        s_val, b_val = strat_metrics[key], bh_metrics[key]
        print(f"{key:<16}{format(s_val, fmt):>14}{format(b_val, fmt):>14}")
    print(f"T-test on daily returns: t = {t_stat:.4f}, p = {p_value:.4f}")
    print("(Baseline only — plain t-test likely overstates significance here.)")


if __name__ == "__main__":
    for symbol, asset_class in INSTRUMENTS:
        try:
            run_one(symbol, asset_class)
        except FileNotFoundError as e:
            print(f"[skip] {symbol}: {e}")

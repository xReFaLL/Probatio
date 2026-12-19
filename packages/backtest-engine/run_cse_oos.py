"""
Out-of-sample test: compare two SMA crossover variants (50/200 and 20/50) on
the first half of each instrument's history only, lock whichever performs
better there, then report its performance on the untouched second half.

Moving averages are computed once over the FULL continuous series (not
restarted at the midpoint) to avoid a fake cold-start warm-up period in the
second half — only the *results* (equity curve, trades) are split by date.

Place this file at: packages/backtest-engine/run_cse_oos.py
Run after ingest_cse.py (and ideally after run_cse_backtest.py, for context).

Usage (from the repo root, with the venv activated):
    python packages/backtest-engine/run_cse_oos.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from warehouse_reader import load_ohlcv  # noqa: E402
from strategies import sma_crossover  # noqa: E402
from engine_vectorized import run_backtest  # noqa: E402

INSTRUMENTS = [
    ("MASI", "index"),
    ("ATW", "equity"),
    ("IAM", "equity"),
    ("BCP", "equity"),
]

CANDIDATES = [(50, 200), (20, 50)]  # (fast, slow) — classic vs. faster alternative
INITIAL_CAPITAL = 10_000.0


def segment_metrics(equity_curve, trades, start, end):
    """Metrics computed only on the slice of an already-full-series backtest
    falling between [start, end). end=None means 'to the end of the data'."""
    mask = equity_curve["timestamp"] >= start
    if end is not None:
        mask &= equity_curve["timestamp"] < end
    seg = equity_curve[mask].reset_index(drop=True)
    if len(seg) < 2:
        return None

    returns = seg["equity"].pct_change().dropna()

    n_days = (seg["timestamp"].iloc[-1] - seg["timestamp"].iloc[0]).days
    years = n_days / 365.25
    cagr = (seg["equity"].iloc[-1] / seg["equity"].iloc[0]) ** (1 / years) - 1 if years > 0 else float("nan")

    if len(returns) > 1 and returns.std(ddof=1) > 0:
        sharpe = float(returns.mean() / returns.std(ddof=1) * np.sqrt(252))
    else:
        sharpe = 0.0

    running_max = np.maximum.accumulate(seg["equity"].to_numpy())
    drawdown = (seg["equity"].to_numpy() - running_max) / running_max
    max_dd = float(drawdown.min())

    end_bound = end if end is not None else pd.Timestamp.max.tz_localize(seg["timestamp"].dt.tz) if seg["timestamp"].dt.tz else pd.Timestamp.max
    seg_trades = [t for t in trades if start <= t["exit_time"] < end_bound]
    wins = [t for t in seg_trades if t["pnl"] > 0]
    win_rate = len(wins) / len(seg_trades) if seg_trades else 0.0

    return {
        "cagr": cagr, "sharpe": sharpe, "max_drawdown": max_dd,
        "win_rate": win_rate, "total_trades": len(seg_trades), "returns": returns,
    }


def run_one(symbol, asset_class):
    df = load_ohlcv(symbol, asset_class, timeframe="1d")
    split_date = df["timestamp"].iloc[len(df) // 2]

    print(f"\n=== {symbol} ({asset_class}) ===")
    print(f"Full range: {df['timestamp'].min().date()} to {df['timestamp'].max().date()}")
    print(f"In-sample:  {df['timestamp'].min().date()} to {split_date.date()}")
    print(f"Out-of-sample: {split_date.date()} to {df['timestamp'].max().date()}")

    # Step 1: compare candidates, in-sample only
    full_results, in_sample = {}, {}
    for fast, slow in CANDIDATES:
        positions = sma_crossover(df, fast=fast, slow=slow)
        result = run_backtest(df, positions)
        full_results[(fast, slow)] = result
        in_sample[(fast, slow)] = segment_metrics(result["equity_curve"], result["trades"], df["timestamp"].iloc[0], split_date)

    print("\nIn-sample comparison (deciding which rule to lock in):")
    for (fast, slow), m in in_sample.items():
        print(f"  {fast}/{slow}: CAGR={m['cagr']:.2%}  Sharpe={m['sharpe']:.3f}  MaxDD={m['max_drawdown']:.2%}  Trades={m['total_trades']}")

    chosen = max(CANDIDATES, key=lambda c: in_sample[c]["sharpe"])
    print(f"  -> Locked in: {chosen[0]}/{chosen[1]} (highest in-sample Sharpe)")

    # Step 2: out-of-sample, chosen rule only, untouched
    chosen_result = full_results[chosen]
    oos_strategy = segment_metrics(chosen_result["equity_curve"], chosen_result["trades"], split_date, None)

    bh_positions = pd.Series(1, index=df.index)
    bh_result = run_backtest(df, bh_positions)
    oos_bh = segment_metrics(bh_result["equity_curve"], bh_result["trades"], split_date, None)

    t_stat, p_value = stats.ttest_ind(oos_strategy["returns"], oos_bh["returns"])

    print(f"\nOut-of-sample result for locked-in {chosen[0]}/{chosen[1]} rule (never touched during selection):")
    print(f"{'Metric':<16}{'Strategy':>14}{'Buy & Hold':>14}")
    for key, fmt in [("cagr", ".2%"), ("sharpe", ".3f"), ("max_drawdown", ".2%"), ("win_rate", ".2%"), ("total_trades", "d")]:
        print(f"{key:<16}{format(oos_strategy[key], fmt):>14}{format(oos_bh[key], fmt):>14}")
    print(f"T-test on OOS daily returns: t = {t_stat:.4f}, p = {p_value:.4f}")
    print("(Still the plain t-test, likely overstates significance — Newey-West/bootstrap is the next step.)")


if __name__ == "__main__":
    for symbol, asset_class in INSTRUMENTS:
        try:
            run_one(symbol, asset_class)
        except FileNotFoundError as e:
            print(f"[skip] {symbol}: {e}")

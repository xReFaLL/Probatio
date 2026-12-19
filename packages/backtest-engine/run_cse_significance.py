"""
Significance testing on the out-of-sample period: plain t-test, Newey-West
(HAC) correction, and a block bootstrap — all three reported side by side,
since the plain t-test likely overstates significance on autocorrelated,
fat-tailed daily returns (see run_cse_oos.py's own warning).

Reuses the same in-sample rule selection / out-of-sample split as
run_cse_oos.py (kept self-contained here, same as the other scripts).

Place this file at: packages/backtest-engine/run_cse_significance.py
Run after ingest_cse.py.

Usage (from the repo root, with the venv activated):
    python packages/backtest-engine/run_cse_significance.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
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

CANDIDATES = [(50, 200), (20, 50)]
BLOCK_LENGTH = 10       # trading days per block (~2 weeks)
N_BOOTSTRAP = 2000
RNG_SEED = 42


def segment_returns(equity_curve, start, end):
    mask = equity_curve["timestamp"] >= start
    if end is not None:
        mask &= equity_curve["timestamp"] < end
    seg = equity_curve[mask].reset_index(drop=True)
    return seg["equity"].pct_change().dropna().to_numpy()


def segment_sharpe(equity_curve, start, end):
    r = segment_returns(equity_curve, start, end)
    if len(r) > 1 and r.std(ddof=1) > 0:
        return float(r.mean() / r.std(ddof=1) * np.sqrt(252))
    return 0.0


def newey_west_test(diff, maxlags):
    """Test whether the mean of `diff` (strategy - benchmark daily returns)
    is significantly different from zero, using HAC standard errors."""
    X = np.ones(len(diff))
    model = sm.OLS(diff, X).fit(cov_type="HAC", cov_kwds={"maxlags": maxlags})
    return float(model.params[0]), float(model.tvalues[0]), float(model.pvalues[0])


def block_bootstrap_test(diff, block_length, n_boot, seed):
    """Circular block bootstrap under the null of zero mean difference.
    p-value = fraction of bootstrap means at least as extreme as observed."""
    rng = np.random.default_rng(seed)
    n = len(diff)
    observed = diff.mean()
    centered = diff - observed  # impose the null (zero mean) before resampling
    n_blocks = int(np.ceil(n / block_length))

    boot_means = np.empty(n_boot)
    for b in range(n_boot):
        starts = rng.integers(0, n, size=n_blocks)
        pieces = []
        for s in starts:
            if s + block_length <= n:
                pieces.append(centered[s:s + block_length])
            else:
                pieces.append(np.concatenate([centered[s:], centered[:s + block_length - n]]))
        resampled = np.concatenate(pieces)[:n]
        boot_means[b] = resampled.mean()

    p_value = float(np.mean(np.abs(boot_means) >= np.abs(observed)))
    return float(observed), p_value


def run_one(symbol, asset_class):
    df = load_ohlcv(symbol, asset_class, timeframe="1d")
    split_date = df["timestamp"].iloc[len(df) // 2]
    t0 = df["timestamp"].iloc[0]

    # Step 1: pick the rule using in-sample Sharpe only (same as run_cse_oos.py)
    full_results, in_sample_sharpe = {}, {}
    for fast, slow in CANDIDATES:
        positions = sma_crossover(df, fast=fast, slow=slow)
        result = run_backtest(df, positions)
        full_results[(fast, slow)] = result
        in_sample_sharpe[(fast, slow)] = segment_sharpe(result["equity_curve"], t0, split_date)
    chosen = max(CANDIDATES, key=lambda c: in_sample_sharpe[c])

    # Step 2: out-of-sample returns for the locked rule and for buy-and-hold
    strat_returns = segment_returns(full_results[chosen]["equity_curve"], split_date, None)
    bh_positions = pd.Series(1, index=df.index)
    bh_result = run_backtest(df, bh_positions)
    bh_returns = segment_returns(bh_result["equity_curve"], split_date, None)

    n = min(len(strat_returns), len(bh_returns))
    diff = strat_returns[:n] - bh_returns[:n]

    # Three tests on the same out-of-sample difference series
    t_stat, p_plain = stats.ttest_ind(strat_returns, bh_returns)
    nw_mean, nw_t, p_nw = newey_west_test(diff, maxlags=BLOCK_LENGTH)
    boot_mean, p_boot = block_bootstrap_test(diff, BLOCK_LENGTH, N_BOOTSTRAP, RNG_SEED)

    print(f"\n=== {symbol} ({asset_class}) — locked rule {chosen[0]}/{chosen[1]} ===")
    print(f"Out-of-sample: {split_date.date()} to {df['timestamp'].max().date()}, n={n} daily differences")
    print(f"Mean daily return difference (strategy - buy&hold): {diff.mean():.5f}")
    print(f"{'Test':<28}{'statistic':>12}{'p-value':>12}")
    print(f"{'Plain t-test':<28}{t_stat:>12.4f}{p_plain:>12.4f}")
    print(f"{'Newey-West (HAC)':<28}{nw_t:>12.4f}{p_nw:>12.4f}")
    print(f"{'Block bootstrap':<28}{'--':>12}{p_boot:>12.4f}")


if __name__ == "__main__":
    for symbol, asset_class in INSTRUMENTS:
        try:
            run_one(symbol, asset_class)
        except FileNotFoundError as e:
            print(f"[skip] {symbol}: {e}")

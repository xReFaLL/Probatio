"""
Ingest the four Casablanca Stock Exchange CSVs (collected manually from
investing.com) into Probatio's Parquet warehouse.

Place this file at: packages/data-pipeline/ingest_cse.py

Before running: copy masi.csv, awb.csv, iam.csv, bcp.csv into
./data/raw/cse/ (create the folder if it doesn't exist).

Usage (from the repo root, with the venv activated):
    python packages/data-pipeline/ingest_cse.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parquet_writer import write_ohlcv  # noqa: E402

RAW_DIR = Path(__file__).resolve().parents[2] / "data" / "raw" / "cse"

# (filename, symbol, asset_class) — asset_class must be one of Probatio's
# recognised values: "equity" for single stocks, "index" for MASI.
INSTRUMENTS = [
    ("masi.csv", "MASI", "index"),
    ("awb.csv", "ATW", "equity"),
    ("iam.csv", "IAM", "equity"),
    ("bcp.csv", "BCP", "equity"),
]


def main():
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for filename, symbol, asset_class in INSTRUMENTS:
        path = RAW_DIR / filename
        if not path.exists():
            print(f"[skip] {path} not found — copy it into data/raw/cse/ first")
            continue

        df = pd.read_csv(path, parse_dates=["Date"])
        df = df.rename(columns={
            "Date": "timestamp",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        })
        if "volume" not in df.columns:
            df["volume"] = pd.NA  # MASI has no volume data — kept as null, not zero

        summary = write_ohlcv(
            df,
            asset_class=asset_class,
            symbol=symbol,
            timeframe="1d",
            source="investing.com (manual download, CSE)",
        )
        print(f"{symbol} ({asset_class}): wrote {summary}")


if __name__ == "__main__":
    main()

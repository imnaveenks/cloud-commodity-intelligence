import os

import json
import logging
import argparse
import pandas as pd

from pathlib import Path
from datetime import datetime, timezone

# Project paths
BASE_DIR = Path(__file__).resolve().parents[2]

WORK_DIR = Path(
    os.environ.get("PIPELINE_WORK_DIR", str(BASE_DIR))
).resolve()
CONFIG_PATH = BASE_DIR / "config" / "commodities.json"
RAW_DIR = WORK_DIR / "data" / "raw"
PROCESSED_DIR = WORK_DIR / "data" / "processed"

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def get_latest_run():

    runs = sorted(
        folder for folder in RAW_DIR.iterdir()
        if folder.is_dir()
    )

    if not runs:
        raise FileNotFoundError("No ingestion runs found")

    return runs[-1]


def transform_commodity(commodity, run_dir):

    file_path = run_dir / f"{commodity['series_id']}.json"

    with open(file_path, encoding="utf-8") as file:
        data = json.load(file)

    df = pd.DataFrame(data["observations"])

    # Standardise column names
    df = df.rename(columns={
        "date": "observation_date",
        "value": "price",
        "realtime_start": "vintage_start",
        "realtime_end": "vintage_end"
    })

    # Convert data types
    df["observation_date"] = pd.to_datetime(
        df["observation_date"], errors="raise"
    )

    df["price"] = pd.to_numeric(
        df["price"], errors="coerce"
    )

    df["vintage_start"] = pd.to_datetime(
        df["vintage_start"], errors="raise"
    )

    df["vintage_end"] = pd.to_datetime(
        df["vintage_end"], errors="raise"
    )

    # Add commodity metadata
    df["commodity"] = commodity["name"]
    df["series_id"] = commodity["series_id"]
    df["category"] = commodity["category"]
    df["currency"] = "USD"
    df["unit"] = commodity["unit"]
    df["source"] = "FRED"

    # Add ingestion lineage
    df["run_id"] = run_dir.name

    df["ingested_at"] = datetime.strptime(
        run_dir.name,
        "%Y%m%dT%H%M%S%fZ"
    ).replace(tzinfo=timezone.utc)

    # Standardise column order
    columns = [
        "observation_date",
        "commodity",
        "series_id",
        "category",
        "price",
        "currency",
        "unit",
        "source",
        "vintage_start",
        "vintage_end",
        "ingested_at",
        "run_id"
    ]

    return df[columns]


def main(run_id):

    datetime.strptime(run_id, "%Y%m%dT%H%M%S%fZ")

    commodities = load_config()
    run_dir = RAW_DIR / run_id

    if not run_dir.is_dir():
        raise FileNotFoundError(
            f"Ingestion run not found: {run_id}"
        )

    expected_files = {
        f"{commodity['series_id']}.json"
        for commodity in commodities
    }

    actual_files = {
        file.name for file in run_dir.glob("*.json")
    }

    if actual_files != expected_files:
        raise ValueError(
            "Incomplete or unexpected ingestion files"
        )

    logger.info("Starting Silver transformation")
    logger.info("Source run: %s", run_dir.name)

    frames = []

    for commodity in commodities:

        df = transform_commodity(commodity, run_dir)
        frames.append(df)

        logger.info(
            "PASS | %s | %s records",
            commodity["name"],
            len(df)
        )

    # Combine all commodities
    combined = pd.concat(frames, ignore_index=True)

    combined = combined.sort_values(
        ["series_id", "observation_date"]
    ).reset_index(drop=True)

    # Preliminary data quality checks
    missing_prices = combined["price"].isna().sum()

    duplicates = combined.duplicated(
        subset=["series_id", "observation_date"]
    ).sum()

    if missing_prices or duplicates:
        raise ValueError(
            f"Validation failed: "
            f"{missing_prices} missing prices, "
            f"{duplicates} duplicate observations"
        )

    # Save Silver dataset
    snapshot_dir = PROCESSED_DIR / run_id
    snapshot_dir.mkdir(parents=True, exist_ok=True)

    output_path = snapshot_dir / "commodity_prices.parquet"

    combined.to_parquet(
        output_path,
        engine="pyarrow",
        compression="snappy",
        version="1.0",
        coerce_timestamps="us",
        index=False
    )

    print("\n" + "=" * 60)
    print("SILVER TRANSFORMATION SUMMARY")
    print("=" * 60)

    print(f"Total records: {len(combined):,}")
    print(f"Total columns: {len(combined.columns)}")
    print(f"Commodities: {combined['commodity'].nunique()}")
    print(f"Missing prices: {missing_prices}")
    print(f"Duplicate observations: {duplicates}")
    print(f"Start date: {combined['observation_date'].min().date()}")
    print(f"End date: {combined['observation_date'].max().date()}")
    print(f"Output file: {output_path}")
    print(f"File size: {output_path.stat().st_size / 1024:.2f} KB")

    print("\nRecords per commodity:")
    print(combined.groupby("commodity").size().to_string())

    print("\nData types:")
    print(combined.dtypes)


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Transform commodity market data"
    )

    parser.add_argument(
        "--run-id",
        required=True,
        help="Ingestion run identifier"
    )

    args = parser.parse_args()

    main(run_id=args.run_id)

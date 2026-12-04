import os

import argparse
import hashlib
import io
import json
import pandas as pd
import numpy as np

from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parents[2]

WORK_DIR = Path(
    os.environ.get("PIPELINE_WORK_DIR", str(BASE_DIR))
).resolve()
CONFIG_PATH = BASE_DIR / "config" / "commodities.json"
PROCESSED_DIR = WORK_DIR / "data" / "processed"
REPORT_DIR = WORK_DIR / "reports"


def main(run_id):

    datetime.strptime(run_id, "%Y%m%dT%H%M%S%fZ")

    data_path = (
        PROCESSED_DIR / run_id / "commodity_prices.parquet"
    )

    report_dir = REPORT_DIR / run_id

    dataset_bytes = data_path.read_bytes()

    dataset_sha256 = hashlib.sha256(
        dataset_bytes
    ).hexdigest()

    df = pd.read_parquet(io.BytesIO(dataset_bytes))

    with open(CONFIG_PATH, encoding="utf-8") as file:
        commodities = json.load(file)

    config = pd.DataFrame(commodities)

    results = []

    def check(name, condition):

        passed = bool(condition)

        results.append({
            "run_id": run_id,
            "dataset_sha256": dataset_sha256,
            "check": name,
            "status": "PASS" if passed else "FAIL"
        })

        print(f"{'PASS' if passed else 'FAIL'} | {name}")

    print("=" * 60)
    print("COMMODITY DATA QUALITY REPORT")
    print("=" * 60)
    print(f"Run ID: {run_id}")

    expected_columns = [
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

    # Schema and completeness

    check("Dataset is not empty", not df.empty)

    check(
        "Expected schema",
        list(df.columns) == expected_columns
    )

    check(
        "No missing values",
        not df.isna().any().any()
    )

    check(
        "No duplicate rows",
        not df.duplicated().any()
    )

    check(
        "Unique commodity-date combinations",
        not df.duplicated(
            ["series_id", "observation_date"]
        ).any()
    )

    check(
        "All configured series present",
        set(df["series_id"]) == set(config["series_id"])
    )

    # Price validation

    check(
        "Numeric price data type",
        pd.api.types.is_numeric_dtype(df["price"])
    )

    check(
        "All prices are finite",
        np.isfinite(df["price"]).all()
    )

    check(
        "All prices are positive",
        df["price"].gt(0).all()
    )

    # Metadata validation

    check(
        "Valid currency",
        df["currency"].eq("USD").all()
    )

    check(
        "Valid data source",
        df["source"].eq("FRED").all()
    )

    check(
        "Valid commodity categories",
        df["category"].isin(["Metals", "Energy"]).all()
    )

    metadata = df.merge(
        config,
        on="series_id",
        how="left",
        suffixes=("", "_expected")
    )

    check(
        "Commodity names match configuration",
        metadata["commodity"].eq(metadata["name"]).all()
    )

    check(
        "Measurement units match configuration",
        metadata["unit"].eq(metadata["unit_expected"]).all()
    )

    check(
        "Categories match configuration",
        metadata["category"].eq(
            metadata["category_expected"]
        ).all()
    )

    # Date and lineage validation

    check(
        "Valid monthly observation dates",
        df["observation_date"].dt.day.eq(1).all()
    )

    check(
        "No future observation dates",
        df["observation_date"].le(
            pd.Timestamp.now(tz="UTC").tz_localize(None)
        ).all()
    )

    check(
        "Valid vintage date ranges",
        df["vintage_start"].le(df["vintage_end"]).all()
    )

    check(
        "Single ingestion snapshot",
        df["run_id"].nunique() == 1
    )

    check(
        "UTC ingestion timestamps",
        str(df["ingested_at"].dt.tz) == "UTC"
    )

    # Additional V2 lineage checks

    check(
        "Run ID matches requested snapshot",
        df["run_id"].eq(run_id).all()
    )

    expected_timestamp = pd.Timestamp(
        datetime.strptime(
            run_id, "%Y%m%dT%H%M%S%fZ"
        ),
        tz="UTC"
    )

    check(
        "Ingestion timestamps match run ID",
        df["ingested_at"].eq(expected_timestamp).all()
    )

    # Historical coverage

    for commodity in commodities:

        subset = df[
            df["series_id"] == commodity["series_id"]
        ]

        expected_dates = pd.date_range(
            start="1992-01-01",
            end=df["observation_date"].max(),
            freq="MS"
        )

        actual_dates = set(subset["observation_date"])

        check(
            f"Complete monthly history: {commodity['name']}",
            actual_dates == set(expected_dates)
        )

    # Save run-specific validation report

    report_dir.mkdir(parents=True, exist_ok=True)

    report = pd.DataFrame(results)

    report_path = report_dir / "data_quality_report.csv"

    report.to_csv(report_path, index=False)

    passed = report["status"].eq("PASS").sum()
    failed = report["status"].eq("FAIL").sum()

    print("\n" + "=" * 60)
    print("VALIDATION SUMMARY")
    print("=" * 60)

    print(f"Run ID: {run_id}")
    print(f"Dataset SHA-256: {dataset_sha256}")
    print(f"Total records: {len(df):,}")
    print(f"Total checks: {len(report)}")
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")
    print(f"Success rate: {passed / len(report) * 100:.2f}%")
    print(f"Report: {report_path}")

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Validate commodity market data"
    )

    parser.add_argument(
        "--run-id",
        required=True,
        help="Ingestion run identifier"
    )

    args = parser.parse_args()

    main(run_id=args.run_id)

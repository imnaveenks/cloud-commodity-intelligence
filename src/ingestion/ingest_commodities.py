
import os
import json
import logging
import requests
import argparse

from pathlib import Path
from datetime import datetime, timezone
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Project paths
BASE_DIR = Path(__file__).resolve().parents[2]

WORK_DIR = Path(
    os.environ.get("PIPELINE_WORK_DIR", str(BASE_DIR))
).resolve()
CONFIG_PATH = BASE_DIR / "config" / "commodities.json"
RAW_DIR = WORK_DIR / "data" / "raw"

# Load credentials
load_dotenv(BASE_DIR / ".env")
API_KEY = os.getenv("FRED_API_KEY")

API_URL = "https://api.stlouisfed.org/fred/series/observations"

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


def load_commodities():
    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def create_session():
    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"]
    )

    session = requests.Session()
    session.mount(
        "https://",
        HTTPAdapter(max_retries=retry)
    )

    return session


def fetch_commodity(session, commodity):

    params = {
        "series_id": commodity["series_id"],
        "api_key": API_KEY,
        "file_type": "json",
        "observation_start": "1992-01-01",
        "limit": 100000
    }

    response = session.get(
        API_URL,
        params=params,
        timeout=30
    )

    response.raise_for_status()

    data = response.json()

    if not data.get("observations"):
        raise ValueError("No observations returned")

    if data.get("count", 0) > len(data["observations"]):
        raise ValueError("Incomplete API response")

    return data


def save_raw_data(commodity, data, run_dir):

    file_path = run_dir / f"{commodity['series_id']}.json"

    with open(file_path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=2)

    return file_path


def main(run_id=None):

    if not API_KEY:
        raise RuntimeError("FRED API key not found")

    commodities = load_commodities()

    if run_id is None:
        run_id = datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%S%fZ"
        )

    # Validate the run ID format
    datetime.strptime(run_id, "%Y%m%dT%H%M%S%fZ")

    run_dir = RAW_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    total_records = 0
    successful = 0
    failed = 0

    logger.info("Starting commodity ingestion")
    logger.info("Run ID: %s", run_id)

    with create_session() as session:

        for commodity in commodities:

            try:
                data = fetch_commodity(session, commodity)

                save_raw_data(
                    commodity, data, run_dir
                )

                records = len(data["observations"])

                total_records += records
                successful += 1

                logger.info(
                    "PASS | %s | %s records",
                    commodity["name"],
                    records
                )

            except Exception as error:

                failed += 1

                # Avoid logging URLs containing API credentials
                logger.error(
                    "FAIL | %s | %s",
                    commodity["name"],
                    type(error).__name__
                )

    print("\n" + "=" * 55)
    print("INGESTION SUMMARY")
    print("=" * 55)
    print(f"Commodities requested: {len(commodities)}")
    print(f"Successful: {successful}")
    print(f"Failed: {failed}")
    print(f"Total records: {total_records:,}")
    print(f"Raw data location: {run_dir}")

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Ingest commodity market data from FRED"
    )

    parser.add_argument(
        "--run-id",
        type=str,
        default=None,
        help="Unique UTC ingestion run identifier"
    )

    args = parser.parse_args()

    main(run_id=args.run_id)

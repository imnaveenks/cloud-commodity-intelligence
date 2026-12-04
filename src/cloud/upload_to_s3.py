import os

import argparse
import json
import hashlib
import logging
import boto3
import pandas as pd

from pathlib import Path
from datetime import datetime, timezone
from botocore.exceptions import ClientError

# Project configuration
BASE_DIR = Path(__file__).resolve().parents[2]

WORK_DIR = Path(
    os.environ.get("PIPELINE_WORK_DIR", str(BASE_DIR))
).resolve()

AWS_CONFIG_PATH = BASE_DIR / "config" / "aws_config.json"
COMMODITY_CONFIG_PATH = BASE_DIR / "config" / "commodities.json"

RAW_DIR = WORK_DIR / "data" / "raw"
PROCESSED_DIR = WORK_DIR / "data" / "processed"
REPORT_DIR = WORK_DIR / "reports"

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


def load_json(path):

    with open(path, encoding="utf-8") as file:
        return json.load(file)


def calculate_hash(content):

    return hashlib.sha256(content).hexdigest()


def get_cloud_hash(s3, bucket, s3_key):

    # A prefix-scoped ListBucket grant cannot reliably authorize the implicit
    # missing-key check in GetObject. List the exact key before reading it.
    listing = s3.list_objects_v2(Bucket=bucket, Prefix=s3_key, MaxKeys=1)
    if not any(item["Key"] == s3_key for item in listing.get("Contents", [])):
        return None

    try:

        response = s3.get_object(
            Bucket=bucket,
            Key=s3_key
        )

        with response["Body"] as body:
            return calculate_hash(body.read())

    except ClientError as error:

        if error.response["Error"]["Code"] in (
            "NoSuchKey", "404", "NotFound"
        ):
            return None

        raise


def upload_file(
    s3, bucket, local_path, s3_key, expected_hash=None
):

    content = local_path.read_bytes()
    local_hash = calculate_hash(content)

    if expected_hash is not None and local_hash != expected_hash:
        raise RuntimeError(
            "Upload blocked: file changed after validation"
        )

    cloud_hash = get_cloud_hash(
        s3, bucket, s3_key
    )

    if cloud_hash == local_hash:

        status = "SKIPPED"

        logger.info(
            "SKIPPED | %s | Already identical",
            s3_key
        )

    elif cloud_hash is not None:

        raise RuntimeError(
            f"Overwrite prevented: {s3_key}"
        )

    else:

        s3.put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=content,
            IfNoneMatch="*",
            Metadata={"sha256": local_hash},
            ServerSideEncryption="AES256"
        )

        verified_hash = get_cloud_hash(
            s3, bucket, s3_key
        )

        if verified_hash != local_hash:
            raise RuntimeError(
                f"Integrity verification failed: {s3_key}"
            )

        status = "UPLOADED"

        logger.info("UPLOADED | %s", s3_key)

    return {
        "file": local_path.name,
        "s3_key": s3_key,
        "size_bytes": len(content),
        "sha256": local_hash,
        "status": status
    }


def verify_validation(report_path, data_path, run_id, commodities):

    report = pd.read_csv(report_path)

    if "dataset_sha256" not in report.columns:
        raise RuntimeError(
            "Validation report missing dataset fingerprint"
        )

    actual_hash = calculate_hash(
        data_path.read_bytes()
    )

    if not report["dataset_sha256"].eq(actual_hash).all():
        raise RuntimeError(
            "Upload blocked: dataset fingerprint mismatch"
        )

    logger.info(
        "Dataset fingerprint verified | %s",
        actual_hash
    )

    expected_checks = 22 + len(commodities)

    if len(report) != expected_checks:
        raise RuntimeError(
            "Unexpected number of validation checks"
        )

    if report["check"].duplicated().any():
        raise RuntimeError(
            "Duplicate validation checks"
        )

    if not report["run_id"].eq(run_id).all():
        raise RuntimeError(
            "Validation report run ID mismatch"
        )

    if not report["status"].eq("PASS").all():
        raise RuntimeError(
            "Upload blocked: validation checks failed"
        )

    # Verify dataset lineage before publication
    dataset = pd.read_parquet(data_path)

    if dataset.empty or not dataset["run_id"].eq(run_id).all():
        raise RuntimeError(
            "Dataset run ID mismatch or empty dataset"
        )

    logger.info(
        "Validation gate passed | %s checks",
        len(report)
    )

    return actual_hash


def main(run_id):

    datetime.strptime(run_id, "%Y%m%dT%H%M%S%fZ")

    aws_config = load_json(AWS_CONFIG_PATH)
    commodities = load_json(COMMODITY_CONFIG_PATH)

    bucket = os.environ.get("DATA_BUCKET", aws_config["bucket_name"])
    region = aws_config["region"]
    prefixes = aws_config["prefixes"]

    raw_dir = RAW_DIR / run_id
    processed_dir = PROCESSED_DIR / run_id
    report_dir = REPORT_DIR / run_id

    data_path = (
        processed_dir / "commodity_prices.parquet"
    )

    report_path = (
        report_dir / "data_quality_report.csv"
    )

    # Block uploads unless validation has passed
    validated_hash = verify_validation(
        report_path, data_path, run_id, commodities
    )

    # Confirm raw file completeness
    expected_files = {
        f"{commodity['series_id']}.json"
        for commodity in commodities
    }

    actual_files = {
        file.name
        for file in raw_dir.glob("*.json")
    }

    if actual_files != expected_files:
        raise RuntimeError(
            "Incomplete or unexpected raw files"
        )

    # Prepare upload list
    files = [
        (
            file,
            f"{prefixes['bronze']}/{run_id}/{file.name}"
        )
        for file in sorted(raw_dir.glob("*.json"))
    ]

    files.extend([
        (
            data_path,
            f"{prefixes['silver']}/run_id={run_id}/"
            "commodity_prices.parquet"
        ),
        (
            report_path,
            f"{prefixes['reports']}/run_id={run_id}/"
            "data_quality_report.csv"
        )
    ])

    gold_hashes = {}
    gold_enabled = os.environ.get("ENABLE_GOLD") == "true"
    if gold_enabled:
        gold_dir = WORK_DIR / "data" / "gold" / run_id
        gold_manifest = load_json(gold_dir / "gold_manifest.json")
        if (gold_manifest.get("run_id") != run_id or
                gold_manifest.get("silver_sha256") != validated_hash):
            raise RuntimeError("Gold lineage fingerprint mismatch")
        expected_gold = {"market_intelligence.parquet", "dashboard.json"}
        if set(gold_manifest.get("files", {})) != expected_gold:
            raise RuntimeError("Unexpected Gold file manifest")
        for name, expected_hash in gold_manifest["files"].items():
            path = gold_dir / name
            if calculate_hash(path.read_bytes()) != expected_hash:
                raise RuntimeError("Gold file fingerprint mismatch")
            folder = "parquet/" if name.endswith(".parquet") else ""
            files.append((path, f"{prefixes['gold']}/run_id={run_id}/{folder}{name}"))
            gold_hashes[path] = expected_hash
        files.append((gold_dir / "gold_manifest.json",
                      f"{prefixes['gold']}/run_id={run_id}/gold_manifest.json"))
        gold_hashes[gold_dir / "gold_manifest.json"] = calculate_hash((gold_dir / "gold_manifest.json").read_bytes())

    for local_path, s3_key in files:

        if not local_path.is_file():
            raise FileNotFoundError(local_path)

    # Establish AWS connection
    # Lambda obtains temporary credentials from its execution role.
    session_options = {"region_name": os.environ.get("AWS_REGION", region)}
    if not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        profile = os.environ.get("AWS_PROFILE", aws_config.get("profile"))
        if profile:
            session_options["profile_name"] = profile
    session = boto3.Session(**session_options)

    s3 = session.client("s3")

    logger.info("Starting versioned S3 upload")
    logger.info("Run ID: %s", run_id)

    results = []

    for local_path, s3_key in files:

        results.append(
            upload_file(
                s3, bucket, local_path, s3_key,
                expected_hash=(
                    validated_hash
                    if local_path == data_path
                    else gold_hashes.get(local_path)
                )
            )
        )

    uploaded = sum(
        item["status"] == "UPLOADED"
        for item in results
    )

    skipped = sum(
        item["status"] == "SKIPPED"
        for item in results
    )

    # Create a deterministic snapshot manifest
    # Exclude execution-specific upload statuses
    manifest = {
        "run_id": run_id,
        "bucket": bucket,
        "status": "COMPLETE",
        "total_files": len(results),
        "files": [
            {
                key: value
                for key, value in item.items()
                if key != "status"
            }
            for item in results
        ]
    }

    manifest_path = (
        report_dir / "upload_manifest.json"
    )

    with open(manifest_path, "w", encoding="utf-8") as file:

        json.dump(
            manifest,
            file,
            indent=2,
            sort_keys=True
        )

    # Publish manifest only after all data files pass
    manifest_key = (
        f"{prefixes['reports']}/run_id={run_id}/"
        "upload_manifest.json"
    )

    manifest_result = upload_file(
        s3,
        bucket,
        manifest_path,
        manifest_key
    )

    if os.environ.get("ENABLE_CATALOG") == "true":
        import sys
        sys.path.insert(0, str(BASE_DIR))
        from src.cloud.register_catalog import register_snapshot
        register_snapshot(session, bucket, run_id, manifest, gold_enabled)

    print("\n" + "=" * 60)
    print("VERSIONED S3 UPLOAD SUMMARY")
    print("=" * 60)

    print(f"Run ID: {run_id}")
    print(f"Data files processed: {len(results)}")
    print(f"New data uploads: {uploaded}")
    print(f"Identical data files skipped: {skipped}")
    print(f"Manifest status: {manifest_result['status']}")
    print(f"Manifest: {manifest_path}")
    print("Snapshot status: COMPLETE")


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Upload validated commodity snapshots to S3"
    )

    parser.add_argument(
        "--run-id",
        required=True,
        help="Ingestion run identifier"
    )

    args = parser.parse_args()

    main(run_id=args.run_id)

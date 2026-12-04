
import os
import argparse
import logging
import subprocess
import sys
import time

from pathlib import Path
from datetime import datetime, timezone

BASE_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = BASE_DIR / "src"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


def generate_run_id():

    return datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )


def run_stage(stage_name, script_path, run_id):

    logger.info("STARTED | %s", stage_name)

    start_time = time.perf_counter()

    subprocess.run(
        [
            sys.executable,
            str(script_path),
            "--run-id",
            run_id
        ],
        cwd=BASE_DIR,
        # Lambda inserts /var/task into the parent interpreter's sys.path,
        # but a new interpreter needs that dependency directory explicitly.
        env={**os.environ, "PYTHONPATH": os.pathsep.join(
            [str(BASE_DIR)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
        )},
        check=True
    )

    duration = time.perf_counter() - start_time

    logger.info(
        "COMPLETED | %s | %.2f seconds",
        stage_name,
        duration
    )


def main(local_only=False, run_id=None):

    run_id = run_id or generate_run_id()
    datetime.strptime(run_id, "%Y%m%dT%H%M%S%fZ")

    pipeline_start = time.perf_counter()

    logger.info("Starting commodity intelligence pipeline")
    logger.info("Run ID: %s", run_id)

    stages = [
        (
            "Bronze Ingestion",
            SRC_DIR / "ingestion" / "ingest_commodities.py"
        ),
        (
            "Silver Transformation",
            SRC_DIR / "transformation" / "transform_commodities.py"
        ),
        (
            "Data Quality Validation",
            SRC_DIR / "validation" / "validate_commodities.py"
        )
    ]

    if os.environ.get("ENABLE_GOLD") == "true":
        stages.append(("Gold Intelligence", SRC_DIR / "analytics" / "build_gold.py"))

    if not local_only:

        stages.append(
            (
                "S3 Publication",
                SRC_DIR / "cloud" / "upload_to_s3.py"
            )
        )

    # Check that all required scripts exist
    for stage_name, script_path in stages:

        if not script_path.is_file():
            raise FileNotFoundError(script_path)

    completed_stages = []

    for stage_name, script_path in stages:

        try:

            run_stage(
                stage_name,
                script_path,
                run_id
            )

            completed_stages.append(stage_name)

        except subprocess.CalledProcessError as error:

            logger.error(
                "FAILED | %s | Exit code: %s",
                stage_name,
                error.returncode
            )

            logger.error("Pipeline stopped")
            logger.error("Failed run ID: %s", run_id)

            raise SystemExit(1)

    total_duration = time.perf_counter() - pipeline_start

    print("\n" + "=" * 60)
    print("COMMODITY INTELLIGENCE PIPELINE SUMMARY")
    print("=" * 60)

    print(f"Run ID: {run_id}")
    print(f"Stages completed: {len(completed_stages)}")
    print(f"Total duration: {total_duration:.2f} seconds")
    print(f"Execution mode: {'LOCAL' if local_only else 'CLOUD'}")
    print("Pipeline status: SUCCESS")


    return {"run_id": run_id, "status": "SUCCESS",
            "stages_completed": completed_stages}


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Run the commodity intelligence pipeline"
    )

    parser.add_argument(
        "--local-only",
        action="store_true",
        help="Run without publishing data to AWS"
    )

    args = parser.parse_args()

    main(local_only=args.local_only)

# Cloud-Based Commodity Market Intelligence

## [View Interactive Dashboard](https://imnaveenks.github.io/cloud-commodity-intelligence/demo/)

Explore commodity price trends, market momentum and historical volatility.

> **Note:** This public demo uses synthetic data. The operational AWS platform and real market datasets remain private.
A private, serverless data engineering portfolio project that turns monthly FRED/IMF commodity benchmarks into validated, queryable market intelligence.

**Stack:** Python 3.12 · AWS Lambda ARM64 · S3 · Glue Data Catalog · Athena · EventBridge Scheduler · CloudWatch · SQL · HTML/CSS/JavaScript

## What it demonstrates

- Bronze JSON, typed Silver Parquet and SQL Gold layers with run-level lineage.
- 32 quality checks, dataset fingerprints, conditional S3 writes and completion manifests.
- Monthly/yearly changes, indexed prices, rolling averages and historical volatility.
- Scoped IAM, encrypted runtime secret retrieval and confirmed failure alerts.
- Twice-weekly scheduling aligned with a five-day success heartbeat.
- A private executive dashboard with unit-aware comparisons and CSV export.

![System architecture](docs/architecture.svg)

## Validation evidence

Live validation in December 2026 covered ten commodity series and 4,180 historical rows. A real EventBridge-triggered Python 3.12 ARM64 run completed successfully; all 32 checks, 16-object reconciliation, independent Gold calculations and Athena acceptance checks passed. Failure-email delivery and a natural healthy heartbeat evaluation were verified.

Local and clean-source validation passed **19 Python tests and eight dashboard tests**. Dependencies are pinned and 16 ARM64 wheels are hash-locked. Repeat builds matched within the tested toolchain. Hosted GitHub CI is prepared but has **not** been run; no CI badge or production SLA is claimed.

## Run offline with synthetic data

Requires Python 3.12 and Node.js 20 or later. These commands do not deploy AWS resources or fetch market data.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r deployment/requirements-lambda.txt
cp config/aws_config.example.json config/aws_config.json
.venv/bin/python tests/create_fixtures.py --work-dir /tmp/commodity-fixtures-new
PIPELINE_FIXTURE_ROOT=/tmp/commodity-fixtures-new .venv/bin/python -m unittest discover -s tests -v
node --test tests/dashboard.test.js
```

Use a new fixture directory; existing files are preserved. The documented passing tests are prior results, not a claim that a reader's environment or hosted CI has been verified.

## Architecture and trade-offs

FRED → Bronze → Silver → validation → SQL Gold → private S3 → Glue/Athena → saved private dashboard.

Full snapshots make a small monthly dataset auditable. Queries select one snapshot to prevent double counting. Delivery is at least once; event-level exactly-once execution is not implemented. A manifest marks complete publication, while catalog registration can require repair if interrupted.

The dashboard compares indexed prices and percentage changes across different commodity units. Its equal-weighted market summary is not a procurement cost index or forecast. It is a saved private snapshot, not an automatically refreshed hosted portal.

## Privacy and deployment

This repository contains **source and synthetic fixtures only**. Real datasets, credentials, private account reports, deployment binaries and data-bearing dashboard exports are excluded. FRED access does not establish third-party redistribution permission; see [data rights](docs/DATA_RIGHTS.rst). Do not add real-data screenshots or downloads without reviewing the applicable rights.

Deployment helpers default to an offline plan. Live AWS deployment, billable execution and public hosting require explicit owner authorization. The measured small-workload forecast was approximately **US$1.10–1.40/month in Sydney in December 2026**, before credits/taxes; recheck prices and eligibility. This is not a spending cap or free-cost guarantee.

## Documentation

- [Engineering handbook](docs/ENGINEERING_HANDBOOK.rst)
- [Technical interview guide](docs/INTERVIEW_LEARNING_GUIDE.rst)
- [Maintenance and reproducible builds](docs/MAINTENANCE.rst)
- [AWS cleanup instructions](docs/AWS_CLEANUP.rst)
- [Acceptance scope and limitations](docs/ACCEPTANCE_CHECKLIST.rst)
- [Publishing instructions](PUBLISHING.md)

## License

The original project source code is licensed under the
[MIT License](LICENSE).

Third-party commodity datasets are subject to their
respective licensing and redistribution restrictions
and are not covered by this license.

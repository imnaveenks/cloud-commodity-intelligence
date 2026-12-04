Maintenance and recovery guide
================================

Production operating model
----------------------------
Region is ap-southeast-2. Stack is commodity-intelligence-platform. The function
is commodity-intelligence-pipeline. Scheduler group is commodity-intelligence;
the existing physical schedule name remains commodity-daily-perth for continuity,
but its expression is now cron(0 8 ? * MON,THU *): Monday and Thursday at 08:00
Australia/Perth. Do not infer frequency from its historical name.

The source is monthly IMF/FRED benchmark data, not daily spot data. Twice-weekly
refresh captures new monthly releases and revisions with three/four-day latency,
without daily retrieval. At most ten regular runs occur in a calendar month.
A completed run should normally finish within a minute; the timeout remains ten
minutes to allow network retries. Do not tune memory solely from low memory use:
Lambda CPU allocation also changes with memory, so a change requires measurement.

The success heartbeat requires all five daily periods to be missing/below one
success before alarming. Five days exceeds the four-day maximum normal gap.
CloudWatch evaluates this multi-day alarm hourly and uses its missing-data rules;
this is not an exact-to-the-minute SLA. Native error/throttle/delivery alarms
remain prompt. The observation month is intentionally not the pipeline heartbeat:
a freshly retrieved monthly series can legitimately describe an older month.

After each notification
------------------------
1. Identify the function, run ID, scheduled time and execution ID. Scheduler
   context is logged only as correlation metadata; event payloads/secrets are not
   dumped. Open the function's CloudWatch log group and find the first failed stage.
2. Distinguish scheduler delivery failure (encrypted SQS DLQ), Lambda runtime/stage
   failure (SNS async destination), data-quality failure, and stale heartbeat.
   A Scheduler invocation accepted by Lambda can still fail in the application.
3. Check Free Plan status/credit expiry before any paid troubleshooting. Do not
   upgrade plans or add a new service as an incidental fix. Keep changes within the
   owner's cost/resource authorization.
4. Diagnose without rerunning blindly. A failed run can have partial S3 objects.
   Consumers use a COMPLETE manifest and registered partition, not any folder.
   If publication completed but Glue registration failed, inspect both locations
   and repair only that completed run with explicit cloud-change authorization.
5. Fix locally, preserve the prior files/ZIP, and run the regression suite. Build
   a new artifact, review its change set and runtime-test it. Never overwrite an
   existing immutable object or erase failed-run evidence to make a check pass.
6. Confirm recovery by actual success metrics and completed manifests. Do not
   manually set alarms to OK to claim recovery. SNS emails can include unsubscribe
   links: do not unsubscribe unless intentionally disabling monitoring.

Routine checks
---------------
Weekly: inspect the latest COMPLETE manifest, last run's logs, both Glue partitions,
heartbeat and scheduler DLQ. Ensure a successful refresh exists within the allowed
window. Data may remain unchanged; a new run ID still records successful retrieval.

Monthly: review gross service usage, credits and expiry, the existing budget
notification destination, data/code storage growth, Athena query count/scan sizes,
and whether the monthly data is sufficient for business needs. Budget alerts do
not stop spending. The USD 3 target is a workload-based estimate, not a hard AWS cap.
The Free Plan has a finite expiry; stop/pause/review before expiry rather than
allowing an unapproved upgrade or assuming credits are permanent.

Before dependencies change: review release notes and licenses, update exact pins
and reviewed wheel hashes, rebuild in a new directory, verify size and ARM64/native
compatibility, run regression, and test the exact artifact in Lambda or its Linux
ARM64 image. The deployed optimized ZIP has about 6.70 MiB headroom; the clean
hash-locked rebuild has about 2.24 MiB because it retains additional non-test files.
Both must remain below 250 MiB uncompressed. Do not remove shared libraries to
make a package fit. Consider a separately reviewed packaging redesign if it grows.

Source-only reproducibility (no cloud changes)
----------------------------------------------
In a fresh checkout:

  python3.12 -m venv .venv
  .venv/bin/python -m pip install -r deployment/requirements-lambda.txt
  cp config/aws_config.example.json config/aws_config.json
  .venv/bin/python tests/create_fixtures.py --work-dir <new-scratch-directory>
  PIPELINE_FIXTURE_ROOT=<new-scratch-directory> .venv/bin/python -m unittest discover -s tests -v
  node --test tests/dashboard.test.js

Use synthetic fixtures for CI/public examples. Never copy real private datasets
into Git to make tests work. The source archive is tested from a clean extraction;
local dependency-environment tests and actual Lambda runtime tests are reported
separately. GitHub-hosted workflows remain manual and have not been executed.
Private-repository runner billing and public ARM runner eligibility need review
before manually running those workflows.

To recreate the Lambda dependency tree from reviewed wheel hashes:

  .venv/bin/python deployment/prepare_dependencies.py --download --wheels <wheel-cache> --target <new-dependency-directory>
  .venv/bin/python deployment/build_package.py --dependencies <new-dependency-directory> --output <new-package.zip>

Without --download, only cached, matching wheels are accepted. The target must
not exist. Extraction excludes test/cache directories and preserves runtime
libraries, headers, metadata and licenses. All 16 wheels are SHA-256 locked.
ZIP timestamps/permissions are normalized; two clean builds in the tested toolchain
produced identical bytes. Compression-toolchain differences can change ZIP bytes,
so always record the new artifact's actual hash rather than assuming it equals a
historical deployed hash. The clean-built ZIP was size/static checked and its
106 native libraries byte-matched the deployed package; that fresh ZIP was not
separately executed in Lambda. The deployed release itself was scheduled-run tested.

Private dashboard updates
--------------------------
The dashboard is a saved local/private snapshot. It does not secretly connect to
AWS, expose credentials or update a hosted website on a timer. After a new completed
run, retrieve its private Gold dashboard.json, verify its manifest hash, then use
Load private snapshot in dashboard/dist/index.html served on loopback. Retain the
previous snapshot before replacing dashboard/dist/data/dashboard.json. Source data
is excluded from Git.

  .venv/bin/python -m http.server 8765 --bind 127.0.0.1 --directory dashboard/dist

For a hash-verified standalone export of a known completed run (within approved
AWS read/cost authorization):

  .venv/bin/python deployment/export_dashboard.py --run-id <completed-run-id> --output <new-private-file.html> --approved

Omit --approved for an offline plan. Existing exports are never overwritten.

Inspect the retrieval timestamp separately from observation month. Check units,
source attribution, common-baseline chart and monthly-return availability. CSV
exports follow the category filter and contain units/run lineage; they are not
procurement recommendations. The executive summary is equal-weighted across
available monthly returns, not spend-weighted. Do not interpret it as an enterprise
cost index or a forecast.

Changes, releases and rollback
-------------------------------
Review infrastructure changes through CloudFormation. deployment/deploy.py defaults
to an offline plan, guards the Free Plan before preparation/execution, creates a
reviewable change set and preserves an existing schedule state unless an explicit
--schedule-state is supplied. New stacks default to DISABLED. Never pass secret
values in CLI arguments. The key is read from the local private environment or
.env into memory, then stored as a Standard SecureString. Differing existing
secrets are preserved rather than overwritten.

For a failed release, inspect stack events and use the prior immutable artifact
key in a reviewed UPDATE change set. Preserve the active cadence/heartbeat unless
pausing is explicitly intended. A source code rollback should not silently revert
the scheduling/monitoring configuration. Verify the function's CodeSha256 against
the intended artifact after completion. Perform an approved bounded acceptance
run and compare output; a successful stack update alone is insufficient.

At-least-once delivery and retention
-----------------------------------
Scheduler/Lambda can duplicate events. A new run ID represents a new snapshot;
there is no event-level deduplication table. Queries must specify one snapshot_id,
so duplicated full snapshots are not accidentally counted together. Immutable
objects prevent differing overwrites within a snapshot. This is deliberately
simple and adequate at this project's scale; exactly-once semantics are not claimed.
Automatic function-error retries are zero; transient failures alert an operator
instead of spawning repeated full histories. Reassess if business recovery SLAs
change. All snapshots are retained; no automatic deletion policy was added.

Maintenance references
-----------------------
https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html
https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/alarm-evaluation.html
https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/alarms-and-missing-data.html
https://docs.aws.amazon.com/lambda/latest/dg/invocation-async-error-handling.html
https://docs.aws.amazon.com/lambda/latest/dg/python-package.html

Technical interview learning guide
=====================================

Use this with ENGINEERING_HANDBOOK.rst, MAINTENANCE.rst, SQL source and the
architecture diagram. Explain what is actually implemented and tested. Do not
invent business savings, active users, SLAs, exactly-once guarantees or enterprise
scale. The measurable result is an inexpensive private, scheduled pipeline with
reproducible data-quality and analytical evidence.

Your two-minute project explanation
-----------------------------------
"I built a private serverless commodity intelligence pipeline on AWS. It retrieves
ten monthly IMF commodity benchmarks through FRED, preserves the raw responses,
normalizes them into Parquet, and runs 32 quality checks tied to the exact dataset
hash. SQL window functions calculate monthly/yearly changes, rolling averages,
price indices and historical variability. Run-scoped objects are written with
conditional creation and verified hashes; a completion manifest is published last.
Only completed snapshots become Glue partitions. Athena queries one explicit
snapshot, and a private executive dashboard shows comparable indices, units,
momentum and risk. EventBridge runs twice weekly, with a five-day success
heartbeat and tested email failure alerts. I used least-privilege application
roles and encrypted runtime secret retrieval. I validated the actual ARM64 Lambda
runtime and scheduled delivery, rather than relying only on mocks."

Follow with one real challenge: a child interpreter did not inherit Lambda's
application import path. Local virtual-environment tests passed, but the live
pipeline failed to import requests. You corrected PYTHONPATH inheritance, preserved
the failed release, added an isolated regression and verified the full runtime.
That demonstrates diagnosis, evidence and learning rather than a flawless-demo story.

Foundations: Python and data engineering
-----------------------------------------
Understand functions, dictionaries/lists, pathlib, environment variables, context
managers, subprocesses, exceptions, logging, JSON, pandas datatypes and Parquet.
Trace the actual CLI entry points before learning more services.

A context manager closes an HTTP session/body or temporary directory even when
ordinary exceptions occur. A finally block restores environment state after the
handler. A hard timeout/process termination can bypass cleanup, so it is not a
universal durability guarantee. sys.executable ensures stages use the intended
interpreter; PYTHONPATH separately determines where that interpreter finds the
bundled modules. These are different concerns.

The pipeline stops after failed stages. A nonzero subprocess exit becomes a CLI
failure locally and a structured RuntimeError in Lambda. Logging exception types
rather than API request URLs avoids exposing FRED keys in query strings. HTTP
retries handle selected transient statuses with backoff; retries are bounded,
not proof that the source can never be unavailable. Worst-case network delays can
still hit the Lambda timeout.

Exercises:
1. Draw the source/configuration paths versus writable WORK_DIR paths on Mac and
   Lambda. Explain why /var/task is read-only and /tmp is per-environment scratch.
2. Run the synthetic fixture suite without .env or AWS credentials. Follow one
   raw observation into Silver and Gold and locate its run_id.
3. Introduce a missing price, duplicate month and mixed run_id in a temporary
   fixture. Predict which stage/check should fail before running the tests.
4. Change a copied validated Parquet byte. Explain why the fingerprint gate blocks
   publication even if the old validation CSV still contains only PASS statuses.
5. Explain why a real data change creates a new immutable snapshot rather than
   mutating an old successful run.

AWS concepts you must be able to explain
-----------------------------------------
Lambda runs code on demand with configured memory, timeout and a managed runtime.
ARM64 describes instruction architecture, not Python syntax. Native numpy/Arrow
wheels must match both Python ABI and Linux architecture. A Mac virtual
environment cannot simply be copied into a Linux Lambda ZIP.

S3 stores objects addressed by bucket and key. A slash is part of a key, not an
actual filesystem directory. Prefixes organize layers/runs and scope permissions.
Parquet is columnar and compressed, reducing data scanned for analytical queries.
S3 objects are private through public-access blocks and IAM, not because their
names are difficult to guess.

IAM has two different questions: who may assume a role (trust policy), and what
an assumed role may do (permissions policy). The scheduler role trusts the
Scheduler service for the account/schedule group and can invoke only this Lambda.
The pipeline execution role permits only necessary layer-prefix writes/reads,
log writes, secret retrieval, catalog partition operations and SNS failure
publication. The deployment identity has provisioning capabilities; do not
confuse that with the restricted application runtime role.

Parameter Store SecureString encrypts the FRED key. The Lambda environment stores
the parameter NAME. SDK role credentials are temporary and automatically supplied.
The handler decrypts into memory for the child process and restores its environment.
No frontend or GitHub workflow receives cloud keys. Encryption at rest, TLS,
credential scope and public-access controls solve different risks.

Glue is a metadata catalog here, not an ETL engine. You did not run crawlers or
Spark jobs. Tables define schema and partitions point to already validated S3
locations. Athena executes SQL over those files; it does not ingest data into a
traditional always-on database server. The workgroup enforces encryption and a
100 MiB per-query scan cutoff. That cutoff does not cap aggregate monthly spending.

CloudFormation declares desired infrastructure. A change set shows proposed
add/modify/delete actions before execution. Dynamic references can make dependent
resources appear modified even if their resolved ARN stays the same. You inspected
those details rather than approving a broad diff blindly. Stack rollback does not
automatically remove secrets/artifacts created outside the stack or Retain resources.

SQL, statistics and business meaning
-------------------------------------
PARTITION BY series_id prevents a previous copper observation from being used as
the lag for oil. ORDER BY observation_date defines the temporal order. LAG(price,12)
is a year only when months are continuous, which the validation checks establish.
ROWS 11 PRECEDING plus the current row gives twelve observations; it does not
mean twelve preceding observations plus the current one.

MoM = 100 * (price / previous_month - 1).
YoY = 100 * (price / price_12_months_earlier - 1).
An index rebases to 100. The stored Gold index uses the start of full history;
the chart uses the first common visible month. A twelve-month moving average
requires twelve prices. Twelve monthly returns require thirteen prices. Early
undefined indicators stay null; they are not replaced by zero.

Volatility is sample standard deviation of twelve monthly percent returns,
ddof=1. It is measured in percentage points and is not annualized. Do not call it
Value at Risk, a forecast interval or a model of future direction. The SQL
moment-based formula is independently checked against pandas rolling.std.
Floating-point tolerance is appropriate; exact byte equality of separately
serialized numerical files is a different question.

Raw oil, gas and copper prices have different units. Their mean has no sensible
procurement interpretation. Indexed changes and percentage returns are comparable.
The dashboard's equal-weighted mean return is a cross-market summary, not the
company's spend-weighted exposure. To build a procurement cost index you would
need actual quantities/spend weights, contract currencies, hedges and timing.
Those inputs are not present, so you did not fabricate that business metric.

Analytical exercises:
1. Recalculate one latest commodity's MoM and YoY using raw prices.
2. Verify the first chart point is 100 for every selected series, even if histories
   have different starting dates. Explain why a shared baseline matters.
3. Rank latest commodities by yearly momentum within category using DENSE_RANK.
   Explain how ROW_NUMBER, RANK and DENSE_RANK differ for ties.
4. Explain why querying all snapshot partitions would multiply the same monthly
   history. Add WHERE snapshot_id = '<validated-run-id>' to every comparison.
5. Explain why a current retrieval can still have an October observation month
   in December. Retrieval freshness and source observation freshness differ.
6. Discuss why positive-price validation is appropriate for these configured
   monthly benchmarks but not a universal rule for every futures contract.
7. Explain historical revisions: preserved retrieval snapshots do not retroactively
   reconstruct all ALFRED vintages or establish historical point-in-time truth.

Reliability, correctness and failure semantics
----------------------------------------------
A pre-upload existence check is racy. IfNoneMatch='*' on PutObject provides atomic
create-if-absent behavior. Hash comparison skips identical content and prevents
app-level differing overwrites. This is not S3 Object Lock/WORM protection against
an account administrator. The application role has no delete rights, but the
privileged owner still controls the bucket.

The manifest is the publication boundary: data files may exist after a partial
run, but the application does not announce COMPLETE until verification succeeds.
Glue registration follows the manifest. Two table registrations are not a single
transaction; an interrupted registration can need repair. You preserve evidence
and do not equate any S3 folder with a successful published run.

Scheduler and Lambda are at-least-once systems. There is no event-deduplication
state store. Different run IDs isolate duplicate full snapshots. Selecting one
snapshot prevents duplicate analytical counting; that is not exactly-once execution.
At this small data size, avoiding a deduplication database keeps cost and operations
simple. For a financial transaction system, those trade-offs would be different.

A scheduler delivery success means Lambda accepted the request, not that the
pipeline passed. The scheduler SQS DLQ captures delivery failures. Lambda's
asynchronous failure destination captures application/runtime failures. CloudWatch
error/throttle/drop/destination metrics and a success heartbeat cover different
failure modes. A heartbeat absent for five days exceeds the normal four-day gap.
A five-day outage was not deliberately caused; configuration/model checks and live
success/failure routes are distinct evidence.

The real scheduled test reused the existing schedule with a temporary one-time
trigger, captured substituted scheduled time/execution ID in logs, reconciled the
result, then restored the production expression through CloudFormation. No extra
schedule resource was left running. Execution minute precision means a target
scheduled for 08:00 may be invoked at any second in that minute.

Cost and scale trade-offs
--------------------------
At this workload, monitoring dominates compute cost. Seven standard alarms and
one custom metric have a gross baseline around one US dollar/month; ten brief
Lambda runs and small Parquet queries add little. Credits reduce qualifying bills
but do not make architecture costs irrelevant. The Free Plan and credits expire,
and a budget alert is not a hard spending stop. State estimates as estimates,
with region, workload, taxes and shared-allowance assumptions.

This pipeline rereads and stores full history because it is only 4,180 rows at
handover. At millions/billions of rows, incremental ingestion, partitioning by
observation period, careful late revisions and transactional table formats could
be justified. Full snapshots are simple and auditable at the current scale.
Direct schemas are simpler than crawlers when the schema is known. SQLite SQL
avoids adding a large query-engine dependency to a nearly full Lambda ZIP. A
container image could solve future ZIP growth but adds ECR/build lifecycle work.

Security, reproducibility and release questions
-----------------------------------------------
Why hash-lock wheels as well as pin versions? A version identifies a release;
a file hash identifies the exact architecture-specific artifact. Both prevent
accidental substitution. The extraction recipe strips test/cache directories,
not shared libraries or license notices. Normalized ZIP metadata makes repeated
builds deterministic in the tested toolchain. Do not promise identical ZIP hashes
across arbitrary compressors without checking.

Why are synthetic fixtures essential? They allow a clean checkout and public
source review without publishing restricted market data, an API key or a private
AWS profile. A clean-source test is distinct from a clean dependency install and
an actual managed-runtime test. Explain exactly which was performed.

Why no public dashboard? Source accessibility through an API does not establish
third-party redistribution rights. Private local HTML also avoids frontend cloud
credentials and hosting costs. It is a saved snapshot, not an automatically
updated public portal. Describe that product boundary honestly.

Why manually dispatched CI? It avoids unapproved hosted workflow execution or
unexpected runner charges before the owner chooses a repository/audience. Actions
are pinned to reviewed immutable commits, contents permission is read-only and
checkout credential persistence is disabled. Hosted CI is prepared, not claimed
as executed. Public repository publication still requires separate approval.

Twenty interview questions and the core of a strong answer
-----------------------------------------------------------
1. What problem does this solve? Reproducible, private commodity intelligence,
   with units, lineage, data-quality evidence and inexpensive automated retrieval.
2. Why these services? On-demand compute, cheap object storage, explicit metadata,
   serverless queries and simple native scheduling/alerts fit a tiny monthly dataset.
3. What did you personally implement? Trace actual source modules, tests,
   infrastructure, dashboard and the runtime/scheduling evidence.
4. What was the hardest bug? Explain parent sys.path versus child PYTHONPATH,
   how the live failure exposed it, and the regression that prevents recurrence.
5. How did you protect secrets? Runtime role credentials, exact secret ARN,
   encrypted SSM value, no key in code/CLI/frontend, and no URL logging.
6. How did you prove data correctness? 32 checks, fingerprints, raw replay,
   independent Gold math, S3 read-back hashes and Athena result comparison.
7. Is the pipeline idempotent? Object creation within a run is immutable/replay-safe;
   event-level exactly-once execution is not implemented. Explain the distinction.
8. Why publish the manifest last? It marks a verified complete snapshot; partial
   data files must not be treated as complete just because they exist.
9. What happens if Glue fails? Published data can be complete while catalog
   registration is partial; alert, inspect and repair the completed run's metadata.
10. Why partition by snapshot? To isolate immutable complete histories and prevent
    duplicate analytical counting. Always use an explicit snapshot predicate.
11. How do you reduce Athena costs? Parquet, column selection, partition predicate,
    small results and an enforced workgroup scan cutoff; no dedicated capacity.
12. What does volatility mean? Sample historical monthly-return variability,
    in percentage points, with a complete twelve-return window; not a forecast.
13. Why this schedule? Monthly data with unscheduled revisions; two runs/week
    bounds discovery lag to three/four days without daily polling.
14. Why a five-day heartbeat? It tolerates the four-day normal gap and warns when
    successful publication is stale. Explain hourly multi-day evaluation timing.
15. How did you test scheduling? Real Scheduler invocation/context, successful
    publication, data reconciliation and restored production cadence.
16. What are the main failure paths? API retries/timeouts, validation rejection,
    import/runtime errors, S3 preconditions, catalog errors and async delivery issues.
17. How would you scale? Incremental/late-revision design, table/file sizing,
    workload isolation and stronger state coordination only when justified.
18. What would you improve next? Measured retention/lifecycle policy, approved
    private hosting if useful, further fault injection and exact rebuilt-ZIP runtime
    testing; do not present these as already implemented.
19. What did you get wrong? Discuss the documented duplicate Athena SELECT from
    report recovery and the cost/evidence ledger. Show how atomic ID persistence
    and conditional recovery prevent duplicate query submissions.
20. How would you shut it down safely? Disable scheduling and heartbeat actions,
    preserve evidence, delete approved stack resources, then separately review
    retained logs/secrets/artifacts/data. Never empty an existing bucket blindly.

A ten-session study plan
-------------------------
1. Run synthetic tests; explain repository structure and Python environment.
2. Trace ingestion/retries/JSON; practice secret-safe error logging.
3. Trace transformation and all 32 quality checks; break temporary fixtures.
4. Derive every Gold formula and verify it with pandas by hand on a small series.
5. Study IAM trust versus permissions and diagram the runtime secret path.
6. Study S3 keys, hashes, conditional writes and manifest publication.
7. Run approved/read-only catalog inspection and SQL previews; explain partitions.
8. Explain Scheduler acceptance versus Lambda completion and each alarm's purpose.
9. Reproduce the source/archive/dependency build checks without private market data.
10. Present the architecture in two minutes, then answer the questions above and
    demonstrate the dashboard with its units, dates, lineage and limits.

Suggested honest resume wording
--------------------------------
"Built and live-tested a private AWS commodity analytics platform using Python,
Lambda ARM64, S3, Glue, Athena, EventBridge and CloudWatch; implemented 32 quality
checks, SQL-based indicators, immutable snapshot publication, scoped IAM and
verified failure alerts across ten monthly benchmark series."

Use the actual measured timings and costs from the private completion report if
asked. Do not claim thousands of users, production uptime, quantified company
savings or a public launch that did not occur.

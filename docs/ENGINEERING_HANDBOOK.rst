Engineering handbook and interview study guide
==============================================

Project: Cloud-Based Commodity Market Intelligence Platform
Current milestone: real scheduled acceptance passed; twice-weekly production cadence enabled.

Architecture and data flow
---------------------------
FRED API -> Bronze JSON -> Silver Parquet -> validation report -> SQL Gold
-> immutable private S3 publication -> completed manifest -> Glue partitions
-> Athena SQL -> private dashboard snapshot.

The medallion layers have different responsibilities. Bronze preserves the
source response for reproducibility. Silver normalizes dates, prices, metadata
and lineage into a typed table. Gold calculates business-facing indicators.
Reports record evidence that a specific dataset passed validation, rather than
merely asserting that an unrelated run succeeded.

Data is monthly IMF commodity benchmark data served through FRED. It is neither
real-time exchange data nor a tradable quotation. Historical values can be
revised. A daily refresh can pick up revisions or new releases, but does not
turn monthly observations into daily prices.

The platform intentionally has one Python pipeline. The local CLI defaults to
the established Bronze/Silver/validation stages and optionally S3 publication.
ENABLE_GOLD=true adds a Gold stage; ENABLE_CATALOG=true adds catalog registration
at the end of publication. The Lambda template enables both. Existing local
commands retain their established behavior. --local-only suppresses S3 and Glue,
but still contacts FRED. The regression suite uses recorded or synthetic HTTP
responses and never calls FRED or AWS.

Filesystem and invocation model
--------------------------------
BASE_DIR is the source/configuration root. WORK_DIR is generated-data storage.
Each stage resolves PIPELINE_WORK_DIR at process startup. Lambda's source mount
is read-only; only /tmp is writable. The handler creates a unique temporary
directory and passes its path to child stages through the environment.
Subprocesses use the current Python executable, preserving the runtime and
installed dependencies. A failed subprocess stops subsequent stages.

The handler restores FRED_API_KEY and PIPELINE_WORK_DIR after the invocation
and removes its scratch directory on success and ordinary Python exceptions.
A hard Lambda timeout or process termination cannot guarantee finally-block
cleanup; /tmp may survive warm execution-environment reuse. Timeout monitoring
and a retained-data cleanup policy should be reviewed if timeouts occur.

UTC run IDs contain microseconds: YYYYMMDDTHHMMSSffffffZ. They provide lineage
and collision resistance, not event-level exactly-once delivery. Scheduler and
Lambda asynchronous systems can duplicate events. Every snapshot is separate,
and analyst queries select one snapshot partition to prevent double counting.
Automatic function-error retries are disabled initially to bound troubleshooting
cost. The invocation rate is one per day; reserved concurrency is not set because
the account has a low concurrent-execution quota. Account-level throttles remain
possible and are monitored.

Storage integrity and publication
----------------------------------
Silver files and validation reports are tied together using SHA-256. All 32
checks must pass, with the expected check count, distinct check names, matching
run IDs and dataset fingerprint. The uploader also checks raw-file completeness
and dataset lineage. Gold verifies that same validation gate before calculating
anything; its manifest stores the Silver hash and hashes of its own outputs.
The uploader verifies those hashes again before publication.

Objects are run-scoped. The uploader computes the local hash, checks the remote
hash, skips identical objects, and refuses differing overwrites. New PutObject
calls include IfNoneMatch='*', which is an atomic creation precondition. A
pre-upload existence check alone would have a race; the precondition closes it.
A competing writer causing PreconditionFailed is treated as failure rather
than silently accepting unverified bytes. Each uploaded object is read back
and hashed. This costs requests but provides strong small-project reconciliation.

With prefix-scoped ListBucket access, a missing GetObject may return access
denied instead of missing-key information. The uploader first lists the exact
key with Prefix and MaxKeys=1, then reads only an exact match. It does not treat
arbitrary access-denied errors as missing objects. The manifest is published
last, only after data objects have passed verification. A partial upload can
leave objects, but it cannot create a COMPLETE manifest prematurely.

Glue partitions are registered only after complete publication. Gold JSON and
Parquet are separated in S3: gold/run_id=<id>/parquet/ holds only Parquet, while
dashboard.json and gold_manifest.json sit one directory above. This prevents
Athena from attempting to parse JSON as Parquet. Glue registration of two tables
is not a multi-table transaction: a failure can leave one partition registered.
The pipeline then fails without emitting success, and the operator should repair
that run's catalog registration after inspecting its completed manifest. Repeated
partition registration accepts an already-existing partition only if its location
matches. No crawler is required for these known schemas.

Parquet and SQL concepts
------------------------
Parquet is column-oriented, so Athena can avoid reading columns a query does not
need. Snappy compression reduces storage and scanned data. The updated writers
use Parquet format version 1.0 with explicit microsecond timestamp coercion,
avoiding implicit nanosecond timestamp output while preserving ingestion lineage.
Actual Athena timestamp interoperability must still pass a live query; local
Parquet readability is not sufficient proof.

The Glue partition key is named snapshot_id. The Parquet data already contains
a run_id field, so giving the partition a different name avoids conflicting
physical and virtual column definitions. Explicitly selecting snapshot_id also
avoids accidentally aggregating every historical full snapshot. The application
chooses a completed run; the catalog does not discover arbitrary unfinished
folders. Snapshot histories are retained rather than overwritten.

sql/market_intelligence.sql executes in SQLite locally, using window functions.
PARTITION BY series_id isolates each commodity; ORDER BY observation_date orders
its monthly history. LAG accesses previous observations. A frame of ROWS 11
PRECEDING plus the current row defines 12 observations. Continuous-month checks
ensure a 12-row lag actually represents 12 months rather than 12 sparse points.
The Athena SELECT templates query the resulting Gold dataset with engine v3.
Local SQLite validation is not represented as an Athena execution test.

Indicator definitions
----------------------
* Month-over-month: 100 * (current price / prior month's price - 1).
* Year-over-year: 100 * (current price / price 12 months earlier - 1).
* Historical index: 100 * current price / first price for that commodity.
* 12-month average: mean price over the current and preceding 11 months; null
  until all 12 observations exist.
* 12-month volatility: sample standard deviation (ddof=1) of 12 monthly percent
  returns. The result is percentage points, not a percentage of the current price
  and not annualized. It is null until 12 monthly returns exist.

The SQL volatility calculation uses E[r^2] - E[r]^2 and the 12/11 sample-size
correction. Tiny negative floating-point variance is clamped to zero. An
independent pandas rolling.std(ddof=1) calculation validates this implementation.
No average of raw copper, gas and oil prices is shown: their units differ.
The dashboard instead rebases each visible series to 100 at its first displayed
month. That visible-range index differs deliberately from the Gold full-history
index. Changing lookback recalculates the chart's comparison baseline.

Security boundaries
--------------------
Local developer authentication uses commodity-dev or AWS_PROFILE. Lambda ignores
that profile and uses automatically rotated execution-role credentials from the
AWS SDK credential chain. No AWS access key is embedded in source or frontend.

The Lambda environment contains the SSM parameter name, not the FRED key. The
handler retrieves it with GetParameter(WithDecryption=True), requires SecureString,
sets it only for child-process execution, and restores the previous environment.
The deploy helper reads .env into memory and never prints the value or passes it
through command arguments. Existing differing secrets are preserved and trigger
an explicit stop. API request exception logging reports types rather than URLs,
because query-string URLs contain the FRED key.

The pipeline role allows GetObject/PutObject only under the four project-layer
prefixes, prefix-limited ListBucket, one GetParameter, selected Glue reads and
partition creation on two tables, writes to its own log group, and Publish to
its own failure topic. It has no delete rights, IAM rights, Athena query rights,
artifact writes, or bucket-policy modification rights. The scheduler role can
invoke only this function and send failed deliveries to its own DLQ. Its trust
policy is scoped to this account and scheduler group to prevent confused-deputy
access. An analyst policy permits scoped Athena queries and read-only datasets,
with results written only under athena-results/. It is not attached to any
existing identity automatically.

AWS-managed SSM KMS encryption avoids a new monthly customer-key charge. Access
to parameters is controlled through the exact SSM ARN. If a dedicated customer
key becomes a requirement, its policy, kms:Decrypt permissions and costs need a
separate reviewed change. The current bucket is already encrypted and private.
Neither source publication nor data redistribution is authorized by a working
API key. See DATA_RIGHTS.rst before sharing any real dataset or screenshot.

Operations and observability
-----------------------------
The handler's healthcheck action imports the packaged native dependencies and
SQLite without fetching secrets or running ingestion. It establishes imports,
not end-to-end correctness. After an actual full successful publication and
catalog registration, the handler prints CloudWatch Embedded Metric Format JSON
for PipelineSuccess with a bounded FunctionName dimension. It does not create
an unbounded custom metric per run ID. The record becomes a billable custom
metric subject to account allowances, while normal logs use the 14-day group.

CloudWatch native Lambda metrics monitor errors, throttling, duration, async
events dropped and destination failures. The slow alarm threshold is 540 seconds,
leaving warning headroom below the 600-second timeout. A scheduler SQS DLQ
captures delivery failures; it is distinct from Lambda's asynchronous runtime
failure destination. An accepted Lambda invocation can fail later, so monitoring
only Scheduler delivery success would miss application errors.

The success heartbeat alarm uses two daily periods of missing success. It is
intended to detect an absent pipeline over roughly two days, not precise minute-
level freshness. Its actions are disabled while scheduling is disabled. Native
alarms use non-breaching missing data. SNS email must be confirmed by the owner,
and an actual alert must be delivered before monitoring is marked complete.
Observation age in the dashboard measures the source month, not invocation health;
monthly source lag should not be mistaken for a failed daily refresh.

Dashboard and privacy
----------------------
The dashboard is buildless HTML/CSS/JavaScript, with category filters, lookback,
commodity focus, ranking, indexed chart, units, MoM/YoY/rolling statistics,
lineage and CSV export. It uses local SVG rendering and no external scripts,
fonts or analytics. DOM text is assigned with textContent, not HTML interpolation
from data. Imported JSON has size, type, lineage and duplicate-observation checks.
CSV strings beginning with spreadsheet formula characters, including leading
whitespace, are neutralized. Seven Node assertions cover JSON validation and CSV
safety; the browser download contents remain unverified.

The maintained dashboard source has no market data. Local data/dashboard.json
is ignored by Git. A self-contained private HTML deliverable can embed that data
for the owner, but must not be published without a rights review. A private page
is not the same as access-controlled public hosting; this local build has no
public server or login endpoint. The preview server binds to 127.0.0.1 and is
stopped after testing. Browser checks verified the actual category, range, focus
and ranking interactions and inspected the responsive layout. A CSV export
button was exercised, but the download contents were not independently captured.

Testing strategy and honest completion
---------------------------------------
Run from the project root:

  .venv/bin/python -m unittest discover -s tests -v
  node --check dashboard/dist/app.js
  node tests/dashboard.test.js
  .venv/bin/python deployment/deploy.py

Tests block socket connections in the Python process and mock HTTP/S3. Child
processes run the actual transformation, validation and Gold scripts with local
files and no network implementation. Recorded data tests check existing pipeline
regressions; synthetic data tests make a clean GitHub checkout reproducible
without redistributing market data. Corruption tests show that mutated Silver or
Gold bytes cannot be published. Invalid prices stop transformation. Replay tests
check that identical S3 objects are skipped, differing bytes cannot overwrite,
and registration occurs only after the complete manifest exists.

The package's native ELF headers all target Linux AArch64. This proves target
metadata only; it does not prove every shared-library dependency is present or
that optimized packages import. macOS tests use Python 3.11. Docker is not
installed here. deployment/test_linux_package.sh records the exact read-only,
network-disabled ARM64 Lambda-image import test for when Docker is available.
The manually dispatched GitHub workflow has Linux Python 3.12 tests and a
public-repository ARM64 import job; it has not been pushed or run. Neither
substitutes for testing the exact deployment ZIP in the actual Lambda runtime.

AWS CloudFormation validate_template succeeded as a read-only check. That validates
template structure and declared capabilities, not the creation permissions,
service quotas for every resource, account-plan support for every service, IAM
policy correctness at runtime or data query results. See ACCEPTANCE_CHECKLIST.rst.

Commands and errors encountered during Step 50 preparation
-----------------------------------------------------------
1. pwd, directory listings, README/config reads, aws --version and profile listing
   established local access and existing state. No credentials were printed.
2. Initial AWS read calls returned LoginRefreshRequired. The owner ran
   aws login --profile commodity-dev. Read-only checks then authenticated.
3. A preliminary AWS CLI skeleton call lacked a region and returned NoRegion.
   Subsequent SDK sessions explicitly used ap-southeast-2. No resource changed.
4. Existing project access was outside the generated chat directory. Explicit
   filesystem permission allowed editing the project while preserving backups.
5. Local dashboard replay initially selected a legacy standalone Parquet file
   as though it were a run directory, causing NotADirectoryError. The scratch
   script was fixed to select directories only; production files were unchanged.
6. The in-app browser's DOM selector did not find the native form control. Native
   accessibility controls were used, and the resulting 3-commodity Energy view,
   focused Brent chart and alphabetical ranking were verified visibly.
7. Scoped S3 access exposed a potential missing-object ambiguity. The uploader
   now lists the exact key before reading; regression tests cover that path.
8. A source-only export excludes credentials, private data, optimized dependencies,
   backups and historical prototype scripts. The exporter scans against local
   dotenv secret values in memory and refuses to produce a contaminated archive.

Major decisions and alternatives
---------------------------------
A ZIP reuses the existing prepared ARM64 dependencies and fits under 250 MiB.
A container image would ease size pressure but add image/build tooling and ECR
lifecycle concerns. Keep the ZIP now; revisit if dependencies outgrow its roughly
6.7 MiB headroom. An S3 staged upload is required because compressed size exceeds
the 50 MiB direct-upload limit. The earlier artifact and its hash are retained.

CloudFormation provides a reviewable desired state and rollback behavior without
a Terraform state service. JSON avoids another local YAML dependency. Template
generation is offline; validation is read-only; change-set creation and execution
are gated. Secure parameter creation is a documented separate operation because
CloudFormation's SSM resource does not support SecureString creation.

Direct Glue schemas avoid crawling a tiny, known dataset. SQLite handles SQL
Gold transformations without adding a 20+ MiB query-engine dependency to an
already large Lambda ZIP. Athena supplies cloud analytical SQL over those outputs.
A static private dashboard avoids both always-on hosting cost and exposing cloud
credentials to a browser. Automated hosted-dashboard refresh is not implemented;
a future private hosting design needs its own authorization and access review.

Interview practice
-------------------
Explain the problem first: reproducible monthly commodity analysis with cheap,
private, automated ingestion and queryable history. Then trace one record from
FRED JSON through typed Parquet, the fingerprint gate, SQL indicators and an
immutable completion manifest into a catalog partition and dashboard.

Be prepared to explain why SHA-256 binds reports to exact bytes, why a conditional
write is stronger than checking object existence, why partitions prevent snapshot
double counting, and why unit-aware comparisons matter. Distinguish IAM identity
policy from a role trust policy. Explain temporary role credentials, encrypted
secret retrieval, and why no key belongs in frontend code. State what each alarm
can and cannot detect. Describe the difference between an import test, unit test,
mock integration test, runtime test and live acceptance test.

Do not claim exactly-once delivery, real-time prices, public redistribution rights,
a hard spending cap, working email alerts, or cloud deployment until the relevant
acceptance evidence exists. Honest limits are part of sound engineering.

Final preparation notes
-----------------------
The AWS SDK later needed to refresh the authenticated session and could not
write its normal ~/.aws/login/cache temporary token file under the initial
filesystem sandbox. Narrow write permission was granted for that existing cache
directory; the subsequent read-only validation succeeded. No token was printed,
backed up, placed in a deliverable or used to modify cloud resources.

The first clean-source verification command selected a working directory before
it had been created, causing a process-start error. Creating/extracting the
scratch checkout from its parent fixed that setup issue. The exported maintained
source then passed all 12 Python tests using synthetic observations, plus seven
Node assertions. This verifies that tests do not depend on private market data
or the original project path. GitHub itself has not run these jobs.

The final review ZIP passed archive integrity, exact source/configuration matching,
a scan against local dotenv secret values, and AArch64 ELF checks for all 106
native libraries. Those are static/package checks, not Amazon Linux execution.
The self-contained private HTML deliverable embeds only the owner's local Gold
snapshot, CSS and JavaScript; it contains no API key and makes no data requests.


Live runtime learning and acceptance update
-------------------------------------------
The platform was deployed privately on 4 December 2026 under owner approval.
The actual runtime exposed a critical difference from local virtual environments:
Lambda's Python import path modifications in the handler process are not inherited
by new Python interpreters. The runner now explicitly sets PYTHONPATH to include
the application root for child stages while preserving existing entries. A new
regression creates a nested script and a dependency in a separate root, then
proves the child can import it. The handler converts pipeline SystemExit to
RuntimeError so asynchronous failure reporting remains structured. Local CLI
failure behavior stays unchanged.

The final artifact completed all five stages on actual Python 3.12 ARM64. All
32 quality checks passed; 16 encrypted S3 objects reconciled; Bronze replay and
all Gold mathematics matched; Glue partitions and Athena results passed. The
owner confirmed an actual intentional-failure SNS email. An initial runtime
failure and a duplicate Athena query during local report recovery are recorded
transparently in the private deployment report. Thirteen Python tests and seven
Node assertions pass. Scheduling remains disabled; its delivery path and the
two-day heartbeat have not yet been exercised. Provisioning, successful manual
execution, delivered alerts and automated scheduling remain separate milestones.


Final scheduling, product and source handover
--------------------------------------------
After separate owner approval, the existing schedule was validated with a temporary
one-time trigger. Lambda logged the substituted scheduled time and execution ID,
completed all five stages and published a fully reconciled snapshot. The existing
resource was restored through CloudFormation to Monday/Thursday 08:00 Perth.
No additional schedule was created. Its historical physical name still says
commodity-daily-perth; the expression/description are authoritative.

The heartbeat now requires five daily periods without successful publication,
exceeding the four-day normal gap. Multi-day CloudWatch alarms evaluate hourly
and can retain their prior displayed state until that natural evaluation.
No alarm state is manually reset to claim a pass. The final observation is
recorded in the private completion report; a deliberate five-day outage is not
claimed as tested. An independent month-long calendar model checks that normal
cadence does not satisfy the configured missing-success condition.

Dashboard review added a clearly separate retrieval timestamp, equal-weighted
breadth/return context, common-baseline chart construction, continuous-history
import checks and responsive SVG dimensions. Desktop and 390-pixel mobile views
were visually reviewed. Eight Node tests cover analytical helpers, safe imports,
CSV safety and the actual filtered export handler's contents. The standalone
exporter verifies cloud manifest/hash/lineage and escapes embedded JSON. A saved
file remains a private snapshot rather than a hosted auto-refresh product.

The source handover adds a 16-wheel SHA-256 lock and an extraction recipe preserving
shared libraries/licenses while removing tests/caches. Two clean builds in the
tested toolchain matched byte-for-byte. The fresh ZIP is size checked and all
106 native libraries match the deployed release; that fresh ZIP is not separately
executed in Lambda. The actual deployed final ZIP passed scheduled execution.
GitHub workflows are manual, read-only and pinned to reviewed action commits;
no GitHub repository or workflow has been published/run. See MAINTENANCE.rst,
AWS_CLEANUP.rst, GITHUB_PREPARATION.rst and INTERVIEW_LEARNING_GUIDE.rst.

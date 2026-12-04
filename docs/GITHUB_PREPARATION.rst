GitHub source preparation and publication gate
===============================================

The final source archive is a local, sanitized handover. No remote repository,
push, release or workflow run is authorized by preparing it. The owner must
approve the GitHub destination and publication separately. A code license remains
the owner's choice; no license is imposed automatically.

Included: maintained Python stages/handler, SQL, CloudFormation generator/template,
synthetic fixtures, tests, dashboard source without real data, wheel hash lock,
build/deploy/query helpers, architecture source and generic operational/study
material. Exact account billing evidence, inventory with account-specific IDs,
email addresses, real datasets, .env, actual AWS config, login/cache files,
backups, dependency trees and release ZIPs are excluded.

The exporter uses an allowlist and scans against local dotenv secret values in
memory. User-specific bucket defaults are sanitized. A source SHA-256 manifest
and archive checksum should accompany the handover; compare them after transfer.
A secret scan is not a mathematical proof that no possible secret exists, so also
review staged files and any future Git history. The clean extraction test proves
no private source/data path is required; it reuses a known dependency environment.
The fully rebuilt dependency tree is separately hash-locked and size checked.

CI is workflow_dispatch only, with read-only contents permissions, no AWS
credentials or deployment steps, immutable reviewed GitHub action commit pins,
and checkout credential persistence disabled. Standard Linux Python 3.12 tests
use synthetic fixtures. The public-repository ARM64 import job is conditional;
private-runner access/billing and account minutes must be reviewed before running.
CI has not been run on GitHub. Do not imply a passing hosted CI badge until it has.

After the owner approves a destination: extract to a fresh directory, inspect the
source manifest, copy only the example AWS config if needed for tests, run the
synthetic regression and dashboard tests, choose a license if desired, initialize
Git locally and review the staged file list. Use an existing authorized GitHub
connection or owner-authenticated tooling. Never embed personal access tokens in
remote URLs. Push only the approved source audience; keep private project evidence
outside that checkout. Recheck third-party data rights before including any real
screenshot, CSV, JSON, Parquet or data-bearing dashboard HTML.

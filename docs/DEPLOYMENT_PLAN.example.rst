Deployment planning template for source-only checkouts
======================================================

Before provisioning, independently verify the owner's account plan, remaining
credits, expiry, service availability, permissions and current regional rates.
Never assume the presence of a profile or an AWS Free Tier banner means free use.
Keep private billing evidence outside public Git history.

The maintained JSON template proposes Python 3.12 ARM64 Lambda, scoped IAM,
Standard SecureString retrieval, private S3 data, disabled-by-default scheduling,
Glue tables without crawlers, an Athena workgroup with a 100 MiB per-query scan
cutoff, seven monitoring alarms and SNS email notifications. Costs depend on
region, workload, shared allowances, taxes and data retention. The example
Sydney workload was approximately USD 1–3 gross/month in December 2026; reprice
before use. Budget alerts are not hard caps.

Obtain explicit owner approval before storing secrets in AWS, uploading code,
creating change sets or resources, running billed queries or invocations,
enabling scheduling, subscribing email recipients or publishing anything.
The deployment helper defaults to an offline plan; its --approved flag requires
real prior approval and is not an approval mechanism itself.

Read ENGINEERING_HANDBOOK.rst and ACCEPTANCE_CHECKLIST.rst. Validate exact-package
imports in the ARM64 Lambda runtime, then validate the entire published snapshot,
Glue schemas/partitions, Athena query output and real failure notification
delivery. Request scheduling approval only after acceptance passes. Never publish
real data or screenshots before resolving the third-party redistribution rights.

AWS cleanup instructions — no cleanup executed
==============================================

These are maintenance instructions, not authorization to delete resources.
Cleanup is destructive and requires a separate owner decision. Export/verify any
history you want to retain first. The existing bucket contains pre-project and
historical objects; never empty or delete the entire bucket as a shortcut.

Pause first
------------
Use a reviewed CloudFormation parameter update to set ScheduleState=DISABLED.
Preserve every other parameter with UsePreviousValue. The template then disables
the recurring schedule and missing-success alarm actions together. Verify the
actual schedule state and check whether any Lambda invocation is still running.
Disabling a schedule stops future invocation requests; it does not cancel an
already running invocation or automatically erase an asynchronous queued event.
Do not immediately delete destinations needed by in-flight failure records.

Preserve evidence
------------------
Save the current template, parameters excluding secret values, resource inventory,
artifact hashes, required logs, validated manifests and dataset copies. Store
these privately. Confirm no other workload depends on the project Glue database,
Athena workgroup, alert topic or IAM managed policy. If the analyst policy was
later attached manually, identify approved detachments before stack deletion.

Delete stack-managed resources only when approved
--------------------------------------------------
Reference command (DO NOT RUN as a routine maintenance check):

  aws cloudformation delete-stack --stack-name commodity-intelligence-platform --region ap-southeast-2 --profile commodity-dev

Wait for delete completion and inspect any DELETE_FAILED resources. CloudFormation
normally removes the function, two roles, unattached analyst policy, scheduler and
group, SNS resources, encrypted scheduler DLQ, Glue tables/database, Athena
workgroup and seven alarms. Glue partitions are metadata and do not delete S3
objects. The current Athena workgroup has RecursiveDeleteOption=false; later added
named queries/prepared statements may require separate reviewed removal if stack
deletion fails. Do not switch recursive deletion on without reviewing what it removes.

The log group has DeletionPolicy=Retain. The data bucket and secret are outside
the stack. Therefore stack deletion is intentionally NOT complete storage/secret
cleanup. Old CloudFormation change-set metadata can remain in account history;
it is not a running compute service.

Retained/outside-stack cleanup
------------------------------
1. Log group /aws/lambda/commodity-intelligence-pipeline: archive required evidence,
   then delete separately only if approved. Retention is 14 days while the group
   remains. Standard custom metric history cannot be manually deleted; it ages
   out under CloudWatch retention after publishing stops.
2. SSM parameter /commodity-intelligence/fred-api-key: delete only after confirming
   no remaining application uses it. This removes the cloud copy, not the FRED
   account's key. Rotate/revoke the original key through its owner-controlled
   process if required; never paste its value into a cleanup command or report.
3. Immutable artifacts: list artifacts/ and match hashes against the inventory.
   There are three project release ZIPs at handover. Remove only specifically
   approved keys; retain the active/prior version if rollback is still needed.
4. Athena results: inspect the project athena-results/ prefix and retention needs.
   Results are private data too. Delete only reviewed query-result keys.
5. Bronze/Silver/Gold/reports: preserve validated snapshots by default. Delete
   only approved run IDs after confirming backup/restoration requirements.
   If bucket versioning is enabled in the future, ordinary deletion may create
   delete markers while noncurrent versions still incur storage charges.
6. Existing account budget: preserve Commodity-Zero-Spend-Budget. It predates this
   deployment and can still warn about other account costs. Do not delete it as
   part of this stack's cleanup.

Post-cleanup verification
--------------------------
Check that the stack is deleted, schedules no longer invoke, the Lambda is absent,
alarms and project IAM attachments are gone, no orphaned SQS/SNS resources remain,
and only intentionally retained S3/log/secret objects remain. Review billing after
its reporting delay; deleting resources does not reverse past usage charges.
Remain on the Free Plan; no cleanup step requires an account upgrade. Retained
storage can still incur charges after compute is removed. Record exact resource
keys deleted and the owner's approval; never claim zero future account cost from
stack deletion alone.

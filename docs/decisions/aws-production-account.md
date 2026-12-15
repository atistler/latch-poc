# D022: Dedicated Latch production AWS account

Status: **Accepted** on 2026-12-10. Plan a dedicated AWS account for Latch
production. Account provisioning, resource deployment and validation remain
outstanding.

## Scope and boundaries

Place Latch production AWS resources in this account: the private recording
bucket, the separate shared PostgreSQL/OpenBao backup bucket, OpenBao's KMS
seal key, applicable storage-encryption keys, and workload federation providers
and IAM roles under [D021](aws-workload-identity.md). If AWS is selected to host
public OIDC metadata, place that production hosting here as well; hosting
technology remains undecided. Keep lab and development resources out of this
production account.

The account does not replace workload isolation. Retain separate roles and
credentials by purpose and regional recording writer, CMS-account-scoped recording
authorization, and the dedicated OpenBao backup prefix with mutual permission
isolation from PostgreSQL. Recording and backup buckets remain private and
separate. Only OIDC discovery metadata and public signing keys may be published
under D021's exception; no application or Kubernetes API becomes public.

## Accepted AWS region

On **2026-12-10**, select **us-west-2** as the production AWS region for the
recording bucket, shared PostgreSQL/OpenBao backup bucket, OpenBao KMS seal key
and applicable storage-encryption keys. Use us-west-2 regional STS endpoints for
workload federation; exact endpoint allowlists remain to be implemented and
validated. IAM account-level roles/providers do not become regional resources.
If AWS hosts OIDC metadata, use this region for its regional hosting resources;
the hosting service and any global components remain undecided.

This selects resource placement, not a broader contractual data-residency policy.

## Accepted AWS-region outage dependency

Accepted on **2026-12-10**: **us-west-2 outages are an availability dependency**
for this baseline. No second AWS region, cross-region replication, alternate
regional KMS seal or automatic AWS-region failover is required initially. Revisit
this decision if availability or recovery requirements change.

DFW recovery targets assume the required AWS services, retained keys and data
are usable. They do not guarantee recovery during a simultaneous us-west-2
outage. No bounded recovery time is promised for an AWS-region outage itself;
service restoration depends on AWS dependency recovery and subsequent Latch
reconciliation/validation. Region selection and this dependency do not waive
backup retention or authorize data loss as normal operation.

During disruption, continue PostgreSQL/OpenBao operations and alert when only
backup uploads fall behind, accepting possible breaches of their backup RPOs.
This does not override synchronous replication, safe promotion or Raft quorum.
OpenBao restart/unseal may be blocked by unavailable KMS or authentication;
already-running behavior must be tested. Mandatory recording remains required:
do not admit or continue sessions without recording under
[D010](mandatory-recording.md). S3 upload loss alone is not proof that recording
has stopped; validate protected buffering, capacity, outage behavior and recovery
under the recording design. Do not promise uninterrupted existing sessions.

Test service-specific S3, KMS and STS failures, expired credentials, backlog
recovery and cold restart. Alert on the dependency outage and degraded backup
exposure. Exact thresholds, ownership and operational runbooks remain open.

## Administration and recovery follow-up

Integrate account ownership, organizational guardrails, privileged access,
audit, billing and incident response with corporate operations. The exact
administrative federation mechanism, root-account custody, emergency access,
responsibilities and approval procedures remain to be defined. Selecting this
account does not resolve the deferred operator-access network decision.

Recovery must retain authorized access to this account, backup data and required
KMS keys without the original DFW cluster or OpenBao instance. Define independent
recovery authentication under D021 and test it against the accepted recovery
targets. A dedicated account provides an administrative boundary, not a second
recovery copy or an independent AWS-region failure domain.

Define any further data-residency constraints and implement/test the accepted
AWS-region outage dependency before considering cross-region mechanisms.
Account ID/name, AWS organization placement, policies, resource configuration,
cost allocation and operational owners remain open.

[D024](storage-encryption-keys.md) selects separate customer-managed keys for
OpenBao seal, recording-bucket SSE-KMS and shared backup-bucket SSE-KMS.

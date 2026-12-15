# PostgreSQL backups and recovery

Status: **Storage isolation, retention and recovery targets accepted on
2026-12-10**, together with continuing writes and alerting when S3 archiving
falls behind. These are design requirements, not measured guarantees. Backup
tooling, implementation and recovery testing remain outstanding; operating
procedures explicitly marked as recommendations are not yet selected.

## Accepted storage boundary

Use **AWS S3 in a separate private bucket with separate credentials from session
recordings** for database backups. The bucket belongs to the dedicated Latch
production AWS account under [D022](../decisions/aws-production-account.md). This covers the shared DFW CloudNativePG
PostgreSQL deployment: Latch's authoritative database and all regional Warpgate
databases under [D015](../decisions/gateway-state-postgresql.md).

Use customer-managed SSE-KMS with the dedicated shared backup-bucket key under
[D024](../decisions/storage-encryption-keys.md), separate from the recording and
OpenBao seal keys, and verified HTTPS in transit. PostgreSQL/OpenBao/LDAP prefix
isolation remains IAM-based, not separate-key isolation. OpenBao snapshot restore
also requires its seal key. Scope backup identities
to their backup operations; recording upload, playback and export identities
must not access database backups, and backup identities must not access
recordings. Ordinary actors and regional gateways receive no backup credentials.
Separate routine backup operations from recovery and bucket administration.
[D021](../decisions/aws-workload-identity.md) selects Kubernetes OIDC federation
to AWS STS for temporary workload credentials. Exact IAM permissions, workload
authentication wiring, detailed key policies/custody, AWS
bucket configuration and backup tooling remain to be selected. D022 places the
backup bucket in **us-west-2**; its outages are an accepted dependency under
D022, without initial cross-region recovery. The restore targets below assume
required AWS services, retained keys and backup objects are usable; simultaneous
AWS-region disruption can prevent meeting them. Continue writes and alert during
backup lag under the accepted policy, with potentially larger actual data loss.

The same private backup bucket also holds OpenBao Raft snapshots under a
**dedicated OpenBao prefix with separate credentials**, accepted in
[D020](../decisions/openbao-ha-recovery.md). Enforce mutual object and listing
isolation through IAM/bucket policies; PostgreSQL backup identities must not
access that prefix and OpenBao backup identities must not access PostgreSQL
objects. Bucket administration remains shared. Scope lifecycle/retention rules
per service so snapshot expiration cannot break PostgreSQL recovery chains.
This does not merge their backup formats, recovery procedures or objectives.

[D027](../decisions/ldap-backup-recovery.md) also accepts this bucket and its
existing backup key for LDAP, with a dedicated LDAP prefix and separate
credentials. Enforce mutual object/listing isolation among all three services
and service-scoped retention. LDAP uses five-minute full backups, 35-day
retention and a 15-minute backup RPO, with safe restore within one hour in usable
DFW or inclusion in the 24-hour site target. Continue LDAP operations and alert
during backup lag, accepting possible RPO breaches. These are separate from
PostgreSQL PITR; reconcile all service recovery points before restoring access.

Approved DFW backup workloads need controlled HTTPS egress to approved S3
endpoints, plus only the identity/key endpoints their configuration requires.
Recovery credentials and decryption keys must remain usable without DFW. Define
and test equivalent connectivity from the selected recovery location.

Physical backups cover the PostgreSQL deployment, not independently restorable
physical copies of each application database. Treat backup access as privileged
access to Latch and every region's gateway state. Database encryption keys,
Kubernetes secrets, OpenBao/signing state, LDAP and deployment definitions need
separate coordinated protection; PostgreSQL backups alone do not recover Latch.
OpenBao's separate three-member Raft and AWS KMS unseal design is accepted in
[D020](../decisions/openbao-ha-recovery.md); its shared bucket, dedicated prefix
and separate credentials are accepted, together with five-minute snapshots,
35-day retention, a 15-minute snapshot RPO and safe restore within one hour with
DFW otherwise usable. Continue OpenBao operations and alert during backup lag,
accepting possible RPO breaches. Its snapshot-based targets are separate from
the PostgreSQL PITR targets below and remain to be implemented and validated.

## Accepted retention and recovery objectives

Retain **35 days of continuous point-in-time recovery**, with daily physical base
backups and continuous WAL archiving. Retain the base backup preceding the
recovery window and every required WAL segment, even where older than 35 days.
Use backup-aware retention; a blanket S3 age-based deletion rule can break a
recoverable chain. Longer archival copies and Object Lock policy remain open.
The preference for indefinite session-recording retention does not imply
indefinite database-backup retention or replace long-term audit retention.

RPO is the maximum targeted loss of recent database changes. RTO is the targeted
time from service interruption to safely restored service, including detection,
operator response, restore, reconciliation and validation as applicable.

| Scenario | Accepted RPO target | Accepted RTO target | Conditions and scope |
| --- | --- | --- | --- |
| Covered single PostgreSQL node failure | Zero acknowledged commits | Within 5 minutes | Surviving durable copies and a validated safe-promotion mechanism are available. The accepted write-pause policy takes priority over this time target. |
| Loss of database copies requiring S3 restore, DFW otherwise usable | At most 5 minutes | Within 1 hour | Usable backups, retained logs, keys, infrastructure and operators are available. Measure download, WAL replay and safe application recovery. |
| Complete DFW management-site loss | At most 5 minutes for PostgreSQL state | Within 24 hours for safe control-plane recovery | Requires a prepared alternate location, capacity, private connectivity to regions, identity, DNS, keys and coordinated service backups. Those prerequisites and the detailed recovery mechanism remain to be selected and validated. |

These accepted targets require implementation and measured recovery tests;
S3 or CloudNativePG alone does not establish them. The control-plane recovery
time includes its required dependencies. Data-loss objectives for other state,
audit and recordings remain separate under
[D007](../decisions/management-site-recovery.md).

## Accepted archive-lag policy

**Continue database writes and alert when S3 WAL archiving falls behind.** Do not
pause writes solely to enforce the five-minute backup RPO. This applies to the
shared PostgreSQL deployment, including Latch and regional Warpgate databases.

The five-minute backup RPO depends on successful remote WAL archiving, including
low-traffic periods. An S3 or egress outage can increase potential loss beyond
five minutes while local synchronous writes remain healthy. This degraded
backup exposure is accepted; the five-minute restore RPO is therefore a target,
not a hard bound during archive disruption. Restore from the latest usable
remote recovery point and report the actual data-loss window.

Monitor archive lag, failed uploads, base-backup age, local WAL disk headroom and
recoverability. Alert before the recovery objective is exceeded, escalate
breaches and keep the degraded backup status visible until the archive catches
up. Exact thresholds, routing, on-call ownership and capacity protections remain
to be defined. Archive-lag tolerance does not override the accepted pause when
local synchronous replication or safe promotion cannot be established, nor
prevent storage exhaustion or another database fault from stopping writes.
For logical corruption, select a known-good recovery point; a five-minute RPO
cannot promise that all later legitimate changes survive rollback.

## Recovery safety and operational cost

Restoring old database state can restore grants or gateway admissions that were
subsequently revoked. Before reopening admissions, invalidate or independently
revalidate restored active grants, remove stale gateway permissions and reconcile
temporary accounts, network forwarding and cleanup. A restored record is not
proof of current authorization. Include the time this takes in recovery tests.

The initial recommendation remains backup-based recovery rather than operating
a warm standby site; the detailed site-recovery mechanism is not yet selected.
This would avoid another live control-plane deployment but still requires
recovery infrastructure planning, retained key access and rehearsed runbooks.
Stricter site RTOs, cross-site zero-loss commits or independently recoverable
regional databases would add significant operational complexity and need a
separate decision.

Recommend monthly automated restore tests in isolation and quarterly operator-led
recovery exercises. Select supported backup tooling and validate retention,
credential isolation, archive interruption and pruning/immutability behavior.
No automated restore test may publish stale admissions to production gateways.

References: [CloudNativePG backup and retention](https://cloudnative-pg.io/docs/1.28/backup/),
[WAL archiving](https://cloudnative-pg.io/docs/1.28/wal_archiving/) and
[S3 Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html).

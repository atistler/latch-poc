# D020: Latch-operated OpenBao HA, storage and unsealing

Status: **Accepted** on 2026-12-10. Latch operates its own OpenBao deployment:
three nodes in DFW, integrated Raft storage and AWS KMS auto-unseal. The AWS
dependency for unsealing and recovery is accepted. This is a production design
decision; deployment, failure behavior and recovery remain unimplemented or
unvalidated.

## Decision and scope

Run one OpenBao cluster on the DFW Kubernetes cluster within the **Control
network**. Use three voting members on separate worker nodes, with a separate
durable encrypted block volume per member. Spread nodes and storage across
available rack, power and storage failure domains. Separate volume claims alone
do not establish independent storage. The storage product and capacity remain
open. This provides node HA within DFW, not availability across datacenters.

Use **integrated Raft storage** and native leader election. Two of the three
voters form a quorum; the cluster tolerates one unavailable member. Do not force
a minority to act as a writable cluster. Planned maintenance of one member
leaves no margin for a second failure. OpenBao's production guidance recommends
five members for two-failure tolerance; three is the accepted baseline for
Latch's single-node-failure scope and smaller deployment footprint.

OpenBao keeps its own replicated state and does not use the shared PostgreSQL
deployment or an additional Consul cluster. Its data and recovery procedures are
separate from [D015](gateway-state-postgresql.md). PostgreSQL backup retention,
PITR and data-loss targets do not automatically apply to OpenBao.

Expose a private, verified-TLS service endpoint to only authorized Latch services
and regional gateway signing backends. Limit each workload to the required
signing, lease or secret paths. Ordinary actors and targets receive no direct
OpenBao access. Administrative access remains a separate deferred decision;
accepting this topology does not open an operator network path. Preserve
[D002](certificate-authority-scope.md), [D005](certificate-rotation.md) and
[D006](warpgate-least-privilege.md); this does not select CA scope. [D023](openbao-credential-delivery.md)
selects gateway credential custody and delivery. [D024](storage-encryption-keys.md)
separates the seal key from recording and backup SSE-KMS keys; snapshot restoration
requires both the backup key and retained seal key.

## Accepted AWS KMS dependency

Use **AWS KMS auto-unseal** with a dedicated customer-managed seal key and
narrowly scoped AWS credentials. KMS protects the key used to unlock OpenBao's
encrypted state; it does not replace the SSH signing service or change target
SSH authentication. OpenBao members must have access to the same seal key.

Allow controlled verified HTTPS egress to the approved KMS endpoint and only
required AWS identity endpoints. Use the dedicated Latch production AWS account
under [D022](aws-production-account.md), with the seal key in **us-west-2**.
Select key policy,
credential delivery and rotation. [D021](aws-workload-identity.md) selects
Kubernetes OIDC federation to AWS STS for short-lived workload credentials; test
the selected KMS plugin's acquisition and refresh behavior. Bootstrap and
recovery authentication must work without this OpenBao deployment being
available; do not store its only usable AWS credentials inside itself.

AWS/KMS reachability and authorization are accepted dependencies for unsealing
and recovery. A restarted or restored member may remain sealed if they fail.
Test the selected release's behavior for already-unsealed members during KMS
outages as well; do not assume either continued service or immediate shutdown.
Retain key access for the lifetime of recoverable snapshots, restrict key
disablement/deletion and define ownership and alerting. Permanently losing the
required KMS key can make encrypted backups unrecoverable.

Recovery shares authorize recovery operations but **cannot substitute for the
KMS key**. The three-of-five custody model below is accepted; named custodians,
storage implementation and recovery identity remain to be selected. Select a
supported OpenBao release and the
matching AWS KMS plugin; reviewed 2.7.x documentation distributes that seal as
an external plugin. Pin and retain the required artifacts for recovery when
external artifact repositories are unavailable.

## Accepted recovery-share custody

Accepted on **2026-12-10**: generate **five recovery shares**, requiring **three
shares** to authorize recovery-key operations. Assign one share to each of five
designated custodians. Store shares independently of Latch, this OpenBao cluster
and the DFW Kubernetes cluster, with access restricted to the assigned custodian.
Do not aggregate shares in a shared credential accessible to a single operator.

Distribute custodians and share access so complete DFW loss still leaves at least
three available. Define a documented, audited recovery ceremony and a procedure
for replacing custodians and rotating/reissuing shares when required. Do not
place share values in audit logs, tickets, documentation or session recordings.
Routine AWS KMS auto-unseal does not require assembling these shares; they do not
replace the KMS seal key or independently recover encrypted snapshots.

Select the named custodians, approved independent storage mechanism, identity
recovery, availability arrangements and execution procedure. Exercise the
threshold and DFW-loss scenario in recovery testing; the accepted model is a
design requirement, not an implemented or validated custody arrangement. This
does not select or open the deferred operator-access network path.

## Accepted snapshot storage boundary

On 2026-12-10, select the **same private AWS S3 backup bucket as PostgreSQL**,
with a **dedicated OpenBao prefix and separate credentials**. The bucket remains
separate from session recordings. Enforce prefix isolation through IAM and bucket
policies, including scoped listing: OpenBao backup identities must not access
PostgreSQL objects, and PostgreSQL backup identities must not access OpenBao
objects. A prefix name alone is not an access boundary. Bucket administration
remains a shared trust boundary.

Encrypt snapshots at rest and use verified HTTPS in transit. Give the scheduled
snapshot workload only the OpenBao snapshot-read capability and required S3
upload operations, not arbitrary secret reads, restore, deletion or bucket
administration. Separate recovery and retention permissions from routine uploads.
Recovery identities, seal-key access and backup decryption must remain usable
without the original DFW Kubernetes cluster or this OpenBao instance. Select the
exact prefix, authentication, encryption/key policy and retention permissions.

Keep OpenBao retention rules scoped to its prefix. Do not apply an OpenBao
age-based lifecycle rule to PostgreSQL objects: PostgreSQL needs backup-aware
retention of base backups and their WAL chains. Other service-state destinations
remain undecided.

## Accepted snapshot and recovery policy

The following snapshot, retention and recovery targets and the backup-lag policy
were **accepted on 2026-12-10**. They are design requirements, not measured
guarantees; implementation and recovery testing remain outstanding.

| Item / scenario | Accepted target | Scope and conditions |
| --- | --- | --- |
| Scheduled Raft snapshots | Every 5 minutes, uploaded directly from an approved DFW backup workload to the OpenBao S3 prefix | Use a Kubernetes CronJob with overlap prevention, bounded retries and failure alerts; validate completion time and load. Take additional snapshots before upgrades and major administrative/key changes, following the selected release's backup guidance. |
| Retention | 35 days of successful snapshots, including pre-change snapshots | Start with one uniform retention rule to avoid custom hourly/daily pruning. Retain required seal keys, configuration and compatible plugins for at least the recoverable snapshot lifetime. Longer archival retention and Object Lock remain open. |
| Covered single OpenBao node failure | Zero acknowledged Raft writes lost; service recovery within 5 minutes | A healthy surviving quorum, client failover and required dependencies remain available. Use Raft HA rather than restoring an old snapshot; validate this target under leader and follower failures. |
| All usable OpenBao copies lost, DFW otherwise usable | At most 15 minutes of OpenBao state loss; safe service recovery within 1 hour | Measure age of the latest usable snapshot successfully stored in S3 from its capture time, not upload time. Includes download, KMS access, restore, reconciliation and validation. |
| Complete DFW site loss | At most 15 minutes of OpenBao state loss; include OpenBao in the already accepted 24-hour safe control-plane recovery target | Requires prepared recovery infrastructure, independent backup/KMS authentication, configuration, plugins and connectivity. This does not establish an OpenBao-only site RTO or replace PostgreSQL's separate five-minute RPO target. |

The 15-minute snapshot RPO leaves headroom for capture, upload and a retried job;
it is not a guarantee from a five-minute cron schedule. Alert on failed jobs and
remote recovery-point age before the target is exceeded. **Continue normal OpenBao operations and alert during backup/S3 disruption**,
accepting that the 15-minute target can then be exceeded. This accepted policy
does not override Raft quorum or other safety checks. Keep degraded backup
status visible until a usable remote snapshot restores the recovery objective;
report the actual loss window during recovery.

Snapshots recover the state captured at that time, not arbitrary points between
snapshots. For logical corruption or compromise, select a known-good recovery
point; legitimate later changes may also be lost. A 35-day window does not
guarantee recovery from a compromise discovered after that window.

Operationally, use one scheduled backup workflow rather than a second live
OpenBao site. Uniform retention is simple but stores up to roughly 10,080
five-minute snapshots over 35 days, plus pre-change copies; measure snapshot
size, capture I/O, storage and upload cost before finalizing. Recommend monthly
isolated restore tests and quarterly operator-led recovery exercises. Test that
restore and pruning identities cannot cross the PostgreSQL/OpenBao boundary.

## Backup and recovery follow-up

- Implement the accepted shared backup bucket, dedicated OpenBao prefix and
  separate credentials, together with the accepted schedule, retention, numeric
  targets and backup-lag policy above. Select and validate backup/restore tooling,
  alert thresholds, escalation and on-call ownership.
- Include OpenBao and its required identity/key dependencies in the accepted
  24-hour safe control-plane recovery target after DFW loss in
  [D007](management-site-recovery.md). Validate the accepted OpenBao-specific
  node/restore targets and 15-minute snapshot RPO separately from PostgreSQL's
  five-minute RPO.
- Back up deployment configuration and required plugins; preserve independent
  access to KMS, recovery shares, TLS trust and bootstrap authentication. A Raft
  snapshot alone is not a complete recovery plan.
- Reconcile restored credential leases, signing policies and downstream
  permissions before reopening access. Restored state may predate revocations
  or credential/key changes; preserve mandatory recording and grant validation.

## Detailed design and validation

Select the deployment/chart version, persistent storage, private endpoint,
health checks, resource reservations, disruption controls and one-at-a-time
maintenance procedure. Define TLS certificate bootstrap/renewal without a
circular dependency on a sealed OpenBao instance. Add audit, sealed-state,
quorum, storage, KMS and backup-health monitoring; observability tooling remains
open in [D017](observability-platform.md).

Validate leader loss, follower loss, partitions, safe rolling maintenance,
node/volume replacement, KMS and credential outages, cold startup and isolated
restore. Measure client recovery and prevent access bypass when signing or
credential operations are unavailable. Do not infer that existing SSH/RDP
sessions terminate when OpenBao is unavailable; their behavior needs testing.

References: [Raft quorum and production sizing](https://openbao.org/docs/internals/integrated-storage/),
[seal and recovery limitations](https://openbao.org/docs/concepts/seal/),
[AWS KMS seal](https://openbao.org/docs/configuration/seal/awskms/) and
[storage and backup workflows](https://openbao.org/docs/concepts/storage/).

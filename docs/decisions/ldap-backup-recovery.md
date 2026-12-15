# D027: LDAP backups and safe recovery

Status: **Accepted** on 2026-12-13. Backup, retention, recovery targets and
continued operations with alerts during backup lag are accepted. Implementation,
backup tooling and measured recovery validation remain outstanding.

## Accepted backup and storage policy

| Area | Baseline |
| --- | --- |
| Frequency | Full backups every 5 minutes, plus before upgrades, schema changes and significant configuration changes. Prevent overlapping jobs and use bounded retries. |
| Retention | 35 days of successful backups, including pre-change copies, with one uniform service-scoped retention policy initially. |
| Destination | Existing private production AWS S3 backup bucket in us-west-2, with a dedicated LDAP prefix and separate scoped credentials. Preserve PostgreSQL/OpenBao/LDAP object and listing isolation. |
| Encryption and identity | Verified HTTPS and the existing shared backup-bucket SSE-KMS key under D024; Kubernetes OIDC federation under D021. No additional KMS key is selected. Separate backup upload, recovery, retention and bucket administration permissions. |
| Initial approach | Full backups rather than adding LDAP point-in-time recovery. Start with a scheduled Kubernetes job and a supported OpenLDAP backup method; exact tooling remains to be selected and tested. |
| Exercises | Quarterly restore exercises, including reconciliation and safe reopening of AAA access. |

Back up directory data and protect the configuration, schemas, ACLs, replication
settings and compatible software/deployment definitions needed to restore it.
Retain access to required credentials and keys independently of the failed DFW
cluster and OpenBao instance. Do not put plaintext secrets into source control.
Treat backups as privileged material that can contain password hashes and bind
credentials; no ordinary actor, recording or regional gateway identity receives
backup access.

A five-minute schedule is not a recoverability guarantee. Select an eligible,
current backup source using the D025 health policy, record its replication state
and capture time, and include source staleness in the effective recovery-point
age. Do not count a fresh upload from an isolated old replica as a current backup.
Define fallback source selection without accepting divergent writable histories.

## Accepted recovery targets

RPO is the targeted maximum state loss; RTO measures interruption through safe
service restoration, including detection, response, reconciliation and validation.

| Scenario | RPO target | RTO target and conditions |
| --- | --- | --- |
| One LDAP node fails | No zero-loss guarantee: replication is asynchronous | Continued service through an eligible surviving node; endpoint failover within 5 minutes. Freshness and safe eligibility take precedence over availability. Rebuild the failed peer rather than restoring old state into the live pair. |
| All usable LDAP copies lost, DFW otherwise usable | At most 15 minutes of directory state | Safe service recovery within 1 hour, including restore, reconciliation and validation. Measure the latest usable remotely stored backup from its effective capture point, not upload time. |
| Complete DFW site loss | At most 15 minutes of directory state | Include LDAP within the existing 24-hour safe control-plane recovery target, not an additional 24-hour period. Requires prepared recovery capacity, independent AWS/key access, configuration and private connectivity. |

These are targets to validate, not measured guarantees. Backup size, capture and
upload duration, replica lag and recovery work must fit the budgets. Required AWS
services and keys must be available; D022 accepts us-west-2 as a dependency.
Logical corruption or compromise may require an older known-good backup and a
larger state-loss window. Retention is not an audit-history guarantee.

## Accepted backup-lag behavior

**Continue LDAP operations and alert if backups fall behind.** Do not pause
otherwise safe operations solely to enforce the 15-minute backup RPO. Backup
failures, S3/identity/key outages or source lag may exceed that target. Report the
actual exposure and keep degraded backup status visible until usable remote
backups recover the objective. Alert before the target is exceeded and escalate
breaches; exact thresholds and on-call ownership remain open.

This tolerance does not override D025 stale-node exclusion, expiry enforcement,
fail-closed authentication/authorization or safe account-lifecycle operations.
Never weaken encryption or expose an uncertain replica to obtain availability.

## Safe restoration and account reconciliation

1. Isolate the restored directory from production AAA and live replication.
2. Recover one authoritative directory from a tested backup and compatible
   configuration. Coordinate PostgreSQL, OpenBao and LDAP recovery points;
   they are not an atomic cross-service snapshot.
3. Treat restored accounts and memberships as untrusted until independently
   validated against recovered Latch grants and OpenBao leases. Remove expired,
   revoked and uncertain accounts and privileges. A restored grant or lease
   alone is not proof it was never revoked after that recovery point. If current
   validity cannot be established, deny access and require fresh provisioning.
4. Rebuild the second peer from the reconciled directory, validate replication,
   endpoint eligibility and independent expiry enforcement, then reopen AAA.
   Do not independently restore two divergent copies or reconnect an old peer
   before validation. Include this work in the service recovery target.

The goal is safe authorization, not preservation of every temporary account.
This policy does not introduce a guaranteed session-termination deadline.

## Complexity and validation

One full-backup schedule and retention rule avoids adding a point-in-time replay
system. Five-minute full backups still require measuring storage, load and job
duration; 35 days represents roughly 10,080 scheduled copies plus pre-change
backups. Safe account reconciliation remains significant implementation work
already required by D025.

For LMDB, OpenLDAP documents live copies with `mdb_copy`. Live `slapcat` exports
may capture incomplete multi-operation application workflows. Validate data and
configuration recovery together, including any auxiliary databases used by the
chosen replication design; do not assume a live filesystem copy is consistent.
See [OpenLDAP maintenance guidance](https://www.openldap.org/doc/admin26/maintenance.html)
and [replication guidance](https://www.openldap.org/doc/admin26/replication.html).

Test node loss, stale backup sources, upload interruption, retention pruning,
cross-prefix denial, independent AWS/key recovery, configuration/schema restore,
divergent peers and mismatched service recovery points. Demonstrate that revoked
or expired accounts do not regain access and that safe restoration meets the
one-hour/24-hour objectives before claiming production readiness.

Related: [D025](device-aaa-ha.md), [D007](management-site-recovery.md),
[D024](storage-encryption-keys.md), [production architecture](../production/README.md).

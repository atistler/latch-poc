# D007: DFW management-site failure and recovery

Status: **Recovery targets accepted; recovery design open**. The control plane
is centralized in DFW under [D014](centralized-control-plane.md). On 2026-12-10,
the accepted DFW site-loss targets became **safe control-plane recovery within
24 hours** and **at most five minutes of PostgreSQL data loss**. Continue writes
and alert when S3 archiving falls behind, accepting that the data-loss target can
be exceeded during archive disruption. PostgreSQL backups use a separate private
S3 bucket and credentials, with 35 days of point-in-time recovery under D015.
See the [accepted retention and recovery targets](../production/database-recovery.md#accepted-retention-and-recovery-objectives).
The recovery site, mechanism and readiness plan, other state-loss objectives and
measured recovery validation remain outstanding.

[D020](openbao-ha-recovery.md) accepts Latch-operated OpenBao with three DFW Raft
members and AWS KMS auto-unseal. Site recovery must restore this service and its
key/identity dependencies within the 24-hour control-plane target. Retain access
to the required KMS key outside DFW; recovery shares do not replace that key.
The accepted three-of-five recovery-share model must leave at least three
custodians and their independently stored shares available after DFW loss.
Named custodians, storage and the audited recovery procedure remain to be
implemented and tested.
Its snapshots use the shared private backup bucket with a dedicated OpenBao
prefix and separate credentials. D020 accepts snapshots every five minutes,
35-day retention and at most 15 minutes of OpenBao state loss after site loss,
within the accepted 24-hour safe control-plane recovery target. Continue
OpenBao operations and alert if backups fall behind, accepting that its RPO can
be exceeded. Implementation and measured validation remain outstanding.
[D027](ldap-backup-recovery.md) accepts five-minute LDAP full backups, 35-day
retention and a 15-minute LDAP state-loss target within the same 24-hour safe
control-plane recovery target. Use the shared backup bucket/key with dedicated
LDAP prefix and credentials. Continue LDAP operations and alert during backup
lag, accepting possible RPO breaches. Restore in isolation and deny uncertain
accounts until reconciled; rebuild the second peer from validated state.

PostgreSQL, OpenBao and LDAP recovery points must be reconciled before restoring
admissions.

[D021](aws-workload-identity.md) selects Kubernetes OIDC federation to AWS STS.
Recovery must have AWS authentication independent of the lost DFW cluster and
OpenBao instance; the recovery issuer or operator federation mechanism remains
open. Public OIDC metadata availability alone does not recreate a lost issuer's
private signing identity or authorize a replacement cluster.

[D022](aws-production-account.md) selects a dedicated Latch production AWS
account. Its recovery authentication and administrative access must remain
usable independently of DFW/OpenBao. D022 selects **us-west-2** for regional
AWS resources and accepts outages of that region as a dependency, without
initial cross-region recovery. DFW recovery targets assume required AWS services
and keys are usable; they do not promise recovery during simultaneous us-west-2
disruption. Preserve mandatory recording and accepted backup-lag policies.
Dependency recovery and safe reconciliation remain prerequisites to reopening
access.

## Decision to make

**Entire DFW management-site failure:** decide how and where to recover the
central control plane within the accepted targets, and define data-loss
objectives for state outside PostgreSQL. Include API/policy, grant and revocation state, identity,
signing, secrets, deployment configuration and connectivity to every region.

Node HA within DFW does not cover total DFW loss. Regional gateway groups provide
regional node HA; they do not replace the centralized control plane. Their
shared state and Latch's logically separate authoritative database use one DFW HA
PostgreSQL deployment under [D015](gateway-state-postgresql.md), with separate
databases and credentials. They share the physical backup/recovery boundary;
recovery must reconcile Latch grants/policies with regional gateway state before
restoring admissions. Latch's application migration remains outstanding.
New admissions and reconnects stop when required DFW authorization or database
services are unavailable; this dependency is accepted. No autonomous regional
grant or policy service is selected.

## History and current baseline

The earlier design expanded from single-site node HA and separate DR to
three-site control-plane HA on 2026-12-06. The zero-loss acknowledgement
requirement was recorded in [D012](control-plane-state-durability.md).
On 2026-12-07 the user reset the architecture to a centralized DFW control plane
and regional HA gateway groups to reduce operational complexity.

D014 supersedes that cross-site baseline. The former requirement to pause writes
unless cross-site durability is available is not part of this baseline.
Zero loss of acknowledged changes after complete DFW loss is not established.
The accepted five-minute PostgreSQL site-loss RPO target depends on off-site WAL
archiving and may be exceeded under the accepted continue-writes archive-lag policy.

## Recovery options to evaluate

- **Restore protected backups:** recover DFW or another site from tested backups
  and deployment definitions. This needs less continuously operated infrastructure,
  but recovery time and state loss depend on backup design and restore capacity.
- **Warm recovery deployment:** maintain alternate infrastructure and replicated
  state for faster activation. This adds ongoing replication, upgrades, credentials,
  promotion/fencing and failback operations. It is significant additional complexity
  and has not been selected.

Active control planes across datacenters are a superseded alternative, not the
current HA requirement. An available third datacenter does not require deploying
quorum members there. Measure any future recovery-site interconnect when needed;
the old latency assumption is not a selected replication policy.

## Follow-up work

- Apply the accepted PostgreSQL RPO target to database-backed grants,
  revocations, policies, account leases, gateway state and inventory as applicable.
  Define data-loss objectives for other state, audit, recordings, secrets and
  keys, and recover required control-plane dependencies within the accepted
  24-hour site RTO. The accepted
  five-second recording-tail limit for a gateway/node failure does not establish
  the recording RPO after a regional or DFW datacenter disaster.
- Validate D015: new admissions and reconnects stop when required DFW services
  are unavailable. Establish actual existing-session behavior against the DFW
  PostgreSQL service and credential, identity and recording dependencies.
- Preserve [D013](revocation-enforcement.md): central session closure is best
  effort with retries and no guaranteed termination deadline. Keep incomplete
  enforcement visible and reconcile it after recovery.
- Design encrypted, protected backups, recovery credentials and key custody that
  remain usable after DFW loss. Test restoration of databases and signing/secret
  services; backups alone do not prove a usable recovery path.
- Plan alternate private API ingress and management connectivity to each regional
  gateway group, OpenStack APIs and required target account-lifecycle endpoints.
  Gateway session traffic should remain within its assigned target region.
- Cover identity, DNS, time, device AAA, database and storage dependencies. Verify
  recovery access to private encrypted S3 recordings and their encryption keys.
- Define disaster declaration, writer ownership and fencing, restore order,
  reconciliation and failback. A recovered backup can contain grants subsequently
  revoked; define validation before admissions resume. Never treat stale records
  as proof that permissions remain authorized.
- Test DFW loss, regional isolation, unavailable dependencies, stale backup restore
  and failback. Record measured RTO/RPO and audit/recording recovery separately
  from ordinary node-failure acceptance.

## Outcome

DFW site recovery targets are accepted; location, readiness, procedures and
validation remain open. The selected topology is
[D014](centralized-control-plane.md); coordinate networks with
[D001](network-requirements.md), CA scope and transfer with
[D002](certificate-authority-scope.md), key recovery with
[D005](certificate-rotation.md) and gateway administration with
[D006](warpgate-least-privilege.md).

# D007: Management-site failure and second-site recovery

Status: **Open**. Cross-datacenter control-plane HA and zero loss of acknowledged
grant, revocation and policy changes are required. Topology, replication and
failover mechanisms, RTO and other state RPOs remain open and unvalidated.

## Decision to make

**Entire management-site failure:** maintain or resume Latch service through
cross-datacenter HA, requiring replicated state and alternate connectivity to
every surviving target region. Include API/policy, grant state, identity and
signing services rather than only gateway redundancy.

Choose the recovery model and acceptable recovery time (RTO), and determine
which state must be continuously replicated versus restored from protected
backups. [D012](control-plane-state-durability.md) fixes RPO at zero for
acknowledged grant, revocation and policy changes after any one management-site
failure. Select data-loss objectives for other state classes separately.

## Current baseline

On 2026-12-06, the requirement expanded from node HA within one management
datacenter plus separate site DR to control-plane HA across datacenters. The
earlier single-site availability limit is superseded as a planning assumption.
An independent Warpgate cluster per target datacenter is under consideration;
regional placement alone does not satisfy control-plane HA.

A third independent datacenter was confirmed available on 2026-12-06. Use this
as a design input for durable state and quorum placement; service roles and
replica counts have not been accepted. The current proposal is independent
Kubernetes deployments across three management sites, with regional gateways.

For planning, assume less than 50 ms RTT between each pair of management sites,
interpreting the user's 2026-12-07 latency assumption as round-trip time. Actual
locations and network validation remain open in [D011](datacenter-selection.md).

On 2026-12-07, zero loss of acknowledged grant, revocation and policy changes
was accepted in [D012](control-plane-state-durability.md), including pausing
updates when durable cross-site replication is unavailable.

The deployment and failover model remains open. Cross-site HA does not establish
zero interruption, zero loss of all state, active-active database writes or
service availability on both sides of every network partition. Disaster recovery for
corruption, compromise and failures beyond the HA scope is still required.

See [production planning](../production/README.md) and
[network requirements](network-requirements.md).

## Options to evaluate

- **Restore at a recovery site:** rebuild or start recovery infrastructure and
  restore protected state and configuration. Define achievable RTO/RPO and test
  the restoration dependencies. This remains a DR capability; backup restoration
  alone does not satisfy the cross-site HA requirement.
- **Warm standby:** maintain a recovery deployment with replicated state and
  activate it after declaring a site failure. Define replication lag, promotion
  authority and required standby capacity.
- **Active service across management sites:** evaluate whether continued service justifies
  the added state-coordination, routing and operational requirements. Do not
  assume established SSH/RDP connections migrate between sites.

Evaluate independent Kubernetes clusters per management site rather than
assuming one stretched cluster. Frontend activity, database writer ownership
and signing-service leadership are separate choices.

## Follow-up work

- Define RTO separately for new grants, reconnects, revocation and cleanup.
  Apply D012's accepted RPO zero for acknowledged grant, revocation and policy
  records; select RPOs for other state, including audit events and recordings.
  The accepted five-second recording-tail loss
  limit for a gateway/node failure does not select a site-disaster RPO.
- Inventory grant and revocation state, target/account leases, gateway state,
  inventory, policy, CA/credential custody, recordings, audit data and deployment
  configuration. Define replication, encryption, backup protection and recovery
  ownership for each, including which retired keys or credentials must never
  become active after restoration.
- Design alternate private actor ingress and connectivity from the recovery
  site to every region's Neutron floating IPs, device management IPs and required
  OpenStack APIs. Allocate recovery-site egress identities and approve the
  necessary firewall policies in advance.
- Cover dependencies including identity, DNS, time, databases, credential and
  signing services, recording storage and device AAA. Identify dependencies
  that would otherwise remain available only in the failed site. HA database
  and recording-storage operations are part of the production design; AWS S3
  is the recording-storage baseline with controlled HTTPS egress, encrypted
  recordings and a private bucket. Verify recovery-site
  access to the bucket, credentials and encryption keys independently of the
  failed management site.
- Define failure declaration, promotion, fencing, partition handling and
  failback. Prevent concurrent sites from issuing conflicting grants or account
  lifecycle operations. Restore must not reactivate expired/revoked access;
  specify how stale state is reconciled before admissions resume.
- Use the available third independent datacenter when evaluating quorum members
  or supported arbitration services. Specify placement per state system, durable
  replica requirements, latency and behavior after loss of any site. Do not
  assume two sites provide symmetric majority survival or that a lightweight
  witness is supported by every database or signing service.
- Measure inter-site round-trip latency, jitter, bandwidth and loss. Evaluate
  synchronous database commits, quorum services and signer requests against
  these measurements. Select replication, promotion and degraded operation
  against D012's zero-loss requirement for acknowledged access/policy changes;
  pause updates rather than weakening cross-site durability.
  Track site selection and validation of the provisional RTT assumption in
  [D011](datacenter-selection.md); continue architecture planning in the meantime.
- Exercise total site loss, stale replicas, unavailable dependencies and
  failback. Verify access expiry, revocation, cleanup, regional reachability and
  audit/recording recovery, and record measured RTO/RPO.

## Outcome

Cross-datacenter control-plane HA is required. D012 accepts zero loss of
acknowledged grant, revocation and policy changes after any one management-site
failure; topology, RTO and other state RPOs remain open. Coordinate with
[D001](network-requirements.md), [D002](certificate-authority-scope.md),
[D005](certificate-rotation.md) and [D006](warpgate-least-privilege.md).

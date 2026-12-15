# D014: Centralized DFW control plane and regional HA gateways

Status: **Accepted** on 2026-12-07. Production architecture direction only;
deployment and failure behavior have not been implemented or validated.

## Decision

Run a centralized Latch control plane on Kubernetes in the DFW datacenter,
with HA across nodes within that site. Deploy a separate HA gateway group in
each regional datacenter to provide access to its associated devices, VMs and
physical servers. DFW can also host a gateway group for its regional targets.
Each region is one datacenter; multiple availability zones are not assumed.

Keep authoritative grant and policy state, access orchestration, identity
integration and signing/credential services centralized. Actors request grants
through DFW and connect through private regional gateway entry points. SSH/RDP
session traffic flows through the regional group to regional targets.
AWS S3 is the shared recording store: one private encrypted bucket with a
distinct prefix and scoped workload identity per regional gateway group, and
direct uploads from each regional gateway group through controlled regional
HTTPS egress, without a DFW relay or DFW egress transit. This upload path does not
remove the DFW control-plane or database dependencies.
Recording playback is authorized and proxied through the private DFW Latch API,
using separate server-side read permissions and controlled DFW HTTPS egress to
S3. Actors receive no S3 credentials or gateway administrative access. Playback
adds DFW bandwidth and streaming load; regional recording uploads remain direct.
[D015](gateway-state-postgresql.md) subsequently selects
one shared CloudNativePG-managed HA PostgreSQL deployment in the DFW Kubernetes
cluster, with a dedicated Latch authoritative database and credentials and a
separate Warpgate database and credentials per regional group. These databases
share replication, write-pause policy and infrastructure failure/recovery boundaries.

D001 also centralizes TACACS+ and LDAP for temporary device accounts in DFW's
Control network. Enrolled regional devices require restricted connectivity to
DFW TACACS+; directory checks and credential-service account operations remain
within DFW. The device directory is distinct from corporate actor Identity.
Regional AAA/directory deployments and cross-region directory replication are
not selected. Corporate actor Identity integration, grant authorization and
signing/credential orchestration remain centralized.

## Rationale and superseded decisions

The previous cross-datacenter control-plane design introduced more operational
complexity than desired: multiple management deployments, distributed state,
quorum placement, cross-site commit rules and coordinated failover. Centralizing
the control plane makes DFW its explicit site failure boundary.

This replaces the active three-management-site proposal, closes
[D011](datacenter-selection.md) as superseded and supersedes the cross-site
zero-loss contract in [D012](control-plane-state-durability.md). DFW disaster
recovery remains open in [D007](management-site-recovery.md); no site-disaster
RTO/RPO is selected here. Retain these records as history rather than silently
carrying their cross-site guarantees into the new topology.

## Requirements retained

Private ingress, regional target isolation, globally unique gateway-facing
`100.64.0.0/10` addressing, restricted target access, temporary account lifecycle,
mandatory recording, the five-second gateway/node recording-loss limit and
best-effort revocation without a termination deadline remain design requirements.
See [D001](network-requirements.md), [D010](mandatory-recording.md),
[D013](revocation-enforcement.md) and the [production architecture](../production/README.md).

## Consequences and follow-up

- DFW failure can stop control-plane operations across all regions. Regional
  gateway HA does not create autonomous authorization or replace identity/signing.
- Under D015, new admissions and reconnects stop when required DFW authorization
  or database services are unavailable. Existing-session survival depends on
  shared SQL, credentials and recording services and must be tested.
- D015 selects central HA PostgreSQL managed by CloudNativePG for gateway state.
  Its accepted layout is one primary and two standbys on separate DFW worker
  nodes with independent storage. Synchronous commits require the primary and at
  least one standby; pause writes when synchronous replication or safe promotion
  cannot be established. Select supported versions, storage and failover-quorum
  implementation, and operational procedures. The safety requirement does not
  approve a particular automatic-promotion mechanism.
- Regional Kubernetes gateway hosting was accepted on 2026-12-07. Select cluster
  ownership, shared versus dedicated clusters, replica counts, local failure
  domains, private service exposure and stable egress identities. Regional
  clusters do not relocate centralized DFW databases, directory or signing.
  OS account lifecycle now uses DFW orchestration through regional gateways to
  target restricted SSH helpers under D001; no regional worker is selected.
  Production endpoint, permission and failover details remain open. TACACS+ and
  LDAP are centralized in DFW on Control under D001. HA endpoints, directory
  permissions and protocol protection remain to be designed.
- Define DFW HA state services, monitoring, backup/restore and disaster recovery.
  Call out significant complexity and simpler alternatives before adopting them.

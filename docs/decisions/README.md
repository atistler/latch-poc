# Decisions and follow-ups

Use this section to track design choices that need investigation or agreement.
An open record describes a question and its follow-up work; it does not change
implemented behavior. Use the shared [definitions](../definitions/README.md)
when comparing options.

Latch actors are Rackspace operators (Rackers) and Rackspace-developed
applications and automation. Rackspace customers do not use Latch. A CMS account
identifies the ownership and authorization boundary for managed infrastructure;
it is distinct from a Latch actor or a target login account.

## Open decisions

| ID | Decision | Status | Follow-up |
| --- | --- | --- | --- |
| D001 | [Network requirements and boundaries](network-requirements.md) | Open | Define network flows and implementation details. External target management-access enforcement is required; its implementation and ownership remain open. Latch platform administration and recovery access is explicitly deferred. |
| D002 | [Certificate authority scope](certificate-authority-scope.md) | Open | Evaluate a CA per CMS customer account, compromise isolation and VM transfers between customer environments. |
| D003 | [OS account strategy](os-account-strategy.md) | Open | Compare on-demand actor accounts, a shared `racker` account and native privileged accounts. |
| D004 | [Device AAA platform](device-aaa-platform.md) | Working assumption; validation open | Use tac_plus-ng for production planning. Validate configuration, device compatibility, LDAP integration, Security/compliance requirements and operating costs. |
| D005 | [CA rotation and cryptographic agility](certificate-rotation.md) | Open | Plan routine and emergency rotation, target trust updates and migration as quantum-computing risks evolve. |
| D006 | [Warpgate least privilege and recording access](warpgate-least-privilege.md) | Open | DFW API recording delivery and CMS-account-scoped review/export permissions are accepted baselines. Define runtime mapping, gateway lockdown and backend integration; D023 selects OpenBao credential custody. |
| D007 | [DFW management-site failure and recovery](management-site-recovery.md) | Targets accepted; recovery design open | Target safe control-plane recovery within 24 hours and at most five minutes of PostgreSQL data loss. Continue writes and alert during S3 archive lag, accepting that data loss may exceed that target. Recovery location, procedures, other state-loss objectives and validation remain open. Existing-session outage behavior remains unvalidated. |
| D008 | [Secret exposure in session recordings](recording-secret-exposure.md) | Open | Explicitly deferred: sensitive-data redaction and original-versus-redacted delivery. Retain prevention, filtering and video-processing alternatives; no sanitization guarantee. Mandatory recording and review/export permissions remain required. |
| D009 | [Session and recording retention](session-retention.md) | Open | Current preference: retain indefinitely; confirm scope, access, archival, key custody, costs and exceptions. |
| D016 | [Kubernetes CNI, private load balancing and HA egress](kubernetes-networking.md) | Open | Explicitly defer implementation choices; stable regional target-facing egress IPs are required, with the HA mechanism still open. |
| D017 | [Observability platform and telemetry topology](observability-platform.md) | Open | Evaluate OpenTelemetry-based tooling, Datadog or a combination; backend placement, collection topology and outage behavior remain undecided. |
| D019 | [Kubernetes upstream connection address and TLS hostname](kubernetes-upstream-addressing.md) | Open | Compare gateway-scoped DNS overrides with a separate per-target connection IP in Warpgate. Preserve upstream hostname/CA verification; neither option nor a production Neutron path is selected. |
| D026 | [TACACS+ over TLS versus network encryption](tacacs-encryption.md) | Open; explicitly deferred | Compare native device-to-server TLS with encrypted network paths, fleet compatibility, coverage boundaries, certificate/key lifecycle and HA ownership. Inter-datacenter encryption remains mandatory; no unencrypted fallback. |
| D028 | [Actor identity integration and outage behavior](actor-identity.md) | Open; provider direction confirmed | Entra ID OAuth 2.0/OIDC for Rackers and client credentials for application/Ansible actors; Racker identity is a possible interim integration only. Certificate-based application credentials are the baseline, with federation on already capable hosting platforms. Entra owns authentication/application API admission; Latch owns CMS-account-scoped permissions, target policies, grants and recording permissions. Central administration with predefined CMS-account-scoped roles and no initial delegation is accepted. Initial catalog: Access requester, Recording reviewer, Recording exporter and a separate central Permission administrator. Simple access policies constrain target sets, transports, privileges and maximum duration. Plan a bounded embedded Cedar evaluation; exclude Verified Permissions and arbitrary policy authoring initially. Production engine selection remains open. Certain targets may require independent approval via ServiceNow change requests or a future mechanism; provider integration and lifecycle remain open. Credential lifecycle details, concrete policy values/runtime schema/engine, administrator bootstrap/self-assignment controls, approvals, human flows, token/session lifetimes and migration remain open; provider-outage behavior is deferred. |
| D029 | [Target inventory sources and enrollment](target-inventory-enrollment.md) | Open; RRN enrollment and temporary-token baselines confirmed | Explicit and policy-controlled implicit enrollment for Nautobot devices and Nova servers by RRN; no source asset synchronization. Temporary OpenStack tokens from Cloud Environments. RRN resolution, enrollment permissions, mappings, cache/failure behavior and API clarifications remain open. |

## Accepted decisions

| ID | Decision | Status | Implementation and validation |
| --- | --- | --- | --- |
| D010 | [Mandatory session recording](mandatory-recording.md) | Accepted | Production requirement only; durability enforcement and failure testing remain outstanding. No unrecorded emergency mode. |
| D013 | [Revocation without a termination deadline](revocation-enforcement.md) | Accepted | Best-effort session closure with retries; no guaranteed termination deadline or authorization-refresh controller. Document delayed enforcement and pending cleanup; production failure behavior remains unvalidated. |
| D014 | [Centralized DFW control plane and regional HA gateways](centralized-control-plane.md) | Accepted | DFW Kubernetes control plane with local node HA; HA gateways in each target region; S3 shared recordings. D015 selects DFW gateway databases and outage admission policy; DR remains open. |
| D015 | [Shared DFW HA PostgreSQL for Latch and regional gateways](gateway-state-postgresql.md) | Accepted; implementation open | One shared CloudNativePG-managed HA PostgreSQL deployment in DFW: one primary and two standbys on separate worker nodes with independent storage, a dedicated Latch database and credentials, and separate Warpgate databases and credentials per regional group. Single-primary writes were reaffirmed on 2026-12-13 for predictable authorization state and operational simplicity; multi-writer conflict handling and compatibility work are not justified by measured capacity needs. All share the synchronous policy: commits require the primary and at least one standby; pause writes if synchronous replication or safe promotion cannot be established. New sessions and reconnects stop when required DFW services are unavailable. Database backups use a separate private AWS S3 bucket and credentials from recordings, with 35-day point-in-time retention, daily base backups and continuous WAL archiving. Accepted targets are zero acknowledged data loss / five-minute recovery for covered node failures, and five-minute PostgreSQL data loss / one-hour recovery for S3 restores in usable DFW or 24-hour safe control-plane recovery after site loss. Continue writes and alert during S3 archive lag, accepting possible RPO breaches. Latch application migration, failover-quorum implementation and failure testing remain outstanding. |
| D018 | [Kubernetes cluster credentials through Cloud Environments](kubernetes-cluster-credentials.md) | Accepted | Plan Kubernetes as a Cloud Environments cloud type; Latch retrieves and refreshes Warpgate's upstream credentials. Cloud Environments implementation is explicitly deferred; contract, connectivity, bootstrap and validation remain outstanding. |
| D020 | [Latch-operated OpenBao HA, storage and unsealing](openbao-ha-recovery.md) | Accepted; implementation open | Three DFW Kubernetes members with integrated Raft, independent encrypted persistent volumes and AWS KMS auto-unseal. Two-member quorum; one member may fail. AWS dependency and shared PostgreSQL backup bucket with a dedicated OpenBao prefix and separate credentials are accepted. Five-minute snapshots, 35-day retention, 15-minute snapshot RPO, one-hour restore with DFW usable, and continued operations with alerts during backup lag are accepted. Node recovery targets zero acknowledged writes lost and five-minute recovery with quorum; site recovery stays within the 24-hour control-plane target. Three-of-five recovery-share custody is accepted, with independent storage and DFW-loss availability. Named custodians, share-storage implementation, KMS identity/key controls, deployment and failure validation remain outstanding. |
| D021 | [AWS workload identity through Kubernetes OIDC](aws-workload-identity.md) | Accepted; implementation open | Kubernetes OIDC federation to AWS STS, scoped workload roles and public discovery/key metadata only. Private APIs remain private. Hosting, IAM mappings, credential refresh compatibility and independent recovery authentication remain open. |
| D022 | [Dedicated Latch production AWS account](aws-production-account.md) | Accepted; implementation open | Dedicated account for production S3, KMS and workload federation resources. Keep lab/development separate and preserve workload/prefix isolation. us-west-2 is selected for regional production resources and STS endpoints. us-west-2 outages are an accepted availability dependency, without initial cross-region recovery. Account governance, outage behavior/runbooks and independent recovery access remain to be designed and tested. |
| D023 | [OpenBao credential ownership and workload delivery](openbao-credential-delivery.md) | Accepted; implementation open | Scoped application credentials and signing in OpenBao; per-cluster Kubernetes authentication, Agent-rendered protected memory-backed files and direct signing/lease APIs. Static service credentials with controlled rotation initially; AWS federation and independent bootstrap/recovery remain separate. TokenReview networking, reviewer refresh, compatibility, rotation and outage tests remain outstanding. |
| D024 | [S3 encryption and KMS key separation](storage-encryption-keys.md) | Accepted; implementation open | Three customer-managed keys: OpenBao seal, recording bucket SSE-KMS and shared backup bucket SSE-KMS. Preserve prefix/IAM isolation; exact policies, lifecycle, client compatibility and independent recovery testing remain open. |
| D025 | [Centralized LDAP and TACACS+ availability](device-aaa-ha.md) | Accepted; implementation open | Two active-active OpenLDAP nodes and two active TACACS+ instances in DFW. Require replication monitoring, stale/isolated-node exclusion, independent account-expiry enforcement and recovery reconciliation. Eligibility/partition policy, backup implementation, endpoints, encryption and failure tests remain open; D004 assumes tac_plus-ng; D027 now selects LDAP backup/recovery targets. |
| D027 | [LDAP backups and safe recovery](ldap-backup-recovery.md) | Accepted; implementation open | Five-minute full backups and pre-change copies, 35-day retention, shared private S3 backup bucket with dedicated LDAP prefix/credentials and existing backup key. Target 15-minute state loss, one-hour safe restore in usable DFW and inclusion in 24-hour site recovery; eligible-peer failover within five minutes without zero-loss guarantees. Continue operations and alert during backup lag; reconcile accounts before reopening AAA. |

## Superseded decisions

| ID | Decision | Replacement |
| --- | --- | --- |
| D011 | [Management datacenter selection and interconnect](datacenter-selection.md) | D014 selects DFW; the three-site proposal and latency assumption are historical. |
| D012 | [Cross-site durability of acknowledged access and policy changes](control-plane-state-durability.md) | D014 replaces the cross-site baseline; D007 accepts a five-minute PostgreSQL site-loss RPO target with continued writes and alerts during archive lag, which may exceed that target. |

## Follow-ups

- Talk to Johan Van Zyl about the current state of next-generation bastions.

## Record a decision

Give each record a stable ID, status, scope, current behavior, options, follow-up
work and related decisions. Capture the selected option and rationale only when
the decision is accepted. Until then, keep the outcome explicitly open.

Use **Open**, **Accepted** or **Superseded** for decision status. Track
implementation and validation separately: agreement does not establish that a
capability has been built or tested. When a decision changes, preserve its
history and link the replacement rather than silently rewriting the outcome.

Accepted deployment decisions should inform the
[production architecture](../production/README.md). Link implementation and test
claims to the relevant source and [validation evidence](../validation/README.md).

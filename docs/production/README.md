# Production planning

This section is reserved for a potential production environment and architecture.
Selected requirements are recorded below; the complete production deployment
design has not been selected or validated. The
[shared architecture](../architecture/README.md) describes logical components;
the [lab architecture](../lab/architecture/README.md) records the implemented
acceptance environment.

## Confirmed deployment requirements

- The Latch control plane must be highly available across datacenters,
  including the API, policy evaluation and policy state, grant database,
  identity dependencies and signing/credential services. Failure of one
  management datacenter must not leave surviving regions dependent on services
  available only in that failed site. Deployment topology, failover time and
  replication mechanisms remain to be selected in
  [D007](../decisions/management-site-recovery.md).
- Require zero loss of acknowledged grant, revocation and policy changes after
  failure of any one management datacenter. Pause affected updates when durable
  cross-site replication is unavailable; do not weaken durability to keep writes
  available. This accepted requirement is recorded in
  [D012](../decisions/control-plane-state-durability.md).
- A third independent datacenter is available for the control-plane design.
  Its service roles, capacity and inter-site connectivity remain to be selected;
  availability of three sites does not itself establish a safe quorum topology.
- For planning, assume less than 50 ms inter-datacenter latency, interpreted as
  RTT between each pair of management sites. Locations and measured network
  performance remain open in [D011](../decisions/datacenter-selection.md).
  This is an unvalidated assumption, not a production latency guarantee.
- Each Rackspace target region is a single datacenter, with no multiple
  availability zones within a region. The earlier multi-AZ assumption is
  withdrawn. HA must cover node failures within each management deployment
  and management-datacenter failure across deployments. Additional separation
  across racks, power and network failure
  domains should be evaluated against the infrastructure available there.
  Disaster recovery must also address failures beyond the selected HA scope,
  including corruption and compromise; backups alone do not meet the new
  cross-datacenter HA requirement.
- Use a separate HA gateway pool per target region. Hosting an independent
  Warpgate cluster in each target datacenter is the current proposal; the
  earlier placement of all pools in one central cluster is under revision.
  Each pool has distinct egress identities and
  firewall policy restricting target reachability to its assigned region.
  Customer authorization remains required for every grant within a regional
  pool; dedicated pools per customer are not the selected baseline. Regional
  pools group target access; the final physical placement and supporting
  regional services remain to be selected.
- Interruption followed by reconnect is acceptable for SSH and RDP sessions
  affected by a gateway failure. Actors may reconnect through a surviving
  gateway only while their grant remains valid. Preserve grant state through
  failover, enforce expiry and revocation, and do not extend access because of
  failure. This is a required production behavior, not a validation claim.
- Actor ingress to the Latch API and SSH/RDP gateways is private only. Rackers
  connect through the corporate network or VPN; application, Ansible and other
  automation actors also have private connectivity. Public Internet ingress is
  not required.
- Latch will provide access to OS targets in regional customer
  OpenStack cloud environments and to network devices.
- Gateways must have direct routed reachability to regional Neutron floating IPs
  and network-device management IPs. OS access retains the Neutron DNAT path
  into the customer network.
- Gateway-facing floating IPs and device management IPs must be unique across
  all regions and customers. Customer private addresses may overlap behind
  Neutron DNAT. Use allocations from carrier shared address space
  `100.64.0.0/10`; exact subnet sizes and regional allocations remain open.
- Target management access is restricted to Latch and explicitly approved
  management and break-glass systems. Racker workstations must not have direct
  target management access; actors connect through Latch's authorized access path.
- The required Latch connectivity does not exist yet. Routing, address allocation,
  network boundaries and firewall policies must be designed and provisioned;
  OpenStack itself is an existing dependency.
- Include operating the HA databases and recording-storage service in the
  production design. Do not assume these are existing shared platform services.
  AWS S3 is the recording-storage baseline for this design, using tightly
  controlled outbound HTTPS to its public endpoints. Recordings must be
  encrypted and the bucket private; private-only actor ingress is unchanged.
- Session recording is mandatory for all Latch SSH/RDP access, including human
  and automation actors and all target adapters. There is no emergency mode
  that permits unrecorded Latch access. Refuse new sessions and terminate active
  sessions when required recording durability cannot be maintained, as defined
  in [D010](../decisions/mandatory-recording.md).

These requirements establish the deployment baseline, not a validated network
design. Pool membership and enforcement details, address allocation, HA behavior
and the complete traffic matrix remain open in
[D001](../decisions/network-requirements.md). Recovery time and recovery point
objectives for other state and disaster recovery also remain open in
[D007](../decisions/management-site-recovery.md).

## Proposed control-plane deployment

Evaluate independent Kubernetes clusters across the three available management
datacenters, with Latch API/policy replicas and private ingress in each. This is a
proposal, not a selected stretched Kubernetes cluster or a promise of zero
interruption. Regional gateways must be manageable from surviving control-plane
sites through authenticated, restricted connections.

```mermaid
flowchart TB
    Actors["Actors on private networks"]
    Entry["Private Latch API entry points"]
    A["Management site A: API, policy, state, identity and signing services"]
    B["Management site B: API, policy, state, identity and signing services"]
    C["Management site C: API, policy, state, identity and signing services"]
    G["Proposed regional Warpgate HA clusters"]
    Actors --> Entry
    Entry --> A
    Entry --> B
    Entry --> C
    A <-->|"Durable cross-site state; coordinated failover"| B
    B <-->|"Durable cross-site state; coordinated failover"| C
    C <-->|"Durable cross-site state; coordinated failover"| A
    A -->|"Restricted administration"| G
    B -->|"Restricted administration"| G
    C -->|"Restricted administration"| G
    Actors -->|"Private SSH / RDP"| G
```

This logical proposal does not select active-active database writes, per-service
replica placement or quorum membership. The diagram shows logical relationships,
not a required replication protocol or an independent writable database per site.
An upstream identity provider may be external if its availability
meets the same dependency requirements.

Define one authoritative grant/policy history across sites, including revocation
and account leases; API replicas do not imply independent database writers.
Select replication, writer ownership, quorum/arbitration and fencing together.
Identity and signing availability must include upstream authentication, key
custody, unseal/recovery dependencies and network paths. Merely deploying a
second frontend does not make those dependencies site-resilient. The choice
between replicated signing services and separately scoped issuers remains open.

The third independent datacenter is available to resolve the two-site quorum
constraint. Select voter placement so losing any one site leaves a majority
and sufficient durable state. An arbitration witness is not a substitute for durable
data replicas, and witness support must be verified for each selected system.
For example, [OpenBao integrated storage](https://openbao.org/docs/internals/integrated-storage/)
requires a majority of Raft voters and depends on network latency. Do not assume
a generic lightweight witness works for OpenBao or for every state service.

Candidate placements to evaluate, not selected service configurations:

| Service | Proposed use of the three sites |
| --- | --- |
| Latch API and policy evaluation | Stateless replicas and private ingress in all three; surviving sites must have enough capacity after one site fails. |
| Grant and policy database | Evaluate PostgreSQL with one primary and data replicas in the other sites, plus site-resilient failover coordination and fencing. Select cross-site synchronous acknowledgement and promotion rules that preserve every acknowledged grant, revocation and policy change after any one site fails (D012). Pause updates if that durability cannot be maintained. |
| Consensus services | Use supported full voting members across independent sites. A three-member, one-per-site group tolerates one site loss but has no remaining member-failure margin after that loss; size each service separately. |
| OpenBao/signing backend | If selecting Raft integrated storage, evaluate five full voters placed 2/2/1 across sites, on separate hosts within each site. Loss of any one site leaves at least three voters; key/seal availability, capacity, latency and failure tests still need validation. Separate issuers remain an alternative. |
| Identity | Ensure required authentication paths and any operated identity state survive a site failure; placement depends on the identity provider selected. |

PostgreSQL replication and failover coordination are separate mechanisms; a
majority in the coordinator does not prove that a candidate has every
acknowledged grant or revocation. Synchronous replication adds network latency
and can block writes when required standbys are unavailable. Specify degraded
operation and safe promotion rather than silently weakening durability. See
[PostgreSQL synchronous replication](https://www.postgresql.org/docs/current/warm-standby.html#SYNCHRONOUS-REPLICATION).

Use the provisional less-than-50-ms inter-site RTT assumption while continuing
the design. Actual site selection and measurements remain tracked in
[D011](../decisions/datacenter-selection.md). Remaining policy inputs include
acceptable failover interruption, authorization freshness during partitions and
data-loss limits for other state classes.
Mandatory recording and grant expiry/revocation remain requirements throughout
failover; stale state must not resurrect access.

## Control-plane state durability

[D012](../decisions/control-plane-state-durability.md) requires **RPO zero for
acknowledged grant, revocation and policy changes** after loss of any one
management datacenter. Acknowledge updates only after durable cross-site commit
under authoritative writer-ownership rules. Pause affected updates if that
guarantee cannot be met; never fall back to local-only success. Resume only with
safe writer ownership, complete acknowledged history and cross-site durability.

Promotion must preserve every acknowledged change and fence conflicting writers.
A commit can succeed even if its response is lost; safe retries and authoritative
result lookup must address that ambiguity. Commit rules, promotion eligibility,
deadlines, idempotency, monitoring and site-loss tests remain design and
implementation work.

Durable revocation records do not establish a gateway/target enforcement
deadline. Maximum authorization staleness, new-session admission, reconnects
and active-session behavior during control-plane isolation remain to be selected.
RPO zero does not imply uninterrupted updates or select an RTO, nor does it
replace disaster recovery for corruption, compromise or simultaneous multi-site
failure. Recording durability remains a separate requirement below.

## Recording durability

For an abrupt gateway or node failure, at most **five seconds of trailing
session recording data** may be lost. This accepted requirement applies to both
SSH and RDP; it does not permit losing the entire active recording. The storage
and recovery mechanism remains to be selected and validated. This limit does
not establish a recovery-time objective or the data-loss objective for a
complete management-site outage.

The [Warpgate recording documentation](https://warpgate.null.page/recordings/)
describes local scratch files during active sessions and upload to object
storage when the session ends. Object storage selection alone therefore does
not establish durability of an active recording during gateway failure. Verify
the selected version, storage configuration and crash-recovery behavior against
the five-second loss limit. Failure tests must recover interrupted recordings
and measure missing trailing data for SSH and RDP.

The accepted [mandatory-recording policy](../decisions/mandatory-recording.md)
requires refusing new sessions when the recording durability requirement cannot
be met. Active sessions may continue through a storage outage only while
durable buffering still meets the five-second loss limit; terminate affected
sessions before that guarantee would be exceeded, and alert operators. The
five-second limit is a bound on recoverable recording loss, not permission for
an unrecorded operating window. A local buffer alone does not establish safety
against loss of its gateway/node.

Keep grants subject to their existing expiry and revocation rules. Actors may
reconnect after recording health is restored only if their grant remains valid.
No unrecorded emergency mode is permitted. Recording-health detection,
enforcement, buffering and failure tests remain implementation work.

## Database and recording-storage operations

The design must cover database provisioning, failure-domain placement,
replication and failover, access controls, encryption, backup and restore,
upgrades, monitoring and capacity. Database engine, operator, persistent storage
and grant-coordination changes remain to be selected; production HA is not
established by increasing API replica counts.

Recording storage is also in operational scope. Use AWS S3 as the design
baseline. Include bucket and
access-policy management, encryption/key custody, retention and deletion,
monitoring, recovery, capacity/cost planning and the network path in the design.
The managed service option changes infrastructure ownership, not Latch's
responsibility for recording access and lifecycle.

The current preference is to retain sessions and their recordings indefinitely.
The final retention policy remains open in [D009](../decisions/session-retention.md),
including data scope, archival, costs, access, key custody and any exceptions.
This preference does not establish configured retention or immutability.
Preventing script secrets from entering recordings, and the limits of capture
controls or redaction, are tracked in [D008](../decisions/recording-secret-exposure.md).

Controlled outbound HTTPS to S3 public endpoints is accepted; private AWS
connectivity is not required for this baseline. The bucket must remain private
and recordings encrypted. The detailed design must address:

- Verified TLS and restricted TCP 443 egress to approved regional S3 endpoints;
  enumerate any additional identity or encryption-service endpoints separately.
  Define egress enforcement, DNS/address updates and failover behavior.
- Encryption at rest for S3 objects, local recording/scratch storage and backups.
  The proposed S3 mechanism is
  [SSE-KMS with a customer-managed key](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingKMSEncryption.html);
  key ownership, policies, recovery and rotation remain to be designed.
- Account- and bucket-level
  [S3 Block Public Access](https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html),
  disabled ACLs using
  [Bucket owner enforced](https://docs.aws.amazon.com/AmazonS3/latest/userguide/about-object-ownership.html),
  and policies denying unencrypted transport and constraining authorized
  identities to the required bucket, objects and operations.
- Workload credentials, least-privilege upload/playback roles, separate deletion
  authority, regional data residency, retention and recording access auditing.
  Coordinate Latch-mediated playback with
  [D006](../decisions/warpgate-least-privilege.md).

Validate anonymous-access denial, unauthorized reads/writes, transport and
encryption enforcement, and loss/recovery of credentials or encryption keys.

AWS S3 selection alone does not satisfy the five-second active-recording loss
limit above or select site-disaster recovery objectives in
[D007](../decisions/management-site-recovery.md).

## Topics to document

| Topic | Decisions and evidence to capture |
| --- | --- |
| Scope and integrations | Target platforms, transports, identity providers, inventory sources and target provisioning responsibilities. |
| Deployment and networks | Component placement, management access, gateway reachability and trust boundaries. |
| Availability and scale | Service failure behavior, grant coordination, durable state, capacity and session handling during failover. |
| Credentials and trust | Key custody, service authentication, encryption, certificate and account lifecycle, rotation and recovery. |
| Sessions and audit | Recording storage, access controls, retention, integrity and correlation with actors, grants and targets. |
| Operations | Monitoring, cleanup failures, upgrades, backup, restore and incident response. |
| Acceptance | Required security, failure, recovery and access-lifecycle tests and the evidence collected. |

## Status conventions

Mark each design as **proposed** or **accepted**. Record implementation and
validation separately: an accepted decision is not proof that the capability has
been built or tested. Record alternatives, assumptions and unresolved decisions
alongside each proposal. Link test claims to [validation evidence](../validation/README.md).

Use the shared [definitions](../definitions/README.md). Current implementation
limits, including Windows access and temporary Linux OS account provisioning,
remain documented in the [access guides](../guides/README.md).

## Decisions requiring follow-up

The [decision register](../decisions/README.md) tracks unresolved network
requirements, CA scope, OS-account strategy and device AAA selection. Security
follow-ups include:

- [CA scope per CMS customer account](../decisions/certificate-authority-scope.md),
  including a VM moving between customers' cloud environments.
- [CA rotation and cryptographic agility](../decisions/certificate-rotation.md),
  including emergency recovery and planning for quantum-computing risk.
- [Warpgate least privilege](../decisions/warpgate-least-privilege.md), including
  restricted administration, OpenBao credential custody and Latch-mediated
  recording access.
- [Management-site failure and second-site recovery](../decisions/management-site-recovery.md),
  including replicated state, alternate connectivity to every region and RTO/RPO.
- [Secret exposure in session recordings](../decisions/recording-secret-exposure.md),
  including Bash/PowerShell, SSH automation, RDP and raw recording copies.
- [Session and recording retention](../decisions/session-retention.md), with
  indefinite retention as the current preference and final policy still open.
- [Management datacenter selection and interconnect](../decisions/datacenter-selection.md),
  including validation of the provisional less-than-50-ms inter-site RTT assumption.

These choices remain open; production designs should reference their decision
records rather than assume an option has been selected.

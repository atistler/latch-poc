# Control network service access matrix

This is a planning matrix for the [production architecture](README.md), under
[D001](../decisions/network-requirements.md). Dedicated routed Control subnets
in DFW and each region are accepted. Central services reside in DFW; regional
Control endpoints serve the regional gateway groups. Subnet membership grants
no implicit access to other services.

Actors are Rackspace operators and Rackspace-developed applications and
automation. Customer environments are the managed infrastructure; permissions
for their CMS accounts do not grant administration of Latch itself. See the
[shared definitions](../definitions/README.md).

The rows describe required service relationships and proposed access controls,
not deployed firewall rules. Exact addresses, listeners, service identities and
enforcement mechanisms remain to be specified. **Latch platform administration
and recovery access is deferred**: no administrative entry point, bastion or
recovery platform has been selected. No service rule below authorizes that access.

## Regional Kubernetes hosting and addressing

Accepted on 2026-12-07: each regional HA gateway group runs on Kubernetes in
its region. Do not stretch one Kubernetes cluster across datacenters. This
hosting choice does not deploy regional copies of the centralized DFW state,
LDAP, TACACS+ or signing services. Shared versus dedicated clusters, ownership,
networking implementation and local node/failure-domain placement remain open.

The CNI and load-balancer implementation are explicitly deferred under
[D016](../decisions/kubernetes-networking.md). Define the requirements below
before selecting products or configuring addresses.

The addressing requirements are:

| Control path | Required behavior | Implementation still open |
| --- | --- | --- |
| DFW to regional gateway administration | A stable private service endpoint restricted to approved DFW service sources | Private load-balancer implementation, address, DNS name and API listener |
| DFW to regional gateway management SSH | A stable private endpoint with verified SSH host identity and restricted management admissions | Whether it shares an address with another listener, port and host-key handling across replicas |
| Regional gateway workloads to DFW services | A bounded, regional source identity that remains enforceable through pod/node failover | Routed workload addresses versus scoped HA egress addresses, source preservation/NAT and firewall rules |

These are requirements for the design, not a selection of a new load-balancer or
egress product. Actor-facing SSH/RDP endpoints and target-facing egress retain
their separate access policies; a Control address does not select their
addresses or authorize their traffic. Do not require fixed pod IPs, expose
Kubernetes administration to Latch runtime services, or allow an entire shared
cluster merely to accommodate gateway rescheduling.

Kubernetes service and policy behavior must be checked against the chosen
networking implementation, including source-address translation and which
identity an enforcement point sees. See the Kubernetes documentation on
[source IP behavior](https://kubernetes.io/docs/tutorials/services/source-ip/)
and [NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/).

## Control network requirements

These requirements describe the intended network behavior independently of
CNI, load-balancer, routing or firewall products. They do not establish that
production connectivity exists or that enforcement has been validated.

| ID | Requirement | Acceptance evidence required |
| --- | --- | --- |
| CN01 | Use dedicated routed Control subnets in DFW and each region. Allocate addresses that do not conflict along required routed paths, including corporate/VPN and approved target-facing ranges. No stretched Layer-2 network or cross-datacenter Kubernetes cluster. | IPAM and route inventory, plus reachability tests across the permitted DFW/regional paths. Exact CIDRs, subnet sizes and pod/service address handling remain open. |
| CN02 | Expose stable private service endpoints for DFW-to-gateway administration and management SSH. Backend replacement must not require a new client configuration or broadening the permitted source set. | Reachability and endpoint/SSH host-identity verification before and after gateway pod and node replacement. Whether listeners share an address remains open. |
| CN03 | Present a bounded, attributable regional source identity for gateway-to-DFW connections. Support rescheduling and node failover without allowing unrelated workloads merely because they share a cluster, subnet or NAT address. Network rules and workload/service permissions must enforce the boundary together. | Observe the source seen by each enforcement point during failover; demonstrate that unrelated workloads cannot use the gateway's database or signing permissions. Routing, NAT and workload policy mechanisms remain open. |
| CN04 | Default deny between services and boundaries. Permit only the connection initiators, destinations and listeners in the completed service matrix, with stateful return traffic. Deny direct Control traffic between regional gateway groups, including transit through DFW. | Positive tests for approved flows and negative tests for cross-group traffic, arbitrary DFW service access and unauthorized workloads. |
| CN05 | Keep actor ingress, Control service access and target-facing access under distinct policies. Ordinary actors and target systems cannot reach Control administration, databases, LDAP or signing endpoints. The explicit enrolled-device-to-TACACS+ exception is limited to approved AAA endpoints. | Test denial from actor and target sources, including attempts to use an actor listener to reach administrative operations. Latch platform administration and recovery access remains a separate deferred decision. |
| CN06 | Provide approved private routes and valid return paths for DFW/regional service flows, regional OpenStack APIs and device AAA. Control must not become a general transit network between customers, regions or actor and target networks. | Route/NAT and firewall review plus tests for intended paths, asymmetric routing failures and prohibited transit. Customer private-address overlap must not widen Control reachability. |
| CN07 | Accepted on 2026-12-07: encrypt all inter-datacenter Control traffic, including device AAA, with confidentiality, integrity and authenticated cryptographic peers. Cover supporting Control dependencies when they cross datacenters. Private connectivity does not waive encryption. Preserve the service-specific endpoint verification and encryption requirements in the matrix; no unencrypted inter-datacenter fallback. | Verify application or network-layer protection across the datacenter boundary, including AAA, normal and HA paths, peer verification, key/certificate failures and denial of unencrypted fallback. Mechanisms, termination points and key lifecycle remain open; no VPN, CNI, service mesh or universal mutual TLS deployment is selected. |
| CN08 | Preserve availability of new service connections through a supported individual node or network-component failure within a datacenter. Private service exposure and any egress translation must not introduce an unaddressed single point of failure. No requirement for uninterrupted TCP sessions during failover. | Fail gateway nodes and selected load-balancer/egress/routing components; test reconnection and policy preservation. Set recovery objectives later. An actor may reconnect only while its grant remains valid and required DFW services and recording are available. |
| CN09 | Allow only approved supporting dependencies: DNS, time, telemetry, backup and required identity/key services. Accepted on 2026-12-07: each region requires local HA DNS and time services, without DFW as their sole availability dependency. Public HTTPS egress is restricted to approved dependencies, including S3 recording storage; Control has no public inbound service requirement. | Inventory dependencies and verify permitted and denied egress. Test local DNS/time service failover and DFW-link loss, including DNS upstream/zone dependencies and time accuracy/holdover. Platform probes and infrastructure maintenance need explicit bounded rules, not general exceptions. |
| CN10 | Make connectivity and failures diagnosable without capturing application payloads or credentials in network telemetry. Record region/workload/source/destination context where available and monitor endpoint reachability and network failures. | Demonstrate investigation of allowed/denied traffic and alerts for loss of DFW connectivity or a required service endpoint. Telemetry tooling, collection method and retention remain open. |
| CN11 | Size routes, links and connection-handling capacity for expected gateway count, signing and database traffic, device AAA, and reconnection bursts after an outage. Do not size Control links as if actor-to-target session payloads traverse DFW. | Define load assumptions and measure latency, loss, throughput and concurrent connections before setting numeric limits. Load tests must cover mandatory recording and DFW dependency behavior; recording egress is assessed separately. |

Endpoint and source identities must remain restricted during failure and
recovery; a failed dependency must not cause a rule to widen or admit an
unrecorded actor session. This does not add a guaranteed termination deadline,
continuous authorization refresh or autonomous regional authorization.

Local HA DNS and time services may be supplied by approved regional
infrastructure; this does not require deploying Latch-owned DNS or time servers.
Include DFW's own local infrastructure dependencies in its HA design. Kubernetes
DNS forwarding and node time synchronization must use the approved paths;
individual application pods need not each run a time client. Define upstream
sources, required DNS zones, endpoint failover, monitoring and acceptable clock
accuracy/holdover during isolation. Merely placing a local endpoint in a region
does not satisfy the requirement if all usable upstreams depend on DFW.
This preserves basic regional infrastructure availability; Latch authorization,
databases, signing and device AAA retain their accepted DFW dependencies.

## Observability decision point

Logging, metrics and alerting tooling remains open in
[D017](../decisions/observability-platform.md): evaluate an OpenTelemetry-based
approach, Datadog or a combination. Backend placement and collection topology
are also undecided; no central DFW telemetry deployment or external SaaS egress
has been approved by identifying these candidates. CN10 and B07 describe the
dependency, while exact endpoints, protocols and permissions await this decision.

## External software repository access

Accepted on 2026-12-07: permit image pulls and software updates from explicitly
allowlisted external repositories over verified HTTPS. Internal mirrors are
not mandatory. Record approved repository endpoints, required authentication,
redirect and artifact-storage dependencies, and the workloads or nodes allowed
to use them. Changes to that list require an accountable owner and review;
repository access does not authorize general Internet egress or public ingress.
Enforcement technology, repository choices and exact endpoints remain open.

## DFW-to-region and region-to-DFW services

Each row identifies the connection initiator. Stateful response traffic uses
the established connection; it does not authorize a new reverse connection.
Rules must identify approved workloads or HA egress identities and destination
endpoints, rather than allowing whole Control subnets to communicate freely.

| ID | Initiator | Destination | Protocol / listener | Purpose and restriction |
| --- | --- | --- | --- | --- |
| C01 | DFW Latch orchestration | Assigned regional gateway administration endpoint | HTTPS; production listener TBD | Manage admissions, targets and session closure, and retrieve authorized recording information. Service credentials stay server-side. Required API permissions and supported least-privilege identities remain open in D006; the lab's shared administrator identity is not a production design. |
| C02 | DFW Latch account-lifecycle orchestration | Assigned regional gateway management SSH listener | SSH; configured gateway listener | Proxy OS account creation, privilege updates and cleanup. Separate restricted management admissions and credentials from actor admissions; verify the gateway host key. No separate regional worker or direct DFW-to-target SSH route is required. |
| C03 | Regional gateway nodes | Their assigned database on DFW HA PostgreSQL | PostgreSQL over verified TLS; production writer endpoint and listener TBD | Read/write only the group's database using its own credentials. No other regional database, replication privilege or PostgreSQL administration access. Reconnect through the approved HA endpoint after failover. |
| C04 | Regional gateway SSH signing backend | DFW OpenBao signing endpoint | HTTPS; production listener TBD | Obtain short-lived SSH certificates through restricted signing roles. Separate actor and restricted target-management roles, permitted principals and lifetimes. No CA private-key export, arbitrary secret access or administrative token. Current implementation uses a gateway OpenBao backend; D023 selects per-cluster Kubernetes authentication and scoped delivery; exact mappings, integration and rotation testing remain open. |
| C05 | Enrolled regional network devices | Approved DFW tac_plus-ng TACACS+ endpoints | TACACS+ with mandatory inter-datacenter encryption; endpoints, listener and encryption mechanism TBD | Device-initiated authentication/authorization/accounting. Allow only enrolled device source identities and required AAA operations. Gateways initiate target SSH, not the device's AAA exchange. Validate protection across the datacenter boundary and deny unencrypted fallback; private routing alone does not satisfy CN07. [D026](../decisions/tacacs-encryption.md) explicitly defers native TLS versus network encryption and records their tradeoffs. |
| C06 | DFW Latch OpenStack integration | Approved regional Identity, Nova and Neutron API endpoints | HTTPS; provider API listeners | Authenticate and perform scoped inventory, target and DNAT lifecycle operations. Use only required regional/project permissions. Existing OpenStack is an external dependency; these endpoints need not reside on Latch Control subnets. |

C04 makes the signing dependency explicit. The current configuration in
[scripts/warpgate.py](../../scripts/warpgate.py) restricts the gateway backend to
specific OpenBao signing paths; its lab endpoint is not a production endpoint.
Certificate issuance policy, trust scope and rotation remain covered by
[D002](../decisions/certificate-authority-scope.md) and
[D005](../decisions/certificate-rotation.md).

## Services within DFW Control

| ID | Initiator | Destination | Protocol / listener | Purpose and restriction |
| --- | --- | --- | --- | --- |
| C07 | Latch API / policy / orchestration services that require state | Dedicated Latch grant and policy database on the shared DFW CloudNativePG HA PostgreSQL deployment | PostgreSQL over verified TLS; production writer endpoint and listener TBD | Dedicated Latch credentials scoped to required data and operations in its database, separate from regional Warpgate credentials. No access to Warpgate databases using Latch database credentials, or to the Latch database using regional gateway credentials. Separate runtime, migration and administrative roles. The shared synchronous acknowledgement and write-pause policy applies (D015); application migration and concurrency validation remain outstanding. |
| C08 | DFW Latch credential/account-lifecycle services | Central LDAP directory | Verified encrypted LDAP; LDAPS versus StartTLS and listener TBD | Create, update and delete only Latch-owned temporary device accounts and permitted memberships. Use a distinct identity from directory authentication/lookup. Current device-account leases use OpenBao; do not grant every API replica direct directory write access. |
| C09 | Central TACACS+ services | Central LDAP directory | Verified encrypted LDAP; selected directory endpoint | D025 requires lookup/authentication through eligible LDAP nodes only, with independent expiry enforcement and stale/isolated-node exclusion. No account-lifecycle or directory administration rights. No direct directory access from regional gateways or targets. |
| C10 | Authorized DFW Latch services | OpenBao credential/signing services | HTTPS; production listener TBD | Only the signing, credential lease or secret operations needed by that workload. Enumerate separate policies and paths; do not grant all Latch services all OpenBao capabilities. D023 selects OpenBao custody and Agent file delivery; exact policies, integration and rotation remain open in D006/D023. |
| C11 | Latch actor-identity integration | Approved corporate Identity endpoints | Authenticated HTTPS; provider endpoints TBD | Actor authentication, token validation metadata and service-identity dependencies as required by the selected integration. Corporate actor Identity is separate from the LDAP directory of temporary device accounts. Do not assume a synchronous Identity call for every request. |
| C12 | Approved PostgreSQL members / HA controller | Their database peers and required Kubernetes API endpoints | Database replication / Kubernetes HTTPS; exact flows TBD | Only topology-specific replication and operator reconciliation. CloudNativePG gateway PostgreSQL uses one primary and two standbys on separate DFW worker nodes with independent storage (D015). Synchronous commits require the primary and at least one standby; pause writes when synchronous replication or safe promotion cannot be established. Storage implementation, replication credentials and failover-quorum implementation remain open. Regional gateways are database clients, not replication members. |
| C13 | Approved LDAP and TACACS+ HA members | Their own explicitly approved peers / required backends | Product- and topology-specific; TBD | D025 selects two active-active LDAP peers and two active TACACS+ instances in DFW; D004 assumes tac_plus-ng. Allow only approved encrypted directory replication and required product-specific dependencies. Exact endpoints, health/partition eligibility and replication identities remain open; no unrestricted peer traffic or assumed TACACS+ replication protocol. OpenBao peers are covered separately in C14. |
| C14 | The three approved DFW OpenBao members | Their own OpenBao cluster peers; approved join API endpoints | Cluster mTLS, default TCP 8201; verified HTTPS for joining, default API TCP 8200; deployment exposure TBD | D020 selects integrated Raft with two-member quorum and AWS KMS auto-unseal. Restrict peer/join connectivity to this deployment; private client endpoint and health-check mappings remain to be designed. No OpenBao peer path between regions or to PostgreSQL. |
| C15 | Approved DFW OpenBao snapshot workload | Private OpenBao snapshot API endpoint | Verified HTTPS; production listener TBD | Only the capability needed to read Raft snapshots, not arbitrary secret reads or restore/admin operations. Authentication, exact listener and backup tooling remain open in D020. Snapshot access exposes privileged encrypted service state; separate it from ordinary workload signing permissions. |

## Workload authentication and secret delivery

[D023](../decisions/openbao-credential-delivery.md) adds the following flows.
Regional-to-regional Control traffic remains denied. Database and directory
connections above retain their existing scope; secret retrieval grants no new
application network access.

| ID | Initiator | Destination | Protocol / listener | Purpose and restriction |
| --- | --- | --- | --- | --- |
| C16 | Approved DFW/regional workload Agents and API clients | Private DFW OpenBao endpoint | Verified HTTPS; production listener TBD | Kubernetes login and only assigned secret paths, signing or lease operations. Dedicated service accounts; separate cluster auth configurations. Agent renders ordinary credentials to protected memory-backed files. No shared admin tokens or arbitrary cross-region secret access. |
| C17 | DFW OpenBao Kubernetes auth backend | DFW and regional Latch hosting clusters' private Kubernetes API endpoints | Verified HTTPS; configured API listener, exact endpoints/ports TBD | TokenReview only for Latch hosting-cluster workload authentication, with narrowly scoped reviewer permissions. Customer Kubernetes target clusters are excluded; customer API access follows D018. No regional cluster administration. Reviewer credential delivery/refresh and API-outage behavior require validation. This does not publish Kubernetes APIs or permit actor access. |

## Boundary crossings and supporting services

These flows complete the service picture but do not place actors, targets or
AWS endpoints inside Control.

Actor access in B01/B02 is limited to published private service endpoints.
Direct actor access to Kubernetes node and pod addresses is denied, including
on otherwise permitted service ports. Operator access remains a separate
deferred decision; service-to-service flows retain their own policies.

Target access in B03 uses separate OS-target and network-device destination
address groups and firewall policies, as defined in the
[Target management network](target-management-network.md). This does not require
separate regional gateway groups or select physical segmentation. B03 requires
stable regional target-facing egress IPs; the HA mechanism remains open in
[D016](../decisions/kubernetes-networking.md#open-ha-egress-implementation-decision).
This requirement does not select source IPs for the Control paths above.
Management-access restrictions must also be enforced outside the target,
beyond the privileges granted to its administrator. Platform operators own
external enforcement for OpenStack targets; mechanisms, named teams and
network-device enforcement ownership remain open under
[D001](../decisions/network-requirements.md#open-external-enforcement-implementation-and-ownership).
OS access uses a shared regional management external network and floating-IP
pool across customer projects/routers, separate from customer public
networks/pools, with distinct floating IPs allocated per project/router.
Management floating-IP mutations require scoped Latch
service identities or explicitly approved management/break-glass identities;
customer self-service mutations are denied. Share management floating IPs within
each regional customer project/Neutron router, reserving distinct stable external
ports per enrolled OS target/transport until unenrollment and dependent cleanup.
Retain shared IPs while any target reserves ports on them; forwarding follows
grant and account-management dependencies. Capacity grows during enrollment
within configurable per-project/router limits; exhaustion rejects new enrollment
and alerts operators while preserving existing reservations. Subnet/router
layout, exact authorization mechanisms, port exclusions, numeric pool
sizes/limits and detailed runbooks remain open in the
[OpenStack network requirements](openstack-network.md).
Platform operators own OpenStack topology, routing, quotas and external
enforcement; scoped Latch identities manage only approved management floating
IPs, endpoint reservations and dependent forwarding. Control API access must
enforce that boundary; it does not authorize Latch to create or change routers.
External forwarding uses TCP 1024–65535 with explicit exclusions and assigned
mapping restrictions; this does not expand Control service access.

| ID | Initiator | Destination | Protocol / listener | Purpose and restriction |
| --- | --- | --- | --- | --- |
| B01 | Private actors | Private DFW Latch API ingress | HTTPS TCP 443 | Actor-authorized grants, status, access coordination and recording access. Playback requires explicit CMS-account-scoped recording-review permission for every caller, including actors viewing their own sessions; target grants do not confer it. Downloads and packaged exports require both review and the single CMS-account-scoped recording-export permission for every included recording and are delivered through this API with audit of authorization and delivery outcomes. No direct S3 delivery or actor access to databases, directory, OpenBao or gateway administration. |
| B02 | Private actors | Assigned regional gateway actor ingress | SSH TCP 22 / native RDP TCP 3389 | Only authorized target sessions. Deny other actor-initiated ingress to Latch endpoints. These listeners are separate security boundaries from gateway administration, even if a process or load balancer is shared. |
| B03 | Regional gateways | Associated region's approved floating IPs / device management IPs | SSH TCP 22; native RDP TCP 3389 for Windows only; explicitly approved nonstandard exceptions | Actor sessions and separate restricted OS management SSH. CA-based SSH for Linux/Windows; network-device account authentication through TACACS+. Nonstandard ports require approval in target inventory and firewall policy, including Neutron forwarding/translation mappings where applicable. Deny other gateway-to-target traffic. Windows RDP is an already-configured target prerequisite. No workstation-to-target or direct DFW orchestration-to-target rule. |
| B04 | Regional recording writers; DFW Latch API recording reads | Approved AWS S3 endpoints | HTTPS TCP 443 with verified TLS | Writers upload directly through their region's controlled egress, without a DFW relay or DFW egress transit. D024 selects customer-managed SSE-KMS with the dedicated recording key. One private encrypted bucket with a distinct prefix and scoped workload identity per regional gateway group. AWS policies must restrict each group's object and listing access to its assigned prefix; backend compatibility remains to be validated. DFW API playback, downloads and exports use controlled DFW egress and a separate read identity scoped to required prefixes; authorize each caller and deliver recordings through the private API under the review/export permission model in D006. Actors receive no S3 credentials or gateway administrative access. Recording reads do not authorize upload, deletion or bucket administration; runtime permission mapping remains open. |
| B05 | Approved AWS-consuming Kubernetes workloads | Approved AWS STS endpoints; KMS only where required | Verified HTTPS TCP 443; exact endpoints TBD | D021 selects Kubernetes OIDC federation to AWS STS with exact issuer/subject/audience trust and separate scoped roles. Allow only required S3/KMS access; do not grant every gateway KMS access. Token injection, SDK/plugin credential refresh and independent recovery authentication remain to be validated. |
| B06 | Approved workloads / nodes | Approved local HA DNS and time services in their region | Resolver/time protocol and listeners TBD | Regional DNS/time availability must not rely solely on DFW. Include Kubernetes DNS forwarding and node time synchronization as applicable; restrict upstream access to approved sources. No arbitrary external resolver or time-service access. Provider, upstream/zone dependencies, accuracy/holdover and failover implementation remain open. |
| B07 | Approved telemetry collectors / workloads | Approved logging, metrics and alerting endpoints | Collection protocol and direction TBD | Restrict collection, ingestion and query access separately. OpenTelemetry-based tooling, Datadog or a combination is an open decision under D017; backend placement, collection topology, sensitive-data handling and exact endpoint permissions remain open. |
| B08 | Approved DFW PostgreSQL backup, OpenBao snapshot and LDAP backup workloads; separately authorized recovery workloads | Approved AWS S3 backup endpoints and only required identity/key endpoints | Verified HTTPS TCP 443; exact endpoints TBD | D024 selects customer-managed SSE-KMS with one dedicated backup key, separate from recording and seal keys; PostgreSQL/OpenBao/LDAP isolation remains IAM/prefix-based. One private encrypted backup bucket is shared by PostgreSQL, OpenBao and LDAP, separate from recordings. OpenBao and LDAP each have a dedicated prefix and separate credentials; enforce mutual object/listing isolation through AWS policies and service-scoped retention rules. Separate routine upload, retention, recovery and bucket administration permissions. Recording identities have no backup access and backup identities have no recording access. Control DFW egress; recovery-location connectivity, keys, OIDC workload authentication wiring and exact permissions remain open. Other service-state backup destinations remain undecided. PostgreSQL continues writes and alerts during S3 archiving lag, accepting possible breaches of its five-minute restore RPO; local synchronous-replication and safe-promotion requirements still apply. See [database recovery](database-recovery.md) for accepted PostgreSQL targets and [D020](../decisions/openbao-ha-recovery.md) for OpenBao's accepted schedule, retention, recovery targets and continue-and-alert backup-lag policy; its 15-minute snapshot RPO may also be exceeded during backup disruption. [D027](../decisions/ldap-backup-recovery.md) accepts LDAP five-minute full backups, 35-day retention, 15-minute backup RPO and safe restore within one hour in usable DFW or within the 24-hour site target. Continue LDAP operations and alert during backup lag, accepting possible RPO breaches. |
| B09 | Approved image-pulling infrastructure, build/update workloads and nodes | Explicitly allowlisted external image registries and software repositories, including approved supporting endpoints | Verified HTTPS; exact endpoints/listeners TBD | Accepted on 2026-12-07: external repositories are permitted for image pulls and updates; internal mirrors are not required. Limit sources and destinations to approved software-delivery needs. Do not grant all runtime pods repository access or unrestricted Internet egress. |
| B10 | Approved DFW OpenBao members; separately authorized recovery members | Approved AWS KMS seal endpoint and only required AWS identity endpoints | Verified HTTPS TCP 443; exact endpoints TBD | D020 accepts AWS KMS auto-unseal and its AWS dependency. Dedicated customer-managed seal key and narrowly scoped identity; runtime operations do not grant key administration. Bootstrap/recovery authentication must work without this OpenBao instance. D021 selects Kubernetes OIDC federation to STS. Use the dedicated production AWS account under D022; use us-west-2 and select authentication wiring, IAM/key policy and independent recovery-site authentication/egress. This does not authorize KMS access for every gateway or actor. |
| B11 | AWS OIDC verification services; authorized metadata publishers for updates | Dedicated public OIDC metadata hosting endpoint | Verified HTTPS TCP 443 | D021 permits only public discovery documents and public signing keys. No public Kubernetes API, token issuance, Latch/OpenBao API or private-key exposure. Hosting, publisher identity and safe key rotation remain open; publishing uses separately authenticated restricted writes. This exception does not make backup or recording buckets public. |

Gateway peer traffic also needs an explicit rule set if required by the selected
Warpgate HA configuration. Do not infer a full mesh or invent a peer protocol
from the requirement for shared PostgreSQL and recording storage. Kubernetes
platform networking, probes, load-balancer checks and infrastructure maintenance
need their own bounded inventory; they are not blanket exceptions to this matrix.

AWS destinations and workload roles belong to the dedicated Latch production
account under [D022](../decisions/aws-production-account.md). Account selection
does not authorize blanket AWS access; retain the scoped endpoint and permission
boundaries above. For S3 SSE-KMS, S3 calls KMS on behalf of the caller; direct
workload KMS egress is needed only where the selected client actually uses it.
Validate multipart KMS permissions separately from S3 download rights under
[D024](../decisions/storage-encryption-keys.md). D022 selects us-west-2 for regional S3/KMS resources and STS
endpoints. Exact endpoint allowlists remain open. Outages of us-west-2 are an
accepted dependency under D022; no alternate AWS-region access is selected.
Preserve mandatory recording and the PostgreSQL/OpenBao backup-lag policies.

## Policy and follow-up

- Accepted on 2026-12-07: deny direct Control traffic between regional gateway
  groups, including a DFW regional gateway group if deployed. Each group may
  reach only its explicitly permitted DFW services and group-local dependencies.
  Do not use DFW routing to transit between gateway groups. Access to shared DFW
  services remains permitted only by the matrix; group-local HA peer traffic
  still requires explicit rules. This is an accepted design requirement,
  not deployed or tested enforcement.
- Default deny between service identities and boundaries; allow the minimum
  required source, destination, operation and listener. Apply database/directory
  permissions in addition to network restrictions.
- Keep regional gateway credentials and permitted target egress regional in
  scope. Restrict shared DFW signing and state endpoints by service policy;
  reachability to a shared endpoint must not grant another region's authority.
- Require endpoint verification and encrypted application connections for
  HTTPS, PostgreSQL and LDAP paths. SSH verifies host identity. All
  inter-datacenter Control traffic, including device AAA, must be encrypted
  under CN07; only the protection mechanism remains open. A service mesh or
  universal mutual TLS deployment has not been selected; either would add
  deployment and certificate-lifecycle work beyond these requirements.
- Specify stable ingress/egress identities across gateway and Kubernetes node
  failover, actual listeners, routing/NAT, DNS names, rule owners and secret
  delivery before translating this draft into firewall and workload policy.
- Resolve Latch platform administration and recovery access separately under D001/D006: entry path, authentication,
  permitted destinations, auditing and recovery when Latch is unavailable.
- Test permitted and denied paths, cross-region/customer isolation, revoked
  credentials, and dependency/failover behavior. Required DFW-service outages
  stop new admissions/reconnects; established-session behavior remains to be
  tested. Maintain mandatory recording and best-effort cleanup without a
  guaranteed termination deadline.

This matrix documents requirements, not production integration-test evidence.

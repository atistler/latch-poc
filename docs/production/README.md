# Production planning

Latch is for **Rackspace operators (Rackers) and Rackspace-developed applications
and automation**. Rackspace customers do not use Latch. A **customer environment**
is managed infrastructure; its **CMS account** is the ownership and authorization
boundary for targets, grants and recordings. Latch permissions are assigned to
Rackspace actors for approved CMS accounts, targets and actions. CMS accounts
are distinct from actor identities, OS/device login accounts and the dedicated
AWS account hosting Latch resources. See the [definitions](../definitions/README.md).

The accepted deployment direction is a **centralized control plane in DFW**
and **an HA gateway group in each target region's datacenter**. Each regional
group provides access to devices, VMs and physical servers in its own region.
[D014](../decisions/centralized-control-plane.md) records this reset on 2026-12-07
and replaces the earlier three-management-site control-plane proposal.

This is a design baseline, not a built or validated production deployment.
The [product requirements](../requirements/README.md) describe product intent;
the [shared architecture](../architecture/README.md) describes logical components;
the [lab architecture](../lab/architecture/README.md) describes the acceptance environment.

Sequence diagrams for [Linux SSH, Windows SSH, Windows native RDP and customer Kubernetes](access-sequences.md) expand the topology into grant setup, login and cleanup.

## Windows target prerequisites

Windows Server targets already have RDP enabled and correctly configured by the
target operator. That includes the running service, NLA/TLS listener, bound trusted
certificate/private key, chain trust, service private-key permissions and
source-restricted firewall policy. Latch configures CA-only SSH and manages
temporary local accounts; bootstrap validates local RDP readiness read-only.
Certificate issuance, renewal, listener binding and RDP firewall management remain
with the target's existing management process. Latch does not deliver PFX files
or certificate passphrases through config drives. Gateway trust and end-to-end
reachability are independent prerequisites. See the
[Windows provisioning contract](../guides/vendor-data.md#windows-guest-contract).

## Deployment model

Run Latch's central control plane on Kubernetes in DFW. Keep authoritative grant
and policy state, access orchestration, identity integration and signing/credential
services there. Use node HA within DFW and within each regional gateway group.
Run each regional HA gateway group on a Kubernetes cluster in that region.
This selects regional Kubernetes hosting, not a single cluster stretched across
datacenters. Whether clusters are shared with other services or dedicated to
Latch, their networking stack and their operational ownership remain open.
Each region is a single datacenter; do not assume multiple availability zones.
Evaluate separation across available racks, power and network failure domains.

Actors request grants through the private DFW API, then connect directly to the
selected region's private SSH/RDP gateway entry point. Target session traffic
stays on the actor-to-regional-gateway-to-target path; it does not pass through
the DFW API. DFW may also have a gateway group for its own regional targets.

```mermaid
flowchart TB
    Actors["Actors: corporate, VPN and private automation networks"]
    subgraph DFW["DFW datacenter: centralized control plane"]
        API["Private API and policy replicas on Kubernetes"]
        GatewayDB["One shared CloudNativePG PostgreSQL deployment: primary + 2 standbys on separate DFW nodes / independent storage; dedicated Latch DB + database per regional gateway group"]
        Trust["Entra ID: Racker sign-in + application/Ansible client credentials; possible interim Racker identity"]
        Bao["Latch-operated OpenBao: 3 Raft voters on separate DFW nodes / independent encrypted volumes"]
        AAA["DFW tac_plus-ng TACACS+: 2 active instances on separate workers; working assumption"]
        LDAP["DFW OpenLDAP: 2 active-active peers / independent encrypted volumes"]
        API -->|"Verified TLS: dedicated Latch grant / policy database and credentials"| GatewayDB
        API --> Trust
        API -->|"Scoped credential / signing operations: HTTPS"| Bao
        AAA -->|"Restricted directory authentication / lookup"| LDAP
        Bao -->|"Scoped directory account lifecycle"| LDAP
    end
    ClusterAPIs["Private DFW and regional Kubernetes APIs"]
    Bao -->|"Verified HTTPS: scoped TokenReview only"| ClusterAPIs
    subgraph RegionA["Regional datacenter A"]
        GA["Private entry point and HA gateway group A on regional Kubernetes"]
        TA["Regional devices, VMs and physical servers"]
        GA -->|"Actor SSH / RDP and restricted OS management SSH; Neutron DNAT where applicable"| TA
    end
    subgraph RegionB["Regional datacenter B"]
        GB["Private entry point and HA gateway group B on regional Kubernetes"]
        TB["Regional devices, VMs and physical servers"]
        GB -->|"Actor SSH / RDP and restricted OS management SSH; Neutron DNAT where applicable"| TB
    end
    subgraph AWS["Dedicated Latch production AWS account: us-west-2 regional resources"]
        S3["AWS S3 recordings: private SSE-KMS bucket; dedicated recording key, regional prefixes"]
        BackupS3["AWS S3 backups: private SSE-KMS bucket; dedicated backup key, isolated PostgreSQL / OpenBao / LDAP prefixes and credentials"]
        KMS["AWS KMS: dedicated OpenBao auto-unseal key; AWS dependency accepted"]
    end
    GatewayDB -->|"Approved backup workloads: controlled DFW HTTPS egress"| BackupS3
    Bao -->|"Approved snapshot workload: separate credentials, dedicated prefix, HTTPS"| BackupS3
    Bao -->|"Auto-unseal: controlled DFW HTTPS egress"| KMS
    Actors -->|"Private HTTPS: grants, coordination and authorized recording access"| API
    Actors -->|"Private SSH / RDP"| GA
    Actors -->|"Private SSH / RDP"| GB
    API -->|"Restricted gateway administration and management SSH"| GA
    API -->|"Restricted gateway administration and management SSH"| GB
    GA -->|"Private PostgreSQL over TLS: regional database A"| GatewayDB
    GB -->|"Private PostgreSQL over TLS: regional database B"| GatewayDB
    GA -->|"Scoped signing / credential requests: HTTPS"| Bao
    GB -->|"Scoped signing / credential requests: HTTPS"| Bao
    TA -->|"Network devices only: AAA to DFW; encrypted inter-datacenter path"| AAA
    TB -->|"Network devices only: AAA to DFW; encrypted inter-datacenter path"| AAA
    GA -->|"Direct recording upload: regional HTTPS egress"| S3
    GB -->|"Direct recording upload: regional HTTPS egress"| S3
    API -->|"Playback and export reads: controlled DFW HTTPS egress"| S3
```

Latch authoritative state and gateway shared state use one CloudNativePG-managed
HA PostgreSQL deployment in DFW, with a dedicated Latch database and credentials
and a separate database and credentials per regional group
([D015](../decisions/gateway-state-postgresql.md)). Regional Kubernetes gateway
hosting is selected; the networking implementation, replica placement and an
active-recording durability mechanism remain open. TACACS+ and the LDAP directory for temporary device accounts are
centralized in DFW on the Control network. Enrolled devices in each region
require restricted connectivity to DFW TACACS+ endpoints. TACACS+ directory
checks and credential-service account operations stay within DFW.
[D025](../decisions/device-aaa-ha.md) selects two active-active OpenLDAP nodes and
two active TACACS+ instances, spread across separate DFW workers. Require
replication-health monitoring, stale/isolated-node exclusion, independent expiry
enforcement and recovery reconciliation. Exact endpoint publication, partition
eligibility rules, protocol protection and safeguard implementation remain open.
Device AAA
depends on DFW and inter-site connectivity; no regional AAA fallback is selected.
DFW coordinates regional OpenStack APIs and OS account lifecycle operations.
For Linux and Windows account management, DFW orchestration connects through
the target region's gateway to the restricted `latch` SSH account and protected
helper on the target. Target management SSH uses CA authentication; management
admissions are separate from actor admissions. This reuses the existing gateway
path without a new regional orchestration agent or direct DFW-to-target SSH.
Production endpoint, source-policy and failover details remain to be defined.

## Confirmed security and network requirements

Network requirements are developed separately for the
[Control network](control-network.md),
[Gateway ingress network](gateway-ingress-network.md),
[Target management network](target-management-network.md) and
[OpenStack external/provider integration](openstack-network.md). Gateway ingress carries
private actor SSH/RDP traffic. Humans, applications and automation share regional
actor entry points with separate identities and permissions. Approved private
actor networks may reach all regional actor entry points; permissions and
grants control target access. Each region requires dedicated Gateway ingress
subnets, separate from Control and target-facing networks. Production actor
listeners are HTTPS TCP 443 for the private DFW API, SSH TCP 22 and native RDP
TCP 3389 for regional gateways; deny all other actor-initiated ingress to Latch
endpoints. Actors may reach only published private API and gateway service
endpoints, with direct access to Kubernetes node and pod addresses denied.
Exact ingress CIDRs, source ranges, listener addresses and backend mappings
remain open.

The [Control network service access matrix](control-network.md) details the
DFW/regional connections and their restrictions. Latch platform administration
and recovery access remains a separate deferred decision under D001/D006;
runtime service access does not select a platform administration entry path.
The matrix is planning material, not deployed firewall policy or production
validation evidence.

CNI and load-balancer selection are explicitly deferred in
[D016](../decisions/kubernetes-networking.md). Define the
[Control network requirements](control-network.md#control-network-requirements)
for stable private endpoints, source identity, isolation, routing and failover
before selecting their implementation.

- Use dedicated, routed **Control subnets in DFW and each region**, with
  explicitly permitted flows between them. Do not stretch one Layer-2 network
  across sites. Regional Control endpoints support gateway management; LDAP,
  TACACS+, databases and the authoritative control-plane services stay in DFW.
  CIDRs, routing, HA source identities and Kubernetes network integration remain
  to be defined. Target-facing `100.64.0.0/10` addressing does not allocate
  Control subnet ranges.
- Deny direct Control traffic between regional gateway groups, including any
  DFW regional gateway group. Allow only each group's defined DFW service and
  group-local HA flows; DFW must not provide transit between groups. Enforcement
  and isolation tests remain outstanding.
- Encrypt **all inter-datacenter Control traffic, including device AAA**, even
  over private connectivity. Require peer authentication and integrity, retain
  service-specific application protections, and deny unencrypted fallback.
  Encryption mechanisms, termination points and key lifecycle remain open in
  [D001](../decisions/network-requirements.md#accepted-inter-datacenter-control-encryption).
- The **Control network** is the logical boundary for control-plane services,
  orchestration, gateway administration, databases, identity, credentials and AAA dependencies.
  Databases remain within Control with explicit network restrictions and
  least-privilege database roles; there is no separate State network. Each
  regional gateway group may access only its assigned database, and ordinary
  actors and targets have no direct database access.
  Detailed enforcement and permitted flows remain to be designed in D001.
- Each region requires **local HA DNS and time services**, without DFW as their
  sole availability dependency. Approved regional infrastructure may supply
  them; no Latch-owned DNS/time deployment is selected. Define and test upstream
  dependencies, required DNS zones, failover and time accuracy/holdover. This
  does not remove Latch's accepted DFW authorization, state, signing or AAA
  dependencies; see [D001](../decisions/network-requirements.md#accepted-regional-ha-dns-and-time-services).
- Image pulls and software updates may use **explicitly allowlisted external
  repositories over verified HTTPS**. Internal mirrors are not mandatory.
  Restrict access to approved sources and repository dependencies; this is not
  general Internet egress. Exact endpoints, ownership and enforcement remain
  open in [D001](../decisions/network-requirements.md#accepted-external-software-repository-access).
- TACACS+ and LDAP reside centrally in DFW on Control. The directory holds
  temporary device accounts and is distinct from corporate actor Identity.
  Only enrolled devices may initiate AAA requests to approved TACACS+ endpoints;
  devices do not access LDAP directly. TACACS+ has scoped authentication/lookup
  access, while DFW credential services have scoped account-lifecycle access.
  Regional AAA/directory deployments and cross-region directory replication are
  not selected. Define and test HA, WAN failure, timeout and per-platform
  session/command behavior before deployment.
- Zero standing permissions is a primary goal. Retain actor, target, transport,
  grant and session semantics, temporary accounts and managed cleanup.
- OS account creation and cleanup use restricted management SSH through the
  target's regional gateway. DFW orchestration does not require direct target
  SSH access; independent approved management and break-glass paths remain
  separate. Device directory lifecycle access stays within DFW.
- Actor ingress to the API and regional gateway listeners is private only.
  Humans use the corporate network or VPN; applications and automation have
  private connectivity. Public Internet ingress is not required.
- Each regional gateway group requires a small, fixed set of distinct
  target-facing egress IPs, stable through pod/node replacement, and firewall
  policy restricting target reachability to its own region. HA egress
  implementation remains open under
  [D016](../decisions/kubernetes-networking.md#open-ha-egress-implementation-decision).
  CMS account authorization is required for every grant; dedicated per-account gateway groups
  are not the baseline.
- OS targets and network devices use separate destination address groups and
  firewall policies. Both may use the same regional gateway group; separate
  VLANs, VRFs, interfaces or gateway clusters are not required by this choice.
- Target-side ports default to SSH TCP 22 for Linux, Windows and network devices,
  and native RDP TCP 3389 for Windows only. Nonstandard ports require explicitly
  approved exceptions in target inventory and firewall policy. Other
  gateway-to-target traffic is denied; device AAA retains its separate policy.
- Regional gateways directly route to Neutron floating IPs and device management
  IPs. OpenStack OS access retains Neutron DNAT into customer networks. Existing
  regional OpenStack environments are dependencies, not infrastructure to build.
- Use a shared regional Neutron management external network and floating-IP
  pool across customer projects/routers, separate from customer public
  networks/pools. Allocate distinct floating IPs per project/router.
  Allocation, association, forwarding
  and release operations are restricted to scoped Latch service identities and
  explicitly approved management/break-glass identities; customer self-service
  identities cannot perform them. Share management floating IPs within each
  regional customer project/Neutron router, reserving distinct stable external
  ports per enrolled OS target/transport until unenrollment and dependent cleanup.
  Retain shared IPs while any target reserves ports on them; forwarding follows
  grant and account-management dependencies. Grow allocations at enrollment
  within configurable per-project/router limits, using validated port/rule
  capacity. On exhaustion, reject new enrollment and alert operators while
  preserving existing reservations. Exact subnet/router layout, roles/policies,
  port exclusions, numeric pool sizes/limits and detailed runbooks remain open in the
  [OpenStack network requirements](openstack-network.md).
- OpenStack/network platform operators own external networks, subnets, address
  pools, customer routers, routing, quotas and external management-access
  enforcement for OpenStack targets. Latch consumes existing topology and owns
  management floating-IP allocation/release, endpoint reservations and
  grant/account-cleanup-dependent forwarding through scoped service identities.
  Latch cannot create or change platform-owned topology or enforcement policy.
  See the [resource ownership matrix](openstack-network.md#accepted-openstack-resource-ownership).
- Enroll replacement servers as new targets and retire their old enrollments.
  Router changes within the same customer/project require identity, ownership
  and routing revalidation with safe endpoint updates; they do not by themselves
  require full re-enrollment or blanket grant revocation. Actual customer
  ownership transfers remain open, including account/grant and CA trust changes.
  See the [network-change policy](openstack-network.md#accepted-target-replacement-and-network-change-policy).
- External Neutron forwarding uses **TCP 1024–65535**, with explicit exclusions
  and only assigned mappings permitted from approved regional gateway egress
  IPs. Target service ports and actor-facing gateway ports retain their accepted
  SSH/RDP values. Allocation does not authorize standing forwarding.
- Gateway-facing floating IPs and device management IPs are globally unique across
  regions and customers, allocated from `100.64.0.0/10`. Exact allocations remain
  open; customer private addresses may overlap behind DNAT.
- Target management endpoints permit only Latch and explicitly approved management
  and break-glass systems. Rackers do not connect directly from workstations.
- Management-access restrictions require enforcement outside the target, beyond
  the control granted to its administrator. Host/device firewalls supplement
  those controls where practical. Enforcement mechanisms, named teams and
  network-device enforcement ownership remain open under
  [D001](../decisions/network-requirements.md#open-external-enforcement-implementation-and-ownership),
  including validation for VM, physical/Ironic and network-device paths.
- Required connectivity does not yet exist. Define ownership, routing, address
  allocation and explicit permitted flows in [D001](../decisions/network-requirements.md).
- Session recording is mandatory for SSH/RDP, including automation. There is no
  unrecorded emergency mode ([D010](../decisions/mandatory-recording.md)).
- AWS S3 provides shared recording storage in one private encrypted bucket,
  with a separate prefix and scoped workload identity for each regional gateway
  group, and tightly controlled outbound HTTPS to public S3 endpoints. Each
  regional gateway group uploads directly through its region's controlled
  egress; uploads do not require a DFW relay or DFW egress transit.
- Recording playback is authorized and proxied through the private DFW Latch
  API, which reads from S3 using a separate playback identity. Actors receive
  neither S3 credentials nor Warpgate administrative access.
  Every caller requires explicit CMS-account-scoped recording-review permission,
  including actors reviewing their own sessions; target grants do not confer it.
- Revocation uses best-effort central session closure with retries and no
  guaranteed termination deadline ([D013](../decisions/revocation-enforcement.md)).

## OpenBao availability, storage and unsealing

[D020](../decisions/openbao-ha-recovery.md) accepts a **Latch-operated, three-node
OpenBao cluster in DFW Kubernetes**, with **integrated Raft storage** and **AWS
KMS auto-unseal**. Place voting members on separate workers with independent,
durable encrypted block volumes and separation across available infrastructure
failure domains. Two members form quorum; one may fail. Maintenance of one
member leaves no tolerance for another failure. Keep a private TLS endpoint
on Control with scoped workload permissions and restricted peer connectivity.
OpenBao stores its own state, separate from the shared PostgreSQL deployment.

The AWS dependency for unsealing and recovery is accepted. Use a dedicated
customer-managed KMS seal key and narrowly scoped AWS credentials with bootstrap
access independent of OpenBao itself. Protect and retain the KMS key while any
snapshot needs it; recovery shares cannot replace a lost KMS key. Validate
startup, recovery and already-running member behavior during KMS outages.

OpenBao snapshots use the **same private S3 backup bucket as PostgreSQL**, with a
**dedicated prefix and separate credentials**. Enforce mutual object/listing
isolation through AWS policies and scope retention to each service's objects;
bucket administration remains shared. Recovery access must work without DFW or
this OpenBao instance. Session recordings remain in a different bucket.

The production deployment and recovery behavior remain unimplemented or
unvalidated. D020 accepts five-minute snapshots, 35-day retention, a 15-minute
snapshot RPO and safe restore within one hour with DFW otherwise usable. Covered
single-node failure targets are zero acknowledged Raft writes lost and recovery
within five minutes while quorum survives. Continue OpenBao operations and alert
if backups fall behind, accepting that the snapshot RPO can be exceeded. Include
OpenBao in the accepted 24-hour control-plane site-recovery target under D007,
with a 15-minute OpenBao state-loss target. These are requirements to validate,
not measured guarantees or PostgreSQL PITR. Storage product, workload identity wiring,
endpoint details and implementation remain open.

Recovery-share custody uses **five shares with a three-share threshold**, one
share per designated custodian, stored independently of Latch, OpenBao and DFW
Kubernetes. DFW loss must leave at least three custodians and their shares
available. Use a documented, audited recovery ceremony and custodian replacement
procedure. Named custodians, storage implementation and tested procedures remain
open; the shares cannot replace the AWS KMS seal key.

## Target inventory and enrollment

Source direction confirmed on **2026-12-14**:

- **Network devices:** Nautobot is the source of truth.
- **Undercloud OpenStack VMs/servers:** OpenStack APIs are the source of truth;
  obtain temporary OpenStack tokens from the Cloud Environments API; Latch does
  not retrieve or copy the underlying OpenStack password.
- **Kubernetes environments:** plan to store credentials and metadata in the
  Cloud Environments API as well; the supplied specification has no Kubernetes
  provider, and that extension remains deferred under
  [D018](../decisions/kubernetes-cluster-credentials.md).

Support **explicit and implicit enrollment** using resource RRNs for Nautobot
network devices and OpenStack Nova servers. Explicit enrollment registers a
target ahead of access; implicit enrollment admits an unregistered target only
under configured Latch policy. Neither mode bypasses actor authorization or
required independent approval. **Do not synchronize source asset inventories
into Latch.** Resolve referenced resources from authoritative APIs when needed;
retain Latch-owned registrations, grant/session state, audit and cleanup data.

[D029](../decisions/target-inventory-enrollment.md) records source references,
API contract reviews and the remaining RRN mapping, enrollment permission,
cache/failure and lifecycle decisions. RRN syntax has not yet been verified
against the linked specification. The accepted OpenStack baseline uses temporary
tokens from Cloud Environments. Cloud Environments uses Rackspace Identity;
Nautobot declares its own API token mechanism. Service-account permissions and
Cloud Environments response secrecy remain open clarifications. Live API
integration has not been validated.

## Actor identity integration

Latch actors are Rackers and Racker-developed applications or automation,
including Ansible. External users do not receive Latch access. Authorization
scope is a **CMS account**, distinct from an OS/device login account. Any future
delegated permission administration would be performed by authorized Rackers.

Confirmed on **2026-12-13**: Entra ID is the intended Racker identity provider,
using OAuth 2.0 with OpenID Connect for human sign-in. Racker identity may be an
interim method; its protocol and migration design remain open. Applications and
Ansible authenticate as Entra ID applications using OAuth 2.0 client credentials
and app-only access tokens for the Latch API. Confirmed on **2026-12-14**:
certificate-based client credentials are the baseline, with federation where the
hosting platform already supports it; no new federation platform or production
client-secret baseline is selected. Use separate identities per application or
automation service and environment, protected key storage, named owners, expiry
alerts and replacement-before-removal rotation. Detailed certificate lifecycle,
federation trust configuration and permission schemas remain open.

Authorization ownership confirmed on **2026-12-14**: Entra authenticates actors
and controls which applications may call the Latch API. Latch validates access
tokens and API admission, and owns CMS-account-scoped permissions, target access
policies, grants and recording review/export permissions. Keep detailed CMS account
authorization in Latch; do not synchronize it into Entra groups or application
roles. Entra API admission alone confers no CMS account or target access. The Latch
permission administration baseline confirmed on **2026-12-14** is central
administration with predefined CMS-account-scoped roles and no delegated
administrators initially. Central administrators control role definitions and
explicit actor/account assignments; changes are audited. Administration alone
confers no target or recording access. The initial catalog confirmed on
**2026-12-14** has three CMS-account-scoped roles: **Access requester** (permitted
target discovery, own grant requests/connections and own grant view/revocation),
**Recording reviewer** (scoped metadata/playback) and **Recording exporter**
(downloads/packaged exports, also requiring a separate reviewer assignment).
**Permission administrator** is a separate central assignment for named Rackers
within explicit administrative scope; operational roles do not inherit it.

Use fixed roles and additive assignments without role inheritance. Centrally
managed access policies constrain target sets, transports, target privileges and
maximum grant duration; target privilege choices do not require additional Latch
roles. Requester does not authorize approving grants or managing another actor's
grants. Inventory enrollment, infrastructure administration and recording deletion
are outside this catalog pending separate permissions. Concrete policy values,
runtime schema/engine, administrator bootstrap and self-assignment/independent
approval rules remain open. This reduces initial delegation complexity but
creates a central-team workload.

Confirmed on **2026-12-14**: certain targets may require **independent approval**
as an additional access policy condition. The approval process is expected to
use ServiceNow change requests or another mechanism in the future. No internal
Latch approval workflow or approver role is selected. Approval evidence must be
verified before activating a grant requiring it; a change identifier alone does
not establish approval. Provider integration, approval scope/window, cancellation,
outage behavior and audit correlation remain open under
[target-specific approval](../decisions/actor-identity.md#target-specific-independent-approval).
This adds meaningful integration and lifecycle work; it does not replace Latch
permissions, valid grants or mandatory recording.

Confirmed on **2026-12-14**: plan a bounded **embedded Cedar evaluation** for
local authorization in Latch API replicas, using centrally maintained
policies/templates behind predefined roles and structured access policy fields.
Keep assignments and policy configuration authoritative in PostgreSQL. Exclude
Amazon Verified Permissions and arbitrary policy authoring initially. Production
engine adoption remains open pending runtime integration, schema/validation,
policy update consistency, failure handling and authorization tests. This adds
meaningful integration and policy lifecycle work, but no hosted authorization
service is included. See [evaluation scope](../decisions/actor-identity.md#embedded-cedar-evaluation).

[D028](../decisions/actor-identity.md) tracks authentication flows, token/session
policy and identity migration. Provider-outage behavior is explicitly deferred;
no automatic fallback is selected. This is a production direction, not a claim
of implemented integration.

## Directory and device AAA availability

[D025](../decisions/device-aaa-ha.md) accepts two writable OpenLDAP peers with
continuous encrypted replication, independent encrypted durable storage and two
active TACACS+ instances, each sized for full load. Separate each service's
replicas across DFW workers and available infrastructure failure domains. Use
consistent authorization rules and native device server-group failover to both
approved private TACACS+ endpoints where supported.

Replication is asynchronous. Monitor lag and exclude known stale or isolated
LDAP nodes from authentication/authorization. Enforce account expiry in the
authentication path independently of deletion, then reconcile accounts, roles,
grants and leases before recovered nodes serve traffic. Partition eligibility,
lag thresholds and enforcement require implementation; readiness alone does not
prove current authorization. Active-active avoids manual writer promotion but
adds health gating, conflict handling and expiry/recovery work. Do not promise
immediate revocation or zero-loss directory failover.

Deny dependent AAA requests when no eligible LDAP/TACACS+ path exists; do not
fall back automatically to local accounts or permit-if-authenticated behavior.
Existing sessions may survive while further command authorization fails; test
per device family. Mandatory recording remains required.

[D027](../decisions/ldap-backup-recovery.md) accepts full LDAP backups every five
minutes and before significant changes, 35-day retention and a dedicated prefix
and credentials in the shared private SSE-KMS backup bucket. Target at most
15 minutes of directory state loss, safe restore within one hour with DFW usable
and inclusion in the 24-hour site-recovery target. Eligible-peer failover targets
five minutes without a zero-loss guarantee. Continue operations and alert during
backup lag, accepting possible RPO breaches. Restore in isolation, reconcile
accounts against recovered grants/leases, deny uncertain access and rebuild the
second peer before reopening AAA. Quarterly restore exercises are required;
implementation and measured validation remain outstanding.

Use **tac_plus-ng** as the working TACACS+ platform under
[D004](../decisions/device-aaa-platform.md). Production configuration, accounting
durability and encrypted inter-datacenter AAA transport remain follow-up work.
[D026](../decisions/tacacs-encryption.md) explicitly
defers native TACACS+ over TLS versus network encryption, comparing protection
boundaries, compatibility and operational complexity. Encryption is still
mandatory. This is not deployed or validated production HA.

## Service credential ownership and delivery

[D023](../decisions/openbao-credential-delivery.md) accepts OpenBao custody of
SSH signing keys, temporary LDAP leases, scoped Warpgate/OpenStack service
credentials, application database passwords, LDAP bind credentials, TACACS+
shared secrets and other integration credentials as introduced. Keep separate
roles and paths by purpose and regional gateway group. Temporary Windows RDP
passwords remain in the grant lifecycle; AWS STS credentials come directly from
D021 federation. KMS keys, recovery shares and independently recoverable
infrastructure bootstrap credentials stay outside this OpenBao dependency.

Authenticate dedicated workload service accounts through per-cluster Kubernetes
auth. Use OpenBao Agent to render ordinary credentials to protected files on
memory-backed pod volumes; use direct scoped API calls for signing and leases.
DFW OpenBao needs private HTTPS TokenReview access to each participating cluster's
Kubernetes API. Reviewer identity/refresh, endpoints and policies require testing.
Start with static service credentials and coordinated rotation/reload rollouts;
dynamic PostgreSQL users are deferred. Agent/file support and rotation are not
implemented merely by this decision. Existing credential files do not bypass
grant checks or mandatory recording during outages. See D023 for ownership,
bootstrap boundaries, complexity and acceptance requirements.

## Storage encryption and key separation

[D024](../decisions/storage-encryption-keys.md) accepts **three separate
customer-managed KMS keys**: OpenBao auto-unseal, shared recording-bucket SSE-KMS,
and shared PostgreSQL/OpenBao backup-bucket SSE-KMS. All are in the dedicated
production AWS account in us-west-2. Configure bucket defaults and enforce the
assigned key/encryption through validated policies. Keep key administration
separate from routine use. Backup services retain mutual IAM/prefix isolation
while sharing the backup key; recordings retain regional restrictions and
CMS account authorization boundaries while sharing their key. Independent recovery needs retained key
access; OpenBao snapshot restoration requires both the backup and seal keys.
Exact policies, lifecycle/rotation, client compatibility and failure tests remain
open. This selects S3 encryption, not local scratch/volume encryption technology.

## AWS production account

[D022](../decisions/aws-production-account.md) accepts a **dedicated Latch
production AWS account** for recording/backup buckets, KMS keys and workload
federation roles/providers. Keep lab and development resources separate. Preserve
private buckets, workload-specific roles and backup-prefix isolation within the
account. AWS-hosted OIDC metadata, if selected, also belongs here; metadata
hosting technology remains open.

Use **us-west-2** for production recording/backup buckets, KMS keys and
regional STS endpoints under D022. Account governance, administrative federation,
emergency access, further data-residency constraints, operational owners and
independent recovery access remain to be specified. The account has not been provisioned or validated. Account separation
does not itself provide AWS-region disaster recovery. Outages of us-west-2 are
an accepted dependency under D022; no cross-region recovery is required initially.
DFW recovery targets assume required AWS services and keys are usable. Backup
lag follows the accepted continue-and-alert policies; mandatory recording still
applies. Validate session, credential-expiry and unseal behavior during outages.

## AWS workload identity

[D021](../decisions/aws-workload-identity.md) accepts **Kubernetes OIDC federation
to AWS STS**, using short-lived service-account tokens and separate scoped IAM
roles for each workload purpose and regional recording writer. Trust must bind
the approved cluster issuer, exact namespace/service account and audience.

Publishing **only OIDC discovery metadata and public signing keys** is an
accepted public-endpoint exception. Keep Kubernetes APIs, Latch, OpenBao and
administrative interfaces private. Metadata hosting, authenticated publication,
signing-key rotation and workload token injection remain to be designed.

OpenBao unseal authentication must work while sealed. DFW-loss recovery needs an
independent authentication path; its mechanism remains open. Validate initial
acquisition and automatic refresh with every selected backend and plugin; no
long-lived IAM access-key fallback is selected. See D021 for network boundaries,
recovery requirements and operational costs.

## Kubernetes target credentials

[D018](../decisions/kubernetes-cluster-credentials.md) selects Cloud Environments
as the future source of upstream Kubernetes credentials. Kubernetes will be a
Cloud Environments cloud type; Latch will retrieve temporary cluster credentials
and refresh them in Warpgate before expiry. Latch retains user grant, RBAC,
revocation and audit responsibilities. Customer clusters do not need connectivity
to OpenBao for this design.

Latch now supports the shared grant API/CLI through an explicitly enabled
[test credential provider](../guides/kubernetes-access.md), including proxy-token
replacement and durable cleanup. The test-only cluster-admin controller is not
a production bootstrap policy. See [isolated acceptance evidence](../validation/reports/2026-12-09-kubernetes-grants.md).

Cloud Environments Kubernetes implementation is explicitly deferred. Its API
contract, initial trust/credential lifecycle, customer API reachability, gateway
credential delivery and failure behavior still need definition and validation.
The [Kubernetes POC](../lab/kubernetes-target-poc.md) is isolated feasibility
evidence; the Latch test-provider adapter validates the grant workflow, while
Cloud Environments support remains deferred.

Kubernetes API addressing through a management floating IP remains open under
[D019](../decisions/kubernetes-upstream-addressing.md). Compare gateway-scoped
DNS overrides with a Warpgate enhancement for a separate per-target connection
IP, preserving the original FQDN for upstream TLS verification and SNI. DNS adds
record/view lifecycle and caching dependencies; the enhancement adds development
and custom-build maintenance unless accepted upstream. Neither option is
selected or validated through Neutron. Define controller and credential-issuer
reachability separately from the regional gateway path.

## Availability and failure boundaries

| Failure | Design intent and limit |
| --- | --- |
| DFW API or state-service node | Local HA should preserve or restore control-plane service; select replica placement, safe database failover and recovery tests. Extra API replicas alone do not provide HA. |
| Regional gateway node | Reconnect through a surviving gateway is acceptable for SSH and RDP while the grant is valid. Connections need not migrate. Shared state, private ingress, egress identity and recording dependencies must also tolerate the node failure. |
| DFW-to-region connectivity | Regional management and PostgreSQL operations depend on this path. New sessions and reconnects cannot proceed when required DFW authorization or database services are unavailable (D015). Existing-session behavior remains to be tested. |
| LDAP/TACACS+ node or replication fault | D025 selects two active-active LDAP nodes and two active TACACS+ instances. Use only eligible directory paths; deny dependent requests when freshness cannot be established. Async changes may lag; independent expiry and recovery reconciliation are required but unvalidated. Existing sessions need device-specific testing. |
| Entire DFW datacenter | The central control plane is unavailable. Regional gateways do not replace grant, policy, identity or signing services. New sessions and reconnects depend on DFW and stop when required services are unavailable (D015). Target safe control-plane recovery within 24 hours and at most five minutes of PostgreSQL data loss; archive disruption may exceed that data-loss target because writes continue with alerts. Recovery location and procedures remain open in D007. Existing-session survival depends on gateway, database, credential and recording dependencies and must be tested. |
| Entire target-region datacenter | Its gateway group and local targets may be unavailable. Other regional groups remain scoped to their own regions; cross-region target failover is not selected. |
| Required AWS services in us-west-2 | Accepted availability dependency under D022; no initial cross-region recovery. DFW RTOs require usable AWS dependencies. Continue database/OpenBao operations and alert for backup-only lag, accepting RPO exposure. Mandatory recording remains required; validate buffering/capacity and fail-closed session behavior. KMS/STS failures may block restart, unseal or credential refresh. Existing-session survival is not guaranteed. |

This baseline provides node HA, not control-plane HA across datacenters.
[D007](../decisions/management-site-recovery.md) accepts a 24-hour control-plane
recovery time (RTO) and five-minute PostgreSQL recovery point (RPO) target for
DFW loss, with continued writes and alerts during archive lag. Recovery-site
preparation, procedures and data-loss objectives for other state remain open.
The former cross-site zero-loss guarantee in
[D012](../decisions/control-plane-state-durability.md) is superseded; zero loss
of acknowledged changes after destruction of DFW is not established by this topology.
The earlier three-site and less-than-50-ms RTT planning assumptions are preserved
as history in [D011](../decisions/datacenter-selection.md), not active requirements
for a distributed control-plane quorum.

## Gateway shared state

[D015](../decisions/gateway-state-postgresql.md) selects **one shared HA PostgreSQL deployment in DFW**,
managed by **CloudNativePG in the DFW Kubernetes cluster**, with a separate
database and dedicated credentials for each regional Warpgate group. All nodes
within a group share its database. Regional groups remain independent Warpgate
deployments; sharing PostgreSQL infrastructure does not combine their application
databases or introduce cross-region Warpgate peer connectivity. Use private database
connectivity with verified TLS and restrict each group to its own database.
These databases belong to the Control network with restricted access, as does
Latch's authoritative database. On 2026-12-10, a **dedicated Latch database and
credentials on this same PostgreSQL deployment** were accepted. Regional gateway
roles cannot access Latch's database or other groups' databases; Latch database
roles cannot access Warpgate databases. Gateway administration uses separately
authorized gateway APIs. Keep runtime, migration and administrative roles scoped.
AWS S3 remains the shared recording store.

Warpgate's [clustering documentation](https://warpgate.null.page/clustering/)
specifies a shared PostgreSQL or MySQL database, a common credential-encryption
key within the group and peer connectivity. PostgreSQL is the selected backend;
validate the selected deployment against its Warpgate version. Latch's
authoritative grant/policy store remains logically separate while sharing this
PostgreSQL deployment. Migrating Latch's SQLite-backed stores requires substantial
application and coordination work: validate transactions, concurrent API replicas,
grant/account lifecycle coordination and recovery before claiming application HA.

Central hosting reduces the database fleet to operate, at the cost of a shared
DFW/WAN dependency. Separate databases still share the service's outage,
maintenance, resource and physical backup/recovery boundary, including Latch's
database. Define connection and resource budgets to protect Latch from gateway
load; database separation alone does not isolate resource exhaustion. Separate database
credentials limit each regional group to its own database, but do not provide
independent infrastructure failover or physical recovery. Regional HA databases were considered and
not selected because they add significant database operations in every region.

Loss of required DFW authorization or database services prevents new sessions
and reconnects, even when regional gateways and targets remain healthy. This
availability tradeoff is accepted. Do not provide autonomous regional or cached
admission during isolation. Database placement alone does not enforce this
policy: verify the case where DFW authorization is unavailable while Warpgate's
database and previously configured access remain available.

Reaffirmed on **2026-12-13**: retain one writable primary and two standbys,
rather than active-active database writes. Concurrent API and gateway instances
all write through the primary. Predictable grant/revocation ordering, the
accepted interruption-and-reconnect policy and lower operational complexity
favor this model. Multi-writer replication would add conflict handling,
partition recovery and application/migration compatibility work without a
measured capacity requirement. See the [D015 rationale](../decisions/gateway-state-postgresql.md#single-primary-versus-active-active-writes).
The shared deployment remains the baseline; separate single-primary HA clusters
are only a future option if measured capacity or isolation needs justify them.

CloudNativePG is the accepted production PostgreSQL HA tooling choice. On
2026-12-10, the layout was accepted as **one primary and two standbys on separate
DFW worker nodes with independent storage**. Enforce node separation and validate
storage failure domains; separate volume claims alone are insufficient. Supported
operator/PostgreSQL versions, storage technology and physical placement, safe
promotion implementation, endpoint failover, backups and recovery tests remain
to be selected. D015 accepts synchronous commits durably flushed on the primary
and at least one standby, with **writes paused when synchronous replication or
safe promotion cannot be established**. No automatic asynchronous fallback or
unsafe forced promotion is allowed. The failover-quorum implementation remains
an explicit open decision: the reviewed CloudNativePG 1.28 documentation labels
that feature experimental. Automatic promotion requires a selected, validated
safety mechanism; synchronous replication alone does not establish safe promotion
in every partition.
Existing-session and recording behavior during DFW/WAN loss remains unvalidated.

## Control-plane state durability

Persist acknowledged grant, revocation and policy changes in Latch's dedicated
database on the shared DFW HA PostgreSQL deployment. The accepted synchronous
acknowledgement and write-pause policy in D015 applies to Latch and Warpgate
databases alike. Safe promotion implementation, retries and idempotency still
require design and validation. Durable acknowledgement is separate
from completed session termination and target cleanup.

Site-disaster recovery targets and the archive-lag exception are accepted under
D007; backup tooling and recovery mechanisms remain open. See
[database recovery](database-recovery.md). Do not
carry the superseded cross-site commit requirement into this simpler baseline
without a new explicit decision and an explanation of its operational cost.
Recovery must reconcile expired/revoked grants and pending cleanup before
restoring access; restoring a backup must not silently resurrect permissions.

## Revocation enforcement

[D013](../decisions/revocation-enforcement.md) selects **best-effort session
closure with retries and no guaranteed termination deadline**. Retain the
existing central session-close approach; do not add authorization-refresh leases
or a local controller to impose a deadline. A guaranteed deadline was considered
and declined after reviewing the added complexity.

An existing SSH/RDP session may continue after its revocation is durably recorded
if the gateway is unreachable, termination fails or required dependencies are
unavailable. There is no guaranteed upper bound on that delay. Attempt closure
promptly and retry incomplete work after failures and recovery.

Expose durable revocation, session termination and target cleanup separately.
Monitor pending age and failures, preserve retries and reconcile after recovery.
Closing a Latch connection does not prove target processes or accounts were
removed. Grant expiry and mandatory recording remain requirements. Under D015,
new admissions and reconnects require available authoritative DFW services;
existing-session survival during isolation remains unvalidated.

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

## Recording playback

Actors request recording playback through the existing private DFW Latch API
over verified HTTPS TCP 443. The API authenticates the caller, checks recording
authorization and proxies the authorized recording to the caller. DFW playback
reads use controlled HTTPS egress to the approved S3 endpoints and a separate
server-side playback identity, scoped to the required recording prefixes and
read operations. This does not grant that identity upload, deletion or bucket
administration authority. Actors receive no S3 credentials or Warpgate
administrative access; the baseline does not deliver direct S3 playback links.

Playback adds bandwidth and request/streaming load to DFW and depends on the DFW
API, its authorization dependencies and S3 availability. Regional recording
uploads remain direct to S3. An unavailable playback path must not bypass
authorization or expose an alternate direct storage or gateway administration
path. This selects the placement and access path, not a separate playback
service or an implemented recording API.

Every caller requires explicit recording-review permission for the recording's
CMS account, including Rackspace actors viewing their own sessions. Neither session
participation nor a target-access grant confers that permission. The API checks
current review permission against the recording's trusted CMS account association;
a caller-supplied CMS account ID or S3 key cannot establish authorization. Original
target grant expiry does not confer or revoke the separate review permission.

Permission assignment and runtime mapping, ongoing-stream revocation behavior,
historical customer-ownership changes and detailed audit
details remain open in [D006](../decisions/warpgate-least-privilege.md). Validate
own-session and unauthorized CMS account denials, historical playback under current review
permissions, metadata lookup, recording format, replay rendering, range/stream
handling, concurrency limits and failure behavior with the selected backend
before production acceptance. Recording-review is a design permission; this
does not claim it is enforced by the current implementation.

### Downloads and packaged exports

One additional CMS-account-scoped recording-export permission covers both individual
downloads and packaged exports. Require current recording-review and
recording-export permissions for every included recording, including an actor's
own sessions. Downloads return one recording in its original stored format;
packaged exports contain selected recordings and associated CMS account, actor,
target, transport, timestamp and grant/session metadata. Preserve retained
originals. Exact format support and metadata mapping require validation.

The private DFW Latch API authorizes and delivers both actions with server-side
storage credentials. Audit the requester, CMS account, recording selection,
action, timestamps, authorization outcome and server-side completion/failure.
No S3 credentials or direct S3 delivery links are given to callers. Copies leave
Latch's control after delivery and cannot be recalled by permission revocation.
Export permission does not establish that contents are redacted; sensitive-data
redaction and the treatment of original and redacted copies are explicitly deferred in
[D008](../decisions/recording-secret-exposure.md).

Packaging multiple recordings adds DFW processing, bandwidth and potential
temporary-storage load. Limits, artifact protection/cleanup, interrupted or
deferred delivery and any background-job design remain open in
[D006](../decisions/warpgate-least-privilege.md#accepted-download-and-packaged-export-authorization).
These are accepted requirements, not implemented production endpoints.

## Database and recording-storage operations

The design must cover database provisioning, failure-domain placement,
replication and failover, access controls, encryption, backup and restore,
upgrades, monitoring and capacity. PostgreSQL managed by CloudNativePG is selected
for gateway state in DFW. D015 accepts synchronous replication and pausing writes
when replication or promotion safety cannot be established. Persistent storage,
failover-quorum implementation and
Latch grant-coordination changes remain to be designed; production HA is not
established by increasing API replica counts.

Database backups use **a separate private AWS S3 bucket and credentials from
session recordings**, accepted on 2026-12-10. Keep backup and recording access
separate, encrypt backups, and preserve recovery credentials/key access outside
DFW. The [database backup and recovery design](database-recovery.md) records the
accepted 35-day point-in-time recovery window, daily physical base backups and
continuous WAL archiving. Covered node failures target zero acknowledged data
loss and recovery within five minutes. S3 restores target at most five minutes
of PostgreSQL data loss and recovery within one hour when DFW is otherwise
usable, or within 24 hours for safe control-plane recovery after DFW loss.
**Continue writes and alert when S3 archiving falls behind**; the restore RPO
may then exceed five minutes. The local synchronous-replication and safe-promotion
write-pause policy remains in force. Backup tooling, immutability settings,
recovery-site preparation and measured validation remain open. Database backups
do not include all service keys/secrets.

Recording storage is also in operational scope. Use AWS S3 as the design
baseline. Include bucket and
access-policy management, encryption/key custody, retention and deletion,
monitoring, recovery, capacity/cost planning and the network path in the design.
The managed service option changes infrastructure ownership, not Latch's
responsibility for recording access and lifecycle.

Use one shared recording bucket with a distinct prefix for each regional gateway
group. All replicas in a group use that group's namespace; separate regional
workload identities must be restricted to their assigned prefixes by AWS access
policies. Prefix naming alone is not an authorization boundary. Grant only the
object and listing operations required by the validated recording backend; a
regional gateway identity must not access another group's recordings or change
bucket policies. Separately authorize playback and deletion. Authorizing Rackspace
actors to access recordings for a CMS account remains a Latch responsibility;
regional prefixes do not establish isolation between customer environments.

This shares bucket-level configuration across groups. D022 selects us-west-2
for the shared recording bucket. Exact object-key layout, identity delivery and
backend prefix support remain to be validated. Separate encryption keys per
gateway group are not selected; us-west-2 outages are an accepted dependency
without cross-region recovery in the initial baseline.

The current preference is to retain sessions and their recordings indefinitely.
The final retention policy remains open in [D009](../decisions/session-retention.md),
including data scope, archival, costs, access, key custody and any exceptions.
This preference does not establish configured retention or immutability.
Sensitive-data redaction is explicitly deferred as a decision point in
[D008](../decisions/recording-secret-exposure.md), including source prevention,
capture controls and original-versus-redacted delivery. Recordings and exports
may contain sensitive data; no sanitization is promised. Mandatory recording and
CMS-account-scoped recording-review/export permissions remain required.

Controlled outbound HTTPS to S3 public endpoints is accepted; private AWS
connectivity is not required for this baseline. Each regional gateway group
uploads directly through controlled regional egress, without relaying recordings
through DFW. Playback follows the separate
[DFW API path](#recording-playback).
It does not remove the regional gateways' DFW control-plane and database
dependencies or establish the five-second active-recording durability bound.
The bucket must remain private and recordings encrypted. The detailed design
must address:

- Verified TLS and restricted TCP 443 regional egress to approved S3 endpoints;
  enumerate any additional identity or encryption-service endpoints separately.
  Define egress enforcement, DNS/address updates and failover behavior.
- Encryption at rest for S3 objects, local recording/scratch storage and backups.
  [D024](../decisions/storage-encryption-keys.md) selects customer-managed
  SSE-KMS with a dedicated recording key, separate from backup and OpenBao seal
  keys. Exact policies, key administration, recovery and rotation remain to be
  designed and tested; local scratch encryption implementation remains open.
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
Include cross-regional object-access and listing denial, and verify that the
recording backend can operate within its assigned prefix without broader access.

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

For every proposal that adds significant complexity, explicitly identify the
new components, implementation and operational burden, failure modes and simpler
alternatives. This design preference was clarified on 2026-12-07. Do not present
additional machinery as a routine detail or an accepted requirement.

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
- [DFW management-site failure and recovery](../decisions/management-site-recovery.md),
  including recovery-site preparation, protected backups, connectivity to every
  region and validation of the accepted recovery targets.
- [PostgreSQL failover-quorum implementation](../decisions/gateway-state-postgresql.md#open-decision-failover-quorum-implementation):
  select and validate a supported promotion-safety mechanism. The write-pause
  requirement is accepted; using CloudNativePG's failover-quorum feature is not.
- [OpenBao HA and recovery](../decisions/openbao-ha-recovery.md): three DFW Raft
  members, AWS KMS auto-unseal and a dedicated prefix/credentials in the shared
  backup bucket, five-minute snapshots, 35-day retention and recovery targets
  are accepted, together with continuing operations and alerting during backup
  lag. Three-of-five recovery-share custody is accepted. Select custodians and
  independent share storage and AWS recovery authentication, then implement and test
  custody, backups, alerts, node failover and safe site recovery.
- [Secret exposure in session recordings](../decisions/recording-secret-exposure.md),
  explicitly deferred: redaction and original-versus-redacted delivery, including
  Bash/PowerShell, SSH automation, RDP and raw recording copies.
- [Session and recording retention](../decisions/session-retention.md), with
  indefinite retention as the current preference and final policy still open.
- [Observability platform and telemetry topology](../decisions/observability-platform.md):
  OpenTelemetry-based tooling, Datadog or a combination; collection topology,
  backend placement and telemetry-outage behavior remain open.

These choices remain open; production designs should reference their decision
records rather than assume an option has been selected.

# D001: Network requirements and boundaries

Status: **Open**. Centralized DFW control-plane placement and regional HA gateway
groups are confirmed under [D014](centralized-control-plane.md); network design
and validation remain outstanding.

## Decision to make

Define the purpose, membership, reachability and operational requirements of
each network used by Latch. The names below describe logical boundaries.
Dedicated routed Control subnets in DFW and each region, and dedicated regional
Gateway ingress subnets, are accepted below. Physical segmentation for the
target-facing boundaries remains to be designed.

Actors are Rackspace operators (Rackers) and Rackspace-developed applications
and automation. Rackspace customers do not use Latch. Customer environments
contain managed targets; CMS accounts identify their ownership and authorization
boundaries. See the [shared definitions](../definitions/README.md).

## Current behavior

The [lab architecture](../lab/architecture/infrastructure.md) defines concrete
subnets, routes and firewall rules. Warpgate carries SSH sessions; the APIs
coordinate access. The lab's addressing and single-host layout are acceptance
fixtures rather than a production network specification.

## Confirmed production baseline

The Latch control plane runs on Kubernetes in DFW with local node HA. Each
regional datacenter hosts its own HA gateway group, scoped to associated devices,
VMs and physical servers. Each region is one datacenter with no multiple
availability zones. DFW coordinates regional customer OpenStack environments;
OpenStack itself already exists.
Gateways must be able to reach Neutron floating IPs and device management IPs
directly through routed connectivity. For OS targets, Neutron DNAT then carries
the connection into the customer network.

This connectivity does not exist yet. The production design must define the
required networks and access policies without provisioning OpenStack itself.
Direct reachability is a requirement, not permission for unrestricted traffic
between management and customer networks.

Gateway-facing floating IPs and device management IPs must be unique across
regions and customers within the management routing domain. Customer private IPs
may overlap behind Neutron DNAT; their routes must not be imported into that
shared domain as ambiguous destinations.

Use allocations from carrier shared address space `100.64.0.0/10`
(`100.64.0.0` through `100.127.255.255`) for gateway-facing floating IPs and
device management IPs. The user's intended `100.64.x.x` addresses fall within
this range; exact subnet sizes and regional allocations have not been selected.
This does not reserve the entire `/10` for Latch. See the
[IANA special-purpose address registry](https://www.iana.org/assignments/iana-ipv4-special-registry/iana-ipv4-special-registry.xhtml)
and [RFC 6598](https://www.rfc-editor.org/rfc/rfc6598.html).

Coordinate allocations with provider IPAM and existing shared-space uses.
Allocation must account for cluster node, pod, service, corporate, VPN and
regional infrastructure ranges and preserve unambiguous forward and return
paths. Keep these prefixes within the controlled provider management routing
domain and prevent their advertisement to the public Internet.

Still to decide: management address allocations, pool enforcement details and
the HA behavior described below.

## Accepted gateway grouping

Use a separate HA gateway group in each target region's datacenter. Give each
regional group distinct egress identities
and firewall rules restricting its target reachability to that region. Every grant
requires authorization of the Rackspace actor for the target and its CMS account;
a regional route does not authorize access to every customer environment in that region.

Alternatives considered were one shared pool spanning all regions, regional
pools, and dedicated customer pools. Regional pools were selected to constrain
each pool's permitted network reach while keeping the number of pools tied to
regions rather than customer count. Dedicated customer pools are not the
baseline.

This is an accepted design direction, not implemented or validated production
isolation. Pool selection, gateway management credentials, network policy and
egress enforcement must preserve that boundary. Regional placement and DFW
HA PostgreSQL for shared gateway state are selected under
[D015](gateway-state-postgresql.md). TACACS+ and LDAP are centralized in DFW as recorded
below. On 2026-12-07, Kubernetes clusters in each region were selected to host
the regional gateway groups. These are regional clusters, not one stretched
cluster. Shared versus dedicated clusters, platform ownership, CNI, private
load balancing and HA egress implementation remain open. Stable regional
target-facing egress IPs are required as recorded below. Keep the gateway
Control, actor-ingress and target-facing policies distinct regardless of how
the Kubernetes networking implementation attaches workloads to networks.

## Accepted availability scope

HA covers node failures in the DFW control plane and each regional gateway group.
Evaluate rack, power and network separation within each single-datacenter region.
The control plane is not highly available across datacenters. Entire DFW loss
requires the still-open recovery plan in [D007](management-site-recovery.md).
The former cross-site guarantee in [D012](control-plane-state-durability.md) is
superseded by D014. D007 accepts a five-minute PostgreSQL site-loss RPO target
and 24-hour safe control-plane recovery target, with continued writes and alerts
when S3 archiving falls behind; archive disruption may exceed the RPO target.

The detailed design must cover failure domains for gateway pools, APIs and
required supporting services, including state and networking dependencies.
Replica counts, placement across nodes and available infrastructure failure
domains, remaining capacity after failure, ingress and egress failover, and grant
coordination remain to be designed and tested. A regional
gateway pool's distinct egress identity must not introduce a single point of
failure that defeats the accepted HA scope.

Interruption followed by reconnect is acceptable for SSH and RDP sessions on a
failed gateway. Reconnect through a surviving gateway requires a still-valid
grant, with expiry and revocation enforced and no failure-induced extension of
access. Grant state must survive gateway failover. The implementation and
failure tests must demonstrate this contract. Abrupt gateway/node failure may
lose at most five seconds of trailing SSH/RDP recording data; the mechanism and
validation remain open in
[production planning](../production/README.md#recording-durability).

The DFW disaster recovery plan must meet the accepted targets in D007, define
data-loss objectives for other state, and cover protected state, alternate
private ingress and recovery connectivity to regional administration and required
services. New sessions and reconnects stop when required DFW authorization or
database services are unavailable (D015). Existing-session survival remains
unvalidated; regional gateway HA alone does not establish it.

## Confirmed actor ingress boundary

Actor ingress to the Latch API and SSH/RDP gateways is private only. Rackers
connect through the corporate network or VPN. Application, Ansible and other
SSH automation actors also have private connectivity; public Internet ingress
is not required.

Private connectivity does not itself authorize a grant or session. The traffic
matrix must distinguish actor-facing API and transport listeners from service
administration endpoints. Private ingress implementation, client source ranges,
load balancers and administrative access policies remain to be designed.

The [Gateway ingress requirements](../production/gateway-ingress-network.md)
carry this baseline into a separate network design. On 2026-12-07, shared
regional actor entry points were accepted for humans, applications and automation,
with separate actor identities and permissions. Approved private actor networks
may reach all regional actor entry points; actor permissions and grants control
target access. Production actor-facing ports were accepted on 2026-12-07:
HTTPS TCP 443 for the private DFW API, SSH TCP 22 and native RDP TCP 3389 for
regional gateways. Deny all other actor-initiated ingress to Latch endpoints;
administration and service dependencies follow separate Control policies.
Also accepted on 2026-12-07: actors may reach only published private API and
gateway service endpoints, with direct access to Kubernetes node and pod
addresses denied even on the published service ports. Latch platform administration
and recovery access remains a separate deferred decision; actor access does not
authorize that administrative path.
Exact approved source ranges, NAT identities, listener addresses, backend
mappings and client trust across replicas remain open.
Dedicated Gateway ingress subnets in each region were also accepted on
2026-12-07, separate from Control and target-facing network boundaries.
Ingress CIDRs, routing and implementation products remain open; this choice
does not require extra pod interfaces or separate human/automation subnets.

## Confirmed target access boundary

Target management access is restricted to Latch and explicitly approved
management and break-glass systems. Racker workstations must not have direct
access to target management endpoints, including Neutron floating-IP forwarding
endpoints and network-device management IPs. Actors use Latch's authorized
access path.

The traffic matrix must identify the permitted Latch components and source
addresses for session transport and account lifecycle operations, and each
approved management or break-glass exception. A route to the management network
does not authorize access to every target or port. The enforcement mechanisms,
exception ownership and break-glass authentication and auditing remain to be
designed.

## Accepted target destination policy separation

Accepted on 2026-12-08: use separate destination address groups and firewall
policies for OS targets and network devices in each region. OS access uses
approved Neutron floating IPs and DNAT; device access uses approved management
IPs. Keep permitted target listeners distinct, including Windows RDP permission
that does not extend to network devices. Device-to-TACACS+ remains its own
explicit Control policy.

The same regional gateway group may serve both groups. This selects policy
separation, without requiring separate gateway clusters, interfaces, VLANs,
VRFs or egress subnets. Physical segmentation, exact group membership and rule
ownership remain open. See the
[Target management requirements](../production/target-management-network.md).

## Accepted stable regional target-facing egress IPs

Accepted on 2026-12-08: each regional gateway group requires a small, fixed set
of distinct target-facing egress IPs that remain stable through gateway pod or
node replacement. Target-network source allowlists must not need to change
when those workloads move. Scope the addresses to the group's approved regional
destinations and gateway workloads; account for any Neutron source translation
at each enforcement boundary.

HA egress implementation remains an explicit open decision under
[D016](kubernetes-networking.md#open-ha-egress-implementation-decision).
Test egress-component failover, forward/return paths and preservation of source
restrictions; connection interruption followed by authorized reconnect is
acceptable. This does not select an egress product, require fixed pod addresses
or assign source addresses for Control traffic.

## Accepted target-side ports and exceptions

Accepted on 2026-12-08: default to SSH TCP 22 for Linux, Windows and network
devices, and native RDP TCP 3389 for Windows only. Use only the transports
supported by the target and authorized grant. Nonstandard target ports require
explicit approval reflected in both target inventory and firewall policy;
arbitrary inventory edits do not authorize additional ports. Deny other
gateway-to-target traffic. Device AAA and other approved infrastructure flows
retain their separate policies.

For OS paths, record the Neutron forwarding port and translated target listener
separately when they differ. Actor-facing standard ports remain unchanged.
Exception ownership, workflow and enforcement mechanisms remain open in the
[Target management requirements](../production/target-management-network.md).

## Accepted external management-access enforcement

Accepted on 2026-12-08: management-access restrictions must be enforced outside
the managed target, beyond the control granted to an actor administering that
target. Host/device firewalls supplement the external controls where practical.
This applies to source, destination and port restrictions for VM, physical-server
and network-device management paths, including Ironic-backed servers. Customer
application traffic retains its own policies.

The requirement is accepted. OpenStack/network platform operators own external
enforcement for OpenStack targets under the resource split below; mechanisms,
named teams and network-device enforcement ownership remain open.
It does not select an appliance or controller or require per-grant firewall
automation. See the
[Target management requirements](../production/target-management-network.md#accepted-external-management-access-enforcement).

### Open external enforcement implementation and ownership

- Identify and validate suitable external enforcement points for OpenStack VMs,
  physical/Ironic servers and network devices; do not assume one mechanism
  covers every target path.
- Assign responsibility for configuration, group membership, exceptions,
  updates, monitoring, drift detection and recovery.
- Define Latch's integration privileges and any automation, plus enforcement
  availability and failure behavior. Validate that a target administrator
  cannot alter the outer access boundary with the privileges granted by Latch.

OpenStack external enforcement belongs to platform operators under the accepted
resource split below. Implementation, named teams and network-device enforcement
ownership remain open. Establish available infrastructure capabilities before
adding components.

## Accepted dedicated regional management floating-IP pools

Accepted on 2026-12-08: require dedicated regional Neutron management floating-IP
pools, separate from customer public floating-IP pools. Allocate from approved
regional `100.64.0.0/10` ranges, preserving uniqueness across regions/customers
and separation from device management allocations. Reachability is private and
restricted to associated regional gateways and explicitly approved management
and break-glass systems; Neutron DNAT reaches customer OS targets.

Accepted on 2026-12-08: use a shared regional management external network and
floating-IP allocation pool across customer projects/routers, allocating
distinct floating IPs per project/router. Sharing the network/pool does not
permit an individual floating IP to span independent projects or routers and
does not require a network stretched across datacenters. See the
[network-sharing model and diagram](../production/openstack-network.md#accepted-shared-regional-external-network-and-pool).

Exact subnet/router layout and numeric pool sizing/limits remain open;
resource ownership and capacity growth/exhaustion follow the accepted policies
below.
Project external-network RBAC alone does not enforce service-only
mutations; validate the roles/policies below separately. Allocation does not
authorize permanent forwarding or replace actor/grant checks.

## Accepted management floating-IP authorization

Accepted on 2026-12-08: restrict management floating-IP allocation,
release/deletion, association/reassociation/disassociation and forwarding-rule
operations to scoped Latch service identities and explicitly approved
management/break-glass identities. Customer self-service identities must not
perform these operations on management-pool addresses. Required region/project
and resource scoping must preserve trusted target and customer boundaries.

Exact OpenStack roles, policies, project placement, credential arrangements and
detailed operational procedures remain open within the accepted resource split
below. Validate compatibility with the existing
authorization model, including inherited tenant permissions, and test denial of
customer and out-of-scope service mutations. This accepts the authorization
requirement without claiming deployed enforcement.

Accepted on 2026-12-08: share management floating IPs within each regional
customer project/Neutron router, replacing the earlier one-IP-per-target
reservation. Reserve distinct stable external ports per enrolled OS target and
transport through unenrollment and dependent cleanup. Forwarding and owned
access rules follow grants and account-management cleanup dependencies. Retain
a shared address while any target still reserves ports on it; release/reuse
requires all dependent reservations and cleanup to be resolved. Port exclusions,
pool sizing and allocation implementation remain open. See the
[OpenStack network requirements](../production/openstack-network.md#accepted-management-address-allocation-lifecycle).

Accepted on 2026-12-08: use TCP 1024–65535, with explicit exclusions, for
external forwarding on management floating IPs. Permit only assigned mappings
from approved regional gateway egress IPs, following grant and cleanup
dependencies. Target listeners remain SSH TCP 22 and Windows RDP TCP 3389;
actor-facing listeners retain their accepted standard ports. The range does
not authorize unused ports or reserve gateway/node ephemeral source ports.
Exact exclusions, enforcement and capacity validation remain open in the
[forwarding requirements](../production/openstack-network.md#accepted-external-forwarding-port-range).

## Accepted target replacement and network-change policy

Accepted on 2026-12-08: enroll a replacement server as a new target and retire
the old enrollment, subject to dependent cleanup before endpoint reuse. A router
change within the same customer/project requires target identity, ownership and
routing revalidation and safe endpoint updates; it does not by itself require
full re-enrollment or blanket grant revocation. Access still requires valid
grants and verified mappings to the intended, authorized target. Preserve
project/router-scoped sharing and other targets' endpoint/cleanup dependencies.

An actual customer ownership transfer remains an open decision under
[D003](certificate-authority-scope.md#vm-transfer-between-cms-customer-environments),
including grants, temporary accounts and CA trust. Detection, verification
timing, in-flight operations and recovery procedures remain open. See the
[network-change requirements](../production/openstack-network.md#accepted-target-replacement-and-network-change-policy).

## Accepted management floating-IP capacity and exhaustion policy

Accepted on 2026-12-08: allocate additional floating IPs per project/router
during target enrollment when existing addresses reach validated port/rule
capacity, subject to configurable per-project/router limits and available
regional pool/quota capacity. If required capacity is exhausted, reject new
enrollment and alert operators while preserving existing endpoint reservations.
Keep reservations stable between grants; release/reuse still requires
unenrollment and dependent cleanup. Numeric limits must follow deployed
Neutron capacity testing, rather than the TCP port range alone.

Numeric limits, pool sizing, port exclusions, allocator implementation and
detailed operational procedures remain open. The allocator adds durable reservation,
quota, concurrency and reconciliation work; this is a planning decision, not
evidence of implementation. See the
[capacity policy and validation requirements](../production/openstack-network.md#accepted-capacity-growth-and-exhaustion-policy).

## Accepted OpenStack resource ownership

Accepted on 2026-12-08: OpenStack/network platform operators own external
networks, subnets, regional address pools, customer routers, routing, quotas and
external management-access enforcement for OpenStack targets. Latch consumes
the existing customer network topology and uses scoped service identities to
allocate/release management floating IPs, reserve stable target endpoints and
manage grant/account-cleanup-dependent forwarding. Creating or changing routers
and other platform-owned topology or enforcement policy is outside Latch's
service permissions.

Named teams, detailed runbooks, escalation arrangements, exact authorization
mechanisms and enforcement products remain open. Network-device external
enforcement ownership remains a separate decision. Validate both permitted
Latch operations and denial of platform-resource changes. See the
[resource ownership matrix](../production/openstack-network.md#accepted-openstack-resource-ownership).

## Accepted direct regional recording uploads

Each regional HA gateway group uploads recordings directly to approved AWS S3
public endpoints through its region's controlled HTTPS egress, using verified
TLS over TCP 443. A DFW recording relay or DFW egress transit is not required.
Recordings remain encrypted and the bucket private. Explicitly enumerate any
required DNS, workload-identity and key-service dependencies; this decision does
not authorize unrestricted Internet access.

Regional refers to the gateway deployment location. AWS destination region,
exact object-key layout, identity delivery, key custody and HA egress
implementation remain to be selected. Playback follows the accepted DFW API
path below. PostgreSQL backups use a separate private S3 bucket and credentials
under [D015](gateway-state-postgresql.md); other service-state backup destinations
remain open. Regional gateways still depend on DFW control services and
their databases. Direct S3 upload alone does not meet the five-second
active-recording durability requirement; mandatory recording remains unchanged.
See [recording operations](../production/README.md#database-and-recording-storage-operations).

## Accepted shared recording bucket isolation

Use one private encrypted S3 recording bucket shared by regional gateway groups,
with a distinct prefix and scoped workload identity per group. All HA replicas
within a group use its assigned prefix. Enforce object and listing access in AWS
policies; prefix naming alone provides no authorization. Regional gateway
identities must not access other groups' recordings or administer bucket policy.
Separately authorize playback and deletion. Latch must still check each Rackspace
actor's recording permissions for the relevant CMS account.

Validate recording-backend prefix support, minimum required operations and
cross-regional access denial before production acceptance. Bucket-level settings
are shared. AWS region, exact key layout, credential delivery, encryption-key
scope remain open; no separate bucket per group is required. Playback follows
the accepted DFW API path below.

## Accepted DFW recording playback path

Actors request playback through the private DFW Latch API over verified HTTPS
TCP 443. The API authenticates and authorizes recording access, reads from the
shared S3 bucket through controlled DFW HTTPS egress and proxies the recording
to the caller. Use a separate server-side read identity scoped to required
prefixes; playback does not authorize upload, deletion or bucket administration.
Actors receive no S3 credentials, direct S3 playback links or Warpgate
administrative access.

This adds playback bandwidth and streaming load in DFW and depends on DFW API,
authorization and S3 availability. It does not reroute regional recording
uploads through DFW or select a new playback service. Every caller requires
explicit recording-review permission for the recording's CMS account,
including actors viewing their own sessions. The API checks current permission
against trusted recording metadata; session participation and target grants
confer no review permission. Target grant expiry does not confer or revoke the
separate review permission. Permission assignment and mapping, ongoing-stream
revocation, historical customer-ownership handling, export delivery mechanics,
audit details and backend compatibility remain open in
[D006](warpgate-least-privilege.md). Validate authorization denials, recording-ID
and object-key binding, own-session and unauthorized CMS account denials, historical
playback under current review permissions, streaming/replay and dependency failures before
production acceptance. See the [playback design](../production/README.md#recording-playback).

Downloads and packaged exports also use the private DFW Latch API and controlled
DFW HTTPS reads from S3. One additional CMS-account-scoped recording-export
permission covers both actions; require current review and export permissions
for every included recording. Actors receive no S3 credentials or direct S3
delivery links. Audit requests, authorization and server-side delivery outcomes.
Account for packaging load, protected temporary artifacts and cleanup without
assuming a new background service. See
[D006](warpgate-least-privilege.md#accepted-download-and-packaged-export-authorization).

## Networks to evaluate

| Logical network | Purpose and flows to define |
| --- | --- |
| Client network | Private actor access to grant APIs and gateway ingress through the corporate network, VPN or application/automation private connectivity. This network is outside Latch's provisioning scope today. |
| Gateway ingress network | Dedicated subnets in each region for private-only actor-to-gateway SSH TCP 22 and native RDP TCP 3389 entry points, separate from Control and target-facing networks. Define CIDRs, listener addresses and source restrictions without public Internet ingress. |
| Control network | Dedicated routed subnets in DFW and each region for API, orchestration, gateway administration, databases, credential and AAA service traffic; administrative access and dependencies such as Identity, inventory, DNS and time services. Component placement and restricted database access follow the decisions below. |
| Target management network | Gateway-to-target SSH and native RDP, using stable regional egress IPs and separate OS and network-device destination address groups and firewall policies. Management-access restrictions require external enforcement beyond the target administrator's control. Platform operators own OpenStack external enforcement; network-device enforcement ownership remains open. Device-to-AAA follows an explicit Control policy. Physical segmentation, enforcement mechanisms, named teams and HA egress implementation remain open. |
| OpenStack external/provider network | Shared regional management external network and floating-IP pool across customer projects/routers, separate from customer public networks/pools. Allocate distinct floating IPs per project/router, with unique shared-space addresses, restricted private regional gateway reachability, Neutron DNAT and explicitly permitted return paths. Platform operators own topology, routing, quotas and external enforcement. Latch manages approved management floating IPs, endpoint reservations and dependent forwarding through scoped identities; approved management/break-glass access is separately governed. Share individual addresses only within each project/router, reserving distinct stable ports per enrolled target/transport from TCP 1024–65535 with explicit exclusions; forwarding follows grants and cleanup. Port exclusions, numeric pool sizing/limits, subnet/router layout, authorization implementation, named teams and runbooks remain open. |
| Tenant network | OS target reachability inside a tenant or project, including isolation and permitted gateway sources. Applies when a target resides in this boundary. |
| Recording and backup storage access | Regional gateway groups upload recordings directly through controlled regional HTTPS egress to approved AWS S3 public endpoints, with encrypted recordings and a private bucket; no DFW relay or DFW egress transit is required. DFW Latch API authorizes and proxies playback using separate read permissions and controlled DFW HTTPS egress to S3. PostgreSQL backups use a separate private encrypted AWS S3 bucket and credentials from recordings, through approved DFW backup workloads and controlled verified HTTPS egress. Recovery-location access and other service-state backup destinations remain open. Databases and their replication belong to the Control network, not a separate State network. Enumerate DNS, workload identity and encryption-key service dependencies separately. |
| DFW-to-region service traffic | Restricted authenticated gateway administration, OS account-management SSH through regional gateways and regional OpenStack API access. Regional device AAA requests reach DFW TACACS+; directory operations stay within DFW. Regional gateway SQL traffic crosses this boundary to the selected DFW HA PostgreSQL service, using private connectivity and verified TLS. No distributed control-plane quorum is selected. |

## Accepted Control subnet segmentation

Accepted on 2026-12-07: use dedicated **Control subnets in DFW and each region**,
rather than sharing existing infrastructure-management subnets. These are
separate routed subnets, not one Layer-2 network stretched across datacenters.
Permit only explicitly defined inter-site and service flows; subnet membership
does not grant unrestricted service or administrative access.

DFW hosts the centralized API/orchestration, databases, OpenBao/signing, LDAP
and TACACS+ service endpoints. Regional Control connectivity serves gateway
administration and restricted management SSH from DFW, plus gateway connections
to required DFW services. This does not move centralized services into regions
or introduce regional orchestration workers. Device AAA requests reach only
approved DFW TACACS+ endpoints through the defined target-to-Control boundary.

CIDRs, subnet sizing, routing, HA source identities, firewall ownership and
Kubernetes node/pod/service integration remain open. The accepted `100.64.0.0/10`
direction for target-facing addresses does not assign Control subnet ranges.
Dedicated subnets do not require every pod to have a secondary interface;
workload-level enforcement must complement subnet boundaries. This is a design
decision, not provisioned or validated connectivity.

On 2026-12-07, CNI and load-balancer selection were explicitly deferred to
[D016](kubernetes-networking.md). Continue with the implementation-independent
[Control requirements CN01–CN11](../production/control-network.md#control-network-requirements)
and service matrix. Stable private endpoints, bounded regional source identities,
isolation and failover behavior are requirements; they do not select products.

### Accepted isolation between regional gateway groups

Accepted on 2026-12-07: deny direct Control traffic between regional gateway
groups, including any DFW regional gateway group. Permit each group's explicit
connections to DFW central services and its own approved HA dependencies; these
permissions do not authorize access to another group. DFW must not provide
transit between gateway groups. Group-local peer traffic remains subject to
explicit rules for the selected HA configuration. Enforcement and negative
connectivity tests remain outstanding; see the
[service access matrix](../production/control-network.md).

## Accepted inter-datacenter Control encryption

Accepted on 2026-12-07: encrypt **all inter-datacenter Control traffic**, including
regional device AAA requests to DFW TACACS+. The requirement applies regardless
of private routing or carrier connectivity and covers supporting Control flows
whenever they cross a datacenter boundary.

Require confidentiality, integrity and authenticated cryptographic peers across
the inter-datacenter path. Application-protocol protection, network-layer
protection or an appropriate combination may satisfy this requirement; the
mechanism and termination points remain open. Preserve the service-specific
HTTPS, SSH, PostgreSQL and directory protections already required by the matrix.
This does not select a VPN, CNI, service mesh, mutual TLS or load-balancer product.

Do not fall back to unencrypted inter-datacenter connections when protection
fails. Validate normal operation and HA/failover paths, peer verification,
key/certificate failures and denial of unencrypted fallback. Device/platform
compatibility, key custody and rotation, encryption endpoint HA and performance
remain follow-up work under this decision, [D004](device-aaa-platform.md) and
[D016](kubernetes-networking.md). No encryption mechanism has been deployed or
validated by accepting this requirement.

## Accepted regional HA DNS and time services

Accepted on 2026-12-07: require local, highly available DNS and time services in
each region. DFW must not be their sole availability dependency. Approved
regional infrastructure can provide these services; no Latch-owned DNS or time
deployment is selected. Include DFW's own local DNS/time dependencies in its
control-plane HA design.

Define approved endpoints and upstream sources, required DNS zones and forwarding
paths, node time synchronization, failover, monitoring and clock accuracy/holdover
during inter-site isolation. Test individual service failure and loss of DFW
connectivity. Local endpoints alone do not establish independence from DFW if
all usable upstream paths still depend on it. Apply the inter-datacenter Control
encryption requirement to any supporting traffic that crosses datacenters.

This does not make regional Latch authorization, databases, signing or device
AAA independent of DFW. Providers, protocols/listeners and operational ownership
remain open; implementation and validation remain outstanding. See CN09 and B06
in the [service matrix](../production/control-network.md).

## Accepted external software repository access

Accepted on 2026-12-07: allow image pulls and software updates from explicitly
allowlisted external repositories. Internal registries/mirrors may be used but
are not mandatory. Use verified HTTPS and restrict access to the approved
image-pulling infrastructure, build/update workloads and nodes that need it.
This does not allow arbitrary Internet egress, repository access from every
runtime workload or public inbound services.

Define the permitted repository and supporting endpoints, including required
authentication, redirect and artifact-storage destinations, their owners and
the allowlist change process. Exact services, endpoints and enforcement remain
open. Verify approved access and denial of unapproved destinations before
deployment; this decision is not evidence of implemented egress filtering.
See B09 in the [Control service matrix](../production/control-network.md).

## Accepted Control network database boundary

Accepted on 2026-12-07: keep databases within the logical **Control network**
with restricted access, rather than creating a separate State network. This
covers Latch's authoritative grant/policy database and the DFW PostgreSQL
databases used by regional gateway groups. On 2026-12-10,
[D015](gateway-state-postgresql.md) selects one shared DFW CloudNativePG HA
PostgreSQL deployment, with a dedicated Latch database and credentials and
separate Warpgate databases and credentials per regional group. Database
permissions remain separate despite shared infrastructure; Latch and regional
Warpgate database credentials must not access each other's databases.

Control network membership does not grant database access. Define explicit
allow rules for authorized application services and regional gateway sources,
with database authentication and least-privilege roles in addition to network
restrictions. Require verified TLS for application and gateway database
connections. Each regional gateway group may access only its own database using
dedicated credentials; Latch services receive only the database permissions
needed for their functions. Ordinary actors and target devices receive no
direct database access.

Permit replication only between approved database members. Scope backup,
monitoring, migration and operator access separately to their required operations
and approved service or administrative identities. Detailed endpoints, ports,
Kubernetes policies, database permissions and validation remain to be designed.
This decision selects a logical boundary; it does not require an additional
pod interface or establish unrestricted routing between its members.

## Accepted Control network TACACS+ placement

[D026](tacacs-encryption.md) explicitly defers native TACACS+ over TLS versus
network encryption and records their tradeoffs. This does not defer or weaken
the mandatory inter-datacenter encryption requirement.

Revised on 2026-12-07: centralize TACACS+ in DFW within the **Control network**.
This supersedes the earlier same-day regional TACACS+ placement. Enrolled
regional network devices initiate AAA requests to approved DFW TACACS+ endpoints;
gateways continue to initiate SSH sessions to the devices. Scope AAA access to
enrolled device sources and authenticated device/service relationships, rather
than allowing every target or Control network member to use the service.

TACACS+ may reach only the directory and other explicitly required service
dependencies. Define device identity, credential custody, protocol protection,
HA endpoints, timeouts and failure behavior in the detailed design. LDAP is also
centralized in DFW as recorded below. Device AAA depends on DFW services and
inter-site connectivity; no regional AAA fallback or autonomous authorization
is selected. Retain the required DFW admission dependencies in D015. Effects on new logins,
command authorization and existing sessions require platform-specific testing.
D025 selects two active TACACS+ instances; exact endpoints remain open. This is a placement decision,
not evidence of a deployed HA service. Central placement reduces the number of
AAA deployments to operate but creates a shared DFW failure boundary. Routed
regional access does not require a shared Layer-2 network between datacenters.

## Accepted Control network directory placement

Revised on 2026-12-07: centralize the LDAP directory for temporary network-device
accounts in DFW within the **Control network**, alongside TACACS+. This
supersedes the earlier same-day directory-per-region decision. This directory
holds target accounts, not the corporate actor Identity service; actor
authentication and grant authorization remain centralized. Regional directory
deployments and cross-region replication are not selected. [D025](device-aaa-ha.md) subsequently selects two active-active OpenLDAP nodes
in DFW with independent storage, replication-health monitoring, stale/isolated-node
exclusion, independent expiry enforcement and recovery reconciliation. Exact
endpoints, eligibility/partition rules and safeguard implementation remain open.

Allow TACACS+ service identities only the directory authentication and
lookup operations required for AAA. Give the DFW credential/account-lifecycle
services separately scoped access to create, update and remove Latch-owned
temporary accounts and role membership in the centralized directory. The current
implementation leases accounts through OpenBao; this design does not require
direct LDAP write access from every API replica or from regional gateways.
Use distinct scoped service credentials and verified encrypted connections.
Ordinary actors, target devices and regional gateways receive no direct directory
access. Shared directory membership alone does not authorize access to every
region or device. Approved HA, backup, monitoring and operator flows need
separate rules.

Centralization avoids operating a directory in every region. Directory checks
and account-lifecycle operations stay within DFW; HA, patching, backup/restore,
credential rotation and monitoring remain operational responsibilities. No
autonomous regional admission is selected. Specify account expiry, cleanup retries and
recovery reconciliation without adding a guaranteed termination deadline.
D025 selects OpenLDAP and the replica topology; exact placement, endpoints, detailed ACLs and failure
tests remain open. These are design requirements, not deployed capabilities.

## Accepted OS account-management path

Accepted on 2026-12-07: use the regional gateways for Linux and Windows account
management. The path is **DFW Latch orchestration → the target region's gateway
→ the target's restricted `latch` SSH account → the protected account helper**.
Keep lifecycle decisions and retries in DFW; the gateway proxies management SSH
to its region's targets. This reuses the existing management flow and does not
introduce a regional orchestration worker or autonomous regional authorization.

Allow authorized DFW orchestration services to authenticate to the regional
gateway for management SSH and separately scoped gateway administration. Permit
the gateway's approved target-facing sources to reach restricted management SSH
on its region's OS targets. Target account operations use CA-authenticated SSH
and the forced account helper, not an unrestricted administrator shell. Keep
management admissions and credentials separate from actor admissions, verify
gateway and target host identities, and audit lifecycle actions against grants
and targets. Do not add a direct DFW-worker-to-target SSH route for this path;
approved independent management and break-glass exceptions remain separate.

Detailed management endpoints, ports, source restrictions, HA reconnection and
retry/reconciliation tests remain to be defined for production. An unavailable
gateway or target may delay account cleanup; retain best-effort revocation with
retries and no guaranteed termination deadline. Device directory account
management follows the separate scoped path within DFW described above.

## Service access matrix

Observability is an explicit open decision in
[D017](observability-platform.md). OpenTelemetry-based tooling, Datadog or a
combination remain candidates; backend placement and collection topology are
not selected. Do not finalize telemetry paths or authorize external telemetry
egress based only on the candidate list.

The [Control network service access matrix](../production/control-network.md)
records connection initiators, destinations, protocols, purposes and restrictions
for DFW, regional and supporting service flows. It includes the regional
gateway-to-DFW OpenBao signing dependency and separates gateway administration,
management SSH, database access and device AAA. It is a planning draft, not a
deployed firewall policy; exact endpoints, listeners and service identities
remain open.

Gateway database replication stays within DFW. D015 selects CloudNativePG with
one primary and two standbys on separate DFW worker nodes with independent
storage. Synchronous commits require the primary and at least one standby;
pause writes if synchronous replication or safe promotion cannot be established.
Storage implementation, failover-quorum implementation and exact HA endpoint
behavior still require design and validation. Gateway peer traffic must be inventoried
against the selected Warpgate configuration rather than assuming a full mesh.

## Deferred operator access decision

As of 2026-12-07, administration and recovery access to the Latch platform remains
an explicit decision point while service access is defined. Rackspace operators'
use of Latch for target access is separate. No bastion, administrative entry path
or recovery platform is selected. Define platform administrator identities,
authentication, destination permissions, audit and access during a Latch outage separately from runtime
service permissions. Coordinate gateway-specific controls with
[D006](warpgate-least-privilege.md); deferring this choice does not authorize
platform administration or recovery access through the service rules.

## Options to evaluate

Compare which logical boundaries need dedicated segments, which can share
infrastructure with explicit access controls, and which already exist in the
hosting environment. Evaluate direct routed target access versus an
adapter-managed forwarding path for applicable platforms. Keep transport proxying
at the gateway distinct from packet forwarding through network infrastructure.

## Follow-up work

- Complete the draft service access matrix with exact endpoints, ports, service
  identities, authentication, encryption and allow/deny policy for each flow.
- Define who owns each network, route and firewall policy; specify whether actors
  can reach service administration endpoints directly. Enforce the confirmed
  prohibition on direct Racker workstation access to target management endpoints.
- Define address allocation, routing, NAT and source preservation, return paths,
  overlapping address handling, name resolution and time synchronization.
- Define management access, outbound dependencies, recording/storage traffic,
  monitoring, capacity and failure behavior, including multiple gateways.
- Map Linux SSH, network-device SSH and Windows SSH/RDP onto the matrix.
  Identify requirements that depend on inventory or target platform integration.
- Specify acceptance tests for permitted flows, isolation, dependency outages and
  recovery, including denial of direct workstation access and verification that
  management exceptions are limited to approved sources and purposes. Keep lab
  test results separate from production evidence.

## Outcome

Centralized DFW control-plane placement, regional gateway placement, private actor
ingress, restricted target access and unique gateway-facing shared-space addresses
are confirmed. DFW HA PostgreSQL with a separate database per gateway group is
selected in D015. Dedicated routed Control subnets in DFW and each region are
accepted. Exact allocations, routing, enforcement, segmentation of other
boundaries, node HA behavior and DFW disaster recovery remain open. Record the
remaining network decisions and their rationale here, then update the
[production design](../production/README.md). Account lifecycle
and credential traffic depend on [D002](certificate-authority-scope.md) and
[D003](os-account-strategy.md).

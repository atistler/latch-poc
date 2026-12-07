# D001: Network requirements and boundaries

Status: **Open**. Cross-datacenter control-plane HA and target reachability are
confirmed; network design and validation remain outstanding.

## Decision to make

Define the purpose, membership, reachability and operational requirements of
each network used by Latch. The names below describe logical boundaries; they
do not yet require separate subnets, VLANs or physical networks in production.

## Current behavior

The [lab architecture](../lab/architecture/infrastructure.md) defines concrete
subnets, routes and firewall rules. Warpgate carries SSH sessions; the APIs
coordinate access. The lab's addressing and single-host layout are acceptance
fixtures rather than a production network specification.

## Confirmed production baseline

The Latch control plane must be highly available across management datacenters,
including API/policy, grant state, identity dependencies and signing services.
The earlier single-management-datacenter availability scope is superseded.
A third independent management datacenter is available. Service placement and
inter-site replication/quorum paths remain design work; measure actual latency,
jitter, bandwidth and loss before selecting synchronous state dependencies.
Use less than 50 ms RTT between each pair as the provisional planning assumption;
actual locations and validation remain open in [D011](datacenter-selection.md).
Each Rackspace target region is also a single datacenter with no multiple
availability zones within the region. Latch will serve OS targets in regional
customer OpenStack environments and network devices.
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

Use a separate HA gateway pool per target region. Independent Warpgate clusters
in target datacenters are now proposed; the earlier placement of all pools in
one central cluster is under revision. Give each regional pool distinct egress identities
and firewall rules restricting its target reachability to that region. Customer
authorization remains required for every grant; a regional route does not
authorize access to every customer in that region.

Alternatives considered were one shared pool spanning all regions, regional
pools, and dedicated customer pools. Regional pools were selected to constrain
each pool's permitted network reach while keeping the number of pools tied to
regions rather than customer count. Dedicated customer pools are not the
baseline.

This is an accepted design direction, not implemented or validated production
isolation. Pool selection, gateway management credentials, network policy and
egress enforcement must preserve that boundary. Regional pools group target
access; final physical placement and supporting services remain to be selected.

## Accepted availability scope

HA must cover node failures and failure of a management datacenter.
The earlier assumption of multiple availability zones within a Rackspace region
is withdrawn: each Rackspace region is a single datacenter. The revised
requirement places control-plane HA across datacenters, not across nonexistent
availability zones within a region. Evaluate rack, power and network separation
within each site as well. Identity, grant/policy state, signing/key custody and
their upstream dependencies must not remain available only in one management
site. Failover interruption and replication mechanisms remain open.
[D012](control-plane-state-durability.md) requires zero loss of acknowledged
grant, revocation and policy changes after any one management-site failure;
updates must pause when durable cross-site replication is unavailable.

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

The cross-site HA and disaster recovery plans must define recovery time and recovery point
objectives, recovery infrastructure, state restoration, dependency recovery and
restoration of private client and regional target connectivity. These details
remain open in [D007](management-site-recovery.md), including quorum, fencing,
partition handling and connectivity from surviving management deployments to
regional gateway administration and required regional services.

## Confirmed actor ingress boundary

Actor ingress to the Latch API and SSH/RDP gateways is private only. Rackers
connect through the corporate network or VPN. Application, Ansible and other
SSH automation actors also have private connectivity; public Internet ingress
is not required.

Private connectivity does not itself authorize a grant or session. The traffic
matrix must distinguish actor-facing API and transport listeners from service
administration endpoints. Private ingress implementation, client source ranges,
load balancers and administrative access policies remain to be designed.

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

## Networks to evaluate

| Logical network | Purpose and flows to define |
| --- | --- |
| Client network | Private actor access to grant APIs and gateway ingress through the corporate network, VPN or application/automation private connectivity. This network is outside Latch's provisioning scope today. |
| Gateway ingress network | Private-only actor-to-gateway SSH and native RDP access; define entry points and source restrictions without public Internet ingress. |
| Service management network | API, gateway administration, credential and AAA service traffic; administrative access and dependencies such as Identity, inventory, DNS and time services. |
| Target management network | Gateway-to-target SSH and native RDP; device-to-AAA connectivity where applicable. Determine whether OS and network-device management need separate boundaries. |
| OpenStack external/provider network | Provider or floating-IP reachability when using the OpenStack adapter. Determine whether this remains part of the production path. |
| Tenant network | OS target reachability inside a tenant or project, including isolation and permitted gateway sources. Applies when a target resides in this boundary. |
| State and recording storage access | Private database traffic, replication, backups and recording upload/recovery/playback. AWS S3 is the design baseline with controlled HTTPS egress to public endpoints, encrypted recordings and a private bucket. Enumerate DNS, workload identity and encryption-key service dependencies separately. |
| Cross-datacenter control-plane traffic | Authenticated and encrypted state replication, supported quorum/arbitration, service failover and private ingress steering. Define paths from each management site to regional gateway administration, identity, signing and required regional APIs, with partition and site-loss behavior. |

## Options to evaluate

Compare which logical boundaries need dedicated segments, which can share
infrastructure with explicit access controls, and which already exist in the
hosting environment. Evaluate direct routed target access versus an
adapter-managed forwarding path for applicable platforms. Keep transport proxying
at the gateway distinct from packet forwarding through network infrastructure.

## Follow-up work

- Produce a traffic matrix with source, destination, initiator, protocol, port,
  purpose, authentication, encryption and allow/deny policy for every required flow.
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

Cross-datacenter control-plane HA, private actor ingress, restricted target access,
unique gateway-facing shared-space addresses and regional gateway grouping are
confirmed. Gateway placement, detailed segmentation, HA behavior, site disaster
recovery and enforcement remain open. Record the
remaining network decisions and their rationale here, then update the
[production design](../production/README.md). Account lifecycle
and credential traffic depend on [D002](certificate-authority-scope.md) and
[D003](os-account-strategy.md).

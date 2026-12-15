# OpenStack external/provider network integration

This planning document defines Latch's requirements for existing regional
OpenStack environments under [D001](../decisions/network-requirements.md).
It does not provision OpenStack or establish production validation evidence.

## Accepted dedicated regional management floating-IP pools

Accepted on 2026-12-08: require dedicated regional Neutron floating-IP pools
for Latch management access, separate from customer public floating-IP pools.
Use approved allocations from `100.64.0.0/10`, with management floating IPs and
device management IPs unique across regions and customers in the management
routing domain. The entire `/10` is not reserved for Latch.

Regional gateways must reach the management floating IPs through private routed
connectivity. Neutron DNAT then reaches the approved server listener inside
the customer network. Customer private addresses may overlap; do not import
ambiguous tenant routes into the shared management routing domain.

Management reachability remains restricted to the associated regional gateways
and explicitly approved management and break-glass systems. Keep these pools
outside public Internet reachability. Allocation of a management IP does not
authorize an actor session or every port on the target.

The accepted network-sharing model is defined below. Exact CIDRs, subnet sizes,
router topology and detailed operational procedures remain open. Resource
ownership follows the accepted split below.
Address retention and project/router-scoped floating-IP sharing follow the
accepted lifecycle below.

## Accepted shared regional external network and pool

Accepted on 2026-12-08: use a shared regional management external network and
floating-IP allocation pool, with floating IPs allocated separately per customer
project/Neutron router. Multiple projects and routers may use the same regional
external network and draw distinct floating IPs from its pool. The management
network/pool remains separate from customer public floating-IP networks/pools;
this does not introduce a network stretched across datacenters.

Sharing the external network is distinct from sharing an individual floating
IP. Within each project/router, one floating IP may serve multiple enrolled
targets through distinct reserved external ports. A floating IP must not be
shared across independent customer projects or routers.

```mermaid
flowchart TB
    Pool["Regional management external network / floating-IP pool"]
    Pool --> A1["Customer A / Router 1: floating IP 100.64.1.10"]
    Pool --> A2["Customer A / Router 2: floating IP 100.64.1.11"]
    Pool --> B1["Customer B / Router 3: floating IP 100.64.1.12"]
    A1 --> TargetsA1["Targets behind Router 1: distinct external ports"]
    A2 --> TargetsA2["Targets behind Router 2: distinct external ports"]
    B1 --> TargetsB1["Targets behind Router 3: distinct external ports"]
```

Addresses and router counts above are illustrative. Customer private addresses
may overlap behind DNAT; management floating IPs remain unique in the shared
management routing domain.

Use project-scoped `access_as_external` RBAC to authorize external gateway and
floating-IP use. This is distinct from `access_as_shared`, which permits regular
port creation on the network. Review wildcard external-access policies rather
than assuming a newly marked external network is restricted. See the
[OpenStack network RBAC documentation](https://docs.openstack.org/neutron/2025.2/admin/config-rbac.html#allowing-a-network-to-be-used-as-an-external-network).

Project-level external access alone does not restrict floating-IP operations to
Latch service identities. Exact roles/policies must also enforce the accepted
[management floating-IP authorization](#accepted-management-floating-ip-authorization),
including denial of customer self-service mutations. Validate this on the
deployed OpenStack release/backend. Capacity growth and exhaustion follow the
[accepted policy](#accepted-capacity-growth-and-exhaustion-policy). Numeric
limits, provider subnet layout and allocator implementation remain open.

## Accepted OpenStack resource ownership

Accepted on 2026-12-08: separate platform networking responsibilities from
Latch's management floating-IP and forwarding lifecycle.

| Owner | Resources and responsibilities |
| --- | --- |
| OpenStack/network platform operators | Provide and operate external networks, provider subnets, regional address pools, customer routers, routing, quotas and external management-access enforcement for OpenStack targets. Own changes to customer network topology. |
| Latch | Allocate and release management floating IPs from approved pools, reserve stable target endpoints, and manage grant/account-cleanup-dependent forwarding through scoped service identities. Maintain durable allocation and reservation state and reconcile owned resources. |

Latch consumes existing, platform-provided customer network topology. Its
service permissions must not include creating or changing routers, external
networks, subnets, routing, quotas or the platform's external enforcement
policy. The platform owns the authorization configuration that permits only
the approved Latch operations; exact roles and policy mechanisms still require
validation. Explicitly approved management and break-glass identities retain
their separately governed access.

This accepts responsibility at the platform/Latch boundary. Named teams,
on-call and escalation arrangements, credentials, detailed runbooks, enforcement
products and integration mechanisms remain to be defined. Network-device
external enforcement ownership remains a separate open decision. This record
does not establish deployed permissions or change production infrastructure.

## Connection and enforcement requirements

- Use the regional gateway group's approved stable target-facing egress IPs.
  Document the source seen before and after any translation and verify return
  routing, including during HA egress failover.
- Apply the [Target management policies](target-management-network.md): separate
  OS/device destination groups, standard target-side ports with explicitly
  approved exceptions, and management-access enforcement outside the target.
- Keep floating-IP allocation, forwarding configuration, gateway admission and
  actor authorization distinct. Grant and account-cleanup lifecycle requirements
  still apply; assigning a dedicated pool does not authorize permanent forwarding.
- DFW orchestration accesses approved OpenStack APIs through the
  [Control service matrix](control-network.md). Session and account-management
  SSH/RDP traffic uses the regional gateway path.

## Open implementation and validation work

- Map the logical pools to supported regional Neutron resources, routing and
  allocation controls within the accepted ownership split. Define named teams,
  quota/capacity procedures and overlap checks with IPAM and existing
  shared-space allocations.
- Validate VM and physical/Ironic target paths independently, including DNAT,
  permitted gateway sources, external enforcement and return routing.
- Define allocation, association, forwarding and release procedures, including
  shared-grant dependencies, retries and cleanup failures. Validate that scoped
  Latch identities can manage only approved floating-IP/forwarding resources
  and cannot mutate platform-owned topology or enforcement policy.
- Test regional isolation, denial from unauthorized sources, approved listener
  mappings and absence of public Internet management reachability.

## Accepted management floating-IP authorization

Accepted on 2026-12-08: restrict management floating-IP operations to scoped
Latch service identities and explicitly approved management/break-glass
identities. This includes allocation, release/deletion, association,
reassociation/disassociation and creation, modification or deletion of forwarding
rules. Customer self-service identities must not perform these operations on
the management pools and their addresses.

Service identities must be scoped to the required regional/project resources
and operations. Authorizing a management identity does not authorize arbitrary
cross-customer reassociation or replace trusted inventory validation. Keep actor
identities distinct from the service identities performing network operations.

Exact OpenStack roles, policy mechanisms, project placement, credentials and
detailed operational arrangements remain open within the accepted resource
ownership split. Validate this requirement against the
existing OpenStack authorization model, including tenant roles and inherited
permissions; this is not evidence that the existing deployment enforces it.
Test permitted service operations and denial of customer self-service and
out-of-scope service operations across allocation, association and forwarding
lifecycle changes. Named teams and external enforcement products remain open;
platform operators own OpenStack authorization and external enforcement.

## Accepted management address allocation lifecycle

Accepted on 2026-12-08: use shared management floating-IP pools scoped to a
regional customer project/Neutron router. Reserve distinct stable external
ports per enrolled OS target and transport, retaining those endpoint
reservations between grants. This replaces the earlier one-IP-per-target
reservation baseline. It does not select one shared address across customers,
projects or routers.

Forwarding and owned access rules follow grant/account-management dependencies,
closing after the final relevant grant and cleanup operation. An allocated IP
or reserved port alone does not provide standing forwarding or an authorized
login. Free a target's ports only after unenrollment and dependent cleanup;
retain the shared floating IP while any target still reserves ports on it.
Never release or reassign an endpoint while old forwarding or cleanup
dependencies remain. Cleanup failures remain visible and retried; no guaranteed
termination or cleanup deadline is introduced.

### Accepted target replacement and network-change policy

Accepted on 2026-12-08: distinguish a replacement server, a router change within
the same customer/project, and a change in customer ownership. There is no
blanket requirement to re-enroll a target or revoke its grants for every router
change.

| Change | Required handling |
| --- | --- |
| Replacement server | Enroll the replacement as a new target and retire the old enrollment. Do not identify a replacement solely by a reused name or IP, or carry the old target's grants onto it. Old endpoint release/reuse remains subject to dependent cleanup. |
| Router change within the same customer/project | Revalidate target identity, ownership and routing, and safely update endpoint mappings and reservations as needed. Full re-enrollment and blanket grant revocation are not required solely because the router changed; grants still require normal authorization and validity checks. |
| Actual customer ownership transfer | The transfer procedure remains an explicit open decision under D003, including grants, temporary accounts and CA trust. Router revalidation alone does not authorize a customer transfer. |

The essential safeguard is that each management endpoint reaches the intended,
authorized target. Do not enable an unverified mapping or silently repoint an
old target's endpoint at a different server/customer. Reconcile old forwarding
and cleanup dependencies before endpoint release/reuse, and preserve other
targets sharing the floating IP. Replacement endpoints must respect the
accepted project/router scope; changing a router does not permit an individual
floating IP to serve independent routers simultaneously.

Platform operators own topology changes. Latch revalidates its inventory and
owned endpoint resources within the accepted service permissions. Detection
sources, verification timing, handling of in-flight operations, partial-failure
recovery and operational procedures remain open. No automatic migration
controller or guaranteed termination deadline is selected by this policy.

Validate replacement servers with reused names/IPs, same-customer router
changes, stale inventory, concurrent grants, partial endpoint updates and
cleanup isolation for targets sharing an IP. This is a planning requirement,
not evidence of implemented detection or production acceptance testing. See
[D003's customer-transfer follow-up](../decisions/certificate-authority-scope.md#vm-transfer-between-cms-customer-environments).

### Shared address and endpoint ownership

Neutron port forwarding can map different external ports on one floating IP
to different internal target addresses and ports. For example, external TCP
22001 and 22002 could each forward to TCP 22 on a different OS target. The
same floating IP and external TCP port cannot identify two target mappings
simultaneously. See the [OpenStack port-forwarding design](https://docs.openstack.org/neutron/latest/contributor/internals/ovn/port_forwarding.html).

Sharing requires validation of project/router constraints and coordinated ownership, port
allocation, grant dependencies and cleanup across all targets sharing an IP.
The floating IP must remain reserved while any sharing target still depends
on it. Existing forwarding code checks external-port conflicts, but this does
not establish end-to-end support or acceptance testing for a shared-IP pool.
Gateway-facing forwarding ports are distinct from actor-facing gateway
listeners and target-internal service ports. Use the accepted external range
below, with assigned mappings recorded in trusted inventory and network policy.

### Accepted sharing scope and considered alternatives

The project/router-scoped sharing model is the accepted production planning
baseline. Pool sizes, port exclusions, allocator implementation and detailed
operational arrangements remain open within the accepted resource ownership
split; acceptance does not establish deployed support.

Neutron's 2025.2 port-forwarding implementation requires an added forwarding
rule's router to match the floating IP's existing router. It rejects overlapping
external port ranges for the same floating IP/protocol. Validate the deployed
release/backend and project authorization before production deployment. See
[Neutron's forwarding implementation](https://github.com/openstack/neutron/blob/stable/2025.2/neutron/services/portforwarding/pf_plugin.py),
particularly `_check_router_match` and `_check_port_collisions`.

| Option | Reservation | Tradeoff |
| --- | --- | --- |
| Superseded baseline | One floating IP per enrolled target | Simplest address ownership; consumes addresses for idle targets. |
| Accepted baseline | Shared floating IPs within a customer project/router, with distinct stable ports per enrolled target | Fewer addresses, but requires persistent port reservations and shared-resource cleanup coordination. |
| Considered, not selected | Allocate floating-IP/port endpoints for access periods | Can reduce idle reservations further, but adds endpoint churn, concurrency and recovery work on the grant path. |

Example backend mappings on one shared floating IP; the targets must satisfy
the project/router constraints above:

| Gateway destination | Internal destination | Dependency |
| --- | --- | --- |
| `100.64.1.10:22001` | Target A, TCP 22 | SSH grants and restricted account-management cleanup |
| `100.64.1.10:22002` | Target B, TCP 22 | SSH grants and restricted account-management cleanup |
| `100.64.1.10:23002` | Target B, TCP 3389 | RDP grants |

These are reserved endpoint examples, not continuously installed forwarding
rules. Actor-facing regional gateway listeners remain SSH TCP 22 and RDP TCP
3389; internal target listeners remain TCP 22/3389. Network policy for the
accepted forwarding range must remain limited to assigned mappings,
approved management destinations and regional gateway egress sources.

Persistent reservations must also preserve the pool's intended router ownership
when no forwarding rules exist; Neutron clears `router_id` when the last rule is
deleted. Pool retirement and IP release must be coordinated across all users of
the address. Failed cleanup must not make a reservation available for reuse.

**Added complexity:** allocation needs durable unique port reservations,
coordination across API replicas, ownership checks during retries/recovery and
reference tracking for shared addresses. An IP/router failure affects multiple
targets. Stable reservations avoid adding a fresh allocation step to each grant,
but do not remove the need for reconciliation. Implementation remains open.

Current Latch inventory accepts configured forwarding ports, and forwarding
code checks external-port conflicts and removes owned rules. It does not
provide a shared pool allocator or production validation of this lifecycle.
Acceptance work must cover simultaneous grants, cross-target cleanup isolation,
crashes/retries, router changes, pool exhaustion and HA failover.

For Windows RDP, the current gateway requires the target certificate to validate
against the configured endpoint host: a floating-IP endpoint requires that IP
as a typed IP SAN. Sharing does not itself solve target certificate provisioning
or target identity verification. Confirm compatibility with the already
configured RDP certificates before production rollout; this planning baseline
does not introduce PFX delivery, alter target RDP configuration or permit TLS
verification bypass. See the [current configuration contract](../reference/configuration.md).

## Accepted external forwarding port range

Accepted on 2026-12-08: use TCP 1024–65535, with explicit exclusions,
for Latch-managed external forwarding ports on approved management floating
IPs. Keep internal target
listeners at SSH TCP 22 and Windows RDP TCP 3389, and actor-facing gateway
listeners at their accepted standard ports. The range bounds allocation; it
does not authorize every port in that range. Permit only assigned endpoint
mappings from approved regional gateway egress sources, subject to the accepted
grant and cleanup dependencies. Exact enforcement remains open under D001.

The range must be checked against existing platform port reservations and
capacity requirements before deployment. The accepted capacity policy below
governs additional floating-IP allocation; numeric limits remain open.

## Accepted capacity growth and exhaustion policy

Accepted on 2026-12-08: grow each project/router's allocation from the shared
regional management pool during target enrollment, within configurable limits.

- Reserve a stable endpoint on an existing floating IP when validated port/rule
  capacity permits. Allocate an additional floating IP for that project/router
  when existing addresses cannot accommodate the enrollment, subject to its
  configured limits and available regional pool/quota capacity.
- Apply configurable per-project/router limits. Set numeric limits using
  capacity testing of the deployed Neutron release/backend, accounting for
  reserved endpoints, port exclusions, forwarding-rule capacity and applicable
  quotas. The TCP range alone does not establish usable Neutron capacity.
- If required capacity is exhausted or the applicable limit is reached, reject
  the new enrollment and alert operators. Preserve existing endpoint
  reservations; do not reclaim them to admit another target. This policy does
  not itself revoke existing grants or bypass their normal authorization,
  recording and forwarding requirements.
- Keep endpoint reservations stable between grants. Growth occurs on the
  enrollment path; a grant uses the target's reserved endpoints. Release/reuse
  remains subject to unenrollment and dependent cleanup, as defined in the
  [allocation lifecycle](#accepted-management-address-allocation-lifecycle).

**Added complexity:** the shared allocator needs durable, atomic reservations
and coordination with Neutron allocation, quotas and retries across API
replicas. Reconcile partial failures without losing existing reservations or
making an incompletely enrolled target available for access. No allocator is
implemented or production-validated by this documentation decision.

Numeric thresholds, per-project/router limits, regional pool sizing, exact port
exclusions, alert delivery/escalation and allocator implementation remain open
within the accepted resource ownership split.
Acceptance testing must cover concurrent enrollments, configured limits,
regional address/quota exhaustion, partial allocation failures and recovery,
operator alerts, and preservation of existing reservations and endpoint values.

### Conflicts and capacity to validate

- A floating-IP/protocol/external-port combination can belong to only one
  mapping at a time. Exclude existing mappings and platform reservations;
  never adopt or overwrite an unrelated rule. The same external port number
  can be used on different floating IPs.
- Concurrent API replicas must claim reservations atomically in durable state,
  including ports reserved between grants when no Neutron rule exists. Current
  forwarding conflict checks alone do not provide this allocator.
- A gateway's ephemeral source port may have the same number as a floating
  IP's destination forwarding port without a conflict merely from numerical
  overlap. These are different endpoints. This allocation policy does not reserve the
  whole range in gateway/node operating-system settings or reuse management
  floating IPs as gateway egress addresses. See the
  [Linux local-port settings](https://docs.kernel.org/networking/ip-sysctl.html).
- Validate provider port policies, firewall/NAT behavior, existing associations,
  router constraints and per-project resource quotas. The 64,512 candidate TCP
  ports per address are an addressing upper bound before exclusions, not a
  demonstrated capacity of 64,512 Neutron rules or simultaneous sessions.
- Endpoint reuse must wait for dependent forwarding and account cleanup to
  complete. Apply the
  [target replacement and network-change policy](#accepted-target-replacement-and-network-change-policy):
  revalidate same-customer/project router changes, enroll replacement servers
  as new targets, and keep the customer ownership-transfer procedure open.

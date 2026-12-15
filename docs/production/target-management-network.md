# Target management network

This planning document defines gateway-to-target access under
[D001](../decisions/network-requirements.md). It records requirements for the
[production architecture](README.md), not deployed firewall rules or acceptance
evidence.

## Purpose and accepted baseline

Each regional HA gateway group reaches only its associated region's approved
OS and network-device targets. Actors connect through published private gateway
endpoints; they do not connect directly to target management addresses. DFW
orchestration uses regional gateways for OS account management rather than a
direct DFW-to-target SSH path.

Gateway-facing floating IPs and device management IPs are globally unique across
regions and customers, using approved allocations from `100.64.0.0/10`.
Customer private addresses may overlap behind Neutron DNAT. Allocation from
this range does not itself authorize access to a destination.

## Accepted destination address groups and firewall policies

Accepted on 2026-12-08: maintain separate destination address groups and firewall
policies for OS targets and network devices within each region.

| Destination group | Connection path | Permitted purpose |
| --- | --- | --- |
| OS targets | Regional gateway to approved Neutron floating IP, then DNAT to the server | Authorized SSH sessions, restricted SSH account-management operations, and native RDP where supported by the Windows target and grant. |
| Network devices | Regional gateway directly to approved device management IP | Authorized device SSH sessions. Device AAA follows its own explicit device-to-DFW TACACS+ policy. |

Rules must identify the approved gateway source identities, destination group
and approved target listeners. Allowing RDP to Windows targets
must not also allow RDP to network devices. Actor-facing standard listener ports
do not automatically determine target-side ports. Return traffic follows the
approved connection policy; this does not authorize arbitrary target-initiated
connections.

The same regional gateway group may serve both destination groups. This choice
does not require additional gateway clusters, separate gateway interfaces,
VLANs, VRFs or egress subnets. Physical segmentation remains open. Because the
same gateways may reach both groups, the policy separation does not fully
isolate them from compromise of a gateway authorized for both.

Broader network security zones were considered; the accepted scope is separate
destination address groups and firewall policies. Exact group membership, IPAM
integration, named teams, update procedures and enforcement products remain
open. Platform operators own OpenStack external enforcement; network-device
enforcement ownership remains undecided.
Network reachability never replaces actor, customer, target and grant checks.

## Related boundaries and required evidence

- Restrict target management access to Latch and explicitly approved management
  and break-glass systems. Ordinary actors receive no direct target route.
- Keep regional target access distinct from
  [Gateway ingress](gateway-ingress-network.md) and
  [Control service access](control-network.md). Device-to-TACACS+ is an explicit
  exception to target-to-Control denial; all inter-datacenter Control traffic,
  including device AAA, requires encryption.
- Test allowed target listeners in both groups and denial of unapproved
  destinations, cross-region access and unintended listeners. Verify that a
  rule for one destination group cannot broaden the other group's permissions.
- Document forward and return routing, Neutron DNAT and any source translation,
  so enforcement uses the source identity actually visible at each boundary.
- Validate account-management SSH independently from actor admissions and verify
  target SSH identity and Windows RDP trust. Group membership is not a credential.

## Accepted stable regional target-facing egress IPs

Accepted on 2026-12-08: require a small, fixed set of target-facing egress IPs
per regional gateway group. These approved source addresses remain stable
through gateway pod or node replacement, keeping target-network allowlists
independent of changing pod/node addresses. Each regional group's set is
distinct and restricted to that region's approved destinations.

HA egress implementation is explicitly deferred under
[D016](../decisions/kubernetes-networking.md#open-ha-egress-implementation-decision).
The address requirement does not select an egress product, SNAT design,
appliance, routing protocol or fixed pod addresses. It also does not assign
Control or actor-ingress source addresses, or require separate source IP sets
for OS and device destinations.

Document the source identity visible at each enforcement boundary, including
any Neutron source translation. Test source-address stability, forward/return
paths and policy enforcement through pod, node and egress-component failure.
Existing SSH/RDP connections may be interrupted; reconnect must use an approved
source address and satisfy the normal grant, DFW-dependency and recording checks.
Do not bypass a failed egress mechanism by allowing arbitrary pod/node sources
or unrelated cluster workloads. Recovery objectives and address counts remain
open.

## Accepted target-side listener policy

Accepted on 2026-12-08: use standard target-side ports, with explicitly approved
exceptions for nonstandard ports.

| Target type | Default permitted target listener |
| --- | --- |
| Linux OS | SSH TCP 22 |
| Windows OS | SSH TCP 22 and native RDP TCP 3389, as supported by the target and grant |
| Network device | SSH TCP 22 |

Permit nonstandard target ports only when explicitly approved in target
inventory and firewall policy. An inventory value alone must not authorize
an exception. Record the target, transport and approved port consistently in
inventory, connection configuration and network policy; approval ownership and
the update mechanism remain open. For OS paths, document the gateway-facing
Neutron forwarding port and translated server listener separately if they
differ. Actor-facing listeners remain on their already accepted standard ports.

Deny other gateway-to-target traffic. This baseline includes no UDP RDP
permission or RDP permission for Linux/network-device destinations. Device AAA,
Control and other approved infrastructure flows retain separate policies. Test
standard listeners, approved nonstandard mappings and denial of unapproved ports
or inventory changes that lack an approved firewall exception.

## Accepted external management-access enforcement

Accepted on 2026-12-08: enforce management-access source, destination and port
restrictions outside the managed target. An actor granted administrator access
to a target must not gain control of its outer management-access boundary.
Host/device firewall rules are supplementary controls where practical.

Apply this requirement to OpenStack VMs, physical servers including
Ironic-backed targets, and network devices. A firewall or ACL configured only
inside the administered OS or device does not satisfy the requirement.
This concerns management access; customer application traffic follows its own
policies. Approved management and break-glass source exceptions remain explicit.

The requirement does not select a new firewall product or controller, or decide
whether Latch automates network-policy updates for each grant. Test allowed and
denied management paths and demonstrate that target administrator privileges
cannot remove the external restrictions. Validate each supported target path
instead of assuming that an OpenStack VM mechanism also covers physical servers.

### Open implementation and ownership decisions

Track these explicitly under
[D001](../decisions/network-requirements.md#open-external-enforcement-implementation-and-ownership):

- Select and validate external enforcement mechanisms for OpenStack VM,
  physical-server/Ironic and network-device management paths.
- Assign ownership of rule configuration, approved source/destination groups,
  exception approval, updates, drift detection and recovery.
- Define Latch's integration privileges and responsibilities, including any
  automation, plus enforcement availability and failure testing.

OpenStack/network platform operators own external enforcement for OpenStack
targets under the [accepted resource split](openstack-network.md#accepted-openstack-resource-ownership).
Mechanisms, named teams and network-device enforcement ownership remain open.
Availability of suitable existing infrastructure must be established before
adding components.

## Accepted management floating-IP pool separation

Accepted on 2026-12-08: require dedicated regional Neutron management floating-IP
pools, separate from customer public floating-IP pools. Use approved allocations
from `100.64.0.0/10` and retain the restriction to associated regional gateways
and explicitly approved management and break-glass sources. Pool allocation does
not authorize actor access or unrestricted forwarding.

Continue with [OpenStack external/provider integration](openstack-network.md).
Accepted on 2026-12-08: share the regional management external network and
floating-IP pool across customer projects/routers, allocating distinct floating
IPs per project/router. Share individual management floating IPs only within
each customer project/Neutron router. Reserve distinct stable external ports per enrolled OS target/transport
until unenrollment and dependent cleanup, retaining shared IPs while any target
reserves ports on them. Forwarding follows grant and account-management
dependencies. External forwarding uses TCP 1024–65535 with explicit exclusions;
permit only assigned mappings from approved regional gateway egress IPs.
Allocate additional IPs during enrollment when existing addresses reach
validated port/rule capacity, within configurable per-project/router limits.
On exhaustion, reject new enrollment and alert operators, preserving existing
reservations and stable endpoints between grants. See the
[accepted capacity policy](openstack-network.md#accepted-capacity-growth-and-exhaustion-policy).
Exact subnet/router layout, routing, port exclusions, numeric pool sizes/limits,
implementation and detailed runbooks remain open. Platform operators own the
networks, subnets, pools, routers, routing, quotas and external enforcement;
Latch owns management floating-IP allocation/release, endpoint reservations and
dependent forwarding through scoped service identities. Latch consumes existing
topology and cannot create or change routers or platform enforcement policy.
Dedicated pools do not themselves select new customer interfaces, a particular
router topology or permanent management forwarding.

Replacement servers require a new target enrollment and retirement of the old
enrollment, with dependent cleanup before old endpoint release/reuse. Router
changes within the same customer/project require identity, ownership and
routing revalidation and safe endpoint updates, without mandatory full
re-enrollment or blanket grant revocation solely for that change. Customer
ownership-transfer procedures remain open. See the
[network-change policy](openstack-network.md#accepted-target-replacement-and-network-change-policy).

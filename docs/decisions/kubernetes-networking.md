# D016: Kubernetes CNI, private load balancing and HA egress

Status: **Open**. Explicitly deferred on 2026-12-07 while network requirements
are defined. HA egress implementation was explicitly deferred on 2026-12-08.
No CNI, load-balancer or egress product is selected by this record.

## Decision to make

Select Kubernetes networking and private service exposure for DFW and regional
gateway clusters, including HA target-facing egress. The CNI, load balancer and
egress implementation are separate choices; one product need not provide all
three. Establish which capabilities the hosting platform supplies before
adding Latch-specific components.

## Requirements and accepted boundaries

- The central control plane remains in DFW. Regional Kubernetes clusters host
  their own regional HA gateway groups; no stretched cluster is selected.
- Use dedicated routed Control subnets with explicitly permitted service flows.
  Deny direct Control traffic between regional gateway groups and transit
  between them through DFW.
- Provide stable private gateway service endpoints, bounded regional source
  identities, workload isolation and recovery through pod/node failure.
- Each regional gateway group requires a small, fixed set of distinct
  target-facing egress IPs, stable through pod/node replacement. Preserve
  destination and workload restrictions through egress-component failure.
- Preserve distinct Control, actor-ingress and target-facing policies. Do not
  authorize unrelated cluster workloads through broad subnet or NAT exceptions.
- All inter-datacenter Control traffic, including device AAA, requires encryption
  under D001. Support authenticated protection and deny unencrypted fallback
  through normal operation and failover. Encryption mechanisms and termination
  points remain open; this does not require the CNI or load balancer to supply
  inter-datacenter encryption.

The detailed [Control requirements and service matrix](../production/control-network.md)
under [D001](network-requirements.md) are the starting acceptance criteria.
The [Gateway ingress](../production/gateway-ingress-network.md) and
[Target management](../production/target-management-network.md) requirements
also inform product selection.

## Open HA egress implementation decision

Stable regional target-facing egress IPs are an accepted requirement, not an
implementation selection. Decide how the platform provides those source IPs
without introducing an unaddressed single point of failure. Define component
ownership, address allocation, failover detection and recovery, forward/return
routing, source translation and integration with datacenter enforcement.

Evaluate platform-provided capabilities before adding controllers or appliances.
The selected mechanism must restrict use of approved source IPs to authorized
regional gateway workloads. Test pod/node replacement and egress-component
failure, including denial of fallback through unapproved source addresses.
Existing sessions may be interrupted; reconnection must retain normal grant
and mandatory-recording checks. Address counts and numeric recovery objectives
remain open. This target-facing requirement does not select Control egress IPs.

Operational complexity must be explicit: any additional egress controller,
appliance or routing integration needs ownership, monitoring, upgrades and a
tested failure/recovery procedure.

## Follow-up work

Evaluate service exposure for HTTPS and native SSH/RDP, source-address behavior,
network-policy enforcement, routing/NAT, failover, observability and integration
with datacenter networking. Define private address allocation, ownership,
upgrades, health checks, supported versions and failure tests.

Call out significant operational complexity: new controllers, routing protocols,
egress appliances or certificate systems require ownership, monitoring and
recovery procedures. Do not assume a service mesh, per-pod secondary interfaces,
public endpoints or a new regional orchestration agent.

## Outcome

Selection remains open. Continue defining network behavior without making the
requirements depend on a particular CNI, load-balancer or egress product.

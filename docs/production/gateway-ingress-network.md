# Gateway ingress network

This planning document defines the actor-facing SSH/RDP boundary for the
[production architecture](README.md), under
[D001](../decisions/network-requirements.md). It carries forward accepted
requirements and records unresolved choices. It is not a deployed network or
production validation report.

Actors are Rackspace operators and Rackspace-developed applications and
automation. Customer environments contain the managed targets; Rackspace
customers do not use Latch. See the [shared definitions](../definitions/README.md).

## Purpose and accepted baseline

Actors obtain grants through the private DFW Latch API, then connect to the
target region's private gateway entry point. The regional HA gateway group runs
on Kubernetes and proxies the session to an authorized target in that region.
Interactive session transport does not traverse the DFW Latch API.

- Human actors connect from approved corporate networks or VPN connectivity.
  Application, Ansible and other automation actors have approved private
  connectivity. No public Internet ingress is required.
- Actor-facing transports are SSH and native RDP. Browser RDP is outside the
  current scope. A target and grant must support the requested transport.
- Production actor listeners are HTTPS TCP 443 on the private DFW Latch API,
  and SSH TCP 22 / native RDP TCP 3389 on regional gateways. Deny all other
  actor-initiated ingress to Latch endpoints.
- Actors may reach only published private API and gateway service endpoints.
  Deny direct actor access to Kubernetes node and pod addresses.
- Private reachability is not authorization. Session admission must bind the
  authenticated actor to the correct target, transport and valid grant.
- Human, application and automation actors share regional actor entry points,
  with separate actor identities and permissions. Grants and transport policy
  remain actor-specific; a shared endpoint does not imply shared credentials.
- Approved private actor networks may reach every regional actor entry point.
  Actor permissions and grants control access to targets after network admission.
- Actors cannot directly access target management addresses or gateway
  administration. Gateway administration and restricted OS account-management
  SSH remain separate Control policies, even if infrastructure is shared.
- Every SSH/RDP actor session requires recording. There is no unrecorded
  emergency actor path.
- Each region requires dedicated Gateway ingress subnets for actor-facing
  endpoints, separate from Control and target-facing network boundaries.
- Regional node failure may interrupt SSH/RDP sessions. Reconnect through a
  surviving gateway is acceptable while the grant remains valid and required
  DFW services and recording are available. Session migration is not required;
  cross-region target failover is not selected.

## Requirements to carry into the detailed design

| ID | Requirement | Required evidence / remaining detail |
| --- | --- | --- |
| GI01 | Provide stable, private regional entry points in dedicated Gateway ingress subnets, separate from Control and target-facing networks, for authorized actor SSH/RDP connections. Backend pod/node replacement must not require clients to discover new pod addresses. | Test subnet isolation, private DNS/service addressing and reconnection after replacement. Names, CIDRs, addresses and enforcement mechanisms remain open. Target-facing `100.64.0.0/10` allocations do not assign ingress addresses. |
| GI02 | Restrict ingress to approved private actor sources and published listeners: HTTPS TCP 443 for the DFW API, SSH TCP 22 and native RDP TCP 3389 for regional gateways, with return traffic for established connections. Approved actor networks may reach every region's actor listeners; actor permissions and grants control target access. Deny public sources and all other actor-initiated ingress to Latch endpoints. | Define corporate/VPN and application/automation source identities, routing/NAT and rule ownership. Test approved sources reaching all regions, denial of unapproved sources and denial of unpublished ports/protocols. Backend listener mappings remain to be defined. |
| GI03 | Restrict actors to published private API and gateway service endpoints. Deny direct actor access to Kubernetes node and pod addresses. Keep actor access distinct from gateway administration and Control dependencies. Neither private routing nor a shared listener grants administrative operations. | From approved actor networks, test permitted service endpoints and denial of direct node/pod access, including access to otherwise permitted ports on those addresses. Test that actor identities cannot access administrative APIs, account-management admissions, databases, LDAP or signing services. Resolve implementation gaps under D006. |
| GI04 | Encrypt actor-to-gateway transport and verify gateway identity. Define trusted SSH host identities and RDP certificate trust across replicas and failover; do not silently accept changed or untrusted identities. | Test approved client trust, invalid certificates/host keys, key rotation and replica failover. Certificate custody and replica identity strategy remain open. |
| GI05 | Preserve region, target, transport and actor authorization through ingress routing. A shared address or private route cannot authorize access to another customer environment or grant. | Test denial of target access with actor, CMS account or region mismatches, invalid/expired grants, and reconnect admission. Approved actor-network reachability to every region is permitted; target authorization is still required. Confirm no direct actor-to-target path. |
| GI06 | Support the accepted node-HA model without an unaddressed ingress single point of failure. Active connections may be lost and re-established; automatic retry cannot bypass authorization or recording. | Test endpoint/backend failure, reconnection with a valid grant, and denial when required DFW services or recording are unavailable. Existing-session behavior under DFW outage remains unvalidated. |
| GI07 | Make ingress behavior diagnosable with actor/session correlation and source context where available. Do not trust caller-supplied source metadata or log credentials in network telemetry. | Identify where source translation occurs and how trusted routing components supply context. Observability tooling/topology remains open in D017. |

These requirements do not select a CNI, load balancer, transport-termination
product, client authentication mechanism or new regional service. Those
mechanisms must satisfy the requirements and be validated with the selected
Warpgate version. Existing implementation behavior is not proof of production
enforcement.

## Boundary flows

| Initiator | Destination | Purpose and restriction |
| --- | --- | --- |
| Approved private actors | DFW private Latch API ingress | Grants, access coordination and authorized recording playback, downloads and packaged exports over HTTPS TCP 443; separate from native session transport. Recording delivery is authorized and proxied by DFW. Playback requires CMS-account-scoped review permission; downloads and exports require both review and export permissions for every included recording. Actors receive no S3 credentials or gateway administrative access. |
| Approved private actor networks | All regional gateway actor listeners | SSH TCP 22 and native RDP TCP 3389. Network reachability is permitted to every region; session admission requires actor permissions and a valid target/transport grant. Exact listener addresses remain open. |
| Regional gateway | Authorized target in the associated region | Proxied SSH/RDP under the target-management boundary, not a routed client-to-target connection. |

DFW gateway administration, management SSH, database access, signing and other
dependencies follow the [Control service matrix](control-network.md). Regional
gateways still require their approved DFW dependencies; private actor ingress
does not create autonomous regional authorization.

## Accepted shared regional actor entry points

Accepted on 2026-12-07: use shared regional actor entry points for humans,
applications and automation, with separate actor identities and permissions.
This selects shared ingress within each regional gateway group, not one gateway
pool spanning regions. Required SSH/RDP listeners retain their transport-specific
authorization. Network-source restrictions remain independent of actor permissions.

Shared endpoints reduce the number of addresses, DNS names and listener policies
to operate. Separate human and automation endpoints were considered for
independent network controls, but are not the selected baseline. Test that human
and automation identities cannot use another actor's admissions or permissions.

This choice does not require separate customer gateway groups or create an
automation bypass. Listener addresses, client compatibility,
address allocation, recovery/capacity targets and acceptance tests remain to be
defined. CNI/load-balancer selection stays open in
[D016](../decisions/kubernetes-networking.md), gateway least privilege in
[D006](../decisions/warpgate-least-privilege.md), and telemetry in
[D017](../decisions/observability-platform.md).

## Accepted all-region reachability from approved actor networks

Accepted on 2026-12-07: approved private actor networks may reach all regional
actor entry points. Actor permissions and grants control target access; network
reachability alone authorizes no target session. Source-to-region allowlists
were considered but are not required by the baseline, reducing the regional
source rules to maintain. The approved-source allowlist still applies.

Exact source ranges, NAT identities and rule ownership remain open under GI02.
Test reachability from approved sources to every region and denial of
unauthorized target sessions. This choice does not authorize Control traffic
between regional gateway groups or direct actor access to targets.

## Accepted dedicated regional Gateway ingress subnets

Accepted on 2026-12-07: each region requires dedicated Gateway ingress subnets
for its actor-facing endpoints, separate from Control and target-facing network
boundaries. Use these boundaries to apply approved actor-source and listener
restrictions. Shared infrastructure subnets were considered; dedicated ingress
subnets are the selected baseline, with subnet and firewall policy ownership
required in each region.

This choice concerns endpoint addressing and network policy. It does not require
separate human/automation subnets, per-customer endpoints, extra interfaces on
every pod or a particular CNI/load-balancer implementation.
CIDRs, routing, endpoint allocation and enforcement mechanisms remain open.

## Accepted production actor-facing listeners

Accepted on 2026-12-07: use standard production ports for approved actor sources.

| Destination | Actor-facing listener |
| --- | --- |
| Private DFW Latch API | HTTPS TCP 443 |
| Regional gateway entry points | SSH TCP 22 |
| Regional gateway entry points | Native RDP TCP 3389 |

Deny all other actor-initiated ingress to Latch endpoints. UDP RDP listeners
are not included in this baseline. Gateway administration and service dependencies
remain separate Control flows; these ports do not select their listeners or
change target-side ports. Backend mappings and client compatibility must be
validated with the selected gateway and ingress implementation. These are
production requirements, not evidence of a deployed configuration.

## Accepted actor endpoint exposure boundary

Accepted on 2026-12-07: actor networks may reach only published private API and
gateway service endpoints. Deny direct actor access to Kubernetes node and pod
addresses, including TCP 443, 22 or 3389 on those addresses. Publishing an allowed
port does not expose that port on every Kubernetes address.

Keep internal workload addresses outside actor-facing access policy while
preserving stable private regional endpoints under GI01. Enforce this boundary
for approved actor networks as well as unapproved sources. Authorized service
traffic follows its separate Control and target-facing policies. Latch platform
administration and recovery access remains deferred under D001/D006; actor
permissions do not authorize that path. CNI, load-balancer products, address
allocation and the precise enforcement mechanisms remain open.

## Remaining detail and next network

The accepted ingress baseline is sufficient to continue defining the Target
management network. Detailed ingress design still needs endpoint names and
addresses, source/NAT identities, client trust and key custody, implementation
selection, rule ownership and HA/security acceptance evidence under GI01–GI07.

On 2026-12-08, separate OS-target and network-device destination address groups
and firewall policies were accepted. Continue with the
[Target management network](target-management-network.md). Physical segmentation
remains open; this choice does not require separate gateway groups or Kubernetes
clusters.

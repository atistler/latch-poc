# D019: Kubernetes upstream connection address and TLS hostname

Status: **Open**. Explicitly deferred on 2026-12-09. Neither DNS overrides nor
a Warpgate connection-address enhancement is selected or implemented by this
record.

## Decision to make

Choose how a regional Warpgate gateway reaches a customer Kubernetes API through
a management floating IP while verifying the API's existing FQDN certificate:

1. Override hostname resolution within the gateway infrastructure.
2. Add a per-target upstream connection IP to Warpgate, independent of the
   hostname used for TLS verification and SNI.

This is separate from selecting Kubernetes CNI/load-balancer products in
[D016](kubernetes-networking.md) and the credential-provider boundary in
[D018](kubernetes-cluster-credentials.md). Customer API exposure, supported
Neutron topology and controller connectivity still require definition.

## Current behavior and evidence

Source inspection of Warpgate v0.31.1 (the Latch pin) and v0.32.0 found a
`cluster_url` but no separate Kubernetes target connection-IP or TLS-server-name
setting. The upstream client does not apply a per-target address override.
See the [v0.31.1 target options](https://github.com/warp-tech/warpgate/blob/v0.31.1/warpgate-common/src/config/target.rs#L381),
[v0.32.0 target options](https://github.com/warp-tech/warpgate/blob/v0.32.0/warpgate-common/src/config/target.rs#L552)
and [v0.32.0 upstream client](https://github.com/warp-tech/warpgate/blob/v0.32.0/warpgate-protocol-kubernetes/src/server/auth.rs#L502).
This is source inspection, not a live Neutron acceptance result.

The [current Latch adapter](../guides/kubernetes-access.md) requires approved
routes to the API and does not provision customer network paths. Existing
isolated acceptance does not establish either option as production-ready.

## Shared connection and security requirements

For illustration, assume the API certificate covers `api.customer.example`,
and an eligible private Neutron endpoint is `10.0.0.50:6443`:

| Setting | Illustrative value for either option |
| --- | --- |
| Warpgate upstream URL | `https://api.customer.example:16443` |
| Gateway TCP destination | `100.64.10.20:16443` |
| Neutron forwarding | `100.64.10.20:16443` to `10.0.0.50:6443` |
| Upstream TLS identity | `api.customer.example`, verified against the approved cluster CA |

Warpgate terminates the actor's TLS connection and establishes a separate TLS
connection to the customer API. Neutron forwards TCP without terminating TLS or
resolving the FQDN. DNS supplies an address, not a port; the approved external
port remains in `cluster_url`. A translated port does not require a different
certificate hostname.

Keep upstream certificate-chain and hostname verification enabled. Using the
floating IP as the URL hostname would instead require that IP in the certificate's
IP subject alternative names. A client kubeconfig's `tls-server-name` affects
the actor-to-gateway connection, not Warpgate's upstream connection. These
options do not alter actor authentication, grants, RBAC or recording policy.

The private endpoint must be supported by the actual Neutron topology; do not
assume every managed Kubernetes API can be exposed through floating-IP port
forwarding. Direct routed connectivity to the existing FQDN endpoint may make
either workaround unnecessary where approved routing is available.

## Options and tradeoffs

| Consideration | Gateway-scoped DNS override | Separate connection IP in Warpgate |
| --- | --- | --- |
| Mechanism | Resolve the existing cluster FQDN to its approved management floating IP within a gateway DNS view. Keep the FQDN in `cluster_url`. | Keep the FQDN in `cluster_url`; configure a separate TCP destination IP per target. Preserve the URL hostname for SNI, certificate verification and HTTP authority. |
| Warpgate changes | No upstream feature change is expected; validate the deployed resolver behavior. | Requires configuration/API/schema changes and upstream-client implementation, with compatibility and security tests. It is not an existing setting. |
| Operations | Own HA resolution, record publication, access controls, caching and reconciliation with inventory and Neutron reservations. | Own address validation, target updates and connection-pool/cache invalidation. Carry a custom build and rebase/test upgrades unless accepted upstream. |
| Scope and collisions | All clients sharing one DNS view see the same address for a hostname. Duplicate customer FQDNs with different destinations need separate views or another approach, adding significant complexity. | A correctly isolated per-target client can map identical FQDNs to distinct IPs. Verify that shared clients/pools cannot mix customer destinations. This does not solve controller or credential-issuer hostname collisions. |
| HA and changes | All gateway replicas need consistent answers. DNS TTLs, resolver caching and existing connections affect convergence. | All replicas need consistent target configuration. Updated settings must invalidate stale client/address state; established connections need defined handling. |
| Main benefit | Uses unmodified Warpgate and standard infrastructure capabilities. | Makes the intended destination explicit per target without changing shared DNS infrastructure. |
| Main cost | Adds another coordinated inventory/network dependency, especially at scale or with overlapping names. | Adds development, acceptance and ongoing release-maintenance work; relying on an upstream merge/timeline is uncertain. |

For DNS overrides, a dedicated gateway DNS view can use approved regional HA
DNS services and normal forwarding for other names. Its ownership, exact-name
scope and handling of both A and AAAA answers must prevent fallback to an
unapproved destination. No public or customer-wide DNS change is required.
[Kubernetes DNS configuration](https://kubernetes.io/docs/tasks/administer-cluster/dns-custom-nameservers/)
supports custom forwarding. Pod-level
[`hostAliases`](https://kubernetes.io/docs/tasks/network/customize-hosts-file-for-pods/)
are a simpler test option; updates to the pod template require pod replacement
and can interrupt sessions, making them less attractive for dynamic enrollment.

For the Warpgate enhancement, its HTTP library offers a
[per-client address mapping](https://docs.rs/reqwest/latest/reqwest/struct.ClientBuilder.html#method.resolve)
that could support the design. This is a candidate implementation technique,
not a verified patch. Define port handling, proxy behavior and denial of
unapproved fallback explicitly; do not disable TLS checks to achieve routing.

## Follow-up work and acceptance

- Establish the real customer API FQDN, certificate, stable private endpoint
  and supported Neutron path. Confirm whether duplicate FQDNs occur.
- Select an option only after comparing DNS ownership and lifecycle costs
  against Warpgate contribution/custom-build maintenance costs. Call out any
  additional resolvers, DNS views or controllers as operational complexity.
- Coordinate target enrollment, IP/port reservations, grants, forwarding and
  cleanup. A DNS answer or configured connection IP is not an authorization
  mechanism and must not leave forwarding active after required cleanup.
- Define connectivity separately for the Latch RBAC controller and future Cloud
  Environments credential issuer. A gateway-only DNS view or Warpgate-only
  feature does not make those clients reach the API automatically.
- Test trusted TLS with the original FQDN through port translation; reject a
  wrong hostname, untrusted CA or unapproved destination. Verify actor-facing
  TLS independently, along with grant/RBAC and recording behavior.
- Test multiple targets sharing one floating IP on distinct ports, overlapping
  private addresses, duplicate FQDNs if supported, all gateway replicas,
  restart/failover, stale DNS/configuration, endpoint changes and cleanup.
  Define and test failure handling without bypassing grant or TLS checks.

## Outcome

Both options remain open. No DNS override, Warpgate fork or Kubernetes target
Neutron provisioning is selected by this record. Continue using explicitly
configured approved routes for the existing test-provider adapter.

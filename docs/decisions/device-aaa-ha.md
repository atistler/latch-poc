# D025: Centralized LDAP and TACACS+ availability

Status: **Accepted** on 2026-12-13. Use two active-active OpenLDAP nodes and
two active TACACS+ instances in DFW, with the safeguards below. This is a
production design baseline; deployment and validation remain outstanding.

## Topology and placement

Run both LDAP nodes as writable multi-provider peers with continuous encrypted
replication. Place them on separate DFW Kubernetes workers with independent
encrypted durable volumes. Run two active TACACS+ instances on separate workers;
each must support the full expected load. Spread replicas across available rack,
power and storage failure domains and avoid concentrating AAA on one worker.
This provides local redundancy, not DFW-site independence.

Both TACACS+ instances use consistent version-controlled authorization rules
and scoped directory identities. Use OpenBao credential custody/delivery under
[D023](openbao-credential-delivery.md). Devices should use both approved private
TACACS+ endpoints through native server-group failover where supported; exact
endpoint publication, client compatibility and timeout/retry values remain open.
No dedicated TACACS+ load balancer is required by this baseline. All
inter-datacenter AAA paths still require encryption under D001; the mechanism
and termination points remain undecided. [D026](tacacs-encryption.md) records
native TLS versus network encryption, coverage limits and operational tradeoffs.

OpenLDAP is selected for the target-account directory. Use tac_plus-ng as the
working TACACS+ implementation under [D004](device-aaa-platform.md). Validate
its configuration and supported topology against these requirements rather than
assuming the two instances need no configuration or accounting-state coordination.

## Required replication and expiry safeguards

- Monitor replication progress, lag and peer connectivity; alert on degradation.
  Exclude a node known to be stale or replication-isolated from authentication
  and authorization lookup. Both TACACS+ instances and every client path must
  honor this exclusion; a pod liveness check alone is insufficient.
- Enforce temporary-account expiry in the authentication path independently of
  eventual LDAP account deletion or OpenBao lease-revocation retries. Carry the
  grant/account validity into the directory/AAA contract, validate trusted time,
  and deny missing/invalid expiry. Exact schema and enforcement implementation
  remain open; setting an LDAP attribute does not establish enforcement.
- Reconcile directory accounts and role memberships with current grants and
  OpenBao leases after recovery. Do not return a restored or stale node to
  service before validation and reconciliation. Protect against restoring
  deleted accounts, old privileges or expired credentials from backups.
- Document asynchronous propagation of creation, role changes and revocation.
  A recent deletion on one node may not yet be visible on the other; account
  creation may likewise be temporarily unavailable there. No immediate
  revocation or zero-loss directory failover guarantee is selected.

Two writable LDAP peers are not a consensus quorum. Continuous replication is
not synchronous commit. Distinguishing peer failure from partition, selecting
which endpoint may remain eligible, lag thresholds and safe return-to-service
rules need explicit implementation and tests. Do not automatically treat each
side of a partition as authoritative or equate a reachable LDAP port with current
authorization state. Availability may pause when freshness cannot be established;
no particular partition-arbitration mechanism is selected here.

## Failure behavior

| Failure | Required behavior and limit |
| --- | --- |
| One TACACS+ instance unavailable | Devices try the surviving instance using tested server-group behavior. An explicit authentication/authorization rejection must not trigger weaker access. |
| One LDAP node unavailable or stale | Use an eligible current peer only under the tested health policy. If no eligible peer can be established, deny dependent authentication/authorization and pause account lifecycle operations that cannot be completed safely. |
| LDAP replication partition | Exclude known stale/isolated authentication paths; apply the defined eligibility policy. Unresolved freshness/arbitration can interrupt service. Do not assume both sides can safely continue. |
| Both TACACS+ instances unavailable or regional connectivity to DFW lost | Deny new device logins and command authorization requests requiring AAA. No autonomous regional AAA or automatic weaker fallback. |
| OpenBao unavailable | Stop new LDAP leases. Existing accounts may remain usable until enforced expiry or cleanup; verify actual behavior and do not equate lease TTL with immediate deletion. |
| DFW site unavailable | Central device AAA is unavailable until recovery. Local replicas do not provide cross-site HA. |

Do not configure automatic local-account or permit-if-authenticated fallback on
the Latch access path. Separately approved break-glass access remains a separate,
open design. Existing SSH sessions may stay connected; per-command authorization
may deny further commands during an outage. Validate each device family. Mandatory
gateway recording and best-effort revocation under D010/D013 remain required;
there is no guaranteed session-termination deadline.

## Complexity and follow-up

Active-active avoids manual writer promotion but adds replication-health
enforcement, concurrent-update/conflict handling, time/expiry validation and
recovery reconciliation. These safeguards are implementation work, not default
behavior proven by enabling replication. Define supported write/retry semantics
for the OpenBao LDAP plugin and account lifecycle so conflicting updates cannot
silently restore access. Avoid introducing a new failover controller until its
need and operational cost are assessed.

[D027](ldap-backup-recovery.md) accepts five-minute full LDAP backups, 35-day
retention, a 15-minute backup RPO, one-hour safe restore with DFW usable and
inclusion in the 24-hour site-recovery target. Continue operations and alert
during backup lag, accepting possible RPO breaches. Eligible-peer failover
targets five minutes without a zero-loss guarantee. Backup implementation,
independent recovery and reconciliation tests remain outstanding; replication
is not a backup. Define TACACS+ configuration recovery, accounting
durability, endpoint publication, capacity and alert ownership. Test node loss,
partitions, stale reads, expiry, clock faults, concurrent updates, cleanup retry,
credential rotation, rolling maintenance and DFW recovery. Verify a revoked or
expired account cannot regain access after reconciliation and that cross-customer
or device role mappings remain denied. Production safeguards are not implemented
or validated by accepting this record.

Related: [D001](network-requirements.md), [D004](device-aaa-platform.md),
[D007](management-site-recovery.md), [Control network](../production/control-network.md).
Reference: [OpenLDAP replication guide](https://www.openldap.org/doc/admin26/replication.html).

# D015: Shared DFW HA PostgreSQL for Latch and regional gateways

Status: **Accepted** on 2026-12-07; the shared deployment with separate regional
databases was reaffirmed on 2026-12-09. The three-instance DFW layout was accepted
on 2026-12-10, together with the synchronous write-pause and safe-promotion policy
below. A separate Latch database and credentials on this same deployment were
accepted on 2026-12-10. AWS S3 database backups in a separate private bucket with
separate credentials from recordings were also accepted on 2026-12-10, together
with the retention/recovery targets and archive-lag policy linked below.
The single-primary/two-standby design was reaffirmed on 2026-12-13 for the
operational-simplicity rationale below. Failover-quorum implementation remains open.
Production design decision only;
deployment, admission enforcement and failure behavior remain unimplemented
or unvalidated.

## Decision and scope

Operate **one shared HA PostgreSQL deployment in DFW** for Latch authoritative
grant/policy state and Warpgate shared state, managed by
**CloudNativePG** in the DFW Kubernetes cluster. CloudNativePG is the accepted
production PostgreSQL HA tooling choice as of 2026-12-07. Give each regional
gateway group a separate database and dedicated database credentials.
All nodes in a regional group use that group's database; independent regional
groups do not share one Warpgate application database.

Give Latch its own database and dedicated credentials on this same deployment,
separate from every regional Warpgate database. Restrict Latch application roles
to required operations in the Latch database; regional gateway credentials must
not access it, and Latch database credentials must not access Warpgate databases.
Gateway administration remains through separately authorized gateway APIs.
Separate runtime permissions from schema migration and administrative roles.
The accepted synchronous acknowledgement and write-pause policy applies to all
databases on the shared deployment, including Latch's authoritative state.

This is a production design selection, not a completed migration. Latch's
SQLite-backed stores still require PostgreSQL migration and validation of
transactions, concurrent API replicas, grant/account lifecycle coordination and
recovery. Adding PostgreSQL infrastructure alone does not provide application HA.

Run **one primary and two standbys on three separate DFW Kubernetes worker
nodes, with independent storage**. Enforce node separation when scheduling;
separate persistent-volume claims alone do not establish independent storage
failure domains. The storage product, physical placement and capacity remain to
be selected and validated. This is HA within one datacenter, not site recovery.

Each regional gateway group remains an independent Warpgate deployment. Sharing
PostgreSQL infrastructure does not combine regional gateway groups or require
Warpgate peer connectivity between regions. Group nodes share their group's
credential-encryption key; database credentials are separate for each group.

Use private, restricted database connectivity with verified TLS. Limit each
group's database role to its own database and required operations. Account for
database creation, schema migrations and runtime permissions separately in the
detailed design. AWS S3 remains the shared recording store.

Store database backups in **a separate private AWS S3 bucket with credentials
separate from session recordings**. Require encryption and restricted backup and
recovery access; recording identities do not gain access to database backups.
Retain 35 days of point-in-time recovery using daily physical base backups and
continuous WAL archiving. Target zero acknowledged data loss and recovery within
five minutes for covered node failures; for S3 restore, target at most five
minutes of PostgreSQL data loss and recovery within one hour when DFW is otherwise
usable, or within 24 hours for safe control-plane recovery after DFW site loss.
Continue writes and alert if S3 archiving falls behind, accepting that the
five-minute restore RPO can be exceeded. The local synchronous-replication and
safe-promotion write-pause policy remains unchanged. See
[accepted database backup and recovery targets](../production/database-recovery.md).
Bucket/identity configuration, backup tooling, recovery-site preparation and
validation remain outstanding; accepted targets are not measured guarantees.

The databases belong to the logical **Control network**, with restricted access,
as confirmed on 2026-12-07 in [D001](network-requirements.md#accepted-control-network-database-boundary).
There is no separate State network. Network membership does not confer database
permissions; ordinary actors and targets receive no direct database access.

Loss of DFW connectivity may prevent a region from starting new sessions even
while its gateways and targets remain healthy. This availability tradeoff is
accepted. New SSH/RDP admissions, including reconnects under existing grants,
must not proceed when required authoritative DFW authorization or database
services are unavailable. No autonomous regional or cached-admission fallback
is selected.

## Rationale and consequences

Central PostgreSQL reduces the number of HA database deployments to operate.
Regional HA databases were considered but would add failover, patching,
backup/restore, monitoring and capacity management in every region. That
additional operational complexity is not selected for the baseline.

CloudNativePG fits the selected Kubernetes deployment model and manages native
PostgreSQL replication and failover through the Kubernetes API. The selected
topology uses the accepted three-instance layout above. Synchronous acknowledgement
and pausing writes when durability or promotion safety cannot be established are
accepted; the mechanism for safe automatic promotion remains open. See the
[CloudNativePG architecture](https://cloudnative-pg.io/docs/1.28/architecture/).

Separate regional databases and credentials provide logical separation without
operating a PostgreSQL HA deployment per region. One common Warpgate application
database would instead combine regional application state and broaden the scope
of a compromised gateway database credential; that model is not selected. See
[Warpgate clustering](https://warpgate.null.page/clustering/).

Latch and regional Warpgate databases share the DFW PostgreSQL deployment's availability,
maintenance, resource limits and physical backup/recovery boundary. Database
separation does not isolate infrastructure failures or make physical recovery
independent per region; define logical recovery procedures where needed. See
[PostgreSQL database organization](https://www.postgresql.org/docs/current/manage-ag-overview.html).
Regional SQL operations depend on DFW and the WAN; SSH/RDP session
traffic continues to use the regional gateway-to-target path.

Database HA is within DFW, not across datacenters. Site recovery targets are
accepted as described above; the recovery mechanism and other state-loss
objectives remain open in [D007](management-site-recovery.md). Established-session behavior during
DFW or database outages must be tested rather than assumed. Retain mandatory
recording and [D013](revocation-enforcement.md): best-effort revocation with
retries and no guaranteed termination deadline.

## Single primary versus active-active writes

Reaffirmed on **2026-12-13**: retain **one writable primary and two standbys**.
Do not introduce active-active (multi-writer) PostgreSQL for this baseline.
Multiple Latch API replicas and regional gateway nodes may operate concurrently;
their database writes all use the current primary. Application concurrency does
not require multiple database writers.

The rationale is predictable authorization state and lower operational complexity.
Concurrent grant extensions, revocations and policy updates need consistent
transaction ordering. Multiple writable copies would require selecting additional
replication technology and validating conflict behavior, partition safety,
transaction/constraint semantics and schema migrations for both Latch and
Warpgate. Monitoring, upgrades, divergent-state recovery and backup restoration
would become more complex. PostgreSQL logical replication in both directions
alone is not transparent, conflict-free multi-writer operation.

CloudNativePG's primary/standby model fits the accepted interruption-and-reconnect
policy and avoids introducing multi-writer conflict resolution. No measured
capacity requirement currently justifies that additional work. Single-primary HA
still requires tested promotion safety, client retries and restoration; it is
not uninterrupted service or a substitute for DFW disaster recovery.

If measured capacity or isolation needs later justify more infrastructure,
evaluate moving Latch or selected regional gateway databases to independent HA
PostgreSQL deployments, each with its own primary and standbys. That is a future
option, not a change to the accepted shared deployment or a multi-writer design.

References: [PostgreSQL replication options](https://www.postgresql.org/docs/current/different-replication-solutions.html),
[logical replication conflicts](https://www.postgresql.org/docs/current/logical-replication-conflicts.html)
and [CloudNativePG architecture](https://cloudnative-pg.io/docs/1.28/architecture/).

## Accepted replication and failover safety policy

Accepted on 2026-12-10:

- Use native physical streaming replication with quorum-based synchronous
  commits: acknowledge a write after WAL is durably flushed on the primary and
  at least one of the two standbys (`synchronous_commit=on`, synchronous method
  `any`, number `1`, data durability `required`). Do not silently fall back to
  asynchronous commits when no standby can acknowledge. Writes then wait or
  fail through bounded application timeouts; alert operators.
- Permit CloudNativePG-managed automatic failover for primary failures only when
  promotion safety is established: preserve acknowledged writes and prevent
  concurrent writers. If safety cannot be established, stop rather than force
  promotion. Do not promote a stale standby simply because it is reachable.
- Pause database writes when synchronous replication or safe promotion cannot be
  established. Alert operators; neither automatic asynchronous fallback nor
  forced promotion bypasses this policy. A manual recovery procedure must also
  establish safety before resuming writes.
- Target preservation of acknowledged database commits for covered node/storage
  failures under the validated policy. This does not establish a DFW site-loss
  RPO, cover loss of all durable copies, or replace backups and restore testing.
  Latch's logically separate authoritative database shares this deployment and
  its accepted replication and write-pause policy.

Pausing writes can stop Latch grant, revocation and policy updates, gateway
configuration changes and new admissions across all
regional groups that depend on this PostgreSQL deployment. It does not prove
that established SSH/RDP sessions terminate; their outage behavior remains to
be tested. This database policy does not add a session-termination deadline.

## Open decision: failover-quorum implementation

Select and validate the mechanism that establishes promotion safety. The
reviewed CloudNativePG 1.28 documentation labels its failover-quorum safeguard
experimental. Whether to use that feature, and in which supported release,
remains undecided. Synchronous replication alone does not prove safe promotion;
the accepted safety policy does not approve enabling this feature.

Assess feature maturity and support, behavior during partitions and changing
replica membership, old-primary isolation, and preservation of acknowledged
commits through failover. Do not add custom failover logic as an implicit
substitute. Until a safe implementation is selected and validated, automatic
promotion is not approved for production. If promotion safety is uncertain,
remain unavailable rather than relax the accepted policy.

## Recommended operating procedures (not yet selected)

Use a stable private writer endpoint and reconnect after failover. Reconcile
uncertain transaction outcomes before retrying non-idempotent operations.
Rejoin or rebuild the former primary as a standby; do not automatically fail
back to its former node. Use planned switchovers for maintenance. Exact endpoint,
timeouts, retry behavior, recovery procedures and failover timing remain open.

See [CloudNativePG synchronous replication](https://cloudnative-pg.io/docs/1.28/replication/)
and [failover quorum and promotion safety](https://cloudnative-pg.io/docs/1.28/failover/).
This uses the selected HA operator rather than another HA framework. The
significant remaining operational work is validating partition safety,
configuring bounded failures/retries and rehearsing recovery; it must not be
treated as a guarantee obtained from a single replication setting.

## Detailed design and validation follow-up

- Select supported CloudNativePG and PostgreSQL versions, storage technology and
  physical placement, and an implementation of the accepted synchronous
  acknowledgement and safe-promotion policy.
  The accepted layout is one primary and two standbys on separate DFW worker
  nodes with independent storage. Validate the maturity and behavior of the chosen
  release's promotion safeguards; synchronous replication alone does not prove
  that every reachable standby contains all acknowledged commits.
- Define a private database endpoint that follows the writer, connection limits,
  timeouts, reconnection behavior, TLS trust and credential rotation.
- Migrate Latch's SQLite-backed stores to its dedicated database on this shared
  PostgreSQL deployment. Validate transaction semantics, concurrent API replicas,
  grant/account lifecycle coordination, idempotency and recovery before claiming
  production application HA. The migration remains unimplemented or unvalidated.
- Design backups, restore tests, upgrades, monitoring and resource isolation.
  Test that each regional credential cannot access another regional database or
  the Latch database, and that Latch database credentials cannot access Warpgate
  databases. Define connection/resource budgets so gateway load cannot exhaust
  resources required by Latch; a shared deployment still has a common failure boundary.
- Verify admission enforcement when the DFW API is unavailable but PostgreSQL
  remains reachable, as well as database failure and complete WAN isolation.
  PostgreSQL placement alone does not prevent Warpgate from admitting sessions
  using previously configured access. The selected outage policy needs explicit
  integration and acceptance tests.
- Test gateway reconnects after database failover and recovery; measure existing
  session and recording behavior. Revalidate grants before admitting connections
  after recovery and preserve pending cleanup.

See [D014](centralized-control-plane.md), [D001](network-requirements.md) and
[production gateway shared state](../production/README.md#gateway-shared-state).

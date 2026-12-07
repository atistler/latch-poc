# D012: Durability of acknowledged access and policy changes

Status: **Accepted** on 2026-12-07. Production requirement only; replication,
safe failover and failure behavior have not been implemented or validated.

## Decision and scope

Require **zero loss of acknowledged grant, revocation and policy changes**
after failure of any one management datacenter: recovery point objective (RPO)
is zero for these acknowledged records. Prefer durability over the availability
of state-changing requests when both cannot be maintained.

- Acknowledge success only after the change is durably committed across
  independent sites under the selected replication and writer-ownership rules.
  A local commit or an asynchronous replication queue is insufficient.
- Pause affected updates when durable cross-site replication cannot be
  maintained. Do not silently switch to local-only or asynchronous success.
  Requests may wait within a defined deadline or receive an unavailable result;
  timeout, retry and idempotency behavior remain implementation work.
- A surviving writer may resume updates only when it can establish authoritative
  state, fence conflicting writers and again satisfy cross-site durability.
  Do not promote a replica that could discard acknowledged changes. A single
  isolated site must not acknowledge updates on its own.
- An unavailable response does not prove that a change did not commit: a
  response can be lost after commit. Provide safe retries and a way to determine
  the authoritative result without creating duplicate grants or reversing a
  revocation.

The guarantee applies to acknowledged records, not instantaneous enforcement on
gateways or targets. Define revocation propagation, maximum authorization
staleness and disconnected-session behavior separately. Durable acknowledgement
must not be presented as confirmation that all target-side cleanup has finished.

## Rationale and limits

Losing acknowledged access or policy changes could restore revoked permissions
or produce conflicting access decisions after failover. Temporary update
unavailability is accepted to avoid that outcome.

This decision does not select a database, replication protocol, active-active
writes or recovery time. It does not establish zero loss after simultaneous
multi-site failure, corruption or compromise; those require a separate disaster
recovery design. Recording loss limits and other state classes retain their
separate requirements. Existing sessions, reconnects and reads during isolation
still require an explicit authorization-freshness policy.

## Implementation and validation follow-up

- Inventory every authoritative store and code path that acknowledges grant,
  revocation or policy updates, including background workers. Apply this
  contract consistently; returning success before durability is not permitted.
- Select durable replica placement, commit acknowledgement rules, writer
  coordination, fencing and promotion eligibility together. Prove safety for
  loss of each individual site, including loss immediately after acknowledgement.
- Define update deadlines, operator alerts, retry/idempotency semantics and
  recovery criteria. Expose paused updates and replication health in monitoring.
- Test site loss, inter-site partitions, stalled replicas, delayed commits,
  lost responses, stale promotion candidates and failback. Verify acknowledged
  history survives, conflicting writers are fenced and stale policy or revoked
  grants cannot be restored through recovery.
- Measure commit latency and failover interruption under the provisional
  less-than-50-ms inter-site RTT assumption and actual site measurements.

Coordinate topology and remaining RTO/RPO decisions with
[D007](management-site-recovery.md), connectivity with
[D001](network-requirements.md) and measurements with
[D011](datacenter-selection.md). See the
[production architecture](../production/README.md#control-plane-state-durability).

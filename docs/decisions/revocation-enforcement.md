# D013: Revocation without a termination deadline

Status: **Accepted** on 2026-12-07. Production design decision; distributed
enforcement and failure behavior remain unvalidated. After considering a
guaranteed deadline and its complexity, the user chose not to implement one.

## Decision and scope

Do not implement a guaranteed SSH/RDP session termination deadline. Use the
existing central session-close approach with best-effort enforcement and retries.
Do not add authorization-refresh leases or a local enforcement controller for
this purpose. Document enforcement delays and unresolved cleanup explicitly.

- Attempt session termination and managed-access cleanup promptly; retain and
  retry incomplete work. Best effort does not mean abandoning failed cleanup.
- Acknowledgement of the durable revocation record is separate from confirmation
  of session termination and target-side cleanup. Expose pending enforcement
  explicitly rather than reporting it as completed.
- A partition, unavailable gateway/target or failed termination operation can
  leave an existing session running after revocation was acknowledged under the
  existing central API closure approach. There is no guaranteed maximum delay.
- When connectivity recovers, reconcile with authoritative revocation state and
  retry outstanding termination and cleanup. Recovery must not reactivate a
  revoked grant or silently discard pending work.

This decision concerns active-session revocation enforcement.
[D015](gateway-state-postgresql.md) subsequently selects stopping new admissions
and reconnects when required authoritative DFW services are unavailable; no
cached-admission fallback is selected. This does not impose a termination deadline
on existing sessions, extend a grant, remove expiry enforcement or relax the
mandatory-recording requirement in [D010](mandatory-recording.md).

## Rationale and alternatives considered

A guaranteed deadline was considered, including a local authorization-lease
mechanism for partitions. That alternative adds significant complexity: a local
controller or gateway changes, renewal traffic, session ownership, authentication,
stale-response handling, clock assumptions and enforcement supervision. It can
also interrupt valid sessions during control-plane outages. It is not selected.

The selected approach follows the existing integration pattern and avoids those
additional components. Durable retries, monitoring and failure testing still
need production design work. Distinguish ending the actor's Latch connection
from target-side logoff, process termination and account deletion.

## Durability and security implications

Revocations must be durably recorded in the authoritative DFW store before a
durable-success acknowledgement. The former cross-site zero-loss contract in
[D012](control-plane-state-durability.md) is superseded by the centralized DFW
baseline in [D014](centralized-control-plane.md). DFW site-disaster RPO remains
open in [D007](management-site-recovery.md). None of these durability choices
confirms completed enforcement.

Under this policy, an actor may retain an existing session while
revocation cannot be enforced. Durable state alone cannot prove that access has
ended. Grant or certificate expiry must not be represented as proof that an
established session was terminated; actual enforcement needs observation.

## Implementation and validation follow-up

- Define observable milestones for durable revocation, gateway admission removal,
  session termination and resource cleanup. Record timestamps, affected grant,
  gateway/target and retry outcomes without exposing credentials.
- Monitor pending-enforcement count and age, propagation failures, unreachable
  dependencies and repeated cleanup errors. Select alert thresholds and an
  escalation runbook. Distinguish operational targets from a validated guarantee.
- Define durable retry ownership, retry cadence, backoff and reconciliation
  across worker restarts and site failover. Keep unresolved work visible until
  completion is confirmed.
- Test SSH and RDP revocation during network partitions, gateway and target
  outages, termination failures and recovery. Measure observed delays and verify
  pending status, retries and eventual cleanup after dependencies recover.
- Document the absence of a termination deadline and delayed-enforcement risks
  in operator and actor-facing guidance.
  Current implementation behavior and API completion semantics still need to be
  checked against this policy; acceptance does not establish validated behavior.

Coordinate with [D007](management-site-recovery.md),
[D001](network-requirements.md) and
[production revocation enforcement](../production/README.md#revocation-enforcement).

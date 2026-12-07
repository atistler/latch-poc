# D009: Session and recording retention

Status: **Open**. The current preference is to retain sessions and their
recordings **indefinitely**. Final policy, implementation and validation remain
outstanding; this record does not configure retention or immutability.

## Decision to make

Confirm whether indefinite retention should be the production policy, what data
it covers and how long-term access, integrity and recovery will be maintained.
Grant expiry still ends access to the target; retention does not extend a grant
or automatically authorize later recording access.

## Options to evaluate

- Retain session metadata and recordings indefinitely, following the current
  preference, with controlled archival transitions and continued recoverability.
- Adopt explicit retention periods by data class or customer, with approved
  exceptions and holds where required.

## Follow-up work

- Define scope separately for session metadata, SSH/RDP recordings, audit
  events, indexes, exports, object versions, replicas, scratch files and backups.
  Indefinite retention of canonical records need not retain every temporary copy.
- Estimate ongoing growth, storage and retrieval costs, archive latency and
  operational ownership. Preserve the metadata needed to locate and authorize
  replay after grants expire, actors leave or customer ownership changes.
- Define who may replay, export, alter or delete records. Evaluate immutability
  and holds separately from retention; do not enable irreversible controls
  before choosing their policy and recovery procedures.
- Address applicable customer, privacy and contractual requirements, deletion
  exceptions and accidental secret capture with the relevant owners.
- Plan encryption-key rotation, recovery and custody for the full retention
  period. Losing a required key would make retained ciphertext unusable.
- Preserve integrity, recording-format compatibility and migration capability
  across application upgrades and storage changes. Test recovery and replay of
  older recordings, including archive retrieval and metadata restoration.
- Distinguish retention from durability and disaster recovery: indefinite
  retention alone establishes neither the five-second gateway/node loss limit
  nor a management-site recovery objective.

## Outcome

Keep indefinite retention as the planning preference while this decision remains
open. Coordinate authorization with [D006](warpgate-least-privilege.md), recovery
with [D007](management-site-recovery.md), secret exposure with
[D008](recording-secret-exposure.md) and key lifecycle with
[D005](certificate-rotation.md). Reflect the final policy in
[production planning](../production/README.md) and validate storage lifecycle,
access denial, recovery and historical replay before claiming compliance.

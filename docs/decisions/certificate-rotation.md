# D005: CA rotation and cryptographic agility

Status: **Open**. Rotation procedures and a cryptographic migration plan have
not been selected or validated.

## Decision to make

Define how Latch rotates CA keys and target trust during routine maintenance or
compromise, and how it adapts as cryptographic risks evolve. Quantum-computing
risk is an explicit planning concern; algorithm choices, compatibility and
migration timing require evidence and Security review.

## Current behavior

The lab provisions SSH user-CA trust through the target bootstrap payload.
Updating the renderer does not update existing targets automatically.
Windows RDP TLS trust is separate from SSH user authentication. The current lab
does not establish a production CA-rotation or post-quantum migration procedure.
See [vendor-data integration](../guides/vendor-data.md) and
[CA scope](certificate-authority-scope.md).

## Follow-up work

- **Cryptographic inventory:** Identify CA signatures, actor and management SSH
  keys, SSH key exchange, host identity, RDP/service TLS, stored recordings,
  backups and their algorithms, owners and confidentiality lifetimes. Treat
  signature risk and long-term confidentiality risk separately.
- **Routine rotation:** Define key generation/custody, approval and audit,
  distribution of new trust, any bounded overlap, signer cutover, removal of
  old trust, and verification across Linux and Windows targets. Cover offline
  targets, partial rollout and rollback.
- **Emergency rotation:** Define how compromised signers are disabled, affected
  targets identified, outstanding certificates/grants and established sessions
  handled, and clean management access recovered without trusting the compromised
  key. Specify containment and recovery time objectives.
- **Cryptographic agility:** Assess current standards and supported post-quantum
  or hybrid mechanisms against the actual OpenSSH/Windows, Warpgate, OpenBao and
  TLS versions. Distinguish key-exchange support from certificate-signing support;
  record interoperability tests, upgrade dependencies, review cadence and
  migration triggers. Do not equate rotating a key with changing its algorithm.
- **HA and recovery:** Define signer consistency, cache invalidation, key versions,
  disaster recovery and backup handling so failover or restore cannot silently
  reactivate retired trust.
- **Acceptance:** Test routine and emergency rollover, wrong/retired keys,
  unavailable signers, stale targets, partial failures and recovery. Record which
  operations fail closed and how revocation deadlines are monitored.

## Outcome

No algorithm, schedule or rollout mechanism selected. Coordinate CMS account scope
and VM transfers with [D002](certificate-authority-scope.md), gateway authority
with [D006](warpgate-least-privilege.md), and network dependencies with
[D001](network-requirements.md). Document the accepted lifecycle and runbooks
under [production planning](../production/README.md).

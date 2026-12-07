# D006: Warpgate least privilege and recording access

Status: **Open**. Production gateway lockdown and recording-access controls have
not been designed or validated.

## Intent and current behavior

Rackers are expected to use Latch rather than log into Warpgate's administration
interface directly. Evaluate brokering recording access through the Latch API.
Define the distinction between those administrative interfaces and the native
SSH/RDP listeners used for authorized target connections.

The current lab uses shared Warpgate administrator credentials in the
[gateway client](../../latch_common/warpgate.py). `latch sessions` also accesses
gateway administration directly and is not actor-scoped. Recording replay uses
the gateway administration interface. These are implementation gaps against
the intended production boundary, not evidence that lockdown is complete.
See the [current command constraints](../reference/commands.md).

## Follow-up work

- **Interface exposure:** Inventory UI, administration API, session/recording
  endpoints, native listeners and cluster-peer traffic. Define who can reach
  each, authentication requirements and network enforcement. Prevent direct
  actor access to management interfaces while retaining explicitly authorized
  target connections and controlled operator recovery.
- **Least-privilege service identity:** Determine which Warpgate permissions each
  Latch operation needs, whether separate scoped identities are supported, and
  what changes are required if available permissions are too broad. Include
  session termination, admissions, recordings and HA peer operations.
- **Credential custody:** Evaluate storing the administrator password and any
  service credentials in OpenBao. Separate runtime identities from bootstrap
  and break-glass administration; define retrieval authentication, rotation,
  expiry, delivery to pods, cache behavior, outage handling and auditing. OpenBao
  storage is a proposal, not an implemented control or a substitute for scoping.
- **Recording access through Latch:** Define authorization for list, metadata,
  replay, download and export, including customer boundaries and access after
  grant expiry. Do not expose gateway administration credentials to callers.
  Evaluate proxying versus narrowly scoped delivery, range/streaming behavior,
  retention, integrity, redaction and audit of recording access itself.
  Track secret-capture prevention in [D008](recording-secret-exposure.md) and
  retention policy in [D009](session-retention.md).
- **Bypass resistance:** Review default roles, alternate protocols/endpoints,
  direct gateway login paths and the current `latch sessions` behavior. Ensure
  target access cannot bypass Latch policy, ownership checks or expiry. Define
  administrator separation of duties and recovery procedures.
- **Acceptance:** Test network isolation, endpoint exposure, service permissions,
  cross-customer recording denial, revoked credentials, direct-login attempts,
  HA/failover and dependency outages. Document residual administrative authority.
  Verify the mandatory-recording policy in [D010](mandatory-recording.md),
  including denial of any configuration or access path that bypasses recording.

## Outcome

No production configuration selected. Resolve boundaries with
[D001](network-requirements.md), CA/signing scope with
[D002](certificate-authority-scope.md), and credential rotation with
[D005](certificate-rotation.md). Carry accepted controls into the
[Kubernetes production design](../production/README.md).

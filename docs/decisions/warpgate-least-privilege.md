# D006: Warpgate least privilege and recording access

Status: **Open**. DFW API-proxied recording playback and explicit CMS-account-scoped
recording-review and recording-export permissions are accepted production baselines. Detailed
permission mapping, gateway lockdown and backend integration remain to be
designed and validated.

## Intent and current behavior

Rackspace operators (Rackers) and Rackspace-developed applications and automation
are the Latch actors. Rackspace customers do not use Latch. Rackers are expected
to use Latch rather than log into Warpgate's administration
interface directly. Recording playback is brokered through the private DFW Latch
API in the production design.
Define the distinction between those administrative interfaces and the native
SSH/RDP listeners used for authorized target connections.

The current lab uses shared Warpgate administrator credentials in the
[gateway client](../../latch_common/warpgate.py). `latch sessions` also accesses
gateway administration directly and is not actor-scoped. Recording replay uses
the gateway administration interface. These are implementation gaps against
the intended production boundary, not evidence that lockdown is complete.
See the [current command constraints](../reference/commands.md).

## Accepted playback baseline

Actors request playback through the private DFW Latch API over verified HTTPS.
The API authenticates the caller, checks recording authorization, reads the
authorized recording from the shared S3 bucket using a separate server-side
playback identity and proxies it to the caller. Scope playback storage access to
the required prefixes and read operations, without upload, deletion or bucket
administration permissions. Actors receive no S3 credentials, direct S3 playback
links or Warpgate administrative access.

DFW initiates playback reads through controlled HTTPS egress to approved S3
endpoints. Regional recording uploads remain direct through regional egress.
Playback adds bandwidth and streaming load to DFW and depends on the API,
authorization dependencies and S3. Detailed backend integration, recording
permissions and failure behavior remain open; this is a design decision, not
evidence that the current lab implements the boundary.

## Accepted recording-review authorization

Every caller must have explicit recording-review permission covering the
recording's CMS account. This includes Rackspace actors reviewing their own
sessions.
Session participation, a target-access grant, a general Racker identity role or
knowledge of a recording ID does not confer recording-review permission.

The DFW API must evaluate the caller's current review permission and the
recording's trusted CMS account association before serving playback. Deny access
when permission is absent or does not cover that CMS account. The CMS account
association comes from trusted recording metadata and authorization policy, not an arbitrary
CMS account ID or object key supplied by the caller. Regional S3 prefixes and the
server-side playback identity do not replace this caller authorization.

Review permission is separate from target-access grants. Expiry of the original
target grant does not confer or revoke review permission; historical playback
still requires current recording-review authorization. Permission assignment,
identity-provider/API mapping, lifetime, revocation behavior during an ongoing
playback stream and historical customer-ownership changes remain to be defined.
The term recording-review names a design permission, not an implemented API role.

## Accepted download and packaged-export authorization

Use one additional explicit CMS-account-scoped recording-export permission for both
individual downloads and packaged exports. Every caller must hold current
recording-review and recording-export permissions covering every included
recording's CMS account, including their own sessions. Review permission
alone does not authorize either action; a target grant confers neither permission.

A download retrieves one recording in its original stored format. A packaged
export contains selected recordings and their associated CMS account, actor,
target, transport, timestamp and grant/session metadata. Validate available
metadata and supported formats; this does not select format conversion or
promise a standalone portable player. Preserve retained originals.

Authorize and deliver both actions through the private DFW Latch API using
server-side storage credentials; callers receive no S3 credentials, direct S3
delivery links or Warpgate administrative access. Bind recording selection and
metadata to trusted inventory, not arbitrary caller-supplied object keys. Audit
the requester, CMS account, selected recording IDs, action, timestamps,
authorization outcome and server-side delivery completion or failure. A server
completion event is not proof that a client retained a complete copy. Audit
records must not duplicate sensitive recording content.

Once delivered, copies are outside Latch's access controls and permission
revocation cannot recall them. The permission does not imply that a recording
is redacted or safe to distribute; original downloads can expose captured
secrets. Sensitive-data redaction and original-versus-redacted delivery policy
are explicitly deferred in
[D008](recording-secret-exposure.md).

Define packaging limits, temporary-artifact protection and cleanup, permission
checks for resumed/deferred delivery, concurrency and resource limits, audit
storage, and retention of export artifacts. Background jobs or a new export
service are not selected: multi-recording packaging adds processing and
temporary-storage complexity that must be sized and validated. Recording-export
is a design permission, not an implemented API role.

## Follow-up work

Administration and recovery access to the Latch platform is explicitly deferred
while the
[Control service access matrix](../production/control-network.md) is developed.
No platform administration or recovery entry point has been selected; runtime
Latch-to-gateway service access does not select or authorize that path.

- **Interface exposure:** Inventory UI, administration API, session/recording
  endpoints, native listeners and cluster-peer traffic. Define who can reach
  each, authentication requirements and network enforcement. Prevent direct
  actor access to management interfaces while retaining explicitly authorized
  target connections and controlled operator recovery.
- **Least-privilege service identity:** Determine which Warpgate permissions each
  Latch operation needs, whether separate scoped identities are supported, and
  what changes are required if available permissions are too broad. Include
  session termination, admissions, recordings and HA peer operations.
- **Credential custody:** [D023](openbao-credential-delivery.md) accepts OpenBao
  custody of regional gateway administration/API credentials, workload Kubernetes
  authentication and Agent delivery to protected memory-backed files. Separate
  runtime identities from independently recoverable bootstrap and break-glass
  administration. Define exact permissions, integration, rotation, expiry,
  reload behavior, outage handling and auditing. This is an accepted design,
  not an implemented control or a substitute for scoping.
- **Recording access through Latch:** Apply the accepted CMS-account-scoped review
  permission to playback, including an actor's own sessions and historical
  recordings after target grant expiry. Define list/metadata filtering within
  the same CMS account boundary, exact permission mapping, review-permission
  assignment and revocation, mapping for the accepted export permission, and historical
  customer-ownership handling. Do not expose gateway administration credentials
  to callers.
  Implement the accepted DFW API proxy boundary. Validate recording metadata and
  object-key binding, format/rendering support, range/streaming behavior,
  concurrency and resource limits, retention, integrity, redaction and audit of
  recording access itself. Test that guessed recording IDs, caller-supplied
  object keys and CMS account/region mismatches cannot bypass authorization.
  Track secret-capture prevention in [D008](recording-secret-exposure.md) and
  retention policy in [D009](session-retention.md).
- **Bypass resistance:** Review default roles, alternate protocols/endpoints,
  direct gateway login paths and the current `latch sessions` behavior. Ensure
  target access cannot bypass Latch policy, ownership checks or expiry. Define
  administrator separation of duties and recovery procedures.
- **Acceptance:** Test network isolation, endpoint exposure, service permissions,
  denial of recordings for unauthorized CMS accounts, revoked credentials, direct-login attempts,
  HA/failover and dependency outages. Document residual administrative authority.
  Verify denial for an actor's own recording without explicit review permission,
  denial for an unauthorized CMS account, and historical playback based on current
  review permission rather than the original target grant.
  Verify that review alone cannot download/export, export alone cannot bypass
  review, and unauthorized recordings cannot enter a multi-recording package.
  Test export auditing, failures, cancellation and temporary-artifact cleanup.
  Verify the mandatory-recording policy in [D010](mandatory-recording.md),
  including denial of any configuration or access path that bypasses recording.

## Outcome

DFW API-proxied playback, explicit CMS-account-scoped recording-review permission
for every caller, and one additional recording-export permission for downloads
and packaged exports are selected production design baselines. Runtime permission
mapping and production configuration remain open. Resolve boundaries with
[D001](network-requirements.md), CA/signing scope with
[D002](certificate-authority-scope.md), and credential rotation with
[D005](certificate-rotation.md). Carry accepted controls into the
[Kubernetes production design](../production/README.md).

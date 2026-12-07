# D010: Mandatory session recording

Status: **Accepted** on 2026-12-06. Production requirement only; enforcement and
failure behavior have not been implemented or validated against this policy.

## Decision and scope

Recording is mandatory for all Latch SSH and RDP target sessions, covering
human and automation actors and Linux, Windows and network-device adapters.
There is **no emergency mode permitting unrecorded Latch access**.

- Refuse new sessions when required recording durability cannot be met.
- Active sessions may continue through a storage outage only while durable
  buffering maintains the accepted limit of at most five seconds of trailing
  recording loss on abrupt gateway/node failure.
- Terminate affected sessions before that guarantee can no longer be maintained,
  and alert operators. Do not fall back to unrecorded access.
- Preserve grants under their existing expiry and revocation rules. After
  recording health recovers, reconnect requires a still-valid grant; a recording
  outage does not extend access.

The five-second bound does not authorize five seconds of unrecorded operation.
Buffering must be recoverable under the specified gateway/node failure; the
existence of a local scratch file is insufficient evidence. A temporary S3
outage need not stop sessions if the selected durable buffer continues to meet
the requirement.

## Rationale and alternatives

Access without its required recording would undermine the session audit trail.
An emergency bypass allowing unrecorded access was considered and rejected.
The accepted policy prioritizes recording assurance over access availability
when both cannot be maintained. Separately approved external management and
break-glass systems are outside this Latch session policy and do not create a
Latch recording exemption.

## Implementation and validation follow-up

- Select recording storage and recoverable buffering. Define measurable
  recording-health signals, durable progress acknowledgements, capacity limits
  and detection/termination deadlines consistent with the five-second bound.
- Enforce admission and termination at the gateway, including control-plane
  outages or stale health signals. An API admission check alone cannot protect
  active sessions. Specify alerting, audit events and safe recovery criteria.
- Test SSH and RDP storage outages, write failures, buffer exhaustion, gateway
  and node crashes, lost health signals and unavailable control-plane services.
  Verify refused admissions, timely termination, recovered recordings, measured
  loss bounds and denial of recording bypasses.
- Verify healthy sessions are unaffected when safe buffering remains available,
  and that recovery permits reconnect only under an unexpired, unrevoked grant.

Acceptance of this policy does not establish that the pinned Warpgate version
or current deployment provides these controls. Record implementation gaps and
test evidence before making a production-readiness claim.

Coordinate with [production recording durability](../production/README.md#recording-durability),
[D006](warpgate-least-privilege.md), [D007](management-site-recovery.md),
[D008](recording-secret-exposure.md) and [D009](session-retention.md). Secret
handling and final retention policy remain open within this mandatory-recording
constraint.

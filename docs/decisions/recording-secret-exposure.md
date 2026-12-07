# D008: Secret exposure in session recordings

Status: **Open**. Secret handling and recording controls have not been selected
or validated. Latch does not currently promise that recordings are secret-free.

## Decision to make

How should Latch prevent secret values used in Bash and PowerShell scripts from
being captured by Warpgate, while preserving useful session audit evidence?
Cover human and automation actors over SSH, and PowerShell used through RDP.

## Current behavior and constraints

[Warpgate documents](https://warpgate.null.page/recordings/) SSH terminal replay
and RDP video/input replay. Its [RDP documentation](https://warpgate.null.page/targets/rdp/)
describes disabling keyboard-input recording in v0.29+. That setting alone
cannot protect a secret visible on the recorded desktop. Inspect and test the
project's pinned Warpgate version, currently 0.30.2, before relying on any
capture or redaction behavior.

Inventory script bodies, SSH exec requests and standard input, echoed commands,
standard output/error, tracing and error messages, and RDP screen, keyboard and
clipboard paths. Determine what is actually captured for each connection mode.
Include live views, raw files, scratch storage, object storage, exports, logs
and backups; masking only the replay display would leave underlying copies.

## Options and follow-up work

- **Prevent exposure at the source:** Prefer scripts referencing secret IDs,
  with the target retrieving short-lived credentials over a separately
  authenticated connection to a secret service such as OpenBao. Keep values out
  of the recorded channel and script output. Design target identity/bootstrap,
  grant-scoped authorization, network access, expiry and outage behavior;
  avoid introducing a reusable standing credential to fetch other credentials.
- **Evaluate capture controls and redaction:** Inspect the pinned version's
  input/output capture and any supported suppression or redaction controls.
  Determine whether filtering happens before persistence and live viewing.
  Evaluate false positives, missed secrets, chunk boundaries, encoded values
  and RDP video. Do not assume reliable detection of arbitrary secret values.
- **Define script guidance:** Review shell tracing, debug/error output,
  history settings, no-echo prompts and PowerShell secret handling. These
  measures have different scopes; none alone establishes that secret values
  cannot reach the recorder. An authorized actor deliberately displaying a
  secret remains a residual risk to address explicitly.
- **Handle sensitive workflows:** Define the policy for workflows that cannot
  avoid sensitive output, including authorization, exposure response and
  whether to restrict or redesign the workflow. [D010](mandatory-recording.md)
  requires recording and prohibits an unrecorded emergency mode; disabling
  recording is not an available exception.
- **Limit consequences:** Restrict and audit recording access through Latch,
  encrypt all copies and define exposure response. Encryption protects stored
  data but does not remove secrets from a recording available for replay.

## Validation and outcome

Use synthetic canary secrets in interactive and non-interactive Bash/PowerShell,
Ansible/SSH execution, output/error/debug paths and RDP input/video. Inspect raw
stored data as well as replay, exports, logs and crash-recovered recordings.
Document remaining exposure rather than claiming universal redaction.

No control selected. Coordinate network paths with [D001](network-requirements.md),
key lifecycle with [D005](certificate-rotation.md), recording authorization with
[D006](warpgate-least-privilege.md) and long-term exposure with
[D009](session-retention.md). Carry accepted controls into
[production planning](../production/README.md).

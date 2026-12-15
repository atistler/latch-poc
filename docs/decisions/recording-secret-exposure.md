# D008: Secret exposure in session recordings

Status: **Open — explicitly deferred on 2026-12-09**. Sensitive-data redaction
remains a decision point. No redaction approach or original-versus-redacted
delivery policy has been selected or validated. Latch does not promise that
recordings or exports are secret-free.

## Decision to make

How should Latch prevent secret values used in Bash and PowerShell scripts from
being captured by Warpgate, while preserving useful session audit evidence?
Cover human and automation actors over SSH, and PowerShell used through RDP.

## Deferral and retained requirements

Retain the alternatives and validation work below for a future design decision.
Deferral does not select prevention-only handling, restricted originals with
redacted derivatives, or redaction before persistence. It also does not select
gateway changes, video/OCR processing or new target-to-secret-service access.

Mandatory recording remains required under [D010](mandatory-recording.md), with
no unrecorded emergency mode. The accepted CMS-account-scoped review/export
permissions and DFW API delivery boundary in
[D006](warpgate-least-privilege.md) remain in place as production requirements.
Recordings, original downloads and packaged exports may contain sensitive data;
authorization and encryption do not establish sanitized content.

## Current behavior and constraints

[Warpgate documents](https://warpgate.null.page/recordings/) SSH terminal replay
and RDP video/input replay. Its [RDP documentation](https://warpgate.null.page/targets/rdp/)
describes disabling keyboard-input recording in v0.29+. That setting alone
cannot protect a secret visible on the recorded desktop. Inspect and test the
project's pinned Warpgate version, currently 0.31.1, before relying on any
capture or redaction behavior.

Inventory script bodies, SSH exec requests and standard input, echoed commands,
standard output/error, tracing and error messages, and RDP screen, keyboard and
clipboard paths. Determine what is actually captured for each connection mode.
Include live views, raw files, scratch storage, object storage, exports, logs
and backups; masking only the replay display would leave underlying copies.

The accepted [download/export baseline](warpgate-least-privilege.md#accepted-download-and-packaged-export-authorization)
requires CMS-account-scoped recording-review and recording-export permissions.
It does not promise sanitized content: an original-format download can expose
captured secrets. Decide whether any redacted playback/export workflow also
restricts original access; otherwise original downloads bypass that masking.

## Redaction approaches to evaluate

These are proposals, not selected controls. Documentation reviewed on
2026-12-09 confirms the RDP keyboard-input setting above; support and behavior
must still be tested against pinned Warpgate 0.31.1. Do not assume a general
secret-redaction capability from that setting.

| Approach | Protection and limits | Complexity |
| --- | --- | --- |
| Prevent secrets entering the recorded channel | Have approved scripts fetch short-lived secrets through a separately authenticated target-to-secret-service path and consume them without displaying values. Avoid command-line literals, tracing and verbose errors. This cannot stop an authorized actor deliberately displaying data they can read. | Script changes are relatively small; secure target identity and secret-service connectivity may add significant design and operational work. |
| Redact a derived recording for review/export | Produce a separate sanitized artifact with traceable provenance; retain any original under an explicitly chosen access policy. SSH filtering must cover all replayed/raw input and output streams. RDP requires changes to recorded video frames and any separately retained input or clipboard data. Redacting a viewer overlay alone does not sanitize downloadable files. | Significant processing, format compatibility, false-positive/negative handling, artifact lifecycle and testing. RDP adds video processing and potentially OCR/manual review. |
| Redact before first persistence | Filter recording content before local scratch files, storage, live replay and downstream copies receive it, while preserving the original actor-to-target session behavior. Later S3-only processing leaves earlier plaintext copies. Missing or encoded secrets remain a risk; no universal detection guarantee. | High: may require gateway changes and security-critical streaming logic, not just a Latch API filter. Validate support before selecting. |

For derived artifacts, define how redactions are identified, integrity and
provenance are preserved, original access is authorized, and safe delivery is
blocked until required processing succeeds. Known-value/pattern matching can
assist text workflows but must handle chunk boundaries, terminal control
sequences, encodings and repeated appearances. OCR-assisted RDP masking cannot
be assumed to find every visible secret or every frame containing it.

Keeping restricted encrypted originals plus redacted derivatives reduces
reviewer exposure but does not keep secrets out of storage. Replacing originals
with sanitized evidence has different audit/integrity consequences. This choice
remains open; recording must stay mandatory under D010.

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

Redaction is explicitly deferred; no control or original-versus-redacted policy
is selected. Coordinate network paths with [D001](network-requirements.md),
key lifecycle with [D005](certificate-rotation.md), recording authorization with
[D006](warpgate-least-privilege.md) and long-term exposure with
[D009](session-retention.md). Carry accepted controls into
[production planning](../production/README.md).

# Kubernetes TTY browser replay — 2026-12-10

## Outcome

**61 browser acceptance checks passed** against Warpgate 0.31.1 using local
Playwright 1.65.3 and headless Google Chrome 158.0.8127.109. All four retained
TTY recordings from the [interactive acceptance](2026-12-09-kubernetes-tty.md)
replayed successfully: exec and attach, each terminated by revocation or expiry.
No production API, CLI or gateway change was required.

The [replay harness](../../../scripts/kubernetes_replay_poc.py) exercises the
actual admin UI, session links, terminal renderer and playback controls. It
checks persisted data against the original TTY evidence rather than replacing
responses or injecting a mock player. Recording/index requests returned HTTP
200 or 206, including byte-range reads during seeking. No browser JavaScript
errors or failed recording HTTP responses were observed.

## Playback and terminal resize

For every recording, normal playback rendered the recorded dimension sequence
**31 rows × 97 columns → 43 × 113 → 24 × 80**. The browser observer measures the
actual DOM terminal's row count and screen/cell width. Attach also rendered its
extra initial 32 × 98 resize. The player's empty default 24 × 80 terminal before
the first recorded event is separate from those recorded sizes.

Visible output included both remote terminal descriptors reporting true,
`stty size` results, Ctrl-C and the fresh shell recovery marker. Seeking into
each size interval restored the expected geometry. Seeking backward and then
forward to the end reproduced the same rendered screen without duplicated
output. Pause held the playback position. Changing the browser viewport from
1440 × 1100 to 1050 × 800 preserved the recorded 24 × 80 dimensions and screen.

The player opens paused at time zero, before these recordings' first output.
Press Play or seek to see the terminal. The displayed timestamp remains
`00:00` because the recorded events span less than one second. The expiry cases
had a longer idle live session, but the stored timeline ends at the last event;
this run does not establish preservation of trailing idle time.

| Operation | Original closure | Recording ID | Browser result |
| --- | --- | --- | --- |
| exec | Explicit revocation | `a634683f-27c1-479b-bec5-6477bb05118c` | Passed |
| attach | Explicit revocation | `72fcddbe-049e-49f0-ac82-a44179a51af8` | Passed |
| exec | Grant expiry | `351fba08-6df0-4fc3-99c2-4652d0cc7932` | Passed |
| attach | Grant expiry | `4dfa45b3-a0e0-4487-9730-8be6fa65b2d1` | Passed |

## Session attribution

Each session page displayed its distinct per-grant username under
**Authenticated as**, the matching target under **Connected to**, and a
disconnected state. Its terminal recording link identified **Pod exec session**
or **Pod attach session**, with namespace, pod and container metadata; exec
also showed `/bin/sh -i`. Following that link opened the expected recording.
The saved session, recording metadata and original events matched the grant
evidence after the fixture gateway restarted and the grants were cleaned up.

These four grants belong to synthetic `actor-alice`. The original Latch evidence
maps each grant ID and username to that actor, so attribution is a correlation
between the session username and Latch's grant record. Warpgate does not display
the friendly actor name on the replay page. This validates four distinct grant
identities for one actor; it does not validate corporate Identity, auditor
permissions or a new Latch audit UI.

## Procedure and evidence

The isolated gateway reused its retained volume in `latch-arm64`, under
`/tmp/latch-kubernetes-api-poc`. No cluster or workload worker was needed for
replay. A temporary SSH forward exposed only its loopback admin endpoint at
`https://localhost:19240`. The test used a fresh browser context, with an exact
SPKI pin derived from the fixture certificate. It did not disable certificate
validation globally, bypass CSP or export cookies/login state.

After installing the optional Playwright package and Chrome locally:

```sh
.state/browser-replay-venv/bin/python scripts/kubernetes_replay_poc.py \
  --evidence .state/kubernetes-tty-20261209.json \
  --url https://localhost:19240 --lima latch-arm64 \
  --state /tmp/latch-kubernetes-api-poc/.state/kubernetes-poc \
  --output .state/kubernetes-replay-20261210
```

Private evidence is `.state/kubernetes-replay-20261210/results.json`, plus
session, intermediate-size and final-screen PNGs for each case. JSON retains
61 check outcomes, browser versions, actor/grant/session/recording mappings,
recording hashes, index duration, observed playback dimensions, seek dimensions
and recording HTTP statuses. Credentials remain in separate fixture files.
Screenshots contain synthetic commands and grant identifiers.

Initial harness runs required correcting selectors, JSON metadata decoding,
CSP-compatible wait syntax and rendered-text comparison. A browser viewport
change does not necessarily change the terminal font size; the final assertion
checks the requested viewport and preserved recording geometry instead.
The final complete run passed all four cases. Python compilation, CLI help and
`git diff --check` were checked separately. The offline application suite was
not rerun for this validation-only addition.

## Limits

This covers recorded shell output and resize/replay behavior in one Chromium
browser against an isolated gateway. It does not establish general terminal
emulation fidelity for full-screen applications, Unicode, large recordings,
other browsers, live tailing, export/retention policy or production HA. Active
expiry/revocation and RBAC results come from the linked original live run;
this run confirms those saved recordings remain usable afterward.

The isolated Compose project and temporary SSH forward were stopped after
validation, retaining the named recording volumes. The primary lab was not
redeployed.

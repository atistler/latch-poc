# Windows RDP actor accounts — 2026-12-10

RDP now follows the Identity-based account naming convention used for SSH and
network-device access. The deployed Windows target uses `adam2444` for both SSH
and RDP, replacing new RDP grants' generated `lat_<grant>` accounts. A native
RDP connection authenticated through the gateway and reached Windows profile
preparation. A usable desktop and the full live lifecycle matrix remain
unverified.

## Deployed behavior

Both transports bind a validated Identity actor to a durable username on the
target. Windows normalization lowercases names, replaces unsupported characters
with hyphens, and limits names to 20 characters with a hash suffix when needed.
Reserved names and collisions fail closed; an Identity rename retains the
existing binding. These are temporary standard local accounts.

Overlapping SSH and RDP grants share the owned account. SSH group membership and
RDP group membership follow their respective active leases. Releasing a grant
preserves peer grants. Ending the final RDP lease removes RDP admission and logs
off desktop sessions; ending the final SSH lease removes SSH admission and
terminates that actor's SSH service-session processes. Final release disables
and deletes the account. Legacy generated RDP accounts remain supported for
cleanup.

The upstream Windows password stays stable during the shared account lifetime
and is kept in an owner-only API credential file. It is removed after final
cleanup and regenerated for a later account lifetime. Each RDP grant has a
separate gateway password. Passwords are absent from public grant rows and
Windows lease records.

The Windows helper and API changes were deployed to `win-server-2025` and the
running Lima API. Installed helper SHA-256:
`7fcf3d903d09764c05a7bd5ef28ceb658075765f5a6e6fd6e422b7c211b18097`.

The running lab gateway is **Warpgate 0.30.2**. The earlier Windows SSH report's
0.31.1 attribution was incorrect; 0.31.1 was used in the separate Kubernetes
fixture.

## Native client compatibility

The pinned gateway accepts TLS for the viewer connection and validates the
viewer's gateway credentials. Its separate upstream Windows connection requires
TLS and NLA. The CLI now configures FreeRDP with `/sec:tls` and
`/from-stdin:force`, passing its password only through a private stdin pipe.
Prepared `.rdp` files disable viewer CredSSP and retain certificate verification.
No certificate-verification bypass was added. The live client trusted the lab
gateway certificate explicitly and used `/cert:deny`.

## Observed live results

- Real internal Identity issued RDP grant
  `d69894e2-6e55-4200-be28-91cc4fc36b71` for `adam2444`.
- Native FreeRDP connected through Warpgate to Windows Server 2025. Windows
  displayed that user's profile-preparation screens. The display subsequently
  went black; no usable desktop or desktop `whoami` result was obtained.
- Grant expiry was `2026-12-09T18:33:53.709383Z`. Gateway session
  `af123ce0-7606-4a6a-8d4f-faa1a2329ee1` ended at
  `2026-12-09T18:33:54.686094Z`, approximately one second later.
- Desktop recording metadata exists for recording
  `bca4637d-3f8e-4369-8048-4ffa67d66c16`, target session
  `c8e5245c-57f2-4923-8393-747a9133d337`. Playback was not verified.
- A concurrent SSH grant attempt returned HTTP 503 after a management timeout.
  Shared-account overlap is covered by the automated fixtures below, but was
  not established live during this RDP session.
- On December 10, the deployed Windows grant store contained no grants outside
  `revoked`, and its credential directory contained no files. The trusted
  Administrator console was locked. The disposable native client container,
  temporary helper-update HTTP server and expired local RDP credentials were
  removed or stopped; the lab target remains available.

## Automated verification

The targeted Python suite ran **72 tests: 71 passed and one skipped**:

```sh
.state/latch-api-venv/bin/python -m unittest \
  tests.test_os_client tests.test_windows_access tests.test_windows_bootstrap \
  tests.test_windows_user_data tests.test_gateway_rdp_config tests.test_management_ssh
```

The PowerShell account fixture passed **36 checks**:

```sh
pwsh -NoProfile -File tests/windows-accounts-tests.ps1
```

Coverage includes trusted actor binding, collisions, shared account ownership,
independent protocol release, stable passwords for overlapping RDP grants,
API restart, final password removal/rotation, legacy lease migration, exact-SID
process cleanup, and secret-free client arguments and connection files.

## Remaining acceptance

Internal Identity authentication recovered on December 10: the internal endpoint
returned HTTP 200 and a fresh authenticated RDP grant was issued. Earlier token
acquisition attempts had timed out after 65 seconds.

The retry exposed Windows cleanup defects. SSH enumeration queried interactive RDP processes before checking their session ID; a disconnected `rdpclip.exe` returned owner-query status 8. It now filters service session 0 before querying ownership, and final RDP release avoids repeating already completed SSH cleanup. A further live diagnostic caught a service process exiting between enumeration and its CIM owner query. Confirmed exited processes are now skipped; unresolved ownership of an existing process still fails closed.

These fixes are deployed to the running target. Its trusted console confirmed the helper hash above at `2026-12-10T17:48:45.6279893Z`. Windows management operations now allow 90 seconds instead of 35; other targets retain the 35-second timeout. The focused Python management/Windows suite passed 41 tests, and the PowerShell fixture passed 36 checks. The older grants completed cleanup through the normal service before the next desktop attempt.

The native session for grant `495a729e-b309-4a70-bdfb-61cf9c6bcc86` rendered Windows desktop wallpaper and icons before its five-minute lease expired. Desktop command input remains under active verification. A later grant, `73b9f837-899a-44e9-a885-8e8fff4d6a55`, reached profile preparation but expired before a usable shell was established. An overlapping grant attempt exceeded the management deadline.

The host had 24 GiB allocated across the 12 GiB Nova VM, 8 GiB Latch VM and 4 GiB x64 Windows VM, with substantial compression and swap activity. The Latch VM was reduced to 4 GiB and its existing services, gateway route and trust restored. The separate Nova VM was left running. Desktop acceptance is being retried after this resource change.

The black display's cause is unresolved. Continue with a fresh real Identity grant
to verify a usable desktop, same-SID SSH/RDP overlap, independent live revocation,
recording playback, and the remaining Windows lifecycle/negative cases. The
emulated x64 guest's first-login performance may be relevant but is not an
established diagnosis. Full end-to-end desktop acceptance is not claimed.

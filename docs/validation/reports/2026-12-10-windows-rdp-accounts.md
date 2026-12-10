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
`5b0ec23c21b6a7bf7fea557c9ee9c3a0ca87b6a28ff91da8c0a3a1b1c38c5c84`.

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

The PowerShell account fixture passed **34 checks**:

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

The retry exposed an independent Windows cleanup defect. SSH process enumeration
queried interactive RDP processes before checking their session ID. A disconnected
`rdpclip.exe` returned owner-query status 8, leaving the account disabled and the
grant in `revoking`. The helper now filters service session 0 before owner queries,
and final RDP release avoids repeating already completed SSH lease cleanup.
The PowerShell fixture now passes 35 checks, including both regression cases;
the targeted Python suite still passes 71 tests with one skip. Live deployment
and recovery are in progress.

The black display's cause is unresolved. Continue with a fresh real Identity grant
to verify a usable desktop, same-SID SSH/RDP overlap, independent live revocation,
recording playback, and the remaining Windows lifecycle/negative cases. The
emulated x64 guest's first-login performance may be relevant but is not an
established diagnosis. Full end-to-end desktop acceptance is not claimed.

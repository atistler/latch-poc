# Windows RDP actor accounts — 2026-12-10

RDP now follows the Identity-based account naming convention used for SSH and
network-device access. The deployed Windows target uses `adam2444` for both SSH
and RDP, replacing new RDP grants' generated `lat_<grant>` accounts. A native
RDP connection through the gateway produced a usable desktop and command prompt.
Concurrent SSH returned the same account SID. The full live lifecycle matrix and
RDP recording playback remain unverified.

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

## Earlier partial results — December 9–10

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

The final PowerShell account fixture passed **36 checks**:

```sh
pwsh -NoProfile -File tests/windows-accounts-tests.ps1
```

Coverage includes trusted actor binding, collisions, shared account ownership,
independent protocol release, stable passwords for overlapping RDP grants,
API restart, final password removal/rotation, legacy lease migration, exact-SID
process cleanup, and secret-free client arguments and connection files.

Final verification on the isolated Windows PR branch ran **479 Python tests:
473 passed and six skipped** (container integration fixtures requiring explicit
opt-in or unavailable tools). All **36 PowerShell checks** passed. Older Windows
network fixtures were updated to pass validated Identity actors for RDP, so their
network-failure assertions continue to exercise the intended paths.

After merging `main` for PR review on December 11, the combined branch ran
**509 Python tests: 503 passed and six skipped**, plus **36 passing PowerShell
checks**. OpenAPI schema generation matched the committed schema, and all 60
relative documentation links in the remaining PR changes resolved. This was
automated regression verification; live desktop acceptance was not repeated.

## Successful desktop acceptance — December 10

Internal Identity authentication recovered: the endpoint returned HTTP 200 and
fresh authenticated grants were issued. Earlier token acquisition attempts had
timed out after 65 seconds.

RDP grant `99dc9a27-1642-4bd2-9113-8117f09836a5` opened a usable native desktop.
Through RDP keyboard input, a command prompt ran `whoami /user` and printed:

```text
win-vh479503st1\adam2444
S-1-5-21-2053699879-2948312691-3161620877-1014
LATCH_RDP_DESKTOP_ACCEPTANCE
```

![Verified native Windows desktop](assets/2026-12-10-windows-rdp-desktop.png)

Gateway session `ebb8429d-9a32-4924-a158-05baa42998e5` started at
`18:47:30.172160076Z`, with target session
`48c00c1b-d38c-421d-9724-6b357d4c40f0`. The grant expired at
`18:50:39.207617Z`; the session ended at `18:50:39.424900414Z`, 0.217 seconds later.

Concurrent SSH grant `b45feb4a-681f-495b-99f6-95b0c66b49ff` returned the same
username and SID before expiry. Membership included Users, Remote Desktop Users,
`latch_ssh_actors` and OpenSSH Users, with medium integrity and no Administrators.
This establishes shared identity across transports; independent live revocation
preserving each transport's peer session remains unverified.

Follow-up RDP grant `ee73913e-16df-4eb3-a83a-1c279176352d` expired at
`18:54:45.266228Z`; session `d65a02e3-f815-4d40-aa8f-f2615a6a10b5` ended
0.107 seconds later. Its Desktop recording metadata identifies
`4b5c1839-c1ed-4252-9235-bb74ac2a149c`, target session
`2ee2ade3-6708-4dfa-9536-b4cef26adc48`. Playback was not verified.

## Corrections and lab preparation

Cleanup queried interactive RDP process ownership before filtering service session
0; a disconnected `rdpclip.exe` returned owner-query status 8. The helper now
filters by session first and avoids repeating completed SSH cleanup during final
RDP release. A second race involved a process exiting between enumeration and
its CIM owner query. Confirmed exited processes are skipped; unresolved ownership
of an existing process still fails closed. Older grants then completed cleanup
through the normal service. Windows management now allows 90 seconds, while other
targets retain 35 seconds. The focused management/Windows suite passed 41 tests;
the PowerShell fixture passed 36 checks. The trusted console confirmed the
installed helper hash above after deployment.

A native session exposed Windows diagnostic-data privacy setup. Selecting
**Required only**, then **Accept**, allowed the usable desktop above. The operator
subsequently set the `DisablePrivacyExperience` DWORD to `1` under
`HKLM\SOFTWARE\Policies\Microsoft\Windows\OOBE` through the trusted console.
This is external image/desktop preparation, separate from Latch's read-only RDP
bootstrap validation. Fresh-profile behavior after setting this policy remains
unverified. See the [lab runbook](../../lab/windows-access.md#prepare-the-target).

On the 24 GiB Apple Silicon host, x64 Windows runs under TCG. New-profile setup
and management commands remain slow. Reducing Latch Lima to 4 GiB was insufficient;
it was restored to **6 GiB**. At final acceptance the separate Nova Lima VM had
**10 GiB**, and Windows had **4 GiB**. Restarting Latch interrupted a separate
Nova validation clone, now stopped, whose evidence was preserved. These changes
do not establish a general performance diagnosis.

## Final cleanup and remaining acceptance

After acceptance the deployed grant store had **zero non-revoked grants**, and
its private credential directory had **zero files**. The trusted console confirmed
that `adam2444` no longer existed. Three disconnected sessions from earlier failed
account lifetimes required explicit operator logoff; this is distinct from the
successful run's grant cleanup. The final console query showed only Administrator.
The Administrator console was locked. Temporary validation scripts, HTTP staging,
the disposable native-client container/image and expired credentials were removed.
Operational VM disks, provisioning state, protected recovery credentials and trust
material were retained. The lab target and gateway were left running for fresh
grants at the end of acceptance.

The full Windows lifecycle matrix, independent live revocation with surviving
peer transports, reconnect denials, outage sweep, restart/retry and negative
TLS/direct-path cases remain incomplete. RDP recording playback and fresh-profile
behavior with the privacy policy remain unverified. Cloud-image/config-drive and
bare-metal deployment are outside this local target acceptance.

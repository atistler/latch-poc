# Windows Server SSH deployment — 2026-12-09

Real Windows SSH access passed through the running Latch API and Warpgate
0.30.2, authenticated by internal Rackspace Identity. The gateway version was
corrected after checking the running binary on December 10; 0.31.1 belongs to
the separate Kubernetes fixture. This is SSH deployment
evidence, not completion of the full Windows SSH/RDP acceptance matrix.

## Deployed target

- Inventory target: `win-server-2025`.
- Guest: Windows Server 2025 Datacenter Evaluation, x64, version 10.0.26100,
  standalone server, hostname `WIN-VH479503ST1`.
- Host: Apple Silicon; QEMU TCG, four emulated CPUs and 4 GiB guest memory.
  The existing `latch-arm64` Lima VM runs the access services.
- Windows SSH: host loopback `127.0.0.1:22225` forwards to guest TCP 22.
  Warpgate reaches the host endpoint through Lima at `192.168.5.2:22225`.
  Its isolated container has a single host route through `10.1.1.254`;
  no default route was added.
- Windows sees the QEMU NAT source `10.0.2.2`. Both management and actor SSH
  allow only that source. Latch inventory permits Windows SSH only.
- Target host-key fingerprint, exported through the trusted provisioning path:
  `SHA256:d5VxFa6LUkEP8+5jVMKWtLhz9iCl0SUaTpZNswpD5JA`.

Official evaluation media was booted and configured locally. No generalized
Glance image, Nova launch or Cloudbase-Init/config-drive first boot is claimed.
Disks, setup credentials and private evidence stay under ignored `.state`.

## Observed results

1. A real `tok` internal Racker token authenticated the live grant API. A fresh
   grant for the authenticated actor `adam2444` became active.
2. Bootstrap and a separate `-ValidateOnly` invocation passed on Windows. These
   checked the CA-only SSH configuration, restricted `latch` management helper,
   temporary actor model, firewall, scheduled sweep and local RDP prerequisites.
3. The grant connected through the pinned gateway and pinned target using an
   SSH certificate. The remote command returned Windows Server 2025 Datacenter
   Evaluation, a 64-bit OS, `ServerNT`, username `adam2444` and
   `administrator: false`. The account was a local temporary actor.
4. The session output marker `LATCH_WINDOWS_SSH_ACCEPTANCE` was present in a
   replayable recording. Session `b66687af-9352-4beb-92a4-983559e7d4aa` has
   recording `f354cb6c-bbe0-40e2-95ee-a5642da04a83`.
5. The probe revoked its grant and waited for Windows cleanup to finish. Its
   final report contained no pending cleanup. Earlier cleanup briefly returned
   `cleanup_pending`; the existing API retry recovered and reached `revoked`.
   Immediate cleanup on every request is not claimed.
6. Separate successful grants created actor SIDs ending in `1003` and `1004`,
   after final release of the preceding grant. This provides evidence of account
   deletion and recreation rather than reuse of a standing actor login.
7. A graceful shutdown followed by a normal start without the setup disk
   preserved SSH access. The post-boot grant
   `e22edb20-ef55-4e72-af9a-262c661f4c75` returned the same standard actor/platform
   properties, with a new SID ending in `1006`. Its replayable recording is
   `96968070-7e06-4b33-8910-e8479ad56900` in session
   `24cfce0f-2985-48ed-8936-a3a1d66d7cfb`. The old Administrator provisioning
   key was rejected after restart (`Permission denied (publickey)`).
   Post-boot revocation also completed; the final check found no Windows grants
   outside `revoked` and no pending cleanup. The VM was left running.

The passing smoke grant was `8e6cad40-d469-49c3-b788-411ca1d38221`.
Private evidence includes `.state/windows-target/check-smoke.json`,
`platform-evidence.json`, `recording-evidence.json`, and the bootstrap/validation
results exported on the private setup disk.

## Compatibility fixes and operation

Windows PowerShell exposes certificate EKU `ObjectId` as a string. Bootstrap now
compares that property directly instead of its nonexistent `.Value` member.
The corresponding fixture uses the real property shape. All 16 tests in
`tests.test_windows_user_data` and `tests.test_windows_bootstrap` passed.

The installed Windows OpenSSH rejected CIDR entries in `AllowUsers`. The lab
passes exact source IP `10.0.2.2` for both source parameters; the Windows firewall
restriction is equivalent to `/32`. This matches the documented Windows host
pattern and avoids the [upstream CIDR issue](https://github.com/PowerShell/Win32-OpenSSH/issues/1771).
General subnet patterns have not been accepted on this target.

The local lifecycle helper uses the existing private disk and restores the
gateway host route:

```sh
python3 scripts/windows/lab-vm.py start
python3 scripts/windows/lab-vm.py status
python3 scripts/windows/lab-vm.py stop
```

Start the Lima access services before `start`. Normal starts omit the private
provisioning media. Use the configured CLI to request and connect:

```sh
.venv/bin/latch grant --target win-server-2025 --transport ssh --ttl 300
.venv/bin/latch connect --grant GRANT_UUID
.venv/bin/latch revoke --grant GRANT_UUID
```

## Remaining acceptance scope

The later [RDP account report](2026-12-10-windows-rdp-accounts.md) records RDP
enablement and authentication; the statements below describe this SSH-only run.

Native RDP, overlapping SSH leases, active-session expiry/revocation, the full
negative authentication matrix and an API-unavailable Windows sweep were not
run as part of this SSH deployment. Local RDP readiness passed bootstrap, but
inventory exposes no RDP transport. The standard account cannot query the WMI
classes used by the existing harness's platform probe; the successful SSH probe
used readable OS registry properties and the current Windows identity instead.
TCG is slow, so successful command and cleanup checks allowed longer than the
existing full harness defaults.

An initial grant request during the cold boot returned HTTP 503 after its
management operation timed out. The API's existing retry completed cleanup and
reached `revoked`. A running QEMU process or listening SSH socket is therefore
insufficient as this emulated target's readiness signal; allow Windows startup
to settle before requesting access.

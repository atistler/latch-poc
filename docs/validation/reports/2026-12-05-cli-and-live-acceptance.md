# CLI separation and live acceptance — 2026-12-05

## CLI separation

The package now installs two executables. `latch` exposes `grant`, `grant-status`,
`revoke`, `connect` and `sessions`. `latch-lab` exposes the 13 local environment
commands documented in the [lab command reference](../../lab/commands.md).
Retired lab invocations under `latch` fail with migration guidance before
dispatch. Existing checkout configuration, credentials and persistent state are
retained.

Verification used the pinned Python 3.12 API environment:

- Full offline suite: **472 tests, 466 passed and six skipped**. The skips require
  their separate real-service fixtures; this result does not replace live acceptance.
- Focused CLI tests: **51 passed**, including both command boundaries, rejection
  before setup, lab dispatch, and installed-module execution outside the checkout.
- Built and installed the package into the project environment with `uv pip install
  --python .venv/bin/python .`; both installed executables returned the expected
  help from `/private/tmp`.
- Generated OpenAPI matches the applications. Pre-report documentation checks
  covered 64 Markdown files and 529 local references/fragments. The final pass,
  including this report and its navigation link, covered **65 Markdown files,
  533 local references/fragments, ten JSON examples and five SVGs**, with no
  errors. Seven API documentation tests passed. Updated diagrams were regenerated.

Local full-suite log: `/tmp/latch-cli-split-tests.log`.

## Live OpenStack and Linux first boot

The Lima host was resumed after adding the reviewed native RDP port forward to
its stopped configuration. Existing disks and the original Linux target were
retained. Source synchronization was corrected to include `scripts/windows`,
which the API Dockerfiles consume; a real tar regression now checks those build
inputs. Core, OS-access and network-device services became healthy.

The live host checks passed Nova service health, Neutron agent health, router
namespace availability and nested ARM64 KVM/UEFI. Vendor-data readiness reported
the `openbao-v1` profile and a public CA fingerprint.

A separate Linux acceptance VM, `63cecf1e-474d-470f-b6a6-15aec010928e`, booted
with config drive enabled and no user data. Cloud-init completed using
`DataSourceConfigDrive`. Inspection of its actual config drive confirmed the
default and restricted `latch` accounts, account helper, exact sudo rule, SSH CA
trust, SSH policy and bootstrap marker payload. The delivered cloud-config was
21,070 bytes with SHA-256
`e9053e24adce32dd812c21750cfc877350c0a732ec1a12bcb7d2fb8adbf8de88`.
The original target `13fdcc3d-0b86-4cc7-a460-13143ea2267e` was not reprovisioned.

This proves live delivery and successful cloud-init processing. A separate
component run using an explicitly synthetic actor subsequently established two
certificate-backed SSH sessions under the temporary `latch-acceptance` account,
sharing one Neutron forwarding rule. Both sessions and durable grants survived
an API restart. Account-management SSH returned successful helper responses.

Full lifecycle acceptance remains incomplete. Earlier admission attempts failed;
the later run stopped when first-grant revocation returned `cleanup_pending`.
The synthetic harness constructs another coordinator against the running API's
database, whereas the implementation uses process-local locks and expects one
coordinator per database. Overlapping reconciliation is therefore a harness
limitation and a possible cause requiring isolation before diagnosing a product
defect. No complete revoke/expiry pass is claimed. Recovery successfully released
the test account leases. This component run excludes HTTP authentication and
Identity and must not be treated as full acceptance.

Local component log: `/tmp/latch-linux-components-retry.log`; recovery log:
`/tmp/latch-linux-components-recovery.log`. The temporary runtime inventory and
firewall exceptions were restored after each attempt. Final inspection confirmed
all four test grants revoked, zero pending Linux grants, the original runtime
inventory restored, zero acceptance forwarding rules and zero acceptance-tagged
firewall rules across the filter, raw and NAT tables.

## Live Identity acceptance

The noninteractive `tok` preflight could not obtain a usable internal token.
Current connectivity and/or credential setup therefore blocks authenticated
acceptance. No valid Racker login, ownership-isolation acceptance or full
grant-to-session workflow is claimed by this run. Credentials were not written
to the report or test logs.

## Windows Server media and acceptance

Downloaded the official Windows Server 2025 evaluation VHDX through Microsoft's
[evaluation download page](https://www.microsoft.com/en-us/evalcenter/download-windows-server-2025).
The completed file is 11,686,379,520 bytes, matching the download response size.
Its locally computed SHA-256 is
`2d175924c8e647969a82e36f931b22397108bd94a030e0e947b7e66e47e0be9a`;
this is a local integrity record, not an independently published Microsoft checksum.
The media and source manifest are under ignored `.state/windows-evaluation/`.

The image has not been prepared or booted. Live Windows acceptance still requires
an OpenStack-ready image with the generic drivers and stock Cloudbase-Init
configuration, an x64 execution environment, and a native RDP client. This ARM
lab can offer x64 emulation, whose viability for this workload is unverified.
See [Windows image preparation](../../lab/windows-access.md#prepare-a-windows-server-image).
No Windows first-boot, CA-only SSH or native RDP pass is claimed.

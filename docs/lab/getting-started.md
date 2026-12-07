# Getting started

Build and operate the local proof of concept; see the [lab index](README.md) for its scope.

Build the local OpenStack lab, request a temporary Linux target grant, and connect
through Warpgate. OpenBao supplies SSH certificates; vendor data installs the
restricted account-management helper used to create temporary actor accounts.
Install the package from the repository root. It provides `latch` for access
grants and sessions, and `latch-lab` for lab lifecycle, service maintenance and
verification. Both work from any directory using this checkout’s configuration
and state.

The default backend is an ARM64 Linux VM managed by Lima. OpenStack runs directly
in that VM; Warpgate, OpenBao and the Latch APIs run in separate containers.
See the [infrastructure overview](architecture/infrastructure.md) for deployment
and networking details, and [validation status](../validation/status.md) for known
limits. Linux grants support `standard` (no sudo) and `admin` (full sudo);
Linux also supports explicit direct reachability for a separately bootstrapped
physical server or VM; the local lab exercises the OpenStack DNAT path. Windows local-account SSH
and native RDP are implemented for explicitly configured targets; real Windows
Server acceptance remains pending.

## Requirements

- Apple Silicon Mac, macOS 13.5 or later; nested acceleration requires supported M3-or-later hardware and macOS 15+.
- Lima (`brew install lima`), Python 3.10+, OpenSSH and `tar`. Docker Desktop is not required for the Lima backend.
- The internal `tok` utility, configured for Racker authentication. Grant commands and connection lookup require it; an internal Identity token with the exact `Racker` role is required by both access APIs. `latch sessions` uses local gateway administration credentials instead.
- Default Linux VM allocation: 8 GiB RAM, six CPUs and an 80 GiB sparse disk. Leave memory for macOS; a 16 GiB or larger Mac is preferable for this complete cloud.
- Internet access to Ubuntu cloud images/APT, Docker Hub, GHCR, OpenDev, PyPI and Warpgate releases.
- HTTPS access from both access API containers to `identity-internal.api.rackspacecloud.com`, including corporate network or VPN routing when required.

The stable OpenStack branch, current Ubuntu cloud images and packages are moving upstream inputs. This is a disposable connectivity lab, not a production cloud or a performance benchmark.

## Build and run

### 1. Install the access client and lab tool

Run these commands in a terminal on your Mac, from this repository's root
directory. Keep this checkout after installation: both tools read their scripts,
configuration and local state from it.

```sh
brew install lima
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
latch --help
latch-lab --help
cp .env.example .env
```

Copy `.env.example` only for a new setup. If `.env` already exists, edit it instead
of overwriting your settings. In a new terminal, activate this environment again
with `source .venv/bin/activate` from the checkout, or use the absolute path to
`.venv/bin/latch` and `.venv/bin/latch-lab`. If updating an existing installation,
rerun `python -m pip install .` to install the new `latch-lab` entry point.

### 2. Configure the lab and your identity

Configure resources and ports in `.env` before creating the Linux VM, including
`LAB_GATEWAY_RDP_PORT` (default `9203`) for native RDP. Its resource
and acceleration settings are creation-time choices; changing them for an existing
VM is rejected. `LAB_ACCEL=auto` probes nested KVM, `tcg` forces software emulation,
and `kvm` requires hardware acceleration. M1/M2 tenants use QEMU software emulation.

Configure the internal `tok` utility before running access tests:

```sh
tok rackersetup
latch-lab doctor
```

`tok` is a separately distributed internal tool; this repository does not install it.
Use your organization's installation instructions. Latch invokes
`tok --internal --no-clipboard --no-prompt racker` for protected API requests.
Your account must have the exact `Racker` role, and the access API containers
must be able to reach internal Identity. `latch-lab doctor` checks the Mac and Lima
configuration; it does not prove that Identity access or SSH login works.

### 3. Start and install OpenStack

```sh
latch-lab up
latch-lab install
latch-lab logs
```

`up` starts Lima and the core containers. `install` launches the background
OpenStack installation. Wait for `Installation complete` in the log before
continuing. Ctrl-C stops log following without stopping installation.

### 4. Provision and test Linux target access

```sh
latch-lab status
latch-lab provision
latch-lab verify
```

`provision` creates tenant resources and deploys both server and network-device
access, including freeRouter, TACACS+ and the LDAP foundation. It waits
up to 30 minutes for Nova ACTIVE; ACTIVE precedes SSH readiness. Existing named
resources are reused. `verify` checks the real SSH path, isolation and certificate
policy. It creates a temporary server grant if no current active grant exists,
then revokes the grant it created. A pre-existing grant remains yours to revoke.
Healthy containers alone do not establish acceptance. The device test is
`latch-lab network-verify`, described in the [network-device guide](network-device-lab.md).
It temporarily stops LDAP and TACACS+ services, so run it when no one needs the
device path. `latch-lab verify` tests the Linux target path only; it does not establish
Windows acceptance.

For an existing lab, complete the [Linux bootstrap and inventory cutover](server-access.md#trusted-linux-target-inventory)
before issuing new grants. Existing `ubuntu` inventory is retained for cleanup
and cannot issue new direct native-account grants. Guest bootstrap changes need
the [vendor-data cutover procedure](vendor-data-cutover.md), rather than an
inventory marker change alone. An older Lima VM also needs a reviewed port-forward
update before it can expose native RDP on `9203`.

## Connect to a Linux target

Missing `tok` credentials or unavailable internal Identity prevent grant creation,
inspection, connection lookup and revocation. See
[API authentication](../reference/api.md#actor-authentication) for validation and ownership.

```sh
latch grant --target TARGET_ID --transport ssh --access-role standard --ttl 300
latch connect --grant GRANT_UUID
```

Replace `GRANT_UUID` with the `grant_id` value in the JSON returned by
`grant`; do not type the placeholder literally. Linux login uses a temporary
account derived from the actor's name. `standard` gives a shell without sudo;
choose `--access-role admin` for full sudo when authorized. A standard shell
is not read-only. Actors cannot log in as native `ubuntu`, `root`, `admin` or
management `latch`. Connecting uses an existing grant and never creates one.
Type `exit` to disconnect; the grant remains active until expiry or revocation:

```sh
latch revoke --grant GRANT_UUID
```

Use `latch-lab host-shell` for the OpenStack host's `stack` shell, which has sudo access.
That is separate from the tenant shell. See [server access](server-access.md)
for target selection, trust, recordings and cleanup.

Replace `TARGET_ID` with the authorized Linux target ID in
`.state/lima/vm/inventory.json`. The target ID is independent of the underlying
server UUID; trusted inventory determines `target_type: linux` and SSH transport.
Windows targets share this OS inventory and advertise SSH and/or RDP in their
`transports` map. Network-device targets use their separate inventory and SSH.
See the [naming conventions](../design/naming-conventions.md).

## Windows target access

Add a reachable Windows Server target using the [Windows acceptance runbook](windows-access.md).
The template does not deploy a VM. Windows SSH creates a temporary standard
actor-named account with CA authentication; each RDP grant uses its own temporary local
account, logged off/deleted on cleanup. Trusted optional OpenStack network
inventory enables Nova/Neutron-managed paths; otherwise reachability is
preconfigured. Domain controllers are unsupported because they lack local accounts.
Request SSH or native RDP without a Linux access role:

```sh
latch grant --target win-server-acceptance --transport rdp --ttl 300
latch connect --grant GRANT_UUID
```

Native RDP uses laptop loopback port `9203` by default. The CLI prepares a
password-free `.rdp` file and a separate private credentials file for the native
client. Browser RDP and Active Directory integration are outside this workflow.
Real Windows Server SSH/RDP acceptance remains pending; follow the runbook to
collect evidence from an actual target.

## Network-device access

Network-device access is a standard Latch feature. `latch-lab provision` starts
freeRouter, TACACS+ and the LDAP foundation alongside server access. Request and
use a separate network-device target grant:

```sh
latch grant --target freertr --transport ssh --access-role readonly --ttl 300
latch connect --grant GRANT_UUID
```

See the [network-device guide](network-device-lab.md) for role policies,
validation and the `network-up` / `network-down` service controls.
Device command roles differ from Linux `standard`/`admin` OS privileges.

The former `./lab` and root `./server-*` scripts have been removed. Update existing
automation to use `latch` for access workflows and `latch-lab` for lab management,
as shown above. Lab commands formerly under `latch` must also move to `latch-lab`.

## Stop and resume

```sh
latch-lab down
latch-lab up
latch-lab verify
```

`up` resumes the existing services once the environment has been provisioned.
Routine restart does not require `provision`; use it when applying configuration
changes as described in [operations](operations.md).
`down` retains volumes, VM disks and laptop state. Deleting Lima or its volumes
can destroy the cloud and SSH CA. Read [operations and recovery](operations.md)
before changing backends, resetting state or restoring backups.

## Next steps

- [Inspect failures and config-drive files](troubleshooting.md).
- [View recordings and development credentials](server-access.md#ssh-certificates-and-target-trust).
- [Understand authorization and grant lifecycle](access-workflows.md).
- [Run offline and live validation](../validation/README.md).
- [Browse all documentation](../README.md).

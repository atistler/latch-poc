# Local lab command reference

These commands manage the local proof of concept. For actor, target, transport,
grant and session terminology, see the [definitions](../definitions/README.md).
For target access commands, use the [product command reference](../reference/commands.md).

## Installation and checkout selection

Install the package using [getting started](getting-started.md#build-and-run), then
run `latch-lab --help`. The same package also installs the separate `latch` access
client. `latch-lab` works from any directory and uses the configuration
and state of the checkout where it was installed. Set `LATCH_ROOT` to an absolute
checkout path to operate a different checkout. Keep the checkout in place after
installing; reinstall with `python -m pip install .` if you move it or update the
CLI entry point.

The default backend is Lima. Linux target grants and the network-device
integration require it. The legacy backend is retained for recovery; new direct
native-account provisioning and connections are refused. Use the CLI
with Lima rather than running old grant/revoke scripts inside the Linux host.

## Lifecycle and service commands

Run these commands on your Mac. The [quick start](getting-started.md#build-and-run)
explains installation order and resource requirements.

| Task | Command |
| --- | --- |
| Check host prerequisites | `latch-lab doctor` |
| Start or resume the host and provisioned access services | `latch-lab up` |
| Install OpenStack on a new host | `latch-lab install` |
| Follow installation logs | `latch-lab logs` |
| Inspect lab containers and host status | `latch-lab status` |
| Provision Linux and network-device access | `latch-lab provision` |
| Enable RDP on an opted-in Lima Windows target | `latch-lab windows-enable-rdp --target WINDOWS_TARGET_ID` |
| Verify real Linux target access and certificate policy | `latch-lab verify` |
| Open the OpenStack host shell | `latch-lab host-shell` |
| Inspect a certificate from the separate operator signing policy | `latch-lab certificate` |
| Stop services and the Linux host, retaining state | `latch-lab down` |

For Windows setup prerequisites, grant restrictions and recovery, see
[explicit lab RDP setup](windows-access.md#enable-rdp-explicitly-in-the-local-lab).

`latch-lab host-shell` opens the Linux **OpenStack host**, where the `stack` account
can use sudo. `latch connect --grant GRANT_UUID` opens a session on the grant's
**target** using a temporary actor-named Linux/Windows SSH account, per-grant
temporary Windows RDP account, or leased network-device account. Linux grants use
`standard` (no sudo, the CLI default) or `admin` (full sudo); actors do not log
in directly as `ubuntu`, `root`, `admin` or the management `latch` account.
The [infrastructure overview](architecture/infrastructure.md) explains the
separate host and tenant shells and network isolation.

## Network-device service maintenance

Network-device access is part of the standard provisioned lab. `latch-lab provision`
starts its services; `latch-lab up` resumes them after provisioning. The `network-*`
commands allow independent device-service maintenance and acceptance testing.

| Task | Command |
| --- | --- |
| Build and start freeRouter/TACACS+ and their LDAP foundation | `latch-lab network-up` |
| Run real LDAP, SSH, command-policy and lifecycle acceptance | `latch-lab network-verify` |
| Stop freeRouter, TACACS+ and the device-router | `latch-lab network-down` |

The generated network-device target ID is `freertr`. Request a grant using the
[access commands](../reference/commands.md#network-device-access); use its returned
grant ID for inspection, connection and revocation. The
[network-device lab guide](network-device-lab.md) defines command permissions,
credential handling, persistent state and validation limits.

`network-verify` temporarily stops and restores LDAP/TACACS+ services. It disrupts
device access while testing failure behavior. See [lab validation](validation.md)
for prerequisites and the full set of live checks.

## Verification and readiness

`latch-lab verify` exercises real tenant access through Warpgate, Neutron isolation,
recordings and certificate policy. Neutron API acceptance of a forwarding rule
does not guarantee that its data path has converged immediately. The live harness
probes gateway-to-server connectivity before attempting SSH; temporary convergence
delay is separate from grant authorization. Existing Linux targets require an
explicit [bootstrap and inventory cutover](server-access.md#trusted-linux-target-inventory)
before new temporary-account grants can be issued; changing inventory alone
does not update guest bootstrap.

Windows local-account SSH and native RDP are implemented, but `latch-lab verify`
does not test Windows. Use the [Windows Server acceptance runbook](windows-access.md)
with a real target; that acceptance remains pending. Native RDP publishes
`LAB_GATEWAY_RDP_PORT` (default `9203`), and an existing Lima VM must have the
corresponding reviewed port forwarding. The template does not deploy Windows.

For portable checks and recorded evidence, see [validation](../validation/README.md).
The live [lab validation procedures](validation.md) describe checks that change
access state or interrupt services.

## Removed command names

Lifecycle and service commands formerly invoked through `latch` now require
`latch-lab`; the access client rejects them. Reinstall the package to add the new
entry point. The former `ssh` command is now `latch-lab host-shell`. The former
`recordings` command is now `latch sessions`, which lists gateway session metadata rather than recording data.
Replay recordings through the Warpgate administration interface. Target access
uses `grant`, `grant-status`, `connect` and `revoke`; former resource-specific and
account-centric commands are removed. See the
[product command reference](../reference/commands.md#removed-command-names).

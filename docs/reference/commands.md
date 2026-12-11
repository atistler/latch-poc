# Command reference

Use `latch --help` to see the access commands. The separate `latch-lab`
tool manages the local environment; [local lab commands](../lab/commands.md) cover installation, lifecycle,
service maintenance and verification. See the [definitions](../definitions/README.md)
for actor, target, transport, grant, session and subordinate account.

## Installation

From the repository root, install the package into a Python 3.10+ environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
latch --help
latch-lab --help
```

The same package installs both entry points. Keep the checkout: both commands
resolve its scripts, configuration and state when called from another directory.
Set `LATCH_ROOT` to an absolute checkout path to select another checkout. Reinstall
after updating installed entry points; this split adds `latch-lab`. The current
access client still requires the configured Lima transport described below;
separating the commands does not introduce a standalone remote deployment client.

Grant commands require the internal `tok` utility and configured Racker
credentials. Latch obtains an internal token for protected API calls; the APIs
require the exact `Racker` role and validate through internal Identity. This
includes grant inspection and revocation, plus the grant lookup performed before
connecting. See [authentication](api.md#actor-authentication).

| Task | Command |
| --- | --- |
| Request a target grant | `latch grant --target TARGET_ID --transport ssh --ttl 300` |
| Inspect a grant | `latch grant-status --grant GRANT_UUID` |
| Open a target session | `latch connect --grant GRANT_UUID` |
| Export Kubernetes gateway credentials | `latch kubeconfig --grant GRANT_UUID` |
| Revoke a grant | `latch revoke --grant GRANT_UUID` |
| List gateway sessions | `latch sessions` |

`latch sessions` lists gateway session metadata, not grants or recording data.
It currently uses the checkout's gateway administration credentials directly;
it is not an actor-scoped grant API operation and does not use `tok`. View and
replay recordings through the gateway administration interface.

## Target selection and options

An actor requests a grant for an OS or network-device target, transport, policy
and expiry. An account is the subordinate login username. Trusted inventory
selects the adapter.

| Option | Applies to | Behavior |
| --- | --- | --- |
| `--target TARGET_ID` | `grant` | Required; selects an authorized target from trusted inventory. |
| `--transport ssh\|rdp\|kubernetes` | `grant` | Defaults to `ssh`; target inventory must advertise the requested transport. |
| `--ttl SECONDS` | `grant` | Lifetime from 1 to 300 seconds; default 300. Connecting does not renew it. |
| `--access-role ROLE` | `grant` | Linux: `standard` (default) or `admin`. Device/Kubernetes: `readonly` (default), `operator`, `admin`. Omit for Windows. |
| `--grant GRANT_UUID` | `grant-status`, `connect`, `kubeconfig`, `revoke` | Selects an existing grant owned by the authenticated actor. |

Replace `TARGET_ID` and `GRANT_UUID` with actual identifiers. Target IDs need not
equal infrastructure resource UUIDs. Grant issuance prints JSON containing
`grant_id`, `target_id`, `target_type` and `transport`. No command lists all
grants or renews a grant. The CLI records the internal adapter for each newly
issued grant. For older grants it queries both services; only `404` means absent.
An unavailable service, authentication failure or duplicate grant ID stops
discovery.

Connecting uses an existing grant and never creates one. Disconnecting closes
that session and leaves the grant active until revocation or expiry. A grant can
admit multiple sessions while valid. Inspect cleanup state after revoking:
`cleanup_pending` means access may still be active, and expiry alone does not
terminate an established SSH session. See the [access workflow](../guides/access-workflows.md#grant-state-and-cleanup).

## Linux target grants

Trusted inventory identifies these targets with `target_type: linux`. The current
network strategies support OpenStack DNAT or explicitly preconfigured direct
reachability to VMs/physical servers; grants provision actor-named temporary
accounts. Choose standard shell access (no sudo) or full sudo with `--access-role
admin`. A standard shell is not read-only. Native root/admin/ubuntu/latch logins
are unavailable to actors. Direct strategy does not provision routes or firewall
rules; bootstrap and endpoint trust are still required.

```sh
latch grant --target TARGET_ID --transport ssh --ttl 300
latch grant --target TARGET_ID --transport ssh --access-role admin --ttl 120
latch grant-status --grant GRANT_UUID
latch connect --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

Multiple target definitions may refer to one server. Revoking one grant preserves
shared network resources while another effective grant still needs them. The
[Linux target guide](../guides/server-access.md) explains certificates, trust and
cleanup; the [API reference](api.md) describes HTTP contracts and ReDoc access.

## Windows access

```sh
latch grant --target win-server-acceptance --transport ssh --ttl 300
latch grant --target win-server-acceptance --transport rdp --ttl 300
latch connect --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

RDP connection preparation writes a password-free `.rdp` file and a separate
owner-only credentials JSON file under `.state/lima/rdp/`. Enter that gateway
password in the native client; the CLI prints the private file path, not the
password. It launches an available client or leaves files for manual use. SSH
command/TTY options are rejected for RDP. A missing native client leaves the grant
active until revoke/expiry. Confirm revocation to remove the local credential
file. See [Windows setup](../guides/windows-access.md) for TLS trust and limitations.

## Kubernetes access

```sh
latch grant --target TARGET_ID --transport kubernetes --access-role readonly --ttl 300
latch kubeconfig --grant GRANT_UUID
kubectl --kubeconfig /absolute/path/printed/by/latch.json get pods
latch revoke --grant GRANT_UUID
```

`kubeconfig` prints the path of a private file containing a grant-scoped gateway
token. `connect` also prepares this file. The
[Kubernetes guide](../guides/kubernetes-access.md) covers inventory-approved
namespace/role mappings, the test credential provider, gateway setup and limits.

## Network-device access

Trusted inventory identifies these targets with `target_type: network_device`.
The target's allowed access roles and the actor's policy must both permit the
requested role.

| Task | Command |
| --- | --- |
| Request a read-only grant | `latch grant --target TARGET_ID --transport ssh --access-role readonly --ttl 300` |
| Request operator access | `latch grant --target TARGET_ID --transport ssh --access-role operator --ttl 300` |
| Request device administration | `latch grant --target TARGET_ID --transport ssh --access-role admin --ttl 300` |
| Inspect a grant | `latch grant-status --grant GRANT_UUID` |
| Open an interactive device session | `latch connect --grant GRANT_UUID` |
| Revoke a device grant | `latch revoke --grant GRANT_UUID` |

Access-role names do not describe every permitted command. See the
[network-device guide](../guides/device-access.md) for authorization and credential
handling, and the [lab policy](../lab/network-device-lab.md#command-policy) for
current command-level enforcement.

## Current implementation constraints

The current CLI's Linux target grants and network-device integration require a
configured Lima deployment. Complete the [local setup](../lab/getting-started.md#build-and-run)
and [provisioning](../lab/commands.md#lifecycle-and-service-commands) before using
these commands. The legacy backend is retained for recovery and does not provide
equivalent access workflows. Windows requires explicit target configuration and
a reachable Windows Server; the acceptance template does not deploy a VM.

## Removed command names

Use `grant`, `grant-status`, `connect` and `revoke`; former resource-specific and
account-centric access commands are removed. The former `recordings` command is
now `latch sessions`. Lab lifecycle and service commands have moved to
`latch-lab`; they are not aliases under `latch`. The former `ssh` management
command is now `latch-lab host-shell`, which
opens the lab management host rather than a target session; see
[lab command migration](../lab/commands.md#removed-command-names).

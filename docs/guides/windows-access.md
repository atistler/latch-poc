# Windows target access

A Windows **target** can offer SSH and native RDP as separate **transports**.
SSH creates a temporary actor-named standard local **account** and uses
short-lived SSH certificates. Each RDP **grant** gets a separate temporary local account;
its password is never delivered to the requesting **actor**. Domain controllers
are unsupported because this workflow requires local accounts. Active Directory
integration and browser RDP are outside the current scope.

The implementation includes a Windows Server acceptance configuration and
harness. Real Windows first boot, SSH and native RDP acceptance remains pending;
see [validation status](../validation/status.md). Target provisioning uses
[config-drive user data](vendor-data.md#windows-guest-contract), including for
Nova-backed Ironic nodes without HTTP metadata. See the
[lab runbook](../lab/windows-access.md) for target setup.

## Request access

Current authentication requires a validated internal Identity token with the
exact `Racker` role. Permissions authorize SSH and RDP independently on a target.
Windows grants have no `--access-role`; Linux privilege choices do not apply.
Like Linux, Windows uses CA-only SSH and restricted management. OpenStack Windows
targets can use Nova/Neutron-managed access paths through trusted `network`
inventory; other targets need explicitly preconfigured reachability.
The SSH actor account and temporary RDP accounts are standard local users.
SSH accounts are mapped durably from immutable actor ID to normalized actor name;
overlapping grants share that actor account through independent leases. The final
SSH lease removes the login. Unmanaged accounts and ownership collisions reject.

```sh
latch grant --target win-server-acceptance --transport ssh --ttl 300
latch connect --grant GRANT_UUID
latch revoke --grant GRANT_UUID

latch grant --target win-server-acceptance --transport rdp --ttl 300
latch connect --grant GRANT_UUID
```

Replace the target ID with an eligible configured target and use the returned
grant UUID. For SSH, the actor's client key authenticates to the gateway. The
gateway then presents a short-lived CA-signed certificate to Windows; both SSH
host keys must match trusted pins. Password and keyboard-interactive SSH login
are disabled. The helper removes Administrator and Remote Desktop Users
memberships from temporary SSH actors. It does not install an explicit deny-RDP
logon right; review local and domain policy so another entitlement does not
grant these standard accounts RDP access.

For RDP, the API reaches the restricted local `latch` management account over
certificate-authenticated, host-key-pinned SSH. Its forced helper creates a
grant-specific account named `lat_` followed by the first 16 UUID hexadecimal
characters (20 characters total) and a random temporary Windows password.
Concurrent grants use different accounts, so one grant does not reset another's
password. Warpgate uses that account/password for target NLA authentication.
Windows local-account RDP still requires a password; an SSH CA does not replace
RDP's target authentication or TLS identity.

The actor receives separate, grant-specific **gateway** RDP credentials through
the owner-only credentials API. The CLI stores those credentials in a mode
`0600` JSON file and prepares a password-free `.rdp` file for a native client.
No target password is returned to the actor. Passwords are absent from process
arguments, ordinary grant responses and the `.rdp` file. Protect the local
credential file while the grant is valid. If a native client is unavailable,
the CLI reports how to use the prepared files.

The native client must trust the gateway TLS certificate. Independently, the
gateway verifies the Windows target certificate chain and the actual RDP
endpoint host, and requires NLA. The pinned gateway has no TLS-name override:
a floating IPv4 endpoint needs the exact typed IP SAN, not a textual IP DNS SAN. Configure both trust boundaries. Browser desktop UI/API/stream routes are
blocked at the HTTP front end; the native RDP listener remains available.

## Lifetime and cleanup

Grants last at most 300 seconds including preparation. Each grant has independent
gateway admission. Only the owner may inspect, retrieve credentials for or revoke
a grant. Gateway credentials are available only for an active RDP grant and are
returned with `Cache-Control: no-store`.

Revocation/expiry first removes gateway admission and closes its sessions,
rejecting reconnects. For RDP, the target helper then logs off that grant account's
Windows sessions and deletes the account; other grants retain their own accounts.
The API retries failed cleanup, and a minute SYSTEM task sweeps expired managed
SSH/RDP leases as an outage backstop. Neither retry interval is a guaranteed deadline
when the target or required services are unavailable. `cleanup_pending` means
complete cleanup has not been confirmed; check for final state `revoked`.

The helper retains SSH lease history to reject stale retries. New grants stop at
4,096 retained leases per actor account or 768 KiB of serialized state, leaving
room for existing leases to release and expire. Safe history compaction remains
follow-up work; do not delete the ledger to bypass this limit.

The restricted `latch` management identity remains after grants end; actor
SSH accounts are removed after their final lease. Locally generated SSH account
passwords are discarded and are not authentication inputs to Latch. Persistent
management/service identities, cleanup
availability and pending Windows acceptance limit the current implementation of
Latch's zero standing permissions goal.

See the [API reference](../reference/api.md), [command reference](../reference/commands.md)
and [Windows acceptance runbook](../lab/windows-access.md).

# Windows target access

A Windows **target** can offer SSH and native RDP as separate **transports**.
Both use a temporary Identity-named standard local **account**, such as `adam2444`.
SSH uses short-lived certificates; RDP uses a temporary password that is never
delivered to the requesting **actor**. Domain controllers
are unsupported because this workflow requires local accounts. Active Directory
integration and browser RDP are outside the current scope.

The implementation includes a Windows Server acceptance configuration and
harness. Lab Windows first boot, a usable native RDP desktop and concurrent SSH
with the same account SID are verified. The full lifecycle matrix and RDP
recording playback remain pending. See
[validation status](../validation/status.md). Target provisioning uses
[config-drive user data](vendor-data.md#windows-guest-contract), including for
Nova-backed Ironic nodes without HTTP metadata. See the
[lab runbook](../lab/windows-access.md) for target setup.

## Target prerequisites

Bootstrap works whether RDP is enabled or disabled. Latch provisions CA-only SSH
and temporary local-account management without changing RDP settings. An SSH-only
target does not need an RDP listener or certificate.

When an actor requests RDP, Latch checks local readiness through the restricted
SSH management helper. The CLI reports that RDP is disabled or incorrectly
configured when those checks fail; no usable RDP grant is issued. The target
operator owns the RDP service, listener, NLA/TLS settings, certificate/private key,
chain trust and source-restricted firewall policy. Successful local checks do
not establish gateway trust or end-to-end reachability; those still need
independent verification. Latch does not deliver
PFX files, private keys or certificate passphrases through the config drive.
See the [Windows provisioning contract](vendor-data.md#windows-guest-contract)
for exact checks and prerequisites.

## Request access

Current authentication requires a validated internal Identity token with the
exact `Racker` role. Permissions authorize SSH and RDP independently on a target.
Windows grants have no `--access-role`; Linux privilege choices do not apply.
Like Linux, Windows uses CA-only SSH and restricted management. OpenStack Windows
targets can use Nova/Neutron-managed access paths through trusted `network`
inventory; other targets need explicitly preconfigured reachability.
Accounts are mapped durably from immutable actor ID to normalized actor name,
using the same Identity naming convention as SSH and network-device access.
Windows names are lowercase, restricted to letters, digits, underscores and
hyphens, and bounded to 20 characters; long names receive a deterministic hash
suffix. The mapping survives Identity renames. Overlapping SSH and RDP grants
share that actor account through independent leases. The final lease removes
the account. Unmanaged accounts and ownership collisions reject.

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
are disabled. The helper removes Administrator membership and enables SSH and
Remote Desktop Users membership only while their respective grants exist.
It does not install an explicit deny-RDP
logon right; review local and domain policy so another entitlement does not
grant these standard accounts RDP access.

For RDP, the API reaches the restricted local `latch` management account over
certificate-authenticated, host-key-pinned SSH. It checks RDP readiness before
creating actor access. If RDP is disabled, configure it through the customer's
normal management process and retry the grant. If RDP is misconfigured, review
NLA, TLS, the running listener/service and its bound certificate. Latch does not
enable or repair RDP automatically. Its forced helper creates or
retains the same Identity-named account used by SSH and enables its RDP group.
Concurrent RDP grants share the upstream password so one admission does not
invalidate another. The API retains it in an owner-only file while any actor
lease remains, deletes it after final cleanup, and generates a fresh password
for the next account lifetime. Windows lease records contain no password.
Warpgate uses that account/password for target NLA authentication.
Windows local-account RDP still requires a password; an SSH CA does not replace
RDP's target authentication or TLS identity.

The actor receives separate, grant-specific **gateway** RDP credentials through
the owner-only credentials API. The CLI stores those credentials in a mode
`0600` JSON file and prepares a password-free `.rdp` file for a native client.
No target password is returned to the actor. Passwords are absent from process
arguments, ordinary grant responses and the `.rdp` file. Protect the local
credential file while the grant is valid. If a native client is unavailable,
the CLI reports how to use the prepared files.

The pinned gateway accepts TLS viewer connections and validates the gateway
credentials itself. The CLI disables viewer CredSSP and supplies FreeRDP's
password through a private stdin pipe; other native clients prompt for it.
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
rejecting reconnects. Ending the final RDP lease removes RDP membership and logs
off that actor's Windows desktop sessions. Ending the final SSH lease removes SSH
membership and terminates its service-session processes, preserving RDP desktop
processes. Other leases retain the account and their protocol membership. Once
all SSH and RDP leases end, the helper disables and deletes the owned account.
The API retries failed cleanup, and a minute SYSTEM task sweeps expired managed
SSH/RDP leases as an outage backstop. Neither retry interval is a guaranteed deadline
when the target or required services are unavailable. `cleanup_pending` means
complete cleanup has not been confirmed; check for final state `revoked`.

The helper retains actor lease history to reject stale retries. New grants stop at
4,096 retained leases per actor account or 768 KiB of serialized state, leaving
room for existing leases to release and expire. Safe history compaction remains
follow-up work; do not delete the ledger to bypass this limit.

The restricted `latch` management identity remains after grants end; actor
accounts are removed after their final lease across both transports. SSH-only
account passwords are generated locally and discarded. Persistent
management/service identities, cleanup
availability and pending Windows acceptance limit the current implementation of
Latch's zero standing permissions goal.

See the [API reference](../reference/api.md), [command reference](../reference/commands.md)
and [Windows acceptance runbook](../lab/windows-access.md).

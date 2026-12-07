# Network device target access

Latch grants an **actor** temporary access to a network device **target** over
SSH. A **grant** binds the actor, target, transport, access policy and expiry.
Each grant can authorize zero or multiple **sessions** while valid. The device
login account is subordinate to the target; it is not the actor's identity.
See the [definitions](../definitions/README.md).

The current implementation uses a temporary LDAP account managed by OpenBao.
Warpgate supplies that account's password to the device, which authenticates and
authorizes commands through TACACS+. This is directory-backed device access;
Latch does not provision or delete device-local accounts. Support for arbitrary
device platforms depends on their authentication and command-policy integration.

## Request and use a grant

The current CLI obtains an internal Identity token through `tok`. The API requires
the exact `Racker` role and derives grant ownership from the validated Identity
user ID. Applications and automation are part of the actor model, but separate
authentication methods are not implemented. Both the target's allowed access
roles and the actor's permissions must permit the request.

```sh
latch grant --target TARGET_ID --transport ssh --access-role readonly --ttl 300
latch grant-status --grant GRANT_UUID
latch connect --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

Replace `TARGET_ID` with an authorized network device target ID and `GRANT_UUID`
with the returned `grant_id`. Only the owning actor can inspect, connect with or
revoke the grant. An Identity role establishes request eligibility; the grant's
`access_role` selects device privileges. These are separate policies.

The supported access-role names are `readonly`, `operator` and `admin`. The
implemented TACACS+ policy permits diagnostics for `readonly`, a narrow additional
set of changes for `operator`, and all commands for `admin`. Consult the
[implemented command policy](../lab/device-access.md#trusted-inventory-and-role-eligibility)
before relying on a role: diagnostic commands can expose sensitive configuration
or open outbound connections. The role name alone does not define a universal
policy for every device platform.

## Credentials and target trust

Each grant creates a unique leased LDAP username/password and isolated gateway
admission. The client authenticates to Warpgate using its SSH key; Warpgate uses
the temporary password on its separate connection to the target. The API response
and CLI output do not expose that password. The target's AAA logs identify the
temporary LDAP account; gateway records associate sessions with the grant.

Trusted inventory fixes the target endpoint and independently trusted SSH host
key. A request cannot choose a different actor, endpoint or host-key pin.
Warpgate rejects a host-key mismatch. Obtaining a key from an endpoint alone does
not establish its identity; operators must establish trust through a separate
provisioning or administration channel.

`gateway_ssh_username` identifies the gateway's `user:target` selector, rather
than the LDAP login account. Warpgate records terminal sessions. `latch sessions`
lists gateway session metadata; recordings are separate objects available through
the gateway's administration interface.

## Expiry and cleanup

The maximum grant lifetime is 300 seconds from the start of issuance, and a
shorter LDAP lease can reduce it. Connecting does not extend the deadline.
Disconnecting closes a session without revoking the grant.

Revocation or expiry closes the grant's gateway sessions, removes temporary
gateway admission and revokes its LDAP lease. Grant state persists across service
restart. Failed cleanup enters `cleanup_pending` and is retried; confirm the grant
reaches `revoked` before treating cleanup as complete.

Gateway membership expiry and LDAP account expiry prevent new access but do not
independently close an established SSH session. A service outage can delay active
termination until cleanup recovers. Revoking a password also does not erase old
database pages, backups or session recordings.

See the [general access workflows](access-workflows.md),
[network device implementation and runbook](../lab/device-access.md),
[command reference](../reference/commands.md#network-device-access) and
[API authentication](../reference/api.md#actor-authentication).

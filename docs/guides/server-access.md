# Linux target access

Latch grants an **actor** temporary access to a **target** over a selected
**transport**. A grant binds that actor, target, policy and expiry; it can authorize
zero or multiple SSH **sessions** while valid. An account is the underlying OS
login, separate from the actor and the grant. See the
[definitions](../definitions/README.md).

The Linux target adapter supports SSH to VMs or physical servers. Trusted
`neutron_dnat` inventory coordinates OpenStack networking; explicit `direct`
inventory uses preconfigured reachability without Nova/Neutron coordinates. New Linux grants use temporary actor-named local
accounts, with `standard` (shell without sudo) or `admin` (full sudo) privileges.
Strict Linux `readonly` and `operator` command catalogs remain deferred; the
network-device roles with those names are separate policies.

## Request and use a grant

Your actor must be authorized for the target in trusted inventory. The current
CLI obtains an internal Identity token through `tok`; protected API calls require
the exact `Racker` role. Grant ownership comes from the validated Identity user
ID, rather than a caller-supplied name. Applications and automation are part of
the actor model, but separate authentication methods are not implemented.

```sh
latch grant --target TARGET_ID --transport ssh --access-role standard --ttl 300
latch grant-status --grant GRANT_UUID
latch connect --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

Replace `TARGET_ID` with an authorized target ID and `GRANT_UUID` with the
`grant_id` returned by `grant`. A target ID selects trusted inventory; it is not
an OS username or an infrastructure resource ID. Only the owning actor can
inspect, connect with or revoke the grant.

The CLI defaults Linux grants to `standard`; request `--access-role admin` only
when authorized for full administration. The API requires an explicit Linux
access role. A validated Identity name supplies the initial account name;
ownership follows the immutable actor ID. Protected names, collisions with
another actor and existing unmanaged accounts are rejected.

The maximum lifetime is 300 seconds, measured from the start of issuance.
Preparation time counts against it. Connecting does not create or extend a
grant. Exiting a shell closes that session; the grant remains valid until
revocation or expiry.

## Credentials and target trust

The client authenticates to Warpgate with its SSH key. Warpgate opens a separate
connection to the Linux target using its own key and a short-lived actor-account user
certificate signed by OpenBao. The client receives no target private key, signing
key or direct target credential. The target must already trust the SSH CA and
have the Latch bootstrap policy installed. A locked local `latch` service account
can invoke only the root-owned account helper through a forced SSH command;
actors cannot use it for an interactive shell. Actor admission excludes native
`root`, `admin` and `ubuntu` logins.

An SSH user certificate authorizes an account login; an SSH host key identifies
the endpoint. The client checks the gateway's host-key pin, and Warpgate checks
the target's independently trusted host-key pin. A mismatch blocks the connection.
Grant requests cannot replace the trusted endpoint, host key or OS username.

The response field `gateway_ssh_username` is Warpgate's `user:target` selector;
it is distinct from the actor-named target account. The target checks the signed
gateway identity against the exact live grant, so another grant for the same
account does not make an expired grant usable. Warpgate records sessions.
`latch sessions` lists gateway session metadata; recordings are separate objects
available through the gateway's administration interface.

## Expiry and cleanup

Revocation or expiry closes the grant's gateway sessions and removes its
permission to reconnect. Shared network access remains until no other effective
grant needs that target's network path. Cleanup preserves the host-key trust
needed by other grants.

Same-actor grants for the same physical target share an account when their
privileges match, including grants through inventory aliases. A different
privilege is rejected until all previous grants finish cleanup. The final grant
disables the account, kills its remaining processes, removes managed sudo policy
and deletes the login. Its home and files are retained; the username and UID stay
reserved for the same actor. Administrator access can create root-level
persistence beyond this account-cleanup boundary.

Grant state survives service restart. `cleanup_pending` means cleanup is
incomplete and access may still be active; confirm the state becomes `revoked`.
The background worker retries unfinished cleanup. Certificate or gateway
membership expiry alone does not terminate an established SSH session, so a
service outage can delay active termination until recovery.

Existing targets need explicit bootstrap cutover before accepting new temporary
account grants. Updating vendor data or rebooting alone does not update an old
config drive. Existing legacy grants retain their original cleanup snapshots.
See the [vendor-data integration guide](vendor-data.md) for first-boot delivery
and the boundary between bootstrap installation and per-grant account creation.

See the [general access workflows](access-workflows.md),
[Linux implementation and runbook](../lab/server-access.md),
[command reference](../reference/commands.md#linux-target-grants) and
[API authentication](../reference/api.md#actor-authentication).

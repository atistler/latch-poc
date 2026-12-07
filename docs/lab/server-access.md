# Linux target access

This runbook describes Linux access in the local lab. For the general workflow, see [Linux target access](../guides/server-access.md).

Use the installed `latch` command after completing [getting started](getting-started.md).
This lab uses the Linux adapter with OpenStack Neutron DNAT. Explicit direct
inventory also supports preconfigured physical servers or VMs without Nova
coordinates; see [network strategies](../reference/configuration.md#network-strategies).

Install and configure the internal `tok` utility before requesting access. Each
protected API call requires an internal Identity token with the exact `Racker`
role. Latch obtains it through `tok`; grant ownership follows the validated
Identity user ID. See [API authentication](../reference/api.md#actor-authentication).

## Grants and revocation

Run these commands on your Mac. `grant` prints JSON containing a
`grant_id`; replace `GRANT_UUID` below with that value. Each grant lasts at most
300 seconds, including time spent before connecting.

```sh
latch grant --target TARGET_ID --transport ssh --access-role standard --ttl 300
latch grant-status --grant GRANT_UUID
latch connect --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

Replace `TARGET_ID` with an authorized target ID from trusted inventory.
Inventory selects the Linux adapter; the underlying OpenStack server UUID is a
separate field. Grant inspection, connection and revocation select the returned
grant ID. Connecting never creates a grant; disconnecting does not revoke it.

New Linux grants create temporary actor-named accounts. `standard` provides a
shell without sudo or privileged supplementary groups; `admin` provides full
sudo. The CLI defaults to `standard`, while API requests must specify the role.
Inventory authorizes each actor/target/role combination. Linux strict
`readonly`/`operator` command policies remain deferred and are distinct from
the implemented network-device roles.

The initial username comes from the validated Identity name; the durable mapping
uses the immutable actor ID. Names are normalized and checked for protected
names, collisions and unmanaged accounts. Same-role overlapping grants share
one account per actor and physical server, including inventory aliases. A
different privilege is rejected until every preceding grant finishes cleanup.

Revoking or expiring a grant starts cleanup. The API closes its gateway sessions
and removes permission to reconnect. It removes the grant's Neutron forwarding
rule only after no other grant needs that server's network path. A disabled
gateway target can remain temporarily to preserve the shared server host-key pin
for other grants.

Cleanup first removes gateway admission and closes the grant's sessions, then
releases its account lease. After the final effective lease it disables the
account, kills remaining UID processes, removes its managed sudo rule and
deletes the login without deleting files. The retained home becomes root-owned
and mode `0700`; its username and UID remain reserved for the same actor. A later
grant restores that actor's home. Root-level persistence created through admin
access is outside this account boundary.

Cleanup state survives an API restart. `cleanup_pending` means at least one
cleanup action failed and will be retried; it does not confirm that access has
ended. The API's background worker must run to close an active session. Expiring
a certificate or gateway role assignment alone does not terminate an existing
SSH session.

See the [full server access workflow](access-workflows.md#linux-server-access),
[command reference](../reference/commands.md#linux-target-grants) and
[API reference with ReDoc access](../reference/api.md).

## Trusted Linux target inventory

The likely production server inventory is
[Zamboni](https://resources.rackspace.net). This is a planned integration: the
current POC reads local JSON from `.state/lima/vm/inventory.json` and does not
query Zamboni. The `targets` inventory maps a target ID to `target_type: linux`,
`transport: ssh`, `account_mode: temporary`, an explicit OpenStack `server_id`
and network resources. It records trusted SSH host keys and limits which actors
may request each privilege. The username is derived by Latch, rather than selected
in a grant request. Old `ubuntu` inventory must complete bootstrap cutover before
new temporary-account grants can be issued. See the [inventory schema and migration](../reference/configuration.md#target-inventory-migration).

## SSH certificates and target trust

Actor traffic uses separate client-to-gateway and gateway-to-target SSH
connections. Account management has its own service credential:

| Connection | Credential | Where the private key stays |
| --- | --- | --- |
| Laptop → Warpgate | Laptop SSH key, authorized for this grant | `.state/lima/gateway_ed25519` on your Mac |
| Warpgate → server | Gateway SSH key plus a short-lived actor-account user certificate signed by OpenBao | Gateway storage; the CA signing key stays in OpenBao |
| Linux adapter → target through Warpgate | Service-only gateway admission and a `latch` bootstrap certificate | Adapter management key and gateway storage; no actor receives this credential |

An SSH **user certificate** proves permission to use a server account. An SSH
**host key** proves the identity of the server you are connecting to. Latch pins
(stores and checks) the gateway's host key on the laptop and the server's host
key in Warpgate. A key mismatch blocks the connection; investigate it rather
than disabling the check.

Latch creates a unique Warpgate user, role and SSH target for each grant.
Warpgate records the terminal session in persistent storage. OpenBao stores its
SSH certificate authority (CA) and persistent data in the Linux VM's `openbao`
Docker volume. The gateway signing role issues five-minute certificates; the
grant's gateway authorization can expire sooner than the certificate. Target
admission checks the certificate's signed gateway key ID against the exact live
lease, including expiry. A surviving grant for the same account cannot authorize
a released or expired grant's certificate.

View and replay recordings in the administration interface at
`https://localhost:9200/@warpgate/admin` (self-signed TLS in this lab).
This URL assumes the default `LAB_GATEWAY_API_PORT=9200`.

```sh
latch sessions  # list gateway sessions; replay recordings from the administration UI
```

The administration UI path is `/@warpgate/admin`; an HTTP 401 at `/` is expected.

`latch-lab certificate` remains an operator inspection command for the separate restricted lab signing role. Its certificates are not how the laptop authenticates to Warpgate.

### How a new VM learns to trust the CA

Nova, OpenStack's compute service, calls `POST /v1/vendor-data` with instance
context during VM provisioning. Latch fetches OpenBao's public SSH CA key and
returns cloud-init configuration for CA trust, SSH policy, the account helper,
the local management account and local time service.
Fetching that public key does not require a signing token.

The Linux image must provide cloud-init, OpenSSH server, Python 3, sudo, the
standard account-management commands and `pkill`. The public CA endpoint must
be ready before Nova requests the profile. First boot creates `latch-management`
and `latch-actors`, installs `/usr/local/libexec/latch-accounts` and its restricted
sudo rule, and configures root-run certificate-principal checks. Dynamic vendor
data also writes `/etc/latch/bootstrap.json` with the operator profile revision
and CA fingerprint. It contains no signing token, CA private key or actor
credential. See [vendor-data integration](../guides/vendor-data.md).

Nova writes this configuration to `openstack/latest/vendor_data2.json` on the
VM's **config drive**, a small attached disk containing provisioning metadata.
Cloud-init applies it inside the VM. The CA public key arrives as vendor data;
the CA private key never leaves OpenBao. The password-locked local `latch` account
has no interactive SSH access: a forced command permits only the root-owned
JSON account helper. Per-grant preparation invokes that helper to create or
reuse the actor's account. Its root-only ledger records ownership and recovery
intent before OS changes.

Existing VMs retain their original config drive. Running `latch-lab provision` or
rebooting an existing VM does not replace its provisioning data. Use the
[cutover and recovery procedure](vendor-data-cutover.md) when a VM needs updated
bootstrap configuration. Do not mark an old inventory target as temporary until
the helper, SSH policy, management access and account lifecycle have been
validated on that target. Preserve old grant snapshots for cleanup.

The tenant has 1 GiB RAM and an 8 GB disk. Cloud-init installs
`TrustedUserCAKeys`, disables authorized-key, password and keyboard-interactive
login, and blocks native `root`, `admin` and `ubuntu` actor admission. The actor
signing role accepts managed usernames; a root-owned principals command checks
the live lease and signed gateway key ID. The separate `latch-bootstrap` signing
role permits only `latch`, and that account accepts only bootstrap gateway IDs.

### Development credentials

These credentials are for this local POC. The URLs below use default ports.

| Service | Credentials |
| --- | --- |
| Warpgate, `https://localhost:9200/@warpgate/admin` | `admin`; generated password in `.state/lima/warpgate/admin-password` (Lima backend) |
| OpenBao, `http://127.0.0.1:8200` | Userpass `latch` / `latch-local-only` |
| OpenStack | Admin password `latch-openstack` |

The diagnostic operator signing role still permits `ubuntu` certificates with a
15-minute maximum; the updated target policy rejects that native login. The
gateway uses separate actor and bootstrap signing roles for five-minute target
certificates and session attribution. OpenBao signing permission, gateway
authorization and the target's live-lease checks are distinct controls.

**Local lab only:** OpenBao and Latch use HTTP on private lab networks; Warpgate
administration uses self-signed HTTPS. OpenBao automatically unlocks (unseals)
its encrypted storage using root-only recovery material in
`/opt/latch/bao/init.json` in its persistent volume. This makes local restarts
convenient but places the recovery material beside the data it protects. Protect
the VM disk, service volumes and backups; use a different secret-custody design
before deploying outside the POC.

## Related documentation

The disposable certificate acceptance container has validated OpenBao restart
and CA persistence, real OpenSSH forced bootstrap operations, standard/admin
sudo boundaries, concurrent leases, stale and expired certificate denial,
native-account denial, detached-process termination, account deletion and retained
home/UID reuse. This exercises the helper and SSH policy directly; it does not
by itself validate a running Warpgate deployment or cut over an existing VM.

- [End-to-end access workflow](access-workflows.md#linux-server-access).
- [Linux privilege roles and deferred catalogs](../design/server-roles.md).
- [Current validation status](../validation/status.md#server-access).

# Network-device target access and credential lifecycle

This runbook describes the local lab credential services and policy. For the general workflow, see [network-device access](../guides/device-access.md).

The network device target adapter creates a temporary directory account and tells Warpgate how to
use it to log in to a network device. OpenBao manages the account's lifetime as a
**lease**: an expiring credential that Latch can revoke early. The server access
path uses SSH certificates and a separate OpenBao service.

Use the [network-device lab guide](network-device-lab.md#build-and-use) to build
and start the device services. This page explains credential custody, trusted
inventory, grant issuance and cleanup. The [access workflow](access-workflows.md#network-device-access)
shows how those pieces grant end-to-end access.

## Credential services

`latch-lab provision` starts the device services. `latch-lab network-up` builds or updates
them separately. The key services are:

- `openldap`: stores temporary users and their role groups.
- `ldap-openbao`: creates and revokes those users through its LDAP plugin.
- `device-api`: checks user permissions and coordinates grants.
- `tacacs` and freeRouter: enforce device login and command permissions.

OpenLDAP and LDAP OpenBao keep their data in persistent volumes. The network device target adapter
stores grant metadata in its own SQLite database. No device service publishes a
host port; the CLI reaches the API through the Lima control connection.
The server's SSH CA service remains separate.

The OpenBao LDAP plugin is pinned to `secrets-ldap-v0.1.0`; the build verifies its
architecture-specific SHA-256 checksum. See the [OpenBao LDAP engine](https://openbao.org/docs/secrets/ldap/)
and [plugin release](https://github.com/openbao/openbao-plugins/releases/tag/secrets-ldap-v0.1.0).

```mermaid
flowchart LR
    CLI["Mac · latch + tok"] -->|"Encrypted Lima control channel"| HOST["Request runs inside device-api container"]
    HOST -->|"Loopback HTTP · X-Auth-Token"| API["Network device target adapter"]
    API -->|"HTTPS · validate token + Racker role"| ID["Internal Identity"]
    API -->|"Issue/revoke LDAP lease · scoped token"| BAO["Isolated LDAP OpenBao"]
    BAO -->|"LDAPS 636 · constrained manager"| LDAP["OpenLDAP · temporary users + groups"]
    API -->|"Pinned HTTPS · SSH target + expiry + cleanup"| WG["Existing Warpgate"]
    WG --> REC["Persistent terminal recordings"]
```

The directory, LDAP OpenBao and network device target adapter use service management `10.1.3.0/24`.
The device itself is on routed device management `10.1.4.0/24`. Warpgate must
reach its SSH address; the device must reach TACACS+ for login and command checks.
In this lab, tac_plus-ng checks the temporary OpenLDAP account and role group.
The separate vendor-data API only reads OpenBao's public SSH CA key.

## Administrative identity and secret custody

Latch generates service secrets once in the Mac's `.state/lima/device/`
directory, with owner-only file permissions (`0600`), then copies them into the
Linux host's `.state/device/` directory. Do not delete these files to rotate
credentials while the LDAP/OpenBao volumes still exist: the saved service
credentials must match the persistent data.

For user requests, the CLI gets a token from `tok` and sends it in
`X-Auth-Token`. The API validates it against internal Identity and requires the
exact `Racker` role. Each grant belongs to an actor, identified by the validated Identity user ID
stored as `actor_id`; another actor cannot inspect, connect with or revoke it. See
[API authentication](../reference/api.md#actor-authentication).

The network device target adapter and LDAP OpenBao use HTTP on the private lab network. Identity
validation uses HTTPS. Add TLS before deploying these services outside the POC.
The network device target adapter runs as UID 10001, but it holds Warpgate administration rights so
it can manage targets. Treat it as a privileged service: compromising it can
affect gateway access, even though it does not run as root.

For existing labs, migration copies only known state files from the prior
directory when the destination file does not already exist. Existing Docker
backing volumes retain their old physical names solely to preserve data; the
logical service (`ldap-openbao`), Compose profile (`device`) and state directory
(`.state/device/` in Lima) use generic device-access names. No appliance
deployment is retained by this compatibility mapping.

## Trusted inventory and role eligibility

A target ID selects a network device. Its temporary LDAP account is the
subordinate login identity. Linux and network devices use SSH; Windows targets support SSH and native RDP. See the
[naming glossary](../design/naming-conventions.md).

The likely production device inventory is the
[Nautobot API](https://nautobot.prod.undercloud.rackspace.net/). This is a planned
integration: the current POC reads local JSON and does not query Nautobot.

`network-up` registers freeRouter with its exported persistent host key. Trusted inventory is stored in `.state/lima/device/inventory.json` with an address, port, and **independently trusted** OpenSSH host public key:

```json
{
  "targets": {
    "freertr": {
      "target_type": "network_device",
      "transport": "ssh",
      "host": "REPLACE_WITH_PRIVATE_DEVICE_ADDRESS",
      "port": 22,
      "host_public_key": "REPLACE_WITH_TRUSTED_OPENSSH_PUBLIC_KEY",
      "access_roles": ["readonly", "operator", "admin"]
    }
  },
  "permissions": {"role:Racker": {"freertr": ["readonly", "operator", "admin"]}}
}
```

Both the target's `access_roles` and the actor's permissions must allow the request.
The `role:Racker` entry is the default permission set for accepted Racker users;
a user-ID entry overrides that default. `readonly`
permits operational diagnostics and outbound connections. `operator` also
permits changing only the `loopback99` description and saving configuration;
AAA, accounts, management access and other configuration changes are denied.
`admin` permits all commands. The operator allowlist is intentionally narrow
and needs review before expansion. Diagnostics can still expose configuration
secrets or open outbound connections. See
the [command policy](network-device-lab.md#command-policy) for exclusions and
[current validation status](../validation/status.md) for tested coverage.

This JSON is a template, not a runnable configuration. Replace both placeholder
values with the actual device address and an OpenSSH public host key obtained
through a trusted provisioning or administration channel. `latch-lab network-up`
registers the lab router automatically; you do not need to replace its generated
inventory to use the default device.

For additional devices or per-user permission entries, `latch-lab network-up`
copies the inventory and recreates the API to load it. It protects the generated
`freertr` entry and its default `role:Racker` policy: changing that endpoint, host
key or default role list makes setup refuse the change for explicit review.
Do not treat `network-up` as a general inventory editor. Invalid host keys fail
API startup. `ssh-keyscan` retrieves the key presented by an
endpoint but does not prove who owns it, so do not use its output as the only
source of trust. A grant request cannot override the inventory endpoint or
choose a different caller identity.

## Grant issuance and connection

Run these commands on your Mac. Replace `GRANT_UUID` with the `grant_id` returned
as JSON by `grant`. Use that ID for inspection, connection and revocation. Type `exit` to leave the router
shell before running `revoke`, or revoke it from another Mac terminal.

```sh
latch grant --target freertr --transport ssh --access-role readonly --ttl 300
latch connect --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

Each grant creates a unique LDAP username/password and a dedicated Warpgate user,
role and SSH target. The laptop authenticates to Warpgate with its SSH key;
Warpgate supplies the temporary password when it connects to the device.
Neither the CLI output nor the API response contains that password.

The network device target adapter stores lease identifiers and grant metadata in SQLite. Warpgate
stores the target password while it is needed. Protect gateway storage, backups
and recordings. Revoking a credential prevents its future use but does not
securely erase old database pages or backups.

The Warpgate user and target are named `latch-device-<grant UUID without hyphens>`.
The router authenticates a separate LDAP username: currently `l` followed by
15 random characters, generated by OpenBao. Device AAA logs therefore contain
that temporary LDAP identity; gateway records identify the corresponding grant.

## Expiry, revocation and recovery

The maximum grant lifetime is five minutes, measured from issuance, not from
connection. Connecting does not extend it. Exiting the shell disconnects you but
leaves the grant active until expiry or revocation.

On startup and every two seconds, the API checks saved grants for unfinished or
expired work. It closes gateway sessions, removes temporary gateway objects and
revokes LDAP leases. A failed action leaves the grant in `cleanup_pending`, and
the worker retries it. That state means cleanup is incomplete.

An API or gateway outage can delay closing an established session. Gateway role
expiry blocks new authorization, and OpenBao's lease expiry removes the temporary
account when its expiry processing runs; neither action alone ends an existing
SSH session. Restore the failed service and confirm cleanup completes.

Run one API process per grant database. The coordinator uses locks inside that
process, so multiple workers sharing a database would not provide safe parallel
coordination. It refuses new grants if gateway recording or strict host-key
checking is disabled, or if a gateway default role would grant unintended access.

## Verification scope

`network-verify` checks real LDAP password binds, group membership, password hashing, constrained manager/reader ACLs and explicit lease revocation before exercising device SSH and command policy. The offline suite also covers ownership checks, concurrent grant isolation, partial failures, durable restart cleanup, HTTP authentication and the expiry worker. See the [network-device guide](network-device-lab.md#command-policy) for command policy,
the [acceptance checklist](network-device-checklist.md) for required
evidence and the [current validation status](../validation/status.md) for results.

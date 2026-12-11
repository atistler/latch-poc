# Configuration sources

This reference describes trusted target inventory, actor authorization and
configuration migration. For environment settings, private state locations,
bootstrap behavior and routing, see [local lab configuration](../lab/configuration.md).
The [definitions](../definitions/README.md) distinguish actors, targets, accounts,
access roles, grants and sessions.

## Source templates

| Directory | Purpose and consumer |
| --- | --- |
| `config/openstack/` | DevStack base `local.conf`; installation and acceleration selection render the active DevStack configuration. |
| `config/network/` | FreeRtr hardware/software templates and TACACS+ command policy, copied into their container images. |
| `config/ldap/` | OpenBao dynamic-account creation/deletion LDIF templates. |
| `config/windows/` | Windows Server SSH/native RDP inventory and acceptance template. |
| `config/device/` | Initial network device target inventory, copied only when no private inventory exists. |

Template edits affect later builds, provisioning or initial preparation. Editing
an example does not replace an existing inventory or update a running service.
Use the relevant deployment procedure to apply reviewed changes.

## Access identity and inventory policy

Both access APIs require an internal Rackspace Identity token in `X-Auth-Token`
with the exact `Racker` role. The CLI requires `tok` and obtains the token for each
protected API call. There is no stored bearer-token fallback. The API
containers need HTTPS egress to `identity-internal.api.rackspacecloud.com`.

The validated Identity user ID becomes the grant's `actor_id`. Inventory
`permissions` can use `role:Racker` to define allowed target IDs or network-device
target/access-role combinations for authenticated Rackers. An Identity user-ID
entry overrides the role default entirely; an empty actor entry denies access.
This network-device `permissions` fragment allows three access roles by default,
limits one actor to readonly access and denies another actor. Replace the
example user IDs with actual validated Identity IDs:

```json
{
  "permissions": {
    "role:Racker": {"edge-01": ["readonly", "operator", "admin"]},
    "identity-user-id-to-limit": {"edge-01": ["readonly"]},
    "identity-user-id-to-deny": {}
  }
}
```

This is a policy fragment, not a complete inventory. Linux target permissions use a
target-to-role map, such as `{"web-01": ["standard", "admin"]}`. Legacy
target-only lists authorize standard access only; they never imply administrator
access. Windows target policy lists permitted transports, such as
`{"win-server-acceptance": ["ssh", "rdp"]}`. Linux and Windows entries may coexist
in the same OS inventory.
These IDs select OS or network-device targets; they need not equal server UUIDs.

Policy migration translates the previous `lab-operator` policy
to that role key while preserving its target and role restrictions. This policy
migration does not transfer ownership of old grants; expiry cleanup continues
for them. If both old and new keys exist, migration stops for an explicit review.
Inventory changes apply when the relevant API restarts; the POC does not watch
files for updates. They also do not automatically revoke active grants.
Treat inventories as operator-managed policy. Review and back up permission and
host-key changes rather than replacing inventory to bypass a conflict.
See [API authentication](api.md#actor-authentication) for the validation
protocol and failure responses.

## Target inventory migration

Both access services read a `targets` map. Target IDs match
`^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$`. IDs must be unique across the two
inventories for CLI selection; duplicate IDs fail closed. Each entry identifies
its `target_type`. Linux and network devices use `transport: ssh`; Windows uses
a `transports` map advertising `ssh` and/or `rdp` independently. The Linux entry
retains the actual OpenStack `server_id`, with `account_mode: temporary` and an
empty `username`; the coordinator supplies the actor account at grant issuance.
The following is an illustrative Linux target/policy fragment; an operational
inventory also needs trusted gateway configuration:

```json
{
  "targets": {
    "web-01": {
      "target_type": "linux",
      "transport": "ssh",
      "network_strategy": "neutron_dnat",
      "server_id": "11111111-1111-4111-8111-111111111111",
      "project_id": "22222222-2222-4222-8222-222222222222",
      "port_id": "33333333-3333-4333-8333-333333333333",
      "floating_ip_id": "44444444-4444-4444-8444-444444444444",
      "host": "198.51.100.20",
      "port": 22001,
      "host_public_key": "REPLACE_WITH_TRUSTED_OPENSSH_PUBLIC_KEY",
      "internal_ip": "10.20.0.15",
      "security_group_id": "55555555-5555-4555-8555-555555555555",
      "username": "",
      "account_mode": "temporary"
    }
  },
  "permissions": {"role:Racker": {"web-01": ["standard", "admin"]}}
}
```

### Network strategies

`network_strategy` is trusted inventory configuration: `direct` or `neutron_dnat`.
Linux defaults to `neutron_dnat` to preserve deployed inventories and snapshots.
For a directly reachable Linux VM or physical server, select `direct`, omit all
Nova/Neutron coordinates, and supply the SSH endpoint/pin and temporary-account
bootstrap policy. An optional UUID `server_id` supplies stable target identity:

```json
{
  "target_type": "linux",
  "transport": "ssh",
  "network_strategy": "direct",
  "server_id": "11111111-1111-4111-8111-111111111111",
  "host": "linux.example.test",
  "port": 22,
  "host_public_key": "REPLACE_WITH_TRUSTED_OPENSSH_PUBLIC_KEY",
  "account_mode": "temporary",
  "username": ""
}
```

Without explicit `server_id`, direct Linux derives a stable UUID from its host
and port. Changing that endpoint changes account/management lease identity;
retain an explicit stable UUID for a target whose endpoint can move. Endpoint or
pin changes still require trusted review and cannot bypass active cleanup.
Direct networking performs no firewall, route or infrastructure changes. Unknown
strategies, incomplete Neutron coordinates and direct targets carrying Neutron
coordinates reject before side effects. Devices support `direct` only. NSX is not
implemented.

A network device target uses `access_roles` for target access-role eligibility:

```json
{
  "targets": {
    "edge-01": {
      "target_type": "network_device",
      "transport": "ssh",
      "network_strategy": "direct",
      "host": "192.0.2.20",
      "port": 22,
      "host_public_key": "REPLACE_WITH_TRUSTED_OPENSSH_PUBLIC_KEY",
      "access_roles": ["readonly", "operator", "admin"]
    }
  },
  "permissions": {"role:Racker": {"edge-01": ["readonly"]}}
}
```

These addresses are illustrative. Obtain actual host keys through a trusted
provisioning or administration channel; a key presented by an endpoint alone
does not prove its identity.

Multiple Linux target IDs can refer to one server; their grants share its network lease until
the final effective grant completes cleanup.
Target definitions for the same server must use the same network coordinates;
a conflicting new path is blocked until the old effective grants complete cleanup.

Explicit migration helpers recognize original server/VM/device inventories and
the intermediate account-centric schema. They convert the inventory map to
`targets`, `account_type` to `target_type`, `linux_local` to `linux`, and
`connection_protocol` to `transport`, preserving permissions and host-key pins.
They rename the old Linux `login` field to `username` and the network-device
eligibility list to `access_roles`. API startup normalizes retained older
configuration in memory; provisioning and the CLI write the canonical schema.
Conflicting old/new definitions stop migration for review;
the bootstrap must not silently choose a definition or replace policy. Existing
server UUIDs may remain target IDs after migration; later target IDs need not
match resource identifiers.

Migration preserves deployed service identities, resource markers, state paths
and backing volumes so that credentials, grants and cleanup resources remain
reachable. The [lab configuration](../lab/configuration.md#target-inventory-migration)
lists the retained deployment names.
Public commands use `grant --target TARGET_ID --transport ssh`, `connect`,
`grant-status` and `revoke`. HTTP uses `/v1/grants` on the separate management
listeners. Resource-specific and account-centric access aliases are removed.
See the [definitions](../definitions/README.md).

## OS management and Windows target trust

Kubernetes targets also use the shared server API inventory, with
`target_type: kubernetes`, `transport: kubernetes`, approved namespace/role
references and a separate provider configuration. See the complete
[Kubernetes configuration and credential-provider guide](../guides/kubernetes-access.md).

Linux temporary-account inventory also needs `management_gateway` with `host`,
`port` and a trusted `host_public_key`, reachable from `server-api`. The lab uses
`warpgate:2222`. The API persists its management SSH key under
`/data/account-management/`; it never offers that identity to actors. The gateway
OpenBao backend must explicitly allow both signing paths `latch-warpgate` and
`latch-bootstrap`.

The common `gateway` object advertises client SSH host/port/key and `rdp_host` /
`rdp_port` (lab `localhost:9203`). See the complete
[Windows inventory template](../../config/windows/inventory.example.json).
Windows inventory contains `target_type: windows` and `transports`. Retained
`username` is a compatibility field rather than an actor-account selector; SSH
logins derive from the authenticated actor and are created per account lease. A pinned `ssh` endpoint is required even for targets
whose actor policy permits only RDP: it carries restricted account management.
An optional `rdp` endpoint advertises native RDP. The same pinned SSH endpoint
carries the restricted `latch` management principal; no target `management`
object is supported. The top-level `management_gateway` supplies the
service-reachable gateway endpoint/pin.

For OpenStack-managed Windows networking, add `network` containing trusted
`server_id`, `project_id`, `port_id`, `floating_ip_id`, `internal_ip` and
`security_group_id`. The IDs are UUIDs; transport hosts must match the same
floating IPv4 address. Transport `port` values are reserved external forwarding
ports (for example SSH `22002`, RDP `23389`), mapping to target SSH `22` and RDP
`3389`. Latch checks Nova/Neutron ownership before creating gateway `/32` rules
and owned forwarding paths. Set `network_strategy: neutron_dnat` explicitly, or
let the presence of `network` select it. Without `network`, Windows defaults to
`direct`; explicit direct plus Neutron coordinates rejects. SSH is shared across both transports for management;
RDP forwarding exists only while RDP grants require it. Omit `network` only when
trusted infrastructure already supplies explicitly preconfigured reachability.

No `credential_file` or fixed Windows password is accepted. SSH uses a short-lived
CA certificate and temporary standard actor-account lease; the restricted `latch`
helper creates or retains the same Identity-named standard account across SSH and RDP
leases. Overlapping RDP grants retain the same upstream password. No domain identity
or built-in Administrator is an actor target account.

RDP targets require both `verify_tls: true` and `nla: true`. Install the target's
issuing CA in the gateway system trust store. For a routed floating-IP endpoint,
the certificate must match the RDP endpoint's actual `host`. The pinned gateway
has no TLS-name override: an IPv4 endpoint requires that exact typed IP SAN,
not a DNS SAN containing the textual IP. For example, `100.64.10.121:23389`
requires IP SAN `100.64.10.121`. No `tls_server_name` field is supported. The lab gateway's own certificate is a separate client-facing trust boundary.
No TLS-skip or trust-on-first-use path is provided.

Old `ubuntu` inventories normalize to `account_mode: legacy` for recovery only.
Their saved grants can be inspected and cleaned up, but new admission is blocked
until explicit target/bootstrap cutover. See [Linux cutover](../lab/server-access.md).
Vendor-data profiles and their Windows prerequisites are documented separately in
[vendor-data integration](../guides/vendor-data.md).

## Legacy backend compatibility

The legacy Docker backend retains status and cleanup for old OS resources. New
Linux provisioning, grants and connections require the Lima backend and explicit
cutover to temporary accounts; the historical direct `ubuntu` path is refused.

## Windows vendor-data profiles

The vendor-data service reads `LATCH_WINDOWS_PROFILES_FILE`; Compose mounts
`config/windows/profiles.json` read-only. The committed empty mapping disables
Windows image selection. Copy the adjacent example and replace all values. This
map is separate from OS access inventory: it binds trusted Nova image UUIDs to
first-boot policy containing the public SSH CA and trusted SSH source settings.
Legacy RDP identity/thumbprint profile fields are optional and do not make RDP
readiness a bootstrap prerequisite.
No account password is preseeded. Bootstrap configures SSH and restricted
account management whether RDP is enabled or disabled, leaving RDP settings
unchanged. RDP grant requests validate local readiness through management SSH;
the CLI reports disabled or misconfigured RDP to the actor. A usable RDP session
requires NLA/TLS, a bound trusted certificate/private key and restricted firewall
policy configured through the customer's normal management process.
The API and CLI payloads contain public configuration only; PFX/passphrase delivery
and the `ca_certificate_path` profile field are removed. A fixed image-ID map does
not solve per-target identity selection or external RDP provisioning.
See the complete [Linux/Windows vendor-data contract](../guides/vendor-data.md).

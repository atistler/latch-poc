# Naming conventions

The approved model centers access on a target. Apply it across public interfaces,
configuration, durable grant state, code, and current documentation. This revision
supersedes the earlier account-centric naming. There are no legacy CLI or HTTP
aliases. Linux grants use temporary actor-named accounts with a `standard` or
`admin` access role. Windows supports local-account SSH and native RDP; real
Windows Server acceptance remains pending.

The shared [definitions](../definitions/README.md) describe actors, targets,
accounts, transports, access roles, grants and sessions. This page specifies how
those terms appear in interfaces and migration behavior. Broader account-strategy
and CA-scope questions remain in the [decision register](../decisions/README.md);
the current Linux implementation provisions temporary accounts.

External protocol names stay intact: Rackspace Identity `user` and `roles`,
OpenStack `servers` and `device_id`, SSH certificate principals, LDAP attributes,
and Warpgate `users`, `roles`, `targets`, and `username`.

## Interfaces

- CLI: `latch grant --target web-01 --transport ssh --access-role standard --ttl 300`,
  `latch connect --grant UUID`, `latch grant-status --grant UUID`, and
  `latch revoke --grant UUID`. Target selection is required. SSH is the CLI
  default. Infer the internal adapter from the inventory; no target type flag.
  Linux uses `--access-role standard|admin` (CLI default `standard`); network
  devices use their configured access roles. Omit this option for Windows.
  `--transport rdp` selects native RDP for a Windows target advertising it.
  `latch-lab host-shell` opens the OpenStack management host shell; `latch sessions`
  lists gateway session metadata. They replace `latch ssh` and
  `latch recordings`. Infrastructure commands retain their resource meanings.
  `latch` exposes only `grant`, `grant-status`, `revoke`, `connect` and `sessions`;
  all lab lifecycle, service maintenance and verification commands use the
  separate `latch-lab` entry point. Both are installed from the same package.
- HTTP: `/v1/grants` and `/v1/grants/{grant_id}`. Creation requires `target_id`
  and `transport`, with `ttl_seconds` defaulting to 300. SSH requires
  `public_key`; Linux and network devices require `access_role`. Windows grants
  select an allowed transport and reject Linux access roles. Responses identify
  `target_id`, `target_type`, and `transport`, plus grant state and connection
  details.
  `gateway_ssh_username` is the gateway's `user:target` selector, distinct from
  the subordinate target account's `username`. RDP uses `gateway_username`;
  its password is available only to the authenticated grant owner through
  `/v1/grants/{grant_id}/credentials`, never in grant status.
  The internal `server-api:8320` serves Linux and Windows from a shared OS
  inventory; `device-api:8310` serves network devices. `Idempotency-Key` supports
  both OS target types and is rejected on network-device targets.
- Inventory: `targets` maps IDs to target definitions with `target_type` and
  `transport: ssh` for Linux/network devices or a `transports` map for Windows.
  Target types are `linux`, `windows` and `network_device`; transports describe
  connections, not account categories. Linux uses `account_mode: temporary` and
  either direct reachability or trusted OpenStack coordinates. Linux and Windows
  SSH usernames derive from actor names; Windows SSH is standard-only. RDP creates
  a temporary `lat_<16 UUIDhex>` account per grant. The intended architecture uses
  temporary actor-named accounts across target types; current Windows RDP/device
  naming differences remain explicit implementation gaps. Network strategies
  are `direct` and `neutron_dnat`; NSX remains future work. Permissions select target IDs.
  Duplicate target IDs across inventories fail CLI selection rather than
  selecting an arbitrary adapter.
- Persistence: ownership is `actor_id`, selection is `target_id`, and cleanup
  snapshots use `target_json`. Migrate prior state transactionally without
  losing expiry, ownership, idempotency keys, gateway namespaces, or leases.

Gateway port settings are `LAB_GATEWAY_API_PORT`, `LAB_GATEWAY_SSH_PORT` and
`LAB_GATEWAY_RDP_PORT` (native RDP defaults to laptop loopback port `9203`).
The former `LAB_API_PORT` and `LAB_WORKER_PORT` remain configuration aliases;
see [configuration precedence](../lab/configuration.md#local-lab-settings)
for conflict handling and direct Compose behavior.

## Migration and verification

Recognize original server/vm/device inventories and the superseded `accounts`
inventory only in migration helpers. Translate `linux_local` to `linux` and
`connection_protocol` to `transport`, rejecting conflicting old/new definitions.
Preserve operator permissions, IDs, host-key pins, and resource markers. Keep
Compose service identities, resource prefixes, state paths, and volumes where
renaming would orphan resources. Migrate both original and account-centric
SQLite schemas, including snapshots, atomically and idempotently. API startup
consumes retained inventory formats in memory; producers write canonical files.
Old native-account Linux inventory remains available for cleanup, but new grants
require an explicit [temporary-account cutover](../lab/server-access.md#trusted-linux-target-inventory).
Changing an inventory marker alone does not update a guest's bootstrap.

Target IDs match `^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$`. Definitions on the same
server must use matching network coordinates and share its network lease until
its final effective grant ends. Changed network coordinates cannot receive new
grants while an older path still has effective grants; cleanup uses its stored
snapshot. Existing idempotent retries return their original grant first.

The CLI records internal adapter routing for newly issued grants and safely
discovers older grants. Only HTTP 404 means absent; service or authentication
failures cannot be reported as a missing grant. Ambiguous IDs fail closed.

Verify removed public names, transport validation, migration across restart,
ownership, idempotency, shared-resource cleanup, CLI routing, installation,
documentation generation, and the offline suite. See [validation status](../validation/status.md)
for recorded evidence and the distinction between implemented Windows support
and pending real Windows Server acceptance.

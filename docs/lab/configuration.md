# Local lab configuration

This page describes the checked-in local POC environment. Its backend settings,
addresses, state paths and bootstrap rules are deployment details. See the
[general configuration reference](../reference/configuration.md) for inventory
schema, actor authorization and migration semantics, and the
[infrastructure overview](architecture/README.md) for the topology.

## Local lab settings

Copy [`.env.example`](../../.env.example) to `.env` in the checkout before creating
the lab. Use plain `KEY=value` lines; this parser does not interpret shell quotes,
`export`, variable expansion or inline comments. For example:

```dotenv
LAB_BACKEND=lima
LAB_ACCEL=auto
LAB_MEMORY=8192
LAB_CPUS=6
LAB_DISK=80G
```

| Setting | Default | Meaning |
| --- | --- | --- |
| `LAB_BACKEND` | `lima` | `lima` uses an ARM64 Linux VM on Apple Silicon. `legacy` retains the Docker/QEMU backend. |
| `LAB_ACCEL` | `auto` | Tenant CPU acceleration: `auto`, `kvm` or `tcg`. `kvm` requires supported nested virtualization; `tcg` uses software emulation. |
| `LAB_MEMORY` | `8192` | Linux VM memory in MiB; Lima accepts 4096–131072. |
| `LAB_CPUS` | `6` | Linux VM CPU count; Lima accepts 2–64. |
| `LAB_DISK` | `80G` | Virtual disk capacity, in whole GiB. This is capacity, not current host disk usage. |
| `LAB_GATEWAY_API_PORT` | `9200` | Laptop HTTPS port for Warpgate's UI/admin API, not the Latch APIs. |
| `LAB_GATEWAY_SSH_PORT` | `9202` | Laptop SSH port for Warpgate. |
| `LAB_GATEWAY_RDP_PORT` | `9203` | Laptop loopback native RDP port, forwarded to gateway TCP 3389. |
| `LAB_BAO_PORT` | `8200` | Laptop port for the SSH-CA OpenBao instance. |
| `LAB_SSH_PORT` | `2222` | OpenStack host SSH port for the legacy backend; Lima uses its own connection. |

`LAB_API_PORT` and `LAB_WORKER_PORT` remain compatibility aliases for
`LAB_GATEWAY_API_PORT` and `LAB_GATEWAY_SSH_PORT`, respectively. In the Python CLI, within either
`.env` or the process environment, setting both names for one port to unequal
values is rejected. Equal values are accepted. Each source is normalized before
environment variables override `.env` values, so an environment alias can
override a canonical `.env` setting and vice versa. Use the canonical gateway
names in new configuration.

Direct `docker compose` commands use the canonical name first and the legacy
name as a fallback. If both are set, Compose uses the canonical value; it does
not perform the CLI's conflict check.

All five configured ports must be distinct integers from 1024 to 65535, including the legacy SSH port.
Lima VM resources, nested virtualization and port forwards are creation-time
settings. If they change, `latch-lab up` refuses to silently reuse the old definition.
Restore the original settings or plan a migration/recreation that preserves the
data you need. Editing `.env` does not resize an existing VM.

`LATCH_ROOT` is an optional environment variable for both `latch` and `latch-lab` that points to the checkout
when the installed command cannot locate it. The API container settings
`OPENBAO_ADDR` and `LATCH_PROFILE_REVISION` are separate from `.env` parsing; the
Compose file or container environment supplies them. The profile revision marks
new vendor-data output. Changing it does not reconfigure an existing guest.

## Private inventories and state

For the default Lima backend, laptop-side state lives in `.state/lima/`:

| Path | Purpose |
| --- | --- |
| `device/inventory.json` | Network-device target definitions, target host-key pins and actor/access-role permissions. `device` is a retained storage name. |
| `vm/inventory.json` | Linux and Windows target definitions, target host-key pins, permissions and gateway details. `vm` is a retained storage name. |
| `windows/` | Legacy fixed-password storage, no longer used by current Windows inventory. Do not preseed account passwords; see [Windows setup](windows-access.md). |
| `rdp/` | Password-free native client connection files and separate mode 0600 per-grant gateway credentials. |
| `warpgate/` | Gateway admin credential and pinned TLS certificate. |
| `vm/current-grant.json` | Last Linux target grant ID cached for internal verification, not a credential or implicit selector for public access commands. |
| `grant-routes.json` | Private map from grant IDs to internal adapters; lets follow-up commands route by grant ID. |

The CLI copies selected configuration to `/home/stack/latch/.state/` inside the
Linux VM. The Linux target adapter's OpenStack application credential stays in that VM.
Separate Docker volumes hold OpenBao, LDAP, gateway recordings and grant databases.
The legacy backend uses `.state/` directly on the laptop.

## Access identity and inventory policy

The lab uses the [general authorization contract](../reference/configuration.md#access-identity-and-inventory-policy).
The following bootstrap rules apply to its generated device inventory.

The lab bootstrap grants all three freeRouter roles to the `role:Racker` default.
`latch-lab network-up` checks the generated freeRouter target definition, host-key
pin and default role list. It refuses custom changes to those fields rather than
overwriting them; it also recognizes and migrates the older two-role default.
Extra user-ID permission entries survive this merge. A narrower user entry is
therefore compatible with the generated lab policy, while changing the shared
default to readonly requires an intentional change to the bootstrap workflow.

Treat inventories as operator-managed policy. The server setup refuses an
unexpected change to an existing inventory rather than overwriting permissions
or host-key pins. Back up and review the specific fields before an intentional
change; deleting `.state/` is not a configuration-update procedure.

## Target inventory migration

Deployed `.state/vm/` and `.state/device/` paths, Compose `server-api` and
`device-api` services and `servers` / `device` profiles, resource markers and
backing volumes retain their infrastructure names. Renaming them could orphan
credentials, grants or resources, so they are explicit migration exceptions.
See the [inventory migration contract](../reference/configuration.md#target-inventory-migration)
for recognized schemas and conflict handling. The local device inventory copy is
`.state/lima/device/inventory.json`; `config/device/` supplies its initial template
only when no private inventory exists.

## Gateway reachability

The default Lima gateway has ingress `10.1.1.2` and service-management
`10.1.3.10` addresses. It has no interface on the OpenStack provider subnet.
`compose.lima.yaml` supplies `LATCH_SERVER_ROUTE=100.64.10.120/32` and
`LATCH_SERVER_NEXT_HOP=10.1.1.254` to install the floating-IP route. The device
route remains `10.1.4.0/24` through `10.1.3.253`.

`guest/network.sh` configures the host's restricted forwarding and exact
source-NAT exemption for gateway `10.1.1.2` to floating IP `100.64.10.120:22001`.
The Linux target adapter's private OpenStack configuration uses `gateway_ip=10.1.1.2` to
validate the tenant security group's permitted SSH source. Route, host firewall
and source policy must agree when changing addresses. The retained legacy
backend keeps its previous directly connected provider networking.


## Lab network and region names

The Lima Compose networks are `gateway_transit` (`10.1.1.0/24`),
`service_management` (`10.1.3.0/24`) and `device_target_management`
(`10.1.4.0/24`). OpenStack separately names the external target management network
`latch-target-management` and the tenant network `latch-customer-tenant`.
The Linux target is `latch-linux-target`, with Neutron port
`latch-linux-target-port`. See [operations](operations.md) for migration of old
resource names; UUIDs and attachments are retained.

`lab-region-1` describes the lab's logical region. The configured Keystone catalog
region is still `RegionOne`; use `RegionOne` for OpenStack API clients.

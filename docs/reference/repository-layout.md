# Repository layout

`pyproject.toml` installs `latch` for access grants/sessions and `latch-lab` for
local environment management. Both entry points resolve the source checkout and
dispatch to Python in `scripts/`. The lab tool synchronizes required sources to
the Linux host and runs guest scripts or Compose services. Generated images, keys, credentials and local runtime state
belong under ignored `.state/`, outside source control.

| Location | Responsibility and where changes belong |
| --- | --- |
| `pyproject.toml`, `latch_cli.py`, `latch_lab_cli.py` | Package metadata, installed access/lab commands and shared checkout discovery |
| `scripts/cli.py` | Access-only command parsing, target grant/session commands and shared checkout helpers |
| `scripts/lab_cli.py` | Lab-only command parsing and local environment lifecycle/verification dispatch |
| `scripts/lima_backend.py` | ARM64 Linux host creation, acceleration selection, source synchronization and Compose invocation |
| `scripts/warpgate.py`, `scripts/certificates.py` | Gateway bootstrap/client SSH and laptop-side SSH certificate issuance |
| `scripts/server_integration.py` | Linux target adapter deployment, trusted inventory and laptop grant client |
| `scripts/identity_client.py` | Invokes the laptop's `tok` command and migrates the old inventory permission key; it does not validate Identity tokens. |
| `scripts/export_openapi.py`, `openapi.yaml` | Reproducible combined API contract generated from the actual applications |
| `scripts/device_integration.py`, `scripts/network_integration.py` | LDAP/device foundation and freeRouter/TACACS+ lifecycle |
| `guest/` | OpenStack host installation, Neutron/provider networking, tenant provisioning, boot recovery and live VM checks |
| `latch_api/` | Three applications: `app.py` serves vendor data, `server_app.py` serves Linux and Windows OS target grants, and `device_app.py` serves network-device target grants. `grant_app.py` defines their shared HTTP contract. Domain modules implement grant state and cleanup. |
| `latch_api/identity.py` | Validates `X-Auth-Token` against the Rackspace internal Identity service and returns the validated user ID used as `actor_id` by either access API. |
| `latch_api/target_access.py` | Registered Linux, Windows and network-device adapters, request validation, owner-aware dispatch and cross-OS idempotency checks over retained coordinators. |
| `latch_api/access.py` | Shared access errors and target/credential validation primitives. |
| `latch_api/authentication.py` | SSH certificate, TACACS+-backed credential and temporary RDP authentication builders, separate from transport selection. |
| `latch_api/account_strategies.py` | Local helper account leases and LDAP lease issuance/revocation. |
| `latch_api/management_ssh.py` | OS-neutral certificate-authenticated, pinned gateway SSH channel to restricted target account helpers. |
| `latch_api/network_access.py` | Validated `NetworkPath`, direct preconfigured reachability and Neutron DNAT strategy dispatch. |
| `latch_api/openstack.py` | Project-scoped Nova/Neutron backend shared by Linux/Windows Neutron paths; rejects resources and rules outside trusted inventory/ownership. |
| `latch_common/warpgate.py` | Shared Warpgate admin API client used by CLI and both access services |
| `latch_common/cloud_init.py` | Shared tenant platform configuration renderer used by DynamicJSON profiles and the guest StaticJSON helper |
| `containers/` | [Service image/helper map](containers.md), including the pinned freeRouter source patch |
| `containers/openstack/` | Legacy Docker/QEMU OpenStack host image and entrypoint |
| `config/` | Checked-in DevStack, LDAP, TACACS+, device and inventory templates; runtime secrets are generated separately |
| `tests/` | Offline contracts/unit tests and explicit real-service harnesses |
| `docs/` | Documentation index, reference, proposed designs and archive |
| `docs/definitions/` | Shared nouns, verbs and security vocabulary |
| `docs/architecture/` | Shared components, responsibilities and trust boundaries |
| `docs/production/` | Potential production architecture and deployment planning |
| `docs/decisions/` | Open decisions, options and follow-up work |
| `docs/validation/` | Offline checks, validation status and recorded evidence |
| `docs/guides/` | General actor, target, grant and session workflows |
| `docs/lab/` | Local setup, detailed implementation workflows, operations and troubleshooting |

Detailed project documentation lives under `docs/`. Start at the
[documentation index](../README.md), use the [getting-started guide](../lab/getting-started.md)
to build the lab, or read the [infrastructure overview](../lab/architecture/infrastructure.md)
for network boundaries and access flows.

Keep orchestration in `scripts/`, host configuration in `guest/`, API behavior
in `latch_api/`, and behavior shared by installed services and host tools in
`latch_common/`. A new shared module must also be included in the relevant
container build and host synchronization paths. Update the matching tests and
operating guide when changing a lifecycle or access contract.

For an access-flow change, start with the app module's request/response models,
then read `server_access.py` or `device_access.py` for state changes and dependency
cleanup. The CLI client is a separate caller; changing a server model does not
automatically update its command-line options. Regenerate `openapi.yaml` with
`scripts/export_openapi.py` rather than editing the generated contract.

## Compose files

[`compose.lima.yaml`](../../compose.lima.yaml) defines the default backend;
[`compose.legacy.yaml`](../../compose.legacy.yaml) retains the Docker/QEMU
backend. See [lab Compose files and profiles](../lab/containers.md#compose-files)
for service selection and lifecycle behavior.

## Verification

See [validation procedures](../validation/README.md) for offline checks and portable real-service
harnesses, [lab acceptance procedures](../lab/validation.md) for live lab checks, and [current validation status](../validation/status.md) for recorded coverage.

Target naming preserves existing private `.state/vm/` and `.state/device/` paths,
`server-api` and `device-api` service names, Compose profiles, resource markers
and Docker volumes so upgrades retain secrets and durable grants. These are
infrastructure migration exceptions, not public command or API aliases. See the
[naming conventions](../design/naming-conventions.md) and
[inventory migration](configuration.md#target-inventory-migration).

Windows provisioning integrates `latch_common/windows.py`,
`scripts/windows/bootstrap.ps1`, `scripts/windows/accounts.ps1` and
`scripts/windows/render-user-data.py`. The forced Windows helper manages temporary
actor-named SSH account leases, per-grant RDP accounts and a SYSTEM sweep; both
OS platforms use certificate-only SSH.
The CLI renders the same shared Windows payload for Nova config-drive `user_data`,
executed by stock elevated Cloudbase-Init; no guest HTTP fetch bridge is needed.
Operator image profiles live in `config/windows`; keep credentials out of them.
See the [vendor-data contract](../guides/vendor-data.md). Linux account helper
source is `latch_common/account_helper.py`; `latch_api/linux_accounts.py` manages
its platform helper calls over the shared restricted management SSH channel.

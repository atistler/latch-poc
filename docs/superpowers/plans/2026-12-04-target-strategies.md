# Target strategies implementation plan

> Historical execution record for the completed strategy extraction. Workflow
> instructions, counts and pending checks describe that execution snapshot;
> they are not a new work order or the latest live results. See the
> [shared architecture](../../architecture/README.md) and
> [validation status](../../validation/status.md) for current documentation.

> **For agentic workers:** Use the approved parallel workflow, with test-driven implementation and verification before completion. The user authorized execution without approval checkpoints.

**Goal:** Finish Windows CA SSH/on-demand RDP, then separate target adapters, transport, authentication, temporary account management and network access.

**Architecture:** Preserve the three durable grant stores and their cleanup snapshots. Compose Linux, Windows and network-device adapters with explicit account, authentication and network strategies; keep OpenStack networking outside OS behavior. Retain existing public APIs and compatibility imports while moving shared code into neutral modules.

**Tech stack:** Python, FastAPI, SQLite, OpenSSH, OpenBao, Warpgate 0.30.2, PowerShell, cloud-init/Cloudbase-Init.

**Spec:** The user's approved five-part model in this conversation; [existing OS design](../specs/2026-12-04-os-access-design.md) supplies lifecycle constraints.

## Global constraints

- Preserve the dirty workspace, existing grant IDs, durable cleanup snapshots and ownership.
- No commits, deployment, image replacement or destructive lab operations are incidental to this task.
- Linux standard/admin privileges remain grant-scoped; Windows local accounts only; domain controllers unsupported.
- SSH uses certificates for Linux/Windows; device SSH presents leased credentials to TACACS+; native RDP uses an independent temporary password.
- Never persist upstream passwords in grant rows/plans or expose them in status, logs or process arguments.
- Keep cleanup retries and shared network leases until required account/session cleanup succeeds.
- NSX is a future extension, with no selectable placeholder implementation.
- Windows SSH uses temporary standard actor-named accounts with durable actor mapping and overlapping leases. RDP keeps independent UUID-derived temporary accounts for isolation; this remaining naming difference from the actor-account goal is explicit.

## Review focus

- Unknown/mismatched strategy configuration must fail before side effects.
- Direct Linux targets must operate without Nova/Neutron coordinates or API calls.
- Cleanup must use persisted intent when inventory changes or disappears.
- Actor ownership/idempotency must survive adapter dispatch and process restart.
- Certificate destination matching, secret handling and Windows helper ACLs must remain fail closed.

## Tasks

- [x] Finish Windows: fix fixture newline, explicit helper ownership, typed DNS/IP certificate SAN matching, lowercase account validation; rerun focused and real gateway checks.
- [x] Extract shared access primitives into `latch_api/access.py`; retain compatibility exports from device module.
- [x] Extract certificate, TACACS credential and ephemeral RDP authentication builders into `latch_api/authentication.py`; use them in all three gateway implementations.
- [x] Extract platform-neutral management SSH into `latch_api/management_ssh.py`; compose `LocalAccountManagement` and `LDAPAccountManagement` from `account_strategies.py`.
- [x] Add validated `NetworkPath`, `DirectNetwork`, `NeutronDnat`, `NetworkAccess` in `network_access.py`. Support direct and Neutron Linux/Windows configuration without changing durable reference counting. Devices use explicit direct routing.
- [x] Add a registered three-target dispatcher and adapter request contract in `target_access.py`; preserve OS facade and device API behavior.
- [x] Update product, configuration, vendor-data, definitions and architecture docs; regenerate and visually review diagrams.
- [x] Run complete Python/PowerShell suites, real OpenBao/OpenSSH/Warpgate integration, image/configuration smoke tests, documentation/diagram checks and available live lab checks. Record precise limits where Windows/OpenStack endpoints are unavailable.

## Execution record

- Windows resumption baseline: 404 Python tests passed (6 integration skips). Real gateway run restarted after fixing the public-key newline fixture.
- Ruling: preserve mature grant stores and retry logic rather than replace persistence during strategy extraction. This keeps restart recovery reviewable.
- Updated ruling: replace the standing Windows SSH account with temporary standard actor-name leases. Earlier configured-account behavior is historical; RDP keeps independent UUID-derived accounts, and device LDAP names remain generated.
- Final verification: 460 Python tests ran (454 passed, six environment skips);
  all six skipped checks passed in the real gateway fixture. Its seven checks
  cover certificates, management/actor SSH, direct registry retry/restart cleanup,
  HTTP filtering and gateway configuration. Separately, 29 PowerShell helper tests,
  156 real TACACS+ policy decisions, both API image builds/non-root offline smoke
  checks, OpenAPI/Compose checks and 45-document/five-diagram checks passed.
- Live Windows Server and updated Nova/Neutron/Identity acceptance remain pending:
  no reachable Windows target or valid noninteractive Racker token is configured,
  and the existing Lima lab is stopped. No existing guests were silently replaced.
  See the [validation report](../../validation/reports/2026-12-04-os-access.md).
- Retained Windows SSH lease history now rejects new admission before reaching
  its reader limit; existing release/sweep remains possible. Safe history
  compaction is follow-up work.

### Strategy extraction documentation record

The current architecture separates Linux, Windows and network-device adapters
from SSH/native RDP transport, certificate/TACACS+/temporary-RDP authentication,
local/LDAP account management and direct/Neutron DNAT network strategies. Shared
code lives in `access.py`, `authentication.py`, `account_strategies.py`,
`management_ssh.py`, `network_access.py`, `gateway.py` and `target_access.py`. No NSX implementation is selectable.
Direct Linux targets need no Nova coordinates; endpoint-derived identity changes
with host/port unless an explicit stable `server_id` is retained. Windows uses its
pinned SSH transport for management and the actual RDP host for TLS validation;
there is no target `management` object or `tls_server_name` override. A floating-IP
RDP endpoint requires a typed IP SAN. Earlier fixed-account implementation notes
are historical; current account behavior and acceptance limits are in the guides.

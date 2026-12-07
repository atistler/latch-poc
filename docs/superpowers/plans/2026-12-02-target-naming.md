# Target Naming Implementation Plan

> Historical execution plan for the completed target-naming revision. Constraints
> and instructions below describe that revision, not today's feature set or an
> active work order. See [current naming conventions](../../design/naming-conventions.md)
> and [access guides](../../guides/README.md).

> **For agentic workers:** Use the approved delegated execution in this chat. Steps use checkbox syntax for tracking.

**Goal:** Revise the account-centric implementation to the approved actor, target, transport, grant, and session model.

**Architecture:** Keep Linux and device coordinators and durable deployment identities. Share the grant HTTP contract across internal listeners; the CLI discovers the target adapter and remembers grant routing. Migrate old inventories and databases without losing cleanup state.

**Tech Stack:** Python, FastAPI/Pydantic, SQLite, unittest, existing SSH/Warpgate/OpenBao adapters.

**Spec:** `docs/design/naming-conventions.md` (user approved the proposed model and implementation).

## Global constraints

- No Windows or temporary Linux account implementation in this revision.
- Preserve existing dirty workspace work, deployment identities, leases, expiry, ownership, and pins.
- No legacy public command or HTTP aliases; external protocol vocabulary stays intact.
- No live service start, reconfiguration, commit, or deployment.

## Review focus

- Both original and superseded account schemas migrate safely and survive restart.
- Duplicate target IDs cannot silently select the wrong backend.
- Grant discovery distinguishes absent grants from unavailable services.
- Original idempotent retries survive inventory changes and preserve network cleanup.
- Shared HTTP operations and generated schemas describe the same contract.

### Task 1: Backend and public grant contract

**Files:** `latch_api/{server_access,device_access,server_app,device_app,documentation,grant_app}.py`, `scripts/export_openapi.py`, corresponding access/app/documentation tests.

**Interfaces:** `OpenStackLinuxTarget`, `NetworkDeviceTarget`, `ServerTargetAccess`, `DeviceTargetAccess`; shared `/v1/grants` request/response per spec; canonical `target_id` and `target_json` state.

- [x] Rename domain objects and implement transactional original/account-schema migrations.
- [x] Implement shared request validation, response schemas, operations, and compatible OpenAPI merging.
- [x] Verify migration/restart/rollback, ownership, transport rejection, policy, idempotency, and network-path tests.

### Task 2: Target selection and CLI

**Files:** `scripts/{cli,server_integration,device_integration,network_integration}.py`, `guest/server-api-prepare.py`, device example inventory, corresponding tests and live harness sources.

**Interfaces:** `grant --target ID --transport ssh`, `connect`, `grant-status`, `revoke` with `--grant UUID`; canonical `targets` inventory and internal adapter route registry.

- [x] Add original/account inventory migrations with conflict checks and pin/policy preservation.
- [x] Replace public commands and infer adapters from unique target IDs.
- [x] Persist new grant routing and discover older grants without hiding unavailable services.
- [x] Verify ambiguity, HTTP failures, old-option rejection, routing, and installed CLI.

### Task 3: Documentation and integration verification

**Files:** Current docs and diagram sources/SVG, `pyproject.toml`, `guest/{grant,revoke}.sh`, `tests/test_identity_client.py`, generated `openapi.yaml`.

- [x] Update vocabulary and examples retaining accurate infrastructure identifiers and support limits.
- [x] Generate OpenAPI; run `/private/tmp/latch-naming-validation/bin/python scripts/export_openapi.py --check`.
- [x] Run `/private/tmp/latch-naming-validation/bin/python -m unittest discover -s tests` and `git diff --check`.
- [x] Obtain independent review, resolve material findings, and record verification.

## Execution record

Revision authorized by the user's “yes” after the target-centric model and commands were proposed. Existing offline validation environment is reused. Backend, CLI/producers, and documentation are delegated to the three existing agents, with root handling integration and review.


## Verification

Final offline suite: 275 tests, OK with one live OpenBao/OpenSSH integration test
skipped. OpenAPI export/check, installed CLI help, five JSON documentation
examples, SVG XML, local documentation link audit, and git diff --check passed.
Independent reviews covered backend/API, CLI/inventory, and current docs.
Review found and resolved startup compatibility for retained inventory files
and conflicting legacy resource-ID snapshots; regressions verify rollback and
preservation of pins/policy. No remaining actionable review findings.
No live services were started or reconfigured, and no live acceptance is claimed.

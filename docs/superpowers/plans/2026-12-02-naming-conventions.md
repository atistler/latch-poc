# Naming Conventions Implementation Plan (superseded)

This records the earlier account-centric iteration. The user approved its replacement by the [target-centric revision](2026-12-02-target-naming.md); the current [naming specification](../../design/naming-conventions.md) is authoritative.

> **For agentic workers:** Implement the scoped tasks below and review their integration before completion.

**Goal:** Apply the approved actor/account vocabulary throughout existing OS and network-device access.

**Architecture:** Keep Linux-server and network-device adapters and deployment identities. Give each an account registry and an account-oriented public contract. Account type and connection protocol are independent.

**Tech Stack:** Python, FastAPI, SQLite, argparse, shell, Markdown, generated OpenAPI.

**Spec:** `docs/design/naming-conventions.md`

## Global Constraints

- No Windows, database, Kubernetes, or temporary Linux account implementation.
- Account types: `linux_local`, `windows_local`, `network_device`; protocol is separate.
- No legacy CLI/HTTP aliases; explicit migrations retain durable cleanup state.
- Preserve external protocol fields and deployed infrastructure identifiers.
- Preserve existing working-tree edits; do not deploy or broadly stage/commit them.

## Review Focus

- Existing grants retain immutable actor ownership after migration and restart.
- Different account definitions sharing a server retain shared network connectivity.
- Conflicting inventory schemas fail without replacing policy or host-key pins.
- CLI validates and routes account selection and access roles consistently.
- Current documentation and generated contracts describe implemented behavior only.

### Task 1: API, account definitions, durable naming migration

- [x] Update server/device access models, HTTP schemas, ownership names, and account metadata.
- [x] Add migration tests for old grant schemas, ownership, idempotency, cleanup, and shared server leases.
- [x] Verify focused access/API/auth/documentation tests with the pinned API dependencies.

### Task 2: CLI, inventory producers and integration harnesses

- [x] Replace access commands/options and API paths with the spec's account names.
- [x] Migrate inventory definitions to `accounts`, retaining resource IDs and pins.
- [x] Update offline and live harness contracts; verify focused CLI/integration tests.

### Task 3: Documentation and integration review

- [x] Update current docs and diagrams with the glossary, commands, schemas, and migration notes.
- [x] Export OpenAPI, check for obsolete public names, and run the full offline suite.
- [x] Review diffs and report checks plus live-validation limits.

## Verification

On 2026-12-02, the full offline suite ran 256 tests successfully, with the real
OpenBao/OpenSSH integration test skipped as expected. A temporary environment
at `/private/tmp/latch-naming-validation` used the exact pinned API requirements
because the existing API environment contained cloud-evicted files that stalled
imports. OpenAPI export/check, installed CLI help, and `git diff --check` passed.
Independent backend review found and resolved a shared-network-path conflict and
verified durable retries after inventory changes. No live services were started
or redeployed, and no live acceptance results are claimed.

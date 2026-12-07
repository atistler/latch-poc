# Documentation and architecture review — 2026-11-16

> Historical review of the implementation on 2026-11-16. Its fixed `ubuntu`
> login, proposed role status and command names describe that baseline. Use the
> [current guides](../../guides/README.md) and [validation status](../status.md)
> for subsequent implementation and acceptance.

This review updates the operating guides and reference pages for junior
developers and product engineers. It compares the documentation with the
current CLI, API models, orchestration code and recorded validation results.
It changes documentation only; it does not establish new live acceptance.

## Corrected instructions and examples

| Issue | Correction |
| --- | --- |
| Getting started ran a protected verification command before configuring authentication. | Configure the separately installed `tok` utility before access tests. Explain that both API containers need access to internal Identity. |
| The installed CLI could be mistaken for a standalone distribution. | Explain that it depends on the source checkout for scripts, configuration and state. |
| Global CLI options suggested server roles were supported. | State that `--role` applies to device grants. Current server access uses `ubuntu`; server roles remain proposed. |
| Default server selection and remembered-grant behavior were unclear. | Explain inventory selection, explicit `--grant` for connection, and the narrower use of the remembered grant for status and revoke. |
| Shell validation passed many filenames to one `bash -n` invocation, which checks only the first file. | Use a loop that checks each script. See [validation procedures](../README.md#run-offline-checks). |
| API examples did not make Nova's request and response formats clear. | Show hyphenated context fields and explain that the vendor-data response is a JSON string containing cloud-init text. |
| Readiness checks appeared interchangeable across listeners. | Identify the three listeners and document that only the vendor-data API exposes `/health/ready`. Liveness does not test dependencies. |
| Provisioning, recovery and shutdown commands had broader implied effects than the code provides. | Distinguish Nova ACTIVE from SSH readiness, separate recovery waits, explain install-log following, and specify what `network-down` leaves running. |
| Vendor-data changes could appear to update the current VM. | Explain that the config drive is a provisioning snapshot and replacement remains a manual cutover. Correct the recovery-state location. |
| Device inventory could appear freely editable. | Explain that `network-up` validates generated freeRouter entries and default role policies, while preserving extra devices and per-user policy entries. |

Use the corrected [getting-started commands](../../lab/getting-started.md),
[CLI reference](../../reference/commands.md) and [API snippets](../../reference/api.md)
as the current examples. Archived plans and historical reports describe earlier
states and are not current operating instructions.

## Clarified boundaries, data flows and state changes

The [infrastructure overview](../../lab/architecture/infrastructure.md) now identifies
which services run in containers, which run in the Lima Linux VM, and which
dependencies are external. It separates API coordination from SSH traffic,
defines the logical networks and explains the two SSH connections and their
credentials. Warpgate terminates SSH and handles decrypted terminal traffic;
it must be trusted with credentials, sessions and recordings.

The [access workflows](../../guides/access-workflows.md) now distinguish a grant
from a session. Connecting first reads the grant through the authenticated API,
then uses the returned gateway selector. Exiting SSH does not revoke a grant.
Server network forwarding is shared by grants for the same server, whereas
device routing exists before a grant is issued.

The [API reference](../../reference/api.md) documents behaviors that affect client
design: the lifetime starts before provisioning finishes; retries do not renew
server grants; reading an expired grant can start cleanup; and a failed create
can leave resources for the background worker to remove. Server creation
supports owner-scoped idempotency, but device creation does not. A fresh CLI
grant command can create another grant.

The guides explain `creating`, `active`, `revoking`, `cleanup_pending` and
`revoked`. A saved `active` state can lag the expiry deadline. Two seconds is the
worker's polling interval, not a guaranteed session-termination time.

## Architectural limits that remain

These are implementation or validation limits, not documentation fixes:

| Limit | Practical consequence |
| --- | --- |
| Identity is an external dependency, checked on every protected API request. | An outage blocks grant creation, inspection, CLI connection lookup and manual revocation. The internal expiry worker can continue without a user token. |
| Cleanup spans separate systems and can fail partway through. | `cleanup_pending` does not prove access has ended. Restore dependencies and confirm cleanup; certificate expiry alone does not terminate an established session. |
| Each grant database supports one API process. | Do not add API workers or replicas against the same SQLite database. Locks and reconciliation have not been designed for multiple processes. |
| Device creation has no idempotency key or grant-list endpoint. | A lost response makes a retry ambiguous; another request can create another temporary account and grant. |
| Device operators can change all configuration, including AAA settings. | Operator is not a strict security boundary from admin. Readonly configuration and diagnostic access can expose secrets or initiate outbound connections. |
| The lab stores recovery material near the protected state and uses HTTP on private service networks. | Local convenience does not provide production secret custody or transport security. Protect disks and backups; recording storage is not an independent tamper-resistant audit system. |
| Physical-server adapters, server role enforcement and OVN validation are absent. | Use the implemented OpenStack/`ubuntu` path. Do not promise proposed roles or treat OVN as the deployed backend. |
| Live acceptance is incomplete for the current authentication and routed-device changes. | Successful offline checks and older SSH recordings do not prove a valid Racker login or full acceptance of the current topology. See [current validation status](../status.md). |

### Follow-up: operator policy hardening

The unrestricted operator configuration finding above records the behavior at
the time of this review. On 2026-11-17, the policy changed to a narrow allowlist:
operators can change only the `loopback99` description and save configuration.
AAA, accounts, management access, configuration escapes and other configuration
changes are denied. The router now supplies the current configuration scope to
TACACS+ so the policy can check which section a command would change. See the
[current command policy](../../lab/network-device-lab.md#command-policy) and
[validation status](../status.md#operator-policy-hardening) for coverage and limits.

## Validation of this review

Checks passed for 22 active Markdown files: 180 local links and anchors,
32 shell examples and two JSON examples. Installed CLI help and generated
OpenAPI consistency checks also passed. The architecture SVGs were regenerated
after correcting the lifecycle label to `creating`.

Shell checks validate syntax, not command execution. Mermaid sequences were
reviewed for flow and source formatting; no Mermaid renderer was available.
These checks do not issue grants, restart services or test live login. See
[validation procedures](../README.md) for the separate offline and live checks.

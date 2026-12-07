# Project naming audit — 2026-12-02

Follow-up: the user approved all N1–N11 findings, including the optional class
renames and configuration migration. They are now implemented; see the
[implementation record](#implementation-record) below. The original audit and
decision options are retained as historical context.

The actor → target → transport → grant → session model is coherent and is
consistently represented in the main CLI, shared HTTP contract, inventory and
grant ownership fields. The remaining issues are misleading operational text,
gateway terminology, and a few optional interface and internal naming changes.

This is a static naming audit of the current working tree, including existing
uncommitted work. It is not a general security or functional acceptance review.
No implementation, configuration, generated contract or existing documentation
was changed during the audit. This report is the only new artifact. Naming
changes remain proposals pending the user's choices.

## Coverage

| Area | Reviewed |
| --- | --- |
| Public interfaces | Installed CLI help and entry point, all CLI commands/options, request/response models, application descriptions and generated OpenAPI |
| Backend | All `latch_api/` and `latch_common/` Python modules, inventory and snapshot migrations, grant persistence, Identity, OpenStack, OpenBao and Warpgate adapters |
| Orchestration | All `scripts/` Python modules, guest installation/provisioning/recovery scripts and cloud-init policy |
| Deployment | Both Compose files, container definitions/scripts/patches, configuration templates, `.env.example`, packaging and ignore files |
| Documentation | Current guides/references/designs, diagram source and SVGs, validation material, historical archives and superseded plans |
| Tests | Unit, CLI installation, migration and integration tests; live acceptance harness source |

Private runtime state, credentials, virtualenv dependencies and IDE metadata
were outside the source audit. No services or live acceptance tests were run.

## Findings

### N1 — Required: troubleshooting describes the removed grant workflow

Evidence: `docs/guides/troubleshooting.md:16`, `:22` and `:26`–`:33`.

The guide tells operators to choose a revoke command by resource type and says
device grants have no dedicated status command. It also repeats the same revoke
command. The current CLI supports both target adapters through
`latch grant-status --grant UUID` and `latch revoke --grant UUID`.

Proposed correction: document the unified commands for every grant and remove
the duplicate example. Distinguish grant status from infrastructure status.
This changes documentation only.

### N2 — Required: target host keys are called gateway keys

Evidence: `latch_api/server_access.py:332`,
`latch_api/device_access.py:366`, and the related comment at
`latch_api/server_access.py:155`.

Both adapters compare the destination target's host key against Warpgate's
known-host pins but report a conflict with a “pinned gateway key.” A gateway
host key is a different trust boundary: the client checks that key when
connecting to Warpgate. The current message can direct an operator to inspect
the wrong identity.

Proposed correction: “Target host key conflicts with the target key pinned in
Warpgate.” Use “target host-key metadata” in the associated comment. Preserve
all keys, pins, field names and validation behavior.

### N3 — Required: public descriptions narrow actors and conflate grants with sessions

Evidence: `latch_api/grant_app.py:25`, `:73`, and
`docs/reference/api.md:143`.

The grant API calls the request key a “Laptop OpenSSH public key,” although an
actor can also be an application or automation. It also describes “recorded SSH
grants”; recordings belong to sessions rather than the authorization itself.

Proposed correction: “Client OpenSSH public key used to authenticate to the
gateway,” and “Short-lived SSH grants for targets. Sessions are recorded.”
Retain laptop-specific wording in instructions that actually operate the local
Mac lab. Retain external “SSH user certificate” terminology. Regenerate the
OpenAPI artifact after correcting its source descriptions.

### N4 — Consider: `recordings` actually lists sessions

Evidence: `scripts/cli.py:574`–`:575` and
`scripts/warpgate.py:116`–`:132`.

`latch recordings` calls Warpgate's `/sessions` endpoint. The recording verifier
separately enumerates `/sessions/{id}/recordings` and reads recording data, so
these are distinct objects in both the model and implementation.

Proposed name: `latch sessions` for the existing listing. Reserve `recordings`
for an interface that selects or retrieves recordings. This proposal does not
include building a new recording viewer or download feature. It changes a
public CLI command and requires updating its callers, tests and documentation.

### N5 — Consider: bare `ssh` means the management host shell

Evidence: `scripts/cli.py:460`, `:581`–`:585`, `:73`–`:82`.

`latch ssh` opens the OpenStack management VM as `stack`, while
`latch connect --grant UUID` starts the actor's target session. Documentation
explains this, but the flat CLI help gives neither command a description. SSH
is also the target transport, making the bare command ambiguous.

Proposed name: `latch host-shell`, with help identifying the lab management
host. Internally, `guest()` → `management_host()` and `ssh_args()` →
`management_ssh_args()` would distinguish these operations from target access.
An alternative with less interface churn is to retain `ssh` and add explicit
command help. Choose between these before implementation.

### N6 — Consider: `ssh_username` is a gateway selector, not the target account

Evidence: `latch_api/grant_app.py:38`,
`latch_api/server_access.py:205`, `latch_api/device_access.py:188`, and
`docs/reference/api.md:167`–`:177`.

The response field contains Warpgate's `user:target` selector. It differs from
the Linux target account's `username` (`ubuntu` today), temporary LDAP login,
and any future actor-named OS account. Its description is currently accurate,
but its unqualified name invites confusion when temporary accounts are added.

Proposed name: `gateway_ssh_username`, retaining the existing selector value
and explaining its format. Keep inventory `username` as the target account's
login name. This is a public response-field change; update both adapters,
clients, OpenAPI, fixtures and docs together if selected. The field can also
remain unchanged if its current explicit documentation is preferred.

### N7 — Consider: obsolete `worker` and ambiguous gateway port names

Evidence: `guest/common.sh:11`, `:16`, `scripts/cli.py:208`, `:212`,
`scripts/lima_backend.py:10`, `.env.example:10`–`:11` and
`docs/reference/configuration.md:39`–`:40`.

Warpgate's source address is called `WORKER`; container execution is `worker()`.
`LAB_WORKER_PORT` is the gateway SSH port, and `LAB_API_PORT` is Warpgate's
HTTPS UI/admin API port, rather than a Latch grant API port.

Proposed internal names: `GATEWAY_SOURCE_IP`, `gateway_exec()` and
`verify_gateway_network()`. These changes need no state migration.

Proposed optional configuration names: `LAB_GATEWAY_API_PORT` and
`LAB_GATEWAY_SSH_PORT`. Existing documentation already explains the current
variables correctly. Choose a deliberate configuration cutover or a documented
alias/deprecation policy before changing them; do not silently invalidate an
operator's `.env`. Other `LAB_*` settings legitimately configure the local lab.

### N8 — Consider: adapter labels imply broader support than exists

Evidence: `scripts/server_integration.py:159`, `:186`–`:187`, `:238`, `:244`,
`scripts/device_integration.py:188`–`:198`,
`latch_api/server_access.py:48` and `latch_api/device_access.py:63`.

Messages use “Server API”/“Server grant” and “Device API.” The first adapter
currently supports Linux targets on OpenStack; the second supports network
devices. Windows and physical-server adapters remain future work. The same
scope ambiguity appears in internal `ServerTarget` and `DeviceTarget` names.

Proposed message labels: “Linux target adapter,” “Linux target grant,” and
“network device target adapter.” Continue to show literal `server-api` and
`device-api` when identifying deployed services or log commands.

Optional internal class names: `OpenStackLinuxTarget` and `NetworkDeviceTarget`.
These class renames are polish, not a public contract defect; defer them if the
benefit does not justify import churn. Genuine OpenStack server terminology
remains appropriate in infrastructure operations.

### N9 — Consider: qualify project-owned role variables by their purpose

Evidence: `latch_api/server_access.py:297`–`:299`,
`scripts/network_integration.py:58`, `:66`, and
`tests/live_network_device.py:49`.

The project has Identity roles, grant access roles, OpenBao signing roles,
Warpgate roles and TACACS+ profiles. Some project-owned variables still say
only `role`/`roles` even when one specific meaning is intended.

Proposed names: signing adapter `role`/`self.role` →
`signing_role`/`self.signing_role`; network-policy locals → `access_roles` and
`current_access_roles`; live issuance helper argument → `access_role`.
Preserve external JSON keys such as Warpgate/OpenBao `role` and Identity `roles`.
Keep the Identity selector `role:Racker` distinct from grant access roles and
document that distinction rather than renaming the external role itself.

### N10 — Consider: the lab target ID and destination hostname share a variable

Evidence: `scripts/network_integration.py:13`, `:59`, `:62`, `:75`–`:76`.

`DEVICE = 'freertr'` supplies both the inventory ID and target hostname. Equal
values work for this fixture, but the approved model deliberately makes a
target ID independent of its network address and infrastructure identity.

Proposed names: separate `LAB_TARGET_ID` and `LAB_TARGET_HOST` constants, keeping
their current values. Rename `device_config` to `target_definition` where it
means the inventory entry. Do not change actual target IDs or DNS names.

### N11 — Nit: current tests retain account-centric names

Evidence: `tests/test_server_access.py:152`–`:153`,
`tests/test_device_access.py:103`, `:176`–`:181`.

Two current target-validation tests say `account_metadata`; another calls an
actor a `principal`. The server validation case rejects `windows_local` but
does not explicitly exercise the reserved canonical `windows` spelling there.

Proposed names: `target_metadata`, and
`test_unauthorized_actor_target_or_access_role_never_issues_credentials`.
Use `actor_id`, `target_id` and `access_role` for corresponding locals. Add the
canonical Windows negative case if editing this test. Preserve account/principal
terminology in tests explicitly exercising historical schema migration or SSH
certificate principals. Existing tests already verify independent target and
OpenStack server IDs; no general fixture rewrite is needed for that property.

## Conventions worth retaining

- `actor_id`, `target_id`, `target_type`, `transport`, `access_role`, `grant_id`
  and `session_id` convey distinct concepts. `ssh` and future `rdp` are
  transports, never account types.
- An account is an OS/device login identity; `username` is its login name.
  A future actor display name should not replace the stable `actor_id` used
  for authorization and ownership.
- `linux`, `windows` and `network_device` are the approved target categories.
  No database models or support are needed for this audit.
- Human actors may be called users in human-specific instructions. Use “actor”
  for general Latch requesters/owners; qualify OS, directory, service and
  gateway accounts where the distinction matters. Avoid a blanket replacement
  of every occurrence of “user.”
- `server_id`, Nova `instance-id`/`project-id`, Neutron `device_id`, SSH
  principals and user certificates, LDAP attributes, and Warpgate
  users/roles/targets retain their external meanings.
- Preserve deployed service names, Compose profiles, volumes, `.state/vm/`
  and `.state/device/` paths, grant database identities, `latch-server-`,
  `latch-vm-`, `latch-device-` and other historical cleanup markers. Cosmetic
  consistency does not justify risking resource discovery and cleanup.
- Historical commands in archives, dated reports, explicit migration fixtures
  and the clearly superseded account-centric plan are historical evidence.
- Container service accounts called `latch` are not the proposed target-side
  Linux management account. Keep their scope explicit when implementing that
  later feature.
- Python identifiers and JSON fields generally use `snake_case`, classes use
  `PascalCase`, CLI flags and commands use hyphens, and environment variables
  use uppercase underscores. No broad casing-style migration is warranted.

## Verification and decision

The installed `latch --help` was inspected. The OpenAPI drift check passed:
`python scripts/export_openapi.py --check`, using the prepared validation
environment. The source/runtime contract matches; generation alone cannot
catch semantic naming problems such as N2 or N3. The test suite and live
acceptance were not rerun for this static audit.

Assessment: **request changes** for terminology/documentation correctness,
pending the user's approval. Findings: **0 Critical, 3 Required, 7 Consider,
1 Nit**. This is not a claim of a full security or runtime audit.

Suggested choices:

- **A — Corrections and internal cleanup:** N1–N3, private parts of N7,
  human-facing labels in N8, and N9–N11. Public commands, response fields and
  environment names stay as they are.
- **B — A plus public naming refinements:** additionally rename `recordings`
  to `sessions` (N4), `ssh` to `host-shell` (N5), and `ssh_username` to
  `gateway_ssh_username` (N6). Coordinate all callers and generated contracts.
- **C — Select findings individually:** approve specific N numbers and choose
  whether to include N7 configuration migration or N8 optional class renames.

Recommendation: A first. Decide on the three public names in B before adding
Windows or temporary target accounts. Keep configuration migration and optional
class renames separate from the correctness fixes.

## Implementation record

All eleven findings were approved and implemented on 2026-12-02.

- Corrected troubleshooting, target-host-key errors, client-key descriptions and
  the distinction between grants, sessions and recordings.
- Replaced public CLI commands `recordings` and `ssh` with `sessions` and
  `host-shell`; renamed the gateway selector to `gateway_ssh_username` across
  responses, clients, acceptance harnesses, current docs and generated OpenAPI.
- Adopted `GATEWAY_SOURCE_IP`, `gateway_exec`, `verify_gateway_network`,
  `management_host` and `management_ssh_args` for private helpers. Kept the
  literal `guest/` source directory and deployed service/state identities.
- Adopted canonical gateway port settings with documented legacy aliases.
  Python entry points reject conflicting spellings within one settings source;
  environment settings override file settings after normalization. Direct
  Compose uses the canonical value before the legacy fallback.
- Qualified adapter labels, target classes and signing/access-role locals.
  Separated the network lab's target ID from its connection hostname and
  corrected target-validation test names, including canonical Windows rejection.
- Updated diagram sources and regenerated all three SVGs, with visual review.
  Updated the project README to describe the intended PAM scope: Linux,
  Windows and network devices, using SSH and RDP. Windows SSH/RDP remains planned.

This change does not implement Windows support or temporary Linux accounts.
Historical archives, earlier reports, superseded plans and migration fixtures
retain their historical terminology.

Validation: `/private/tmp/latch-naming-validation/bin/python -m unittest discover
-s tests` ran 286 tests successfully (285 passed; one opt-in live OpenBao/SSH
integration test skipped). This includes port interpolation checks against both
Compose files, CLI dispatch and alias precedence, schema/migration checks, and
legacy management-host source packaging. The OpenAPI drift check, Python
compilation, changed shell-script syntax checks and `git diff --check` passed.
Installed `latch --help` exposes the renamed commands. No live acceptance or
service deployment was performed for this naming change.

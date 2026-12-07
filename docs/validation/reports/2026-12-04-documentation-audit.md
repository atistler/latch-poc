# Documentation audit — 2026-12-04

This report records a documentation audit of the existing working tree, including
uncommitted implementation and documentation changes. It is not a live acceptance
report. Use [current validation status](../status.md) and the separate
[OS acceptance report](2026-12-04-os-access.md) for acceptance evidence.

## Scope and method

The audit covered the root README and every Markdown document under `docs/`:
product definitions, guides, architecture, API/CLI/configuration references,
lab runbooks, production decisions, validation reports, archived designs and
execution plans. The starting inventory contained 63 Markdown files. Historical
records were checked for clear scope and working references, without rewriting
their original commands or results into a different implementation history.

Current interface and lifecycle descriptions were compared with:

- CLI parser and command construction in `scripts/cli.py`.
- Shared HTTP models/routes, adapter dispatch and authentication in
  `latch_api/grant_app.py`, `target_access.py` and `authentication.py`.
- Account and network seams in `account_strategies.py`, `management_ssh.py` and
  `network_access.py`, and the durable Linux, Windows and device coordinators.
- Linux provisioning/helper behavior and Windows bootstrap/account helper
  behavior, including Windows group membership and cleanup boundaries.
- Generated OpenAPI contract tests and the integration harnesses' stated scope.

All local inline Markdown links and heading fragments were checked mechanically.
Current fenced JSON examples were parsed. The five generated architecture SVGs
were parsed as XML; the changed OS diagram was rendered and visually inspected.
External HTTP destinations were not fetched. Shell examples requiring a deployed
environment were compared with source rather than executed during this audit.

## Confirmed findings and fixes

| Finding | Correction |
| --- | --- |
| Current Windows prose and the OS diagram claimed SSH identities could not log on through RDP. The helper enforces group membership, but installs no explicit deny-RDP logon right. | Corrected the [Windows guide](../../guides/windows-access.md), [vendor-data guide](../../guides/vendor-data.md), [product architecture](../../architecture/README.md), [Windows lab runbook](../../lab/windows-access.md), [lab infrastructure](../../lab/architecture/infrastructure.md) and OS diagram. They now distinguish membership enforcement from local/domain logon policy. |
| The strategy table implied `DirectNetwork` probed reachability. It validates a typed, operator-preconfigured endpoint and performs no network mutation or probe. | Corrected the [architecture strategy table](../../architecture/README.md#target-adapters-and-independent-strategies). |
| An approved OS design still said it was not implemented, and completed execution plans could read as fresh work orders. | Added historical/current-scope labels to the [OS design](../../superpowers/specs/2026-12-04-os-access-design.md) and completed target-naming, OS-access and target-strategy plans. Preserved their original bodies and recorded results. |
| Historical server-role references suggested all Linux role support remained unimplemented. | Clarified the [archive index](../../archive/README.md) and historical design introduction: `standard` and `admin` exist; strict `readonly` and `operator` catalogs remain proposals. Added a scope banner to the earlier documentation review. |
| The API example referred to an SSH tunnel that had moved out of the product reference, and trusted-name wording covered Linux only. | Used the reachable `VENDOR_DATA_URL` in the [API reference](../../reference/api.md); documented the validated Identity name for Linux and Windows SSH account naming. |
| The shared flow described SSH host keys and terminal traffic for RDP as well. | Corrected [access workflows](../../guides/access-workflows.md) to distinguish pinned SSH host keys from trusted RDP TLS identity and transport-specific sessions. |
| Component catalogs omitted temporary Windows SSH accounts or described the Windows helper as RDP-only. | Updated [repository layout](../../reference/repository-layout.md) and [container reference](../../reference/containers.md). |
| Troubleshooting described two adapters and device-only authorization failures; configuration confused two services with three adapters. | Corrected [troubleshooting](../../lab/troubleshooting.md), [configuration](../../reference/configuration.md) and lab operations wording. |
| Minor grammar obscured the zero-standing-permissions caveat and grant/account descriptions. | Corrected the root README and shared access-flow prose without expanding the implementation claims. |

## Interface and architecture conclusions

The current public vocabulary is coherent: actors request grants against targets
and transports; target accounts are subordinate logins; sessions are interactions
within a valid grant. `gateway_ssh_username` identifies the gateway selector, not
the target account. The current CLI exposes `grant`, `grant-status`, `connect`,
`revoke`, `sessions` and `host-shell`; examples use these names. SSH client keys,
upstream CA certificates and Windows RDP passwords are described as separate
credentials with different trust boundaries.

The references distinguish Linux `standard`/`admin` from network-device
`readonly`/`operator`/`admin`; Windows currently has no access-role selector.
They describe actor-named temporary SSH accounts on both OSes, per-grant Windows
RDP accounts, and leased LDAP/TACACS+ device accounts. Same-role SSH overlap,
final-lease deletion, ownership checks, retained identity reservations, durable
cleanup and dependency-outage limits are documented. Certificate SSH,
TACACS+-mediated SSH and temporary-password RDP authentication remain separate
from local/LDAP account management and direct/Neutron network preparation.

Product guides describe those contracts; local addresses, Lima/OpenStack setup,
Compose operations and acceptance procedures remain under `docs/lab/`.
Windows config-drive user data is distinguished from the public vendor-data
envelope that stock Cloudbase-Init does not consume. Delivery of a bootstrap
artifact is not represented as successful target readiness.

The zero-standing-permissions statements correctly identify a primary goal,
with persistent management/service identities, cleanup availability and privileged
actor persistence as limits. Production network, CA scope, OS-account strategy
and device AAA decisions remain open; lab implementation does not settle them.

Names intentionally retained include literal `server-api`/`device-api` service
identities, existing state directories/volumes/resource markers, OpenStack server
IDs, external Identity users, Warpgate users/roles/targets and LDAP attributes.
They name actual external resources or preserve recovery compatibility. Historical
commands, fixed `ubuntu` login results and prior topology addresses remain in
clearly scoped historical records.

## Verification

- `python scripts/cli.py --help`: confirmed the current commands, transports and
  role choices without contacting the lab.
- `python -m unittest discover -s tests -p test_api_documentation.py -v` in the
  pinned validation environment: **7 passed**, including checked-in OpenAPI drift,
  merged route references, security and transport-specific response contracts.
- Final pass: **64 Markdown files**, **525 local inline links and fragments**,
  **10 current JSON examples**, and **5 SVG XML documents** checked; no errors.
- `python docs/lab/architecture/render_diagrams.py`: regenerated five SVGs;
  the changed `os-access.svg` was rendered with `rsvg-convert` and inspected for
  text overflow and readability.

These checks validate documentation structure and offline contracts. They do not
establish live Windows first boot, native RDP, Identity, Nova/Neutron or physical
target acceptance. No implementation was changed by this audit.

## Remaining limits and follow-up

- Effective Windows local/domain policy can grant logon entitlements beyond the
  helper's managed memberships. The documentation now makes this explicit;
  deployment acceptance must review that policy. No explicit deny right is
  claimed or added here.
- Real Windows and current OpenStack acceptance are separate, ongoing work.
  Record their observed results in the status and OS acceptance report rather
  than inferring them from offline tests or older lab evidence.
- This was a local-reference and implementation-consistency audit, not an
  external-link availability check or a production security approval. No broken
  local documentation references remained at completion.

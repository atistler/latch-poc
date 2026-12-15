# D002: Certificate authority scope

Status: **Open**. CA scope for a potential production environment is undecided.

## Decision to make

Determine whether an SSH user certificate authority should be defined per
**CMS customer account**, per target account, or at another security boundary.
Evaluate the isolation gained if a CA private key is exposed and how targets
move safely between customer environments.

Distinguish a **CMS customer account** (the customer ownership boundary) from a
**target account** (an OS or device login), an actor and an OpenStack project.
Define the mapping between CMS ownership, cloud environments and projects;
do not assume those boundaries are identical. If evaluating a CA per target
account, clarify whether that means one per username across targets or one per
account on each target. Keep user-login CAs separate from SSH host identity and
service TLS certificates.

## Current behavior

The Linux lab uses an OpenBao SSH user CA. Its gateway signing role permits the
actor-named temporary Linux accounts; a separate bootstrap signing role permits
only the noninteractive `latch` management account. Targets trust the public CA
and check certificate key IDs against live account leases. Device grants use leased LDAP credentials instead of SSH user certificates.
See the [Linux lab workflow](../lab/server-access.md#ssh-certificates-and-target-trust).

The lab does not implement a CA per actor or per target account. Windows SSH
also uses a trusted user CA, with a separate restricted management principal.
Windows RDP uses temporary local-account passwords, NLA and independently
trusted TLS certificates; an SSH CA cannot replace local-account RDP authentication. These implementation choices do not resolve production
CA scope.

## Options to evaluate

| Option | Questions to resolve |
| --- | --- |
| CA per CMS customer account | Does this bound signing-key compromise to one customer? How are customer ownership, signing authorization, management trust and VM transfers enforced? |
| CA per target account | Define account identity and scope. How many CAs and target trust entries would be required, and what isolation would this provide? |
| CA per environment or security boundary | Which targets and accounts may share trust? How are account principals and signing permissions constrained within that boundary? |
| CA per platform, tenant or target group | Which grouping matches operational ownership and trust requirements? What happens when a target changes groups? |

CA scope, certificate principal selection, signing policy and grant policy are
separate choices. Record how they work together rather than treating a CA name
as the complete account-authorization policy.

## Follow-up work

- Define the intended trust and compromise boundaries and the consequences of a
  signing key or gateway credential being compromised.
- Compare key custody, signing authorization, CA count, distribution, rotation,
  revocation, backup and recovery for each option.
- Define how principals map to native, shared or actor-specific OS accounts.
- Determine how target trust is updated after initial provisioning; the current
  config-drive snapshot does not update existing targets automatically.
- Identify which requirements apply to SSH user certificates and which need a
  separate design for Windows RDP or directory-backed network-device access.
- Define tests for incorrect principals, cross-boundary use, expired credentials,
  key replacement and dependency failure.

## VM transfer between CMS customer environments

Explicit scenario to resolve: **a VM moves from one CMS customer account's cloud
environment to another**. A CA per customer must include a transfer lifecycle,
not just initial trust provisioning. The transfer procedure is not yet selected.

Accepted on 2026-12-08: the
[OpenStack target/network-change policy](../production/openstack-network.md#accepted-target-replacement-and-network-change-policy)
distinguishes a replacement server (new target enrollment) from a router change
within the same customer/project (revalidation and safe endpoint updates,
without mandatory full re-enrollment). Neither selects a customer-transfer
procedure. A CMS ownership change must not be assumed to be the same event as
an OpenStack project or router change. Grants, temporary accounts and CA trust
across an actual customer transfer remain open here.

- Identify the authoritative ownership source and transfer event. Define how CMS
  identity maps to inventory, Nova/Neutron resources and policy when identifiers
  or project membership change.
- Define ordering for suspending new grants, handling in-flight operations,
  terminating existing sessions, revoking grants for the source CMS account and removing
  temporary accounts, credentials and network admissions.
- Define how source-customer CA trust and management authority are removed and
  destination-customer trust is installed and verified. Include SSH actor and
  management identities, host/TLS identity where applicable, stale config drives,
  cached policy and recovery from snapshots or backups.
- Decide whether an in-place transfer is permitted or requires rebuilding or
  sanitizing the VM, particularly after privileged access under the source CMS account.
- Define a quarantine state and recovery path for partial failures or offline
  targets. Decide when destination grants may start and how rollback avoids
  restoring access under the source CMS account unintentionally.
- Prove that Rackspace actors authorized only for the source CMS account cannot
  reconnect with still-valid certificates
  or grants after handoff, existing sessions are handled according to policy,
  destination access works, and the ownership/trust transition is auditable.

Separate a change of ownership from routine rotation within the same customer;
evaluate both with [D005: CA rotation](certificate-rotation.md).

## Outcome

No option selected. Resolve account mapping with
[D003: OS account strategy](os-account-strategy.md), network dependencies with
[D001](network-requirements.md), and document the accepted design under
[production planning](../production/README.md). Coordinate signing-key lifecycle
with [D005](certificate-rotation.md) and gateway authority with
[D006](warpgate-least-privilege.md).

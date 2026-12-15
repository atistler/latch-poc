# D028: Actor identity integration and outage behavior

Status: **Open**, with the intended identity provider confirmed on 2026-12-13:
Microsoft Entra ID using OAuth 2.0, with OpenID Connect for human sign-in and
client credentials for application and Ansible actors.
Racker identity is a possible interim integration, not a selected fallback.
Application credential baseline confirmed on **2026-12-14**: certificates, with
federation where the hosting platform already supports it. Implementation,
detailed authentication flows and outage policy remain open. The Entra/Latch
authorization split was confirmed on **2026-12-14**.

## Confirmed direction and boundaries

Latch is for Rackers and Racker-developed applications or automation, including
Ansible. External organizations and their users do not receive Latch access.
Use **CMS account** for the authorization scope, distinct from an OS/device login
account. Any future account-scoped delegation would be to authorized Rackers;
it does not introduce external self-service administrators. Central permission
administration with predefined CMS-account-scoped roles and no delegated
administrators initially was confirmed on **2026-12-14**.

Use Entra ID as the intended identity provider for Rackers. OpenID Connect
provides sign-in on top of OAuth 2.0; OAuth access tokens authorize API calls.
Do not treat an ID token as a Latch API access token. App registrations, permitted
tenants, audiences, claims, token validation and UI/CLI flows need design and
validation. See [Microsoft identity platform OIDC guidance](https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc).

Authentication identifies the actor; Latch CMS-account-scoped permissions and
valid grants still control access to targets and recordings. This does not
replace temporary target accounts or the DFW LDAP/TACACS+ design. AWS workload
federation under D021 and OpenBao workload authentication under D023 are separate
integrations; Entra selection does not replace them.

Applications and Ansible authenticate as Entra ID applications using the OAuth
2.0 client credentials flow. They obtain app-only access tokens for the Latch API
and act under their own application identities, without impersonating a Racker.
Latch validates the token and applies CMS-account-scoped permissions and valid
grants to that application actor. A valid token alone does not grant target access.
Entra application permissions control API admission; detailed CMS-account-scoped
authorization belongs to Latch. Exact Entra admission roles and runtime Latch permission schemas still need design. Human delegated permissions are not the authorization
model for this flow.
See [Microsoft client credentials guidance](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow).

## Authentication and authorization ownership

Confirmed on **2026-12-14**:

| Responsibility | Owner |
| --- | --- |
| Authenticate human and application actors; control which applications may call the Latch API | Entra ID |
| Validate incoming access tokens and enforce the configured API admission requirements | Latch API, using the trusted Entra issuer and admission configuration |
| CMS-account-scoped permissions, target access policies and grant authorization | Latch |
| CMS-account-scoped recording review and export permissions, including access to an actor's own sessions | Latch |

Keep detailed CMS account authorization in Latch rather than synchronizing it into
Entra groups or application roles. Entra API admission is a prerequisite, not
permission to access any particular CMS account, target or recording. An actor with
a valid, admitted identity and no applicable Latch permissions receives no such
access. Entra application roles may express coarse API admission; they do not
replace Latch grants or confer CMS-account-wide target privileges.

Associate Latch permissions and audit records with stable provider-scoped actor
identifiers. Display names and email addresses are not authorization keys. The
runtime permission schema remains open; the initial role catalog and central
assignment administration baseline are defined below.
This split does not introduce per-request directory lookups, permission
synchronization or a guaranteed session termination deadline. Identity-provider
outage behavior remains explicitly deferred.

## Central permission administration

Confirmed on **2026-12-14**: central permission administration, predefined
CMS-account-scoped roles and no delegated administrators initially.

- Authorized central Latch permission administrators assign and remove roles
  for Rackers and Racker-developed applications or automation.
- Each role assignment explicitly identifies the actor and CMS account scope.
  An assignment for one CMS account does not authorize another. Cross-account
  access requires explicit assignments covering the relevant accounts.
- Role definitions are centrally controlled. The initial model does not include
  actor-defined custom roles, nested role hierarchies or delegated administration.
- Permission administration is distinct from target access and recording
  review/export. Administrative status alone does not confer those permissions
  or bypass a required target grant. Review and export remain separate explicit
  permissions, including for an actor's own sessions.
- Audit assignment and role-definition changes with the administrator, affected
  actor or role, CMS account scope, before/after values and reason.

The initial role catalog and access policy fields are defined below. Concrete
policy values, administrative bootstrap and named administrators remain open. Whether administrators
may assign access roles to themselves, and whether some changes require an
independent approver, also remain open. Separate role names alone do not prevent
self-escalation by an administrator able to assign those roles.

Central administration reduces initial delegation and privilege-escalation
complexity, at the cost of a central-team workload and potential bottleneck.
Account-scoped delegation is a future decision, not part of the initial design.
This is a production design baseline; it does not claim implemented enforcement.

## Initial role catalog and access policies

Confirmed on **2026-12-14**: three predefined CMS-account-scoped operational
roles and one separate central administrative role.

| Role | Capabilities and boundaries |
| --- | --- |
| Access requester | Discover permitted targets, request grants for themselves, connect using valid grants, and view/revoke their own grants. Centrally managed access policy limits targets, transports, target privileges and maximum duration. No authority over another actor's grants or approval authority. |
| Recording reviewer | View session metadata and play recordings within assigned CMS accounts, including other actors' sessions. Does not permit download/export. |
| Recording exporter | Download recordings and create packaged exports. Requires a separate Recording reviewer assignment covering every included recording; does not inherit it. |
| Permission administrator | Centrally manage predefined role assignments and access policies within explicitly authorized administrative scope. Separate administrative assignment restricted to named Rackers initially; no automatic target access or recording access. |

The first three roles are independently assignable to Rackers and approved
application actors with explicit CMS account scope. Permission administrator is
not inherited from an operational role. Administrative scope must be explicit;
permission to administer one CMS account does not confer authority over others.
Role definitions remain fixed and centrally controlled, with additive assignments
and no role inheritance or actor-defined custom roles initially.

Use straightforward access policies describing allowed target sets, transports,
target privileges and maximum grant durations. Keep target privilege choices in
these policies rather than multiplying Latch roles. For example, an Ansible
actor could have Access requester for a CMS account, limited to a selected Linux
target set, SSH, `standard` privileges and one-hour grants. This is an example,
not a universal duration or privilege default. A different centrally configured
policy may permit `admin`; the same Latch role does not imply identical target
privileges for every actor. Every connection still needs a valid grant.

Policies must authorize the complete request within its CMS account. A role
assignment alone does not confer unrestricted access to every target or target
privilege in that account. Role assignments authorize requesting access; managed
target permissions exist only during the applicable grant lifecycle.

Inventory enrollment, infrastructure administration and recording deletion are
outside these roles until their permissions are defined. Targets may require
independent approval through an external process, as defined below. An embedded
Cedar evaluation is planned below;
production engine adoption is not yet selected. Runtime schema, policy
storage/evaluation details, concrete limits and enforcement tests remain open.
This record documents design, not implemented role enforcement.

## Target-specific independent approval

Confirmed on **2026-12-14**: independent approval may be required for certain
targets. Represent that requirement in centrally managed target access policy.
Approval is expected to come from ServiceNow change requests or another
mechanism in the future; the integration and provider contract are not yet
selected or implemented.

External approval is an additional condition for activating a grant, not a
replacement for actor authentication, CMS-account-scoped roles or access policy
limits. The Access requester role does not confer approval authority, and no
new Latch approver role or internal approval workflow is selected. Human and
application actors must satisfy the applicable target approval requirement.
A supplied change-request identifier alone is not proof of independent approval.
Do not activate access requiring approval when the required approval cannot be
verified; a future integration must not silently bypass the target requirement.

The following remain open:

- Which targets require approval and who may change that requirement.
- How Latch verifies trusted approval evidence from ServiceNow or another
  provider, including approver independence and binding to the authorized actor,
  CMS account, targets, privileges and access window.
- Whether actors submit existing change references or Latch initiates requests;
  polling versus callbacks, provider authentication, connectivity and ownership.
- Pending/denied/expired/cancelled approvals, evidence freshness, provider outage
  behavior and approval withdrawal before or after a grant becomes active.
- Audit correlation among external change records, authorization decisions,
  grants and sessions, including application/Ansible use.

Keep the approval condition distinct from the provider so future mechanisms can
be evaluated without changing the role catalog. External integration adds
meaningful lifecycle, availability and validation work. No specific provider API,
new network path or session termination deadline is selected by this direction.

## Embedded Cedar evaluation

Confirmed on **2026-12-14**: plan a bounded evaluation of embedded Cedar for
Latch authorization. Amazon Verified Permissions and arbitrary policy authoring
are excluded from the initial scope. This accepts the evaluation direction,
not a production engine selection or an implemented integration.

Keep the predefined roles and structured access policy fields as the
administrative interface. Evaluate centrally maintained Cedar policies/templates
behind that interface, with local evaluation in Latch API replicas and
PostgreSQL as the authoritative store for assignments and policy configuration.
Do not introduce a hosted authorization API or a separate policy service as
part of this evaluation.

Evaluate the following before selecting Cedar for production:

- A maintained, compatible integration with the Latch runtime, including library
  packaging, upgrades, performance and error diagnostics.
- A schema mapping authenticated actors, actions, targets, grants, recordings
  and CMS account ownership, with trusted request context for transport, target
  privileges and requested duration. Latch must supply authoritative entity data;
  caller-provided identifiers or attributes cannot establish ownership or access.
- Pre-activation policy validation, schema migrations, versioned changes,
  rollback and authorization tests. Validate both allowed requests and denials
  for cross-account access, excessive privileges/duration, missing assignments,
  exporter-without-reviewer and attempted administrative self-escalation.
- Explicit handling of missing entity data, malformed requests and evaluation
  errors without granting access on an authorization failure.
- Consistent policy/assignment updates across API replicas, cache invalidation
  and behavior during database loss. Document stale-state limits without
  introducing a guaranteed termination deadline or deciding the deferred
  identity-provider outage policy.

Cedar decides whether an operation is authorized; Latch still validates Entra
tokens, enforces the decision, manages grant/session lifecycle and coordinates
account and network cleanup. An authorization engine does not itself revoke
an established gateway session.

This adds meaningful schema, integration, data-loading and policy lifecycle work,
even without a new hosted service. Keep the evaluation bounded to the approved
role catalog and simple access policies. Retain an explicit go/no-go decision
based on correctness, maintainability and operational cost.

References: [Cedar authorization](https://docs.cedarpolicy.com/auth/authorization.html),
[policy validation](https://docs.cedarpolicy.com/validation.html),
[Cedar implementation](https://github.com/cedar-policy/cedar).

## Application credential baseline

Confirmed on **2026-12-14**: use certificate-based client credentials as the
baseline for applications and Ansible. Use workload identity federation where
the hosting platform already supports a suitable trusted identity issuer and
token acquisition. Both obtain app-only Entra access tokens for the Latch API.
Do not introduce a new federation platform solely to enable this integration.
Client secrets are excluded from the production baseline. See
[Microsoft application credential guidance](https://learn.microsoft.com/en-us/entra/identity-platform/how-to-add-credentials).

Use a separate application identity per application or automation service and
environment. Start with an identity per Ansible controller service; separate
identities where jobs have different CMS account permissions or trust boundaries.
Application identities remain subject to CMS-account-scoped Latch permissions and
grants. Exact Entra API admission roles and Latch permission assignments remain
open under the ownership split above.

Keep private keys in the controller's existing credential store or an approved
secrets manager. Use OpenBao where the workload already has secure access;
external clients are not required to integrate with Latch's OpenBao. Each
application needs a named credential owner, expiry monitoring and a rotation
procedure: register the replacement certificate, deploy and test it, then remove
the previous certificate. Certificate lifetime, overlap period, provisioning and
rotation tooling remain open. Federation requires issuer/subject/audience trust
scoping, issuer key rotation and token acquisition validation; it removes the
client certificate lifecycle, not the need to operate the underlying identity
platform.

Use a supported authentication library for token acquisition and keep private
keys and tokens out of playbooks, command arguments and job output. These
application credentials are separate from CA-based SSH authentication to targets.
They do not select a new target account strategy or grant bypass.

## Possible interim Racker identity

Evaluate Racker identity if an interim method is needed. Its protocol, issuer,
validation dependencies, operational ownership and migration plan remain open.
Identify actors by a stable provider-scoped identifier; define verified identity
linking before migrating grant ownership, permissions or audit associations.
Do not merge identities solely by display name or email. No simultaneous dual
provider deployment, automatic Entra-outage fallback or break-glass path is
approved by this possibility.

## Next decisions

- Deferred: define Entra outage behavior for new sign-ins, token acquisition/refresh, authenticated
  API requests and new grants/connections under existing authentication. Decide
  whether locally verifiable unexpired tokens remain usable, subject to Latch
  permissions, valid grants, required DFW dependencies and mandatory recording.
- Define token and application-session lifetimes, signing-key cache/refresh and
  unknown-key failures, account disablement and group/role-change propagation.
  Local token verification alone does not establish immediate revocation.
- Define tenant restrictions, human UI/CLI flows, MFA/Conditional Access
  requirements and coarse Entra API admission roles. Detailed CMS-account-scoped
  authorization remains in Latch.
- Define certificate provisioning, lifetime, rotation tooling, overlap and named
  owners; validate supported-platform federation trust and token acquisition.
- Define concrete access policy values, target selection and runtime permission
  schemas for the accepted role catalog, including identity separation for
  Ansible jobs with different privileges. Complete the embedded Cedar evaluation
  before selecting a production authorization engine.
- Define the external approval provider contract and lifecycle for targets
  requiring independent approval, including ServiceNow change-request validation
  or a future alternative; the Access requester role supplies no approval authority.
- Define central administrator bootstrap, named administrators, self-assignment
  restrictions and any independent approval requirements. Delegation is excluded
  initially; reconsider it only as a future design decision.
- Document bounded HTTPS dependencies for actors and DFW services: issuer
  discovery/keys, authorization, token and any explicitly required identity APIs.
  Private Latch endpoints remain private; no public callback exposure is selected.

## Complexity and validation

A new federation platform would add significant issuer availability, trust and
key lifecycle work; the baseline uses federation only on already capable hosting
platforms. Certificates still require protected key delivery and tested rotation.
A possible interim provider adds identity-linking, migration and testing work.
Avoid silently turning it into permanent dual-provider operation or an outage
bypass. No new identity broker or continuous authorization-refresh controller is
selected. Preserve D013 best-effort revocation without a termination deadline.

Test wrong issuer/tenant/audience, expired or invalid tokens, key rotation,
provider loss, denied permissions and cross-account access. Include app-only
tokens, unassigned applications, admitted actors without Latch permissions,
CMS-account-scoped review/export enforcement, unauthorized assignment changes,
self-escalation paths, certificate overlap/expiry/rotation and federated
issuer/subject/audience mismatches. Production sign-in,
outage behavior and migration are not implemented or validated by this record.

Related: [production architecture](../production/README.md),
[D013](revocation-enforcement.md), [D025](device-aaa-ha.md),
[Control network](../production/control-network.md).

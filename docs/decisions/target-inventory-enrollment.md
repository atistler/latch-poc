# D029: Target inventory sources and enrollment

Status: **Open**, with inventory source direction and temporary OpenStack token
issuance baseline confirmed on **2026-12-14**.
Both implicit and explicit enrollment are selected, with resource RRNs identifying
Nautobot network devices and OpenStack Nova servers. Latch will not maintain a
synchronized copy of those source inventories. Enrollment permissions, RRN
resolution contracts and failure behavior still need definition; this record
does not implement an integration.

## Source direction

| Target category | Source of truth / planned integration | Boundaries |
| --- | --- | --- |
| Network devices | [Rackspace Nautobot](https://nautobot.prod.undercloud.rackspace.net/) is the source of truth. | Define stable device identifiers, management endpoints, region and CMS account mapping, and trusted SSH host-key acquisition. Do not assume all fields are available or authoritative without validating the integration. |
| Undercloud OpenStack VMs and servers | OpenStack APIs are the source of truth; obtain temporary OpenStack tokens through the [Cloud Environments API](https://api.cloud-environments.rackspace.net/docs). | Define environment/region/project/resource identity and how it maps to a CMS account. Inventory and credentials are distinct: credential availability does not authorize Latch actor access. |
| Kubernetes environments | Plan to store credentials and metadata in the Cloud Environments API as well. | The supplied specification has no Kubernetes provider; follow [D018](kubernetes-cluster-credentials.md) for the deferred extension. Define cluster identity, endpoint/FQDN, TLS trust and scoped access credentials. |

These are owner-provided production directions. The owner-supplied Cloud
Environments OpenAPI 3.1.0 specification (`info.version: v1`) and Nautobot OpenAPI
3.0.3 specification (`info.version: 3.1.8 (3.1)`) were reviewed on **2026-12-14**.
These are contract reviews, not live integration validation; the linked internal
services were not accessible during this update. Deployed behavior, populated
inventory conventions, permissions and availability remain unvalidated. No
credentials were retrieved or added to this record.

## Cloud Environments contract review

The supplied specification supports these OpenStack operations:

- `GET /v1/cloud/environments`: search environments using platform, product type,
  CMS account type/ID and other filters. These filters select records; they do
  not establish Latch authorization. A shared environment can lack an
  environment-level CMS account, so project-to-CMS-account mapping still needs
  an authoritative source.
- `GET /v1/cloud/openstack/environments/{id}`: retrieve environment metadata,
  including `keystone_api_endpoint`. The response product-type enum includes
  `OpenStack Undercloud`, but the creation request's enum omits it. Confirm
  deployed support and how undercloud environments are registered.
- `GET /v1/cloud/openstack/environments/{id}/credentials`: list credential
  records; select an explicitly configured credential, not an arbitrary first
  result or an actor-supplied credential ID.
- `POST /v1/cloud/openstack/environments/{id}/credentials/{credential_id}/session_token`:
  request an OpenStack token. The request schema includes project name/ID and
  project domain name/ID; the response includes `value`, `expires_at` and
  issuance metadata. The overview describes a one-hour lifetime. Validate actual
  project scope, roles and expiry before relying on the token for Nova/Neutron
  operations; project fields alone do not prove least privilege.

**Accepted baseline:** use the token-issuance operation so Latch operates with
temporary OpenStack tokens without retrieving or copying the underlying
OpenStack password. API clarifications below remain open decision points;
runtime caching, renewal timing and outage behavior still need definition. Use
trusted environment, credential and project associations, protect tokens in
memory, exclude them from logs and actor responses, and renew against actual
expiry. An infrastructure token's lifetime is separate from a Latch grant.
Disabling a credential is documented to reject new issuance with `409 Conflict`;
it does not establish revocation of previously issued tokens.

The API declares `RackspaceIdentityToken` in the `X-Auth-Token` header, not Entra
OAuth. Define a supported Latch service identity and its authentication/renewal
path separately from Entra actor authentication. Credential RBAC describes
explicit `token_issuers`, but prose permits AD service accounts while the action
table also requires the `Racker` role. Confirm the actual service-account
requirements before assigning access. Token issuance should not require Latch
to own or modify the credential.

There is also a sensitive response-contract inconsistency: the overview says
credential reads exclude secrets, but `OpenStackCloudEnvironmentCredential`
includes a required `password` field and is used by list/get responses. Confirm
and correct the deployed contract before depending on metadata-only responses;
treat responses as potentially sensitive meanwhile.

No Kubernetes environment, credential or session-token operations are defined
in this specification. The future provider remains deferred under
[D018](kubernetes-cluster-credentials.md); generic tags are not a substitute for
an agreed Kubernetes credential contract. The specification supplies no target
inventory synchronization contract. The selected design resolves resources on
demand and retains OpenStack as the VM/server source of truth.

## Nautobot contract review

The supplied specification declares `/api` as its server base path. Relevant
read operations therefore include:

| Operation | Contract evidence and integration boundary |
| --- | --- |
| `GET /api/dcim/devices/` and `GET /api/dcim/devices/{id}/` | Device UUID `id`, name, status, platform, location, nullable tenant, nullable primary IPv4/IPv6 references, custom fields and update timestamps. Resolve the resource RRN to the correct source instance and device UUID; names and addresses can change. |
| `GET /api/dcim/locations/` | Locations have a parent hierarchy and location type. Define which location or ancestor maps to a regional gateway group; do not infer the region from an arbitrary location name. |
| `GET /api/tenancy/tenants/` | Tenant records have UUIDs, names, groups and custom fields. A Nautobot tenant is not automatically a CMS account; agree the authoritative type/ID mapping, including devices with no tenant and shared infrastructure. |
| `GET /api/ipam/ip-addresses/` | IP records expose address, DNS name, status and parent-prefix reference. Resolve the selected device IP reference and validate the resulting management address against approved regional destination ranges. |

Device lists support location, tenant and status filters and `limit`/`offset`
pagination. These operations may support optional browsing; they do not require
an inventory synchronization service. RRN-based access should resolve the
specific resource. Filters do not replace service-side permissions or Latch
authorization.

The device read operations declare token authentication and session-cookie
authentication. Token authentication uses `Authorization: Token <token>`; this
is separate from Entra actor authentication. **Recommendation, not a selected
credential mechanism:** use a dedicated service identity with read-only access
to the required inventory objects, with its credential delivered under
[D023](openbao-credential-delivery.md). Confirm deployed permission scope,
rotation and reachability before integration; no write access or access to
Nautobot-managed secrets is implied.

The reviewed device schema does not establish a trusted SSH host-key source or
a CMS account field convention. Custom fields are generic objects: their
presence does not prove that CMS identifiers, host keys or approved SSH ports
are populated. Primary IPs are candidate endpoints, not proof of an approved
management interface. Decide endpoint selection, regional/CMS account mappings,
eligible device statuses, shared-device scope and trusted host-key enrollment
before enabling access. Missing or conflicting mappings must not silently
produce a new ownership association or route.

No Nautobot inventory polling, webhook flow or write-back is selected. Implicit
enrollment is a Latch admission decision for a referenced resource, not automatic
import of all Nautobot devices.

## RRN-based enrollment without inventory synchronization

Confirmed on **2026-12-14**: support both enrollment modes, using resource RRNs
for Nautobot network devices and OpenStack Nova servers. The
[RRN specification](https://docs.pvceng.rax.io/modeling/rrn/) is the requested
identifier reference. That page could not be retrieved during this review;
exact syntax, canonicalization and resource-to-source resolution remain
unverified. Do not substitute the Cloud Environments specification's URN
examples for a verified RRN contract or invent an RRN format.

- **Explicit enrollment:** register a target RRN in Latch ahead of access and
  associate its Latch-managed configuration and policy. Enrollment itself grants
  no session access.
- **Implicit enrollment:** allow an access request referencing an RRN to proceed
  without prior per-target registration when a centrally configured policy
  permits it. Resolve and validate the resource and apply all actor permissions,
  target requirements and any independent approval before activating a grant.
  Possession of an RRN is not authorization.

Latch does not periodically import or mirror Nautobot/OpenStack assets. The
proposed request path resolves the RRN against approved source APIs to obtain
current resource metadata and validate CMS account, region, target eligibility
and endpoint. Trusted configuration selects API endpoints and service
credentials; RRN contents must not become arbitrary URLs or credential choices.
RRN ownership claims must be checked against authoritative metadata.

Retain Latch-owned explicit registrations, policy and grant/session state, audit
evidence and cleanup references. Store the verified identity and connection
information needed to bind a grant to its target and clean up its temporary
accounts and forwarding. This is operational state, not a source inventory
replica. No periodic asset synchronization is required to retry cleanup or
reconcile Latch-owned resources.

Recommended guardrails, pending detailed policy decisions:

- Permit implicit enrollment only within administrator-defined source, CMS
  account, region and target-category scopes; it must not bypass an explicit
  target block or retirement restriction.
- Validate authoritative metadata before activation. Cache duration and source
  outage behavior remain open; stale or unresolved identity must not silently
  widen access.
- Bind active grants to the verified resource identity. Re-resolution must not
  silently redirect an active grant to a replacement resource, changed CMS
  account or untrusted endpoint. Preserve existing re-enrollment restrictions.
- Account/forwarding creation and cleanup must be safe with concurrent requests
  for the same RRN, including one implicit and one explicit request.

On-demand resolution avoids a discovery scheduler and inventory reconciliation
service, but introduces source API latency and availability dependencies for
access activation. It still needs identity validation, account lifecycle and
cleanup reconciliation. Kubernetes RRN identity and enrollment behavior are
not established by this decision.

## Ownership and authorization boundaries

Infrastructure inventory identifies targets and their ownership; Latch owns
CMS-account-scoped role assignments, access policy and grants. Discovery or
possession of infrastructure credentials does not assign actor permissions or
bypass target-specific independent approval. Implicit enrollment is allowed only
through the configured admission policy.

Keep stable infrastructure identities separate from mutable display names and
addresses. Define trusted mappings from each source to Latch target identity,
CMS account and region before using those values for authorization or routing.
A grant request identifies a target by RRN, with prior explicit registration or
policy-permitted implicit enrollment. It cannot supply a replacement trusted
endpoint, ownership association or host key.

The Cloud Environments API is the selected issuer of temporary OpenStack tokens and
the intended location for Kubernetes credentials/metadata. Define how Latch
retrieves and uses these alongside [D023 OpenBao custody and delivery](openbao-credential-delivery.md).
Retrieval identities, runtime delivery, token caching and renewal remain open;
the baseline does not copy underlying OpenStack passwords into OpenBao. This
does not move all Latch service credentials out of OpenBao or select a new
bootstrap identity mechanism.

## Decisions still required

- Who may explicitly enroll, update and retire targets, and who configures the
  scopes eligible for implicit enrollment. The current role catalog does not
  grant enrollment authority; define precedence for explicit restrictions.
- Verified RRN syntax/canonicalization, source/environment resolution, aliases,
  and whether ownership or resource moves change the RRN.
- Request-time resolution points, cache freshness, source availability and
  behavior for unknown/stale ownership, deleted targets and reconnects.
- Authoritative field mapping, CMS account association, regional routing and
  infrastructure identity collision handling across environments.
- Kubernetes metadata/credential schema and least-privilege credential scopes;
  Cloud Environments API service authentication, authorization and operational ownership,
  including the contract discrepancies above.
- Nautobot CMS account and regional mapping conventions, shared-device scope,
  approved management IP/port selection, trusted host-key acquisition and
  read-only service credential ownership/delivery.
- OpenStack API clarifications: service-account token-issuer authorization,
  metadata response secrecy, undercloud registration support and effective
  project scope/roles/expiry of issued tokens. Keep these open without changing
  the accepted temporary-token baseline.
- Secure credential retrieval/delivery, least-privilege source service identities,
  source API reachability and TLS, audit correlation and secret-safe telemetry.
- Rebuild, move, retirement, source deletion and conflicting inventory handling.
  Preserve existing target re-enrollment and cleanup decisions; source changes
  must not silently transfer active access to another target or CMS account.
- How enrolled targets receive centrally managed access policies, privilege and
  duration limits, and independent approval requirements.

No asset synchronization service is planned. Define approved source API network
flows and request-time failure handling before implementation. Production
integration and acceptance testing remain outstanding.

Related: [production architecture](../production/README.md),
[D028 actor identity and authorization](actor-identity.md),
[D019 Kubernetes upstream addressing](kubernetes-upstream-addressing.md),
[OpenStack network](../production/openstack-network.md).

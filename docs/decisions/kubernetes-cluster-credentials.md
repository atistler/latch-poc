# D018: Kubernetes cluster credentials through Cloud Environments

Status: **Accepted** on 2026-12-08. The responsibility boundary is selected;
the production provider implementation and validation remain outstanding.
Kubernetes support in Cloud Environments is explicitly deferred. This record does not authorize changes to
that application.

## Decision

Add Kubernetes as a cloud type in Rackspace Cloud Environments in a future
change. Latch will use Cloud Environments to retrieve and refresh Warpgate's
upstream Kubernetes cluster credentials. Customer clusters must not require
connectivity to Latch's OpenBao service for this purpose.

Cloud Environments owns the registered cluster's authentication metadata,
underlying credential custody and temporary session-token issuance. Latch owns
retrieving replacements before expiry and applying them to the appropriate
Warpgate target. Warpgate uses the upstream credential to authenticate to the
cluster and impersonates the identity authorized by the Latch grant.

User-facing gateway credentials remain separate from upstream cluster
credentials. An upstream token's lifetime does not define an actor's grant
lifetime. Latch retains responsibility for grant authorization, approved
Kubernetes RBAC, expiry, revocation, reconciliation and audit correlation.

## Current behavior and evidence

The [standalone Kubernetes POC](../lab/kubernetes-target-poc.md) uses a one-hour
service-account token issued by its fixture. It validates Warpgate impersonation,
RBAC, recording and revocation; it does not integrate the Latch grant API/CLI,
Cloud Environments or automatic upstream credential refresh.

The [Latch Kubernetes adapter](../guides/kubernetes-access.md) now implements
the grant API/CLI path with an explicitly enabled protected-file test provider.
The [grant acceptance report](../validation/reports/2026-12-09-kubernetes-grants.md)
records per-grant RBAC, upstream replacement, expiry, revocation, restart recovery
and request recording against the real cluster. The test harness supplies actual
TokenRequest expirations; it does not implement Cloud Environments or a
production credential issuer.

The reviewed [Cloud Environments source](https://github.com/RSS-Engineering/cloud-environments)
already has provider-specific environment and credential models, an abstract
`Credential.read_token()` operation, credential-specific `token_issuers`, and a
session-token response containing `value`, `expires_at`, `created_at`,
`created_by`, `session_name` and `session_tags`. Underlying provider secrets are
stored in AWS Secrets Manager. Kubernetes is not an existing provider in the
reviewed API contract.

See the [API documentation](https://api.cloud-environments.rackspace.net/docs),
[credential models](https://github.com/RSS-Engineering/cloud-environments/blob/main/src/credential/models.py),
[authorization checks](https://github.com/RSS-Engineering/cloud-environments/blob/main/src/api/access.py)
and [OpenStack provider example](https://github.com/RSS-Engineering/cloud-environments/blob/main/src/openstack/models.py).

## Planned integration boundary

- Reference a trusted Cloud Environments environment and credential from Latch
  target configuration. Do not accept arbitrary credential IDs or cluster
  endpoints from an actor's grant request.
- Authorize the Latch service identity explicitly for the selected credential's
  token-issuance operation. Service authentication and renewal need a defined
  mechanism; possession of an actor-supplied session tag grants no permissions.
- Use the issued token's actual expiration to schedule replacement with enough
  overlap for Warpgate credential caching, retries and concurrent gateways.
  Renewal is a cluster-credential operation, separate from individual grants.
- Keep upstream credentials out of actor kubeconfigs, grant responses, command
  arguments, logs and audit metadata. Session names/tags can correlate the
  issuance to the requesting service, cluster and refresh operation.
- Preserve Kubernetes impersonation restrictions and namespace/role policy when
  replacing the upstream credential. Credential issuance does not confer
  permission to create grant RoleBindings; define that controller identity and
  its permissions separately.

The Kubernetes endpoint, request fields, authentication methods, CA distribution,
token TTL policy and Warpgate credential-delivery mechanism remain to be
specified. Existing provider conventions are a starting point, not a published
Kubernetes contract. No additional OpenBao dependency is selected for this path.

## Connectivity and recovery requirements

Latch must reach Cloud Environments, the credential-issuing component must reach
the customer Kubernetes API, and the regional gateway must reach that API for
proxied requests. Do not assume that Cloud Environments can reach a cluster
merely because a regional gateway can. Component placement, approved routes,
source addresses and ownership remain follow-up work under
[D001](network-requirements.md).

[D019](kubernetes-upstream-addressing.md) separately tracks DNS overrides versus
a Warpgate connection-IP enhancement when management floating IPs differ from
the API's TLS hostname. Neither choice automatically supplies a route or address
mapping for Cloud Environments or the Latch RBAC controller.

The provider still needs an initial customer-approved trust relationship or
credential. Define how it is validated, renewed or rotated, revoked and recovered
after expiry or an extended outage. Introducing Cloud Environments does not
remove this bootstrap requirement. No customer-installed renewal agent or
cluster-to-OpenBao flow is required by this decision.

Disabling token issuance must prevent future retrieval; it must not be treated
as proof that previously issued tokens or established streams have stopped.
Latch grant revocation remains independent, with the enforcement and retry limits
in [D013](revocation-enforcement.md). Define refresh failure handling without
falling back to a privileged credential or bypassing required access checks.

## Deferred work and acceptance

Do not implement the Kubernetes provider in Cloud Environments yet. Latch-side
development can define an internal credential-provider interface and use an
explicit test provider while this dependency is absent. Do not describe such a
fixture as live Cloud Environments integration.

Before enabling the production path, agree the external contract and test token
replacement, credential/cluster isolation, TLS trust, disabled and unauthorized
credentials, concurrent refresh, restart recovery, issuance outages and expired
credentials. Separately verify grant expiry/revocation, overlapping grants and
audit attribution while cluster credentials rotate. Link implemented claims to
[validation evidence](../validation/README.md).

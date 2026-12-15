# D023: OpenBao credential ownership and workload delivery

Status: **Accepted** on 2026-12-10. This is a production design baseline;
deployment, application integration and failure validation remain outstanding.

## Ownership

OpenBao owns application service credentials and signing keys. Keep infrastructure
bootstrap and disaster-recovery access independently recoverable. Credential
custody does not grant a workload permission to read every secret.

| Credential | Accepted ownership and scope |
| --- | --- |
| SSH CA private keys | OpenBao signs short-lived actor and restricted target-management certificates through separate policies/roles; no private-key delivery. CA scope and rotation remain D002/D005 decisions. |
| Temporary network-device LDAP credentials | Preserve OpenBao LDAP leases and revocation, including custody of the restricted directory-management bind credential. |
| Warpgate administration/API credentials | OpenBao, separately scoped per regional gateway group. Only the assigned Latch integration receives them; runtime permissions and supported least-privilege identities remain D006 follow-ups. |
| OpenStack service credentials | OpenBao, scoped to approved customer/project operations and regional endpoints. |
| Latch and Warpgate application database passwords | OpenBao is authoritative, with separate database roles and per-region credentials. Start with static credentials and controlled rotation, not dynamic database users. Runtime and migration privileges remain separate. |
| LDAP lookup/bind and TACACS+ shared secrets | OpenBao, with distinct identities and scopes; use per-device TACACS+ secrets where supported. |
| Other integration credentials | OpenBao when introduced, for example telemetry export tokens or future ITSM credentials; authorize only the relevant consumer. |

Temporary Windows RDP passwords stay within the grant/account lifecycle and are
delivered only to the required account-management component and gateway. Do not
add OpenBao copies by default. Warpgate may persist the upstream password;
cleanup must consider gateway storage and backups, not just the originating file.

AWS STS credentials come directly from workload federation under
[D021](aws-workload-identity.md). The KMS auto-unseal key, OpenBao recovery shares
and independent disaster-recovery credentials stay outside OpenBao. Do not make
restoring Kubernetes, PostgreSQL or OpenBao depend on retrieving their only
bootstrap/admin credentials from this OpenBao instance. This does not move
application database passwords out of OpenBao. Infrastructure credential custody,
operator access and independent recovery authentication still need definition.
TLS certificate issuance/custody is not selected by this service-credential record;
Windows RDP listener certificates remain the target operator's responsibility.

## Authentication and delivery

Use a dedicated Kubernetes service account per Latch workload running in a
Rackspace-operated Latch hosting cluster. Authenticate using
short-lived projected service-account tokens through OpenBao Kubernetes auth,
with separate auth configuration for each cluster and explicit namespace,
service-account and intended audience restrictions. Issue short-lived scoped
OpenBao tokens; exact lifetimes and renewal settings remain to be defined.
Do not distribute shared administrator/root tokens or static AppRole credentials
as the production workload-authentication baseline.

Use OpenBao Agent to render ordinary service credentials into protected files on
memory-backed pod volumes. Limit mounts and file permissions to the Agent and
intended consumer. Prefer files to environment variables, and do not synchronize
application secrets into Kubernetes Secrets by default. Agent packaging/injection,
application file support and any necessary adapter remain implementation work.
Use authenticated direct API calls for certificate signing and LDAP lease
issuance/revocation; apply the same workload-identity and scoped-policy boundary.

DFW OpenBao needs verified HTTPS access to the private Kubernetes APIs of the
DFW and regional **Latch hosting clusters** for TokenReview. This validates the
hosting-cluster service-account tokens presented by Latch workloads when they
authenticate to OpenBao. **Customer Kubernetes target clusters are excluded:**
OpenBao does not perform TokenReview against their APIs for customer access.
This is an explicit
Control-network exception for authentication, not general regional administration
or regional-to-regional traffic. Restrict reviewer permissions to TokenReview;
choose and test reviewer-token delivery/refresh without introducing a bootstrap
cycle or silently relying on a non-renewed static reviewer token. Public AWS OIDC
metadata under D021 does not replace Kubernetes TokenReview for this baseline.

Customer Kubernetes access follows [D018](kubernetes-cluster-credentials.md):
Warpgate authenticates to the customer API using the upstream cluster credential
and per-grant impersonation; the Latch API/controller creates and removes
per-grant RBAC bindings through that API. The planned Cloud Environments
integration supplies replacement upstream credentials. These paths do not
require customer-cluster authentication to OpenBao, an OpenBao TokenReview
connection to a customer API, or a customer-cluster connection to OpenBao.

## Rotation, failure behavior and operational cost

Begin with static service credentials and tested, documented rotation rollouts.
A rendered file update does not prove the consumer reloaded it. Coordinate the
upstream credential change, OpenBao update and consumer reload/restart with
validation and recovery steps. Where a service supports overlapping credentials,
use that capability to reduce disruption; do not assume universal support or
promise uninterrupted rotation. Agree service-specific rotation intervals and
emergency replacement procedures during implementation.

OpenBao availability is required for fresh retrieval, signing and leases. Gate
startup/readiness on required credential availability; never fall back to shared
or embedded credentials. Existing rendered credentials may remain usable during
an outage, subject to upstream validity. Their presence is not a cached grant or
permission to admit sessions without the required DFW checks and mandatory
recording. Test renewal, expiry, restart and dependency loss per consumer; do not
promise existing-session survival or a guaranteed termination deadline.

This baseline adds Agent lifecycle management, per-hosting-cluster TokenReview access
and coordinated credential rotation. Dynamic PostgreSQL users add lease expiry,
connection-pool and renewal failure modes and are deferred. Avoid adding another
secret-sync operator initially. Audit authentication, secret access, signing,
leases and rotations without logging secret values.

## Implementation and validation follow-up

Inventory exact secret paths, owners, consumers, roles, audiences and lifetimes.
Validate compatibility with pinned Warpgate, OpenBao, OpenStack, LDAP/TACACS+ and
database clients. Test wrong-cluster/namespace/account denial, cross-region secret
isolation, file permissions, startup gating, token/reviewer refresh, Agent failure,
rotation, outage/recovery and independent bootstrap. No production delivery or
rotation capability is established by accepting this record.

Related: [D006](warpgate-least-privilege.md), [D020](openbao-ha-recovery.md),
[D021](aws-workload-identity.md), [Control network](../production/control-network.md).
References: [OpenBao Kubernetes authentication](https://openbao.org/docs/auth/kubernetes/)
and [Agent templates](https://openbao.org/docs/agent-and-proxy/agent/template/).

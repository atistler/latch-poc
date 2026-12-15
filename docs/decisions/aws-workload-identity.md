# D021: AWS workload identity through Kubernetes OIDC

Status: **Accepted** on 2026-12-10. Use Kubernetes OIDC federation to AWS STS
for on-premises Kubernetes workloads requiring AWS access. Publishing only OIDC
discovery metadata and public signing keys is accepted. Implementation and
compatibility/failure testing remain outstanding.

## Identity and permissions

Exchange short-lived projected service-account tokens through
`AssumeRoleWithWebIdentity` for temporary AWS credentials. Restrict each role's
trust to the approved cluster issuer, exact namespace/service-account subject
and intended audience. Use separate workload identities and IAM roles for
OpenBao KMS access, PostgreSQL backups, OpenBao snapshots, regional recording
writers and recording reads. Separate recovery, retention and administrative
permissions from routine workloads. Do not introduce a shared node-wide AWS role
or long-lived IAM access keys as the baseline.

This selects AWS workload authentication, not actor login or OpenBao API
authentication. Preserve backup-prefix and recording-prefix restrictions and
the separate backup/recording bucket boundary. KMS unseal permission must not
include key administration or arbitrary AWS resource access.

## Public metadata exception and networking

Publish only HTTPS OIDC discovery documents and public verification keys at
approved, publicly reachable endpoints. Host this material separately from the
private Kubernetes API. This exception does not expose token issuance, Kubernetes
APIs, Latch APIs, OpenBao, gateway administration, secrets or private signing
keys. Private application ingress and private S3 backup/recording buckets remain
required; choose the metadata hosting service separately.

Maintain issuer/domain ownership, TLS, availability and an authenticated metadata
publication process. Update public keys safely during rotation, preserving
verification of still-valid tokens and removing retired keys at the appropriate
time. Cluster signing keys remain private. Separate cluster issuers and exact
role trust prevent one region's service account from obtaining another region's
role. Exact issuer URLs, audiences, TTLs, endpoints and publisher identity remain
to be defined.

Allow approved workloads controlled outbound verified HTTPS TCP 443 to the
selected AWS STS endpoints, plus only their authorized S3/KMS endpoints. AWS
retrieves the published verification material; no AWS-initiated connection to
the private Kubernetes API is authorized. Define egress and metadata publication
permissions separately.

## Bootstrap, recovery and validation

OpenBao's AWS credential acquisition must work while OpenBao is sealed. It must
not depend on OpenBao issuing its own token or releasing stored AWS credentials.
Unsealing makes encrypted state usable by the running service; it does not
publish secrets or bypass OpenBao authentication/policies. A compromised server
or process may expose decrypted state, so protect the host, signing identity and
KMS role as privileged infrastructure.

Define a recovery authentication path independent of the lost DFW cluster and
OpenBao instance. Possible approaches include a separately trusted recovery
cluster issuer or independently federated operator recovery role; neither is
selected here. Preserve the three-of-five recovery-share requirement in
[D020](openbao-ha-recovery.md); those shares cannot replace the KMS seal key.
Do not assume a new cluster automatically inherits the old issuer's trust.

Validate initial credential acquisition, token rotation and automatic AWS
credential refresh with the pinned OpenBao KMS plugin, CloudNativePG backup
tooling, snapshot job, Warpgate and recording-read backend. General SDK support
does not prove compatibility for a particular binary. Select any required token
projection/injection mechanism. Test STS/metadata outages, signer rotation,
cross-role denial, cold startup and DFW-loss recovery. Existing credentials may
remain usable until expiry; test actual failure behavior without static-key
fallback. Keep accepted backup-lag and mandatory-recording policies unchanged.

## Alternatives and operational cost

IAM Roles Anywhere would require workload certificates, protected private keys,
renewal/revocation and credential-helper integration; it is not selected.
Long-lived IAM keys are not the production baseline. OIDC avoids that additional
certificate lifecycle but still requires public metadata hosting, publication,
signer rotation, role trust and independent recovery planning. Hosting technology remains open.
[D022](aws-production-account.md) selects a dedicated Latch production AWS
account and selects us-west-2 for regional AWS resources and STS endpoints.
Exact IAM policies, metadata hosting and operational ownership remain open.

References: [AWS OIDC federation](https://docs.aws.amazon.com/sdkref/latest/guide/access-assume-role-web.html),
[IAM OIDC provider requirements](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_create_oidc.html),
[Roles Anywhere](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/introduction.html)
and [OpenBao KMS authentication](https://openbao.org/docs/configuration/seal/awskms/).

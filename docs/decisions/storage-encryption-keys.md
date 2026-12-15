# D024: S3 encryption and KMS key separation

Status: **Accepted** on 2026-12-10. Use three separate customer-managed AWS KMS
keys for the purposes below. This is a production design baseline; resources,
policies, application integration and recovery tests remain outstanding.

Here, **customer-managed** is AWS terminology: Rackspace manages these keys in
the dedicated Latch AWS account. It does not mean Rackspace customers use Latch
or administer its keys. See the [shared definitions](../definitions/README.md).

## Accepted key boundaries

| Key purpose | Scope |
| --- | --- |
| OpenBao auto-unseal | Dedicated seal key used only by approved OpenBao members and independently authorized recovery members. No recording or backup storage use. |
| Session recordings | One SSE-KMS key for the shared private recording bucket, across its regional gateway-group prefixes. Separate keys per region or customer are not selected. |
| PostgreSQL/OpenBao/LDAP backups | One SSE-KMS key for the shared private backup bucket, separate from recordings and the seal key. PostgreSQL, OpenBao and LDAP retain distinct prefixes and IAM identities. |

Place the keys and both buckets in the dedicated production AWS account in
**us-west-2** under [D022](aws-production-account.md). Use customer-managed
SSE-KMS encryption for both buckets, with the corresponding key as bucket
default. Enforce the assigned key and encryption mechanism through validated
bucket/IAM/key policies so upload overrides cannot bypass the baseline. Exact
header/default behavior and multipart compatibility must be tested with each
client; do not assume setting a default alone prevents alternate encryption.

[D027](ldap-backup-recovery.md) extends the shared backup bucket and existing key
to LDAP with a dedicated prefix and credentials; no fourth key is selected.
The backup key is shared between PostgreSQL, OpenBao and LDAP; their isolation is
through IAM/bucket object and listing restrictions, not independent cryptographic
keys. Likewise, the recording key does not establish isolation between customer
environments. Preserve regional prefix restrictions and Latch CMS-account-scoped
review/export checks.
KMS decrypt permission alone must not confer S3 object access.

## Access, recovery and lifecycle

Separate key administration from routine key use. Grant workloads only the
operations required for their purpose, restricted to their key and intended
service/context where applicable. Recording readers need recording decryption;
backup recovery identities need backup decryption. Upload permissions must match
the actual client: SSE-KMS multipart uploads can require KMS Decrypt as well as
GenerateDataKey. That does not authorize S3 object downloads. Validate least
privilege rather than assuming every writer can be denied every decrypt call.

For SSE-KMS, S3 performs the KMS operations on the caller's behalf. Do not infer
that every uploader needs a direct network connection to KMS; enumerate actual
SDK/agent endpoint calls separately. OpenBao auto-unseal does require its KMS
service path. Preserve D021 workload federation and D022's accepted AWS-region
outage dependency; there is no unencrypted or cross-region fallback.

Retain required keys and decryption authorization for as long as retained data
needs them. Restoring an OpenBao snapshot from S3 requires both the backup key
for its stored object and the original seal key needed by OpenBao. Recovery
shares replace neither key. Independent recovery access must work without the
original DFW Kubernetes cluster or OpenBao service.

Rotation, disablement, replacement and deletion procedures, administrative
custody and exact key policies remain follow-up work. Do not delete old keys
merely because new writes use a replacement key. Coordinate recording retention
under D009 and the accepted backup retention/recovery objectives under D015/D020/D027.
This record does not select client-side recording encryption, local disk/scratch
encryption technology, S3 Bucket Keys, immutability or a rotation schedule.

## Complexity and validation

Three purpose-specific keys add modest policy/lifecycle overhead and separate
permissions and failures by purpose; they are still in one AWS region and account.
SSE-KMS introduces KMS request costs and availability dependencies. Test default
and explicit encryption, wrong-key/alternate-encryption denial, multipart uploads,
cross-prefix object/listing denial, unauthorized key use, playback/export,
backup restores and OpenBao unseal with independent recovery credentials. Test
key disablement and S3/KMS/STS outages without weakening mandatory recording or
the accepted backup-lag policies. Audit key administration and cryptographic use.
No production encryption or recovery validation is claimed by this decision.

Related: [D020](openbao-ha-recovery.md), [D021](aws-workload-identity.md),
[D022](aws-production-account.md), [D023](openbao-credential-delivery.md).
Reference: [AWS S3 SSE-KMS documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingKMSEncryption.html).

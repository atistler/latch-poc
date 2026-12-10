# Kubernetes grant API/CLI acceptance — 2026-12-09

## Outcome

The shared Latch grant API and CLI now support Kubernetes targets using an
explicit protected-file test credential provider. **25 acceptance checks passed**
against real Warpgate 0.31.1 and the pinned API-only k3s cluster. Cloud
Environments was not changed.

The full offline suite ran **498 tests: 492 passed, 6 skipped**. OpenAPI export
matches the applications; `git diff --check` and gateway shell syntax passed.
The skipped integration/platform checks are not claimed as covered by this run.

## Fixture and procedure

Harness: [kubernetes_grant_poc.py](../../../scripts/kubernetes_grant_poc.py).
It uses [compose.kubernetes-poc.yaml](../../../compose.kubernetes-poc.yaml),
which pins Warpgate 0.31.1 and k3s v1.37.3-k3s1. The final run used the existing
Docker engine in `latch-arm64`, in a separate `/tmp/latch-kubernetes-api-poc`
checkout and Compose project. The primary lab was not redeployed.

```sh
python3 scripts/kubernetes_grant_poc.py
# Repeat with built images:
python3 scripts/kubernetes_grant_poc.py --no-build
.state/latch-api-venv/bin/python -m unittest discover -s tests
.state/latch-api-venv/bin/python scripts/export_openapi.py --check
git diff --check
bash -n containers/warpgate.sh
```

The CLI runs against FastAPI's in-process HTTP test transport with synthetic
Identity actors. The coordinator, provider, SQLite state, cluster controller,
gateway driver, Warpgate API/TLS, Kubernetes API and native Linux `kubectl` are
real. This does not exercise valid Rackspace Identity authentication, the Lima
stdin HTTP transport, external gateway ingress or customer networks.

The fixture creates a fresh namespace and roles, an impersonation-only proxy
service account, and a separate **test-only cluster-admin controller**. It obtains
real TokenRequest responses and records their actual expiration timestamps.
Finally it revokes known grants and removes the fixture namespace and controller
binding. Containers were stopped after acceptance; recording/state volumes were
retained. The harness can share this project with the earlier standalone POC;
do not run both concurrently.

## Verified behavior

| Area | Observed result |
| --- | --- |
| API/CLI | CLI issues a grant and writes a 0600 kubeconfig; native kubectl lists ConfigMaps through Warpgate. CLI output contains the path, not the bearer token. |
| Credential separation | Owner retrieves a gateway token distinct from the cluster proxy token. Another actor receives 404 for credential retrieval. |
| RBAC | Reader lists ConfigMaps, receives 403 for writes and another namespace; operator creates ConfigMaps with HTTP 201. |
| Grant isolation | Same actor receives separate usernames for overlapping grants; revoking one preserves the other's access. |
| Revocation | An established native kubectl watch exits; a cached kubeconfig cannot reconnect; gateway and cluster cleanup complete. |
| Rotation | Replacing the proxy service account invalidates the old token, confirmed by TokenReview. Publishing a replacement through the protected file and reconciling preserves the existing grant/client token. |
| Expiry | A short grant initially works, then denies requests and reconciles to revoked. |
| Restart | A new coordinator over the same database preserves actor-scoped idempotency and the private client token. |
| Recording | Warpgate Kubernetes recordings contain the reader's denied POST and operator's successful mutation, attributed through each grant's gateway username. Rotation also produces a durable event without token values. |
| Cleanup failure | An injected cluster-cleanup outage produces cleanup_pending. A restarted coordinator retries the durable snapshot, reaches revoked, and the old writer token cannot reconnect. |

The unit suite additionally checks provider opt-in, file protections and expiry,
untrusted request fields, role authorization, cross-adapter retry conflicts,
secret-free responses/errors, failed replacement at the last installed token's
deadline, teardown after inventory removal, independent cleanup barriers and
gateway session cleanup across more than one 100-session page.

Local redacted output is `.state/kubernetes-grants-20261209.json`. The fixture's
`grants/results.json` records each check, issuance metadata and recording-entry
count. Protected credential files and recordings remain local artifacts and are
not committed.

## Limits and next dependency

The test provider rereads operator-supplied replacements; it does not mint or
automatically renew them. Cloud Environments remains the planned production
source under [D018](../../decisions/kubernetes-cluster-credentials.md).

Production controller bootstrap, admission restrictions, credential custody,
service authentication, customer routing, external ingress, HA/concurrent API
replicas, recording export/retention and recovery remain outstanding. Kubernetes
exec/attach/port-forward and workload operations beyond ConfigMaps are not
validated by this run; the subsequent [streaming report](2026-12-09-kubernetes-streaming.md)
adds live exec/attach/port-forward acceptance. RoleBindings are namespaced; this increment does not grant
cluster-wide access. Watch termination was observed on explicit revoke; no
bounded termination guarantee is claimed. See [D013](../../decisions/revocation-enforcement.md)
and the [configuration guide](../../guides/kubernetes-access.md).

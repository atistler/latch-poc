# Kubernetes target integration

Implement Kubernetes as a target adapter in the shared grant service. Cloud
Environments remains a future provider; this increment explicitly enables a
protected-file test provider and does not modify Cloud Environments.

1. Define trusted cluster/namespace/role inventory and expiring proxy/controller
   credentials. Validate protected files and reject expired credentials.
2. Add durable per-grant gateway identities, namespace RBAC, owner-only gateway
   tokens, refresh reconciliation, expiry, revocation, and audit correlation.
3. Register the adapter in the API and add private kubeconfig delivery to the CLI.
4. Verify authorization, overlapping grants, dependency failures, restart cleanup,
   credential rotation, API/CLI compatibility, and a real-cluster acceptance run.

Keep controller credentials separate from Warpgate's impersonation-only proxy
credentials. Gateway admission must close before cluster RBAC cleanup. Persist
intent before side effects; retry incomplete cleanup. Never return cluster tokens
to users. Retain durable grant-to-actor-to-gateway-identity correlation after
revocation. Recording remains mandatory. Revocation follows D013's best-effort
reconciliation contract.

Completed 2026-12-09. All four slices are implemented. The full unit suite ran
498 tests (492 passed, six skipped); the isolated real-cluster API/CLI harness
passed 25 checks. See [acceptance evidence](../../validation/reports/2026-12-09-kubernetes-grants.md)
and [operator setup](../../guides/kubernetes-access.md). Cloud Environments and
production controller bootstrap remain deferred.

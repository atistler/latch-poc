# Kubernetes exec, attach and port-forward — 2026-12-09

## Outcome

**71 live acceptance checks passed** through Latch-managed Kubernetes grants,
Warpgate 0.31.1 and a real k3s workload node. Native kubectl exec, attach and
port-forward worked for operator grants and were denied by cluster RBAC for
readonly grants. Both explicit revocation and expiry terminated established
streams, including an existing forwarded TCP connection carrying traffic.

Warpgate persisted attributed audit events for all three operations and terminal
output recordings for exec and attach. **Port-forward payloads are not recorded.**
Independent Kubernetes audit records identify both the upstream proxy service
account and the impersonated per-grant user.

No production access implementation change was needed for these streaming paths.
This increment adds a repeatable worker fixture, streaming acceptance harness,
evidence export and documentation. Cloud Environments remains unchanged; Latch
uses the explicitly enabled protected-file test credential provider.

## Procedure and fixture

Harness: [kubernetes_streaming_poc.py](../../../scripts/kubernetes_streaming_poc.py),
with the existing [grant fixture](../../../scripts/kubernetes_grant_poc.py) and
[Compose project](../../../compose.kubernetes-poc.yaml).

```sh
# Build the fixture and run streaming acceptance on a disposable Linux Docker host:
python3 scripts/kubernetes_grant_poc.py --streaming
# Repeat using the built images:
python3 scripts/kubernetes_streaming_poc.py
# Stop this fixture, retaining evidence and named recording volumes:
docker compose -f compose.kubernetes-poc.yaml --profile streaming down
```

Acceptance ran inside `latch-arm64`, from `/tmp/latch-kubernetes-api-poc`, in the
separate `latch-kubernetes-poc` project. The primary lab was not redeployed. The
streaming profile adds a privileged k3s agent inside that disposable Linux VM.
The pinned worker uses k3s v1.37.3-k3s1, matching the API server and its bundled
native kubectl. The workload image and a tiny sandbox image are imported from
the existing acceptance image, without additional workload registry downloads.

A fresh namespace contains a stdin-echo/HTTP workload, fixed to this worker.
It uses the worker's Docker network namespace (`hostNetwork`), without CNI or
host-published workload ports. This exercises real API-server/kubelet streaming;
it does not validate general pod networking or scheduling. The fixture's
test-only cluster-admin controller and proxy credentials are separate. Namespace,
grant resources and controller binding are removed after acceptance.

Grant HTTP endpoints run through FastAPI TestClient with two synthetic actors.
The coordinator, file provider, SQLite persistence, cluster controller, gateway
driver, Warpgate API, TLS, native kubectl and workload are real. Kubeconfigs use
the same private-file writer as the Latch CLI. This run does not exercise a live
Racker login, Lima's stdin HTTP transport or external/customer gateway ingress.

## Verified behavior

| Area | Observed result |
| --- | --- |
| RBAC | A readonly grant can discover the pod but receives cluster HTTP 403 for exec, attach and port-forward. An operator grant establishes each operation and exchanges marker data. |
| Actor ownership | A different actor receives 404 when reading or revoking an operator grant. |
| Explicit revoke | A separate grant for each operation is revoked through the Latch API. Its native kubectl process exits, active gateway sessions disappear and cached kubeconfig credentials fail to reconnect. |
| Expiry | Separate 15-second grants establish each operation before expiry; streams terminate, gateway sessions disappear, cached credentials fail and Latch reports revoked. |
| Port-forward | Both teardown paths close the local forwarded endpoint and an already established TCP connection receiving response bytes. |
| Grant isolation | Control exec streams owned by the same actor and another actor exchange fresh markers after every teardown. Revoking/expiring one grant preserves both controls. |
| Warpgate audit | Persisted structured stream events contain the grant username/target, namespace and pod. Exec also records the command. Ordinary Kubernetes request recordings contain the readonly HTTP 403 denials. |
| Terminal recording | Exec and attach terminal recordings contain the actual echoed output marker sent before teardown. These are retrieved from Warpgate's recording API and decoded, rather than inferred from a recording ID. |
| Cluster audit | Independent audit events contain the proxy service-account identity, impersonated grant username, correct pod/subresource, GET verb and HTTP 101 upgrade for every successful stream, plus HTTP 403 for all three readonly denials. |

Each reconnect denial starts with a source IP that is not blocked by Warpgate's
login protection. The harness clears only its isolated acceptance container's
deliberately generated failure history between negative probes, preventing an
earlier failed login from masquerading as grant revocation. Gateway login
protection remains enabled.

Measured native kubectl exit times in the final run:

| Operation | After explicit revoke began | After grant expiry deadline |
| --- | ---: | ---: |
| exec | 0.114 s | 0.695 s |
| attach | 0.089 s | 0.883 s |
| port-forward | 0.099 s | 0.736 s |

The revoke measurement includes the API cleanup call. Expiry timings use the
grant's wall-clock deadline, rather than the time the harness started waiting.
These are single-run observations, not service guarantees.

The full offline suite also ran **498 tests: 492 passed, 6 skipped**. OpenAPI
export, harness compilation and `git diff --check` passed. Skipped platform/live
checks are not claimed as covered by this fixture.

## Evidence and recording semantics

Private host evidence is `.state/kubernetes-poc/grants/streaming-results.json`.
It includes all check outcomes, versions, grant-to-actor/username mappings,
gateway session IDs, termination timings, persisted stream audit events,
terminal recording IDs/metadata and matched independent API-server audit events.
Readonly denial evidence includes both gateway recordings and cluster audit.
The laptop copy is `.state/kubernetes-streaming-20261209.json`. These generated
artifacts contain no bearer tokens and remain ignored by Git.

Successful WebSocket upgrades bypass the ordinary HTTP request-recording path.
Their Warpgate events are `KubernetesExecStarted1`, `KubernetesAttachStarted1`
and `KubernetesPortForwardStarted1`; HTTP 101 evidence comes from the independent
cluster audit. Exec/attach additionally produce `Terminal` recordings whose
input/output events contain base64-encoded data. Port-forward has audit metadata
without a TCP payload recording. This matches the pinned upstream
[WebSocket handler](https://github.com/warp-tech/warpgate/blob/v0.31.1/warpgate-protocol-kubernetes/src/server/handlers.rs)
and [recording classification](https://github.com/warp-tech/warpgate/blob/v0.31.1/warpgate-protocol-kubernetes/src/audit.rs).

Gateway recording data remains in the isolated named volume after containers are
stopped. All isolated containers/networks were removed after the final run,
without deleting named volumes; the primary lab containers remained healthy.
Kubernetes audit uses Metadata policy, without request/response bodies.
Kubeconfigs and controller/proxy/admin credentials remain separate private local
files; do not publish the fixture state directory. Recorded Kubernetes output
can contain secrets; the synthetic markers do not establish general redaction.

## Limits

The later [interactive TTY report](2026-12-09-kubernetes-tty.md) adds exec/attach
terminal allocation, resize recording and lifecycle coverage. The limits below
describe this original non-TTY run.

This validates WebSocket streams without a TTY against one gateway, one API
coordinator and one worker. Legacy SPDY, TTY allocation/resize, interactive replay
UI, multiple forwarded ports, production CNI/customer networking, HA, outages,
audit export/retention and production controller bootstrap remain unvalidated.
See the [grant acceptance report](2026-12-09-kubernetes-grants.md) for the separate
token replacement, persistence and cleanup-retry coverage.

Observed termination timings are measurements of this fixture, not a hard
revocation SLA. Teardown depends on reachable enforcement systems and
reconciliation. Closing an exec/attach stream does not roll back completed
Kubernetes actions or guarantee every remote process has exited. See
[D013](../../decisions/revocation-enforcement.md) and the
[access guide](../../guides/kubernetes-access.md).

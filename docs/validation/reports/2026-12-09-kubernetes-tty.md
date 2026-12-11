# Kubernetes interactive TTY exec and attach — 2026-12-09

## Outcome

**92 live acceptance checks passed** through Latch-managed grants, Warpgate
0.31.1, native kubectl and a real k3s workload node. Interactive exec and attach
allocated remote terminals, propagated terminal sizes and supported Ctrl-C
without losing the shell. Persisted recordings contained terminal input/output,
the interrupt byte and ordered resize events. Expiry and explicit revocation
closed established TTY sessions and denied cached credentials while independent
grants stayed responsive.

No production API, CLI or gateway implementation change was needed. This adds
a repeatable TTY acceptance harness, evidence and a worker identity persistence
fix in the isolated Compose fixture. Cloud Environments remains unchanged;
the protected-file test credential provider supplies upstream credentials.

## Interactive exec

Native `kubectl exec -it streaming -- /bin/sh -i` received real PTY descriptors.
The remote process reported both stdin and stdout as terminals. `stty size`
confirmed dimensions **31x97 → 43x113 → 24x80** after local PTY resize and
SIGWINCH delivery to kubectl. A foreground 30-second sleep was interrupted with
Ctrl-C; a fresh output marker proved the interactive shell remained usable.
Separate grants repeated these checks before explicit revoke and 20-second expiry.

## Interactive attach

Native `kubectl attach -it streaming` connected to the pod's existing shell,
configured with `stdin: true` and `tty: true`. Both lifecycle cases passed the
same terminal detection, dimension and Ctrl-C checks. After each disconnected
attach session, an independent grant verified the pod retained its UID, zero
restarts and ready status. Closing access did not terminate the attached workload.

Attach recordings contained an additional initial 32x98 resize before the local
31x97 size. The harness retains this event and requires the requested three sizes
as the final ordered sequence. Initial probe assertions had incorrectly required
exactly three events; inspection of raw recording data established the extra
event without a missing resize or incorrect remote terminal size.

## Audit recording and RBAC

For each operation and lifecycle case, the harness fetched raw recording data
from Warpgate after the native client exited. `Terminal` recordings contained:

- Input events with commands, `stty size` and the Ctrl-C byte.
- Output events proving remote TTY allocation, all three dimensions and markers
  before and after interruption.
- Ordered `rows`/`cols` resize events; raw snapshot events are also retained.

Structured `KubernetesExecStarted1` and `KubernetesAttachStarted1` audit events
identify the per-grant username/target, namespace, pod and `tty: true`. Independent
API-server audit events identify the authenticating proxy service account and
impersonated grant username, correct subresource, HTTP 101 and `tty=true` query.
Successful upgrades use this structured stream audit rather than an HTTP 101
entry in ordinary Kubernetes request recordings.

Readonly grants were denied both TTY operations by cluster RBAC. HTTP 403
evidence persisted in gateway request recordings and independent cluster audit.
A different actor could neither read nor revoke another actor's grant.

## Expiry and revocation

Each stream was established and responsive before teardown. Explicit revoke
used the Latch grant HTTP endpoint; expiry used separate 20-second grants.
Both paths caused native kubectl to exit with an error, removed active gateway
sessions, reconciled the grant to revoked and denied reuse of its kubeconfig.
Each reconnect test began with an unblocked source IP so login protection could
not masquerade as successful credential revocation. Only the isolated client's
deliberately generated login-failure history was cleared between negative probes.

Control TTY exec sessions belonging to the same actor and a different actor
exchanged fresh remote markers after every teardown. Their grants survived.

| Operation | Exit after explicit revoke began | Exit after expiry deadline |
| --- | ---: | ---: |
| exec | 0.150 s | 1.436 s |
| attach | 0.144 s | 1.367 s |

Explicit timings include the API cleanup call; expiry timings use the grant's
wall-clock deadline. These observations from one local run are not a latency SLA.

## Procedure and evidence

On a disposable Linux Docker host, after building the API/CLI fixture:

```sh
python3 scripts/kubernetes_tty_poc.py
# Build images and run the same checks:
python3 scripts/kubernetes_grant_poc.py --tty
# Stop this project while retaining named recording volumes:
docker compose -f compose.kubernetes-poc.yaml --profile streaming down
```

The [TTY harness](../../../scripts/kubernetes_tty_poc.py) reuses the
[grant fixture](../../../scripts/kubernetes_grant_poc.py), shared worker/audit
helpers and [isolated Compose project](../../../compose.kubernetes-poc.yaml).
The final acceptance used Warpgate v0.31.1 and server/client v1.37.3+k3s1 in
`latch-arm64`, under `/tmp/latch-kubernetes-api-poc`. The worker is privileged
inside this disposable Linux VM. The pod uses host networking and fixed node
placement without CNI; no worker listener is published to the laptop.

Grant endpoints use FastAPI TestClient and synthetic Identity actors. The
coordinator, protected-file provider, SQLite state, controller, Warpgate API,
TLS, kubeconfig writer, native kubectl and remote shell are real. The controller
is deliberately test-only cluster-admin. This does not validate corporate
Identity or the external API/CLI ingress path.

Private evidence is `.state/kubernetes-poc/grants/tty-results.json` on the Docker
host, with laptop copy `.state/kubernetes-tty-20261209.json`. It retains all
92 outcomes, versions, grant/actor mappings, gateway session/recording IDs,
raw terminal events, stream audit, matched cluster audit and timings. It contains
synthetic command data and no bearer credentials. Credential files are separate.
Terminal recordings can contain sensitive commands and output; this fixture
does not establish general secret redaction.

After validation, the isolated containers and networks were removed while all
four named data/identity volumes were retained, including gateway recordings.
The primary lab's health-checked services remained healthy.

The worker originally failed to re-register after an earlier container removal
because `/etc/rancher/node/password` was ephemeral. The Compose fixture now
persists that identity separately from worker data. Its stale disposable node
registration was removed once; worker container replacement then succeeded
without deleting registration again, followed by the passing 92-check run.
The [lab guide](../../lab/kubernetes-target-poc.md#interactive-tty-grant-acceptance)
documents migration for older retained fixtures.

## Regression checks

The full offline suite ran **498 tests: 492 passed, six skipped**. OpenAPI export,
compilation of all three grant/streaming/TTY harnesses and `git diff --check`
passed. Skipped platform/live tests are not covered by this fixture.
The existing **71-check non-TTY exec/attach/port-forward acceptance** also passed
again after the shared worker and audit-helper changes.

## Limits

This validates WebSocket TTY streams against one gateway, coordinator and worker.
Recording data and resize events were verified directly; browser replay and
terminal emulation fidelity were not tested in this run. The later
[browser acceptance](2026-12-10-kubernetes-replay.md) validates replay of these
four recordings, resize/seek restoration and per-grant session attribution.
Legacy SPDY, production customer
networking/CNI, HA, outage behavior, recording export/retention and a restricted
production controller bootstrap remain outside this run. See the earlier
[grant](2026-12-09-kubernetes-grants.md) and
[non-TTY streaming](2026-12-09-kubernetes-streaming.md) reports for their coverage.

Revocation depends on reachable enforcement systems and reconciliation. Closing
a stream does not roll back completed Kubernetes actions or guarantee all
detached remote processes have exited. The attached pod remaining healthy here
is expected. See [D013](../../decisions/revocation-enforcement.md).

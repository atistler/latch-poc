# Kubernetes target POC

This isolated fixture exercises a real Kubernetes API through Warpgate 0.31.1:
native `kubectl`, per-user RBAC, request recordings, API-server audit attribution,
explicit revocation and assignment expiry. See the
[validation report](../validation/reports/2026-12-08-warpgate-kubernetes-poc.md)
for measured results.

It uses an API-only k3s server without workload nodes. No privileged container
or host Kubernetes API port is needed for that default fixture. This is a standalone acceptance harness;
use the separate [API/CLI acceptance harness](../guides/kubernetes-access.md)
to validate Latch-managed Kubernetes grants with the test credential provider.

## Streaming grant acceptance

On the disposable Linux Docker host, first build the API/CLI fixture, then run:

```sh
python3 scripts/kubernetes_grant_poc.py
python3 scripts/kubernetes_streaming_poc.py
# Equivalent, with image rebuilds:
python3 scripts/kubernetes_grant_poc.py --streaming
```

The streaming profile adds a privileged k3s worker inside the disposable VM.
It imports the existing acceptance image into containerd and uses a small local
Python sandbox image, avoiding additional workload registry pulls. The pod is
bound to that worker and uses its Docker network namespace, without CNI. This
tests the kubelet streaming path; it does not test general pod networking or
scheduling. Worker address `172.30.240.10` and pod port `18080` are reserved for
this fixture. Nothing is published from the worker to the laptop.

Native kubectl uses Latch-issued grant credentials and the CLI's kubeconfig
writer. Readonly grants must receive cluster RBAC denials for exec, attach and
port-forward. Separate operator grants establish each stream before explicit
revocation or a 15-second expiry. Port-forward includes an established TCP
connection carrying response bytes. Control exec streams for the same and a
different actor must survive every teardown; cached credentials must fail with
an initially unblocked source IP. The harness clears only its own source's
deliberately generated login-failure history between negative probes.

Evidence in `.state/kubernetes-poc/grants/streaming-results.json` correlates
grants with persisted Warpgate stream audit events, terminal output markers for
exec/attach, and independent API-server audit records containing the proxy
service account and impersonated grant username. Successful WebSocket upgrades
use structured audit events rather than HTTP 101 entries in Kubernetes request
recordings. Port-forward payloads are not recorded by Warpgate. Recordings and
credential files remain private local artifacts. The workload namespace and
grants are removed after each run; stop the isolated services when finished:

```sh
docker compose -f compose.kubernetes-poc.yaml --profile streaming down
```

This retains named volumes, including recordings. Never run multiple acceptance
harnesses concurrently against this project's state.
See the [71-check streaming report](../validation/reports/2026-12-09-kubernetes-streaming.md)
for measured results and coverage limits.

## Interactive TTY grant acceptance

After building the API/CLI fixture, run on the same disposable Linux Docker host:

```sh
python3 scripts/kubernetes_tty_poc.py
# Equivalent, with image rebuilds:
python3 scripts/kubernetes_grant_poc.py --tty
# Optional local PTY driver check, without Docker:
python3 scripts/kubernetes_tty_poc.py --self-test
```

This reuses the privileged streaming worker, with an interactive shell as the
pod's existing process (`stdin: true`, `tty: true`). Native `kubectl exec -it`
and `attach -it` receive real PTY descriptors. Each operation checks remote
`isatty`, dimensions 31x97 → 43x113 → 24x80, Ctrl-C interruption and shell recovery,
then explicit revoke or a 20-second expiry. Other grants must stay responsive,
cached credentials must fail, and the attached pod must remain ready without a
restart. Readonly grants must be denied by cluster RBAC.

Private `grants/tty-results.json` under the fixture state retains decoded-event
structure from Warpgate terminal recordings, including input/output and ordered
resize events, attributed stream audit and independent cluster audit with
`tty=true`. Attach may record an extra initial resize before the requested sizes.
The harness checks stored recording data; it does not exercise browser replay.
See the [TTY report](../validation/reports/2026-12-09-kubernetes-tty.md) and the
separate browser acceptance below.

Worker data and `/etc/rancher/node` identity are separate named volumes, so
container replacement preserves the registered node password. An older retained
fixture created before the identity volume may reject the worker password. For
that disposable fixture only, recreate the worker with the current Compose file,
then remove its stale server-side registration so it can register again:

```sh
docker compose -f compose.kubernetes-poc.yaml --profile streaming up -d --force-recreate worker
docker compose -f compose.kubernetes-poc.yaml exec -T cluster kubectl delete node streaming-worker --ignore-not-found
```

Stop the project with the streaming-profile `down` command above when finished;
omit `-v` to retain recordings and worker identity.

## Browser replay acceptance

After a successful TTY run, retain its evidence and gateway data volume. The
replay harness needs an installed Google Chrome, OpenSSL, read access to the
fixture's private admin password/certificate files and the optional Playwright
package. It does not require a running Kubernetes cluster or worker:

```sh
docker compose -f compose.kubernetes-poc.yaml up -d gateway
python3 -m venv .state/browser-replay-venv
.state/browser-replay-venv/bin/python -m pip install playwright==1.65.3
.state/browser-replay-venv/bin/python scripts/kubernetes_replay_poc.py \
  --evidence .state/kubernetes-poc/grants/tty-results.json
docker compose -f compose.kubernetes-poc.yaml --profile streaming down
```

For a browser on a different machine, forward the fixture's loopback admin
listener over SSH and set `--url` to that loopback HTTPS origin. Copy the
token-free TTY evidence locally. With a Lima fixture, `--lima VM_NAME --state
/absolute/fixture/state` reads only its certificate and admin password via
`limactl shell`; no credential export is needed. Stop the forward afterward.
The harness creates a fresh browser context and pins that fixture's exact
certificate public key. It saves private JSON and screenshots under
`.state/kubernetes-replay/` by default; `--output` overrides this location.

The [browser report](../validation/reports/2026-12-10-kubernetes-replay.md)
records playback, terminal dimensions, seek restoration and session attribution
for exec/attach recordings after revoke/expiry. The UI opens recordings paused
at time zero. Warpgate shows per-grant usernames; correlate them with Latch's
grant evidence to identify the actor.

## Run

Prerequisites: Docker Compose, Python 3.10 or later, and a host `kubectl` compatible
with Kubernetes 1.37. Run from the repository root:

```sh
python3 scripts/kubernetes_poc.py
# Reuse the image on subsequent runs:
python3 scripts/kubernetes_poc.py --no-build
# Select a compatible client without changing your installed kubectl:
python3 scripts/kubernetes_poc.py --no-build --kubectl /path/to/kubectl
# Remove this fixture's containers, networks and named volumes:
python3 scripts/kubernetes_poc.py --down
```

The first command builds the pinned Warpgate image and pulls a digest-pinned
`rancher/k3s:v1.37.3-k3s1` image. Each run creates unique users, grants, targets,
namespaces and RBAC objects. Its `finally` block closes sessions and deletes those
objects; a cleanup error fails the run. Containers remain available for inspection
until `--down`. Do not run the harness concurrently against the same state directory.
The harness enforces Kubernetes' one-minor-version client/server compatibility
range and records the client version. Obtain a suitable binary using the
[official kubectl installation instructions](https://kubernetes.io/docs/tasks/tools/)
and verify its published checksum. The recorded acceptance used kubectl 1.37.3.

The separate Compose project is `latch-kubernetes-poc`. It reserves:

| Resource | Value |
| --- | --- |
| Browser/admin HTTPS, behind the existing nginx filter | `https://localhost:9240` |
| Native Kubernetes proxy | `https://localhost:9241/<target-name>` |
| Internal cluster network | `172.30.240.0/24` |
| Cluster API, reachable by the gateway | `https://cluster:6443` |
| Private local state | `.state/kubernetes-poc/` |

Both published listeners bind laptop loopback. The cluster attaches only to the
internal Docker network. Choose another subnet/ports in the Compose file and
harness constants if they conflict with local networking. The fixture copies the
cluster CA into the gateway trust store and pins the gateway certificate in each
client kubeconfig; TLS verification is enabled on both hops.

## Identity and authorization

Warpgate's Kubernetes target has `impersonation: WarpgateUsername` in the admin
API. The gateway authenticates upstream with a one-hour service-account token,
then supplies the authenticated Warpgate username as the Kubernetes user.
The service account can impersonate only the three exact fixture usernames.
It receives no direct ConfigMap access, group impersonation or RBAC write access.

| Actor | Kubernetes entitlement | Gateway entitlement |
| --- | --- | --- |
| Alice | Namespace ConfigMap reader: get/list/watch | Expiring user-role assignment |
| Bob | Namespace ConfigMap writer | Independent expiring assignment |
| Carol | Namespace ConfigMap reader | Ten-second assignment to test expiry |

Each actor has a separate Warpgate API token valid for one hour. Grant expiry is
therefore tested while the credential remains valid. Kubernetes RoleBindings use
the exact Warpgate username, and a grant-specific Warpgate role gates admission
to the target. The private evidence maps grant UUID, username, role, namespace and
expiry. The harness uses synthetic local identities; corporate Identity/SSO
integration is outside this fixture.

Checks include denied writes by Alice, denied access to a second namespace,
spoofed impersonation/remote-user headers, and the proxy account's lack of direct
data permission. A real `kubectl` watch must receive a newly created marker
before its termination test begins.

## Revocation

The harness distinguishes three operations:

1. Closing a session terminates its open watch. A still-authorized user can
   reconnect with the same credential.
2. Removing a user's target role denies cached credentials and, in 0.31.1,
   automatically closes the existing watch. Bob retains access when Alice loses it.
3. Expiring Carol's user-role assignment denies new requests and automatically
   closes the established watch through Warpgate's expiry sweep.

The explicit revoke path removes the gateway assignment first, sweeps remaining
sessions and then deletes the cluster RoleBinding. A production coordinator still
needs durable intent and retries across these separate systems. Warpgate's
five-second expiry sweep is relevant to the termination budget; measurements in
one local run are not an availability or latency guarantee. Overlapping grants
for the same user/target are not covered by this fixture.

## Evidence and recording limits

`.state/kubernetes-poc/results.json` contains the pass/fail result, per-check
outcomes, cleanup errors, versions, grant mappings, measured termination latency,
gateway session/recording IDs and a run-specific export of Kubernetes audit
metadata. It contains no bearer tokens. Warpgate recording checks fetch raw
records and prove a reader's denied POST and the writer's successful request/body,
with attribution through the session username. They also check that the fixture's
gateway and upstream bearer credentials do not appear in those recordings.

The Kubernetes audit policy records **Metadata**, including the upstream service
account and `impersonatedUser`. It provides an independent attribution trail,
without request/response bodies. The full local API audit log is under
`.state/kubernetes-poc/audit/`. Gateway recordings live in its named data volume;
`--down` deletes that volume, so recording IDs alone are not a durable export.

State directories are private and ignored by Git. Kubeconfigs, admin credentials
and Warpgate configuration contain secrets; do not publish them. Kubeconfigs
become unusable when fixture users are deleted at the end of a run. `--down`
retains local files for inspection; keep them private or remove them when finished.

The default API-only fixture validates ConfigMap HTTP operations and watches.
The streaming profile above adds exec, attach and port-forward acceptance, and
the TTY harness adds interactive exec/attach and resize recording checks. The
separate browser harness validates retained TTY replay and attribution.
Workload scheduling, production recording retention
and a multi-gateway deployment remain outside these fixtures. Kubernetes request bodies and
responses can contain secrets; absence of bearer credentials in these synthetic
records does not establish general secret redaction. Upstream recording limits
also apply to large and streaming bodies. See
[Warpgate's Kubernetes documentation](https://warpgate.null.page/targets/kubernetes/)
and the [0.31.1 implementation](https://github.com/warp-tech/warpgate/tree/v0.31.1/warpgate-protocol-kubernetes).

Latch now implements trusted cluster/CA inventory, actor-to-grant mapping,
approved namespace/role policy, durable reconciliation and upstream replacement
through a test credential provider. Production integration still needs restricted
credential issuance, a reviewed controller bootstrap policy, audit export and
customer-network acceptance. The streaming fixture validates grant isolation
and active revocation for its tested operations and topology.

[D018](../decisions/kubernetes-cluster-credentials.md) selects Cloud Environments
as the future source of Warpgate's upstream cluster credentials, with Latch
retrieving and refreshing them. Kubernetes support in Cloud Environments is
explicitly deferred. This fixture's local token issuance is not that integration
and does not require customer clusters to reach OpenBao.

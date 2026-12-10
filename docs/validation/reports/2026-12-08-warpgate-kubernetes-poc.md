# Warpgate 0.31.1 and Kubernetes target acceptance — 2026-12-08

Warpgate's image pin was upgraded from 0.30.2 to 0.31.1, with published SHA-256
digests for amd64 and arm64. The amd64 image was built and exercised on the local
Docker engine. The arm64 binary digest was checked against the release metadata;
an arm64 gateway runtime was not exercised in this run.

The isolated [Kubernetes POC](../../lab/kubernetes-target-poc.md) passed **26
checks**, with no cleanup errors. This establishes feasibility for native
Kubernetes API access with per-user RBAC, recorded requests and grant revocation.
It does not make Kubernetes a supported Latch API/CLI target type.

## Kubernetes run

Command, from the repository root:

```sh
python3 scripts/kubernetes_poc.py --no-build --kubectl .state/kubernetes-poc/kubectl
```

The matching macOS arm64 kubectl was downloaded from Kubernetes' official release
endpoint and its SHA-256 verified before execution. Earlier exploratory runs used
the laptop's older client; the final harness enforces supported version skew.

| Evidence | Result |
| --- | --- |
| Run | `197f89d4ec`, completed `2026-12-08T06:44:54Z` |
| Gateway / cluster / client | Warpgate 0.31.1 / k3s `v1.37.3+k3s1` / kubectl 1.37.3 |
| Native client | `kubectl get configmap` and real watch event delivery passed |
| Per-user RBAC | Reader list allowed; reader create denied; writer create allowed |
| Namespace isolation | Both users denied access to the second namespace |
| Spoof protection | Combined impersonation and remote-user headers did not elevate the reader |
| Upstream credential | Service account had no direct ConfigMap access; impersonation restricted to three exact users |
| Session close alone | Ended the watch; same authorized credential could reconnect |
| Explicit role removal | Denied cached credential and automatically ended the open watch in **0.028 seconds** |
| Assignment expiry | Denied cached credential and automatically ended the watch **4.212 seconds after the deadline** |
| Independent user | Writer retained access through reader revocation and expiry cleanup |
| Gateway recordings | Reader's denied POST and writer's successful request/body were recorded under their respective sessions |
| Credential check | Fixture gateway/upstream bearer values absent from fetched raw Kubernetes recordings |
| Cluster audit | 84 attributed metadata events exported; upstream service account and impersonated actor both present |
| Cleanup | Temporary users, target, roles and namespaces removed; no cleanup errors |

Each watch received a new ConfigMap marker before its termination test. The
harness waited for the native client to exit before issuing a cleanup session
close, so automatic termination is measured separately from manual termination.
A final sweep closed one remaining Carol session after the watched client had
already exited. These local measurements are observations, not latency guarantees.
Warpgate 0.31.1's expiry sweep runs every five seconds.

Private local evidence is `.state/kubernetes-poc/results.json`; kubeconfigs and
credentials in the same directory must remain private. Representative recording
IDs retained in the fixture's gateway data volume:

| Actor | Recording | Entries |
| --- | --- | --- |
| Alice, first session | `1fc07e07-23eb-409c-a2a3-784e494ce92f` | 9 |
| Alice, reconnected session | `0d5d4b4f-72d9-43f3-a5ec-bd330892b745` | 3 |
| Bob | `0854f331-9965-454e-bb8c-e1f62d2ee7d9` | 7 |
| Carol | `8c88b70e-0224-4664-9818-9ae2d09e70f6` | 62 |

The fixture services remain running on loopback ports 9240/9241 for inspection;
no cluster API host port is published. `python3 scripts/kubernetes_poc.py --down`
removes the fixture and its named volumes, including gateway recordings, while
retaining the local evidence files. After final cleanup, only the four standard
Kubernetes namespaces remained.

## Upgrade compatibility

A disposable fixture initialized a real Warpgate 0.30.2 SQLite database, then
started the 0.31.1 binary against the same configuration and data directory.
Eight assertions passed: running version, user identity, expiring assignment,
target plus role binding, default impersonation mode, TLS certificate, actor
password authentication and authentication with the original API token.
No existing lab database was modified by this check.

An existing Kubernetes target migrated with impersonation **Off**. Upgrading
the binary alone therefore does not enable per-user Kubernetes RBAC; explicitly
configure `WarpgateUsername` and restricted upstream impersonation permissions.

## Existing gateway and offline regression

The following commands passed with the upgraded image:

```sh
docker build -t latch-warpgate-os-test:latest -f containers/Dockerfile.warpgate .
docker build -t latch-gateway-management-test:0.31.1 -f tests/Dockerfile.gateway-management .
docker run --rm --name latch-warpgate-upgrade-regression latch-gateway-management-test:0.31.1
.state/latch-api-venv/bin/python -m unittest discover -s tests
```

The disposable integration fixture passed seven tests covering real
OpenBao/OpenSSH certificate policy, management/actor separation, forced helpers,
standard-account policy, overlapping grants, independent revocation, recordings,
registry durability, native RDP listener configuration and the nginx browser
desktop filter. It did not run a Windows guest. The unit suite ran **474 tests:
468 passed and six skipped**. The initial attempt in the minimal CLI virtualenv
lacked API dependencies; the complete run used the existing API virtualenv above.

Python compilation, shell syntax, Compose configuration and `git diff --check`
also passed.

## Remaining scope

The cluster has no workload nodes. `exec`, `attach`, port-forward, pod scheduling,
interactive session replay, same-user overlapping grants, corporate Identity,
multi-gateway propagation, durable coordinator recovery and production audit
retention/export are not validated here. Recording bodies can contain sensitive
data and are subject to upstream buffering/streaming limits. Synthetic bearer
checks do not establish universal secret redaction.

Sources: [Warpgate 0.31.1 release](https://github.com/warp-tech/warpgate/releases/tag/v0.31.1),
[Kubernetes target documentation](https://warpgate.null.page/targets/kubernetes/),
[pinned Kubernetes implementation](https://github.com/warp-tech/warpgate/tree/v0.31.1/warpgate-protocol-kubernetes),
[pinned expiry sweep](https://github.com/warp-tech/warpgate/blob/v0.31.1/warpgate-core/src/services.rs).

# Validation

See the [definitions](../definitions/README.md) for shared access terminology.
Use [current validation status](status.md) to distinguish recorded evidence from
checks that still need to run. Commands below are procedures, not pass claims.
Run them from the repository root.

## Run offline checks

Use Python 3.11 or later for the API checks: the vendor-data client uses
`asyncio.timeout`, which is not available in Python 3.10. The installed `latch`
access client and `latch-lab` environment tool support Python 3.10 or later.
From the repository root, create a test environment
and install the pinned API dependencies:

```sh
python3 -m venv .state/latch-api-venv
.state/latch-api-venv/bin/python -m pip install -r latch_api/requirements.txt
.state/latch-api-venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
.state/latch-api-venv/bin/python scripts/export_openapi.py --check

for script in guest/*.sh containers/*.sh containers/openstack/entrypoint.sh tests/certificates-integration.sh; do
  bash -n "$script" || exit 1
done
```

Offline tests check rendering, policy, API contracts, command construction and
recovery logic. API tests skip when their Python dependencies are absent;
recovery checks require `jq`. Inspect skips before treating a run as coverage.
`bash -n` checks shell syntax without running a script. The loop checks every
file; passing multiple filenames to one `bash -n` call checks only the first.

## Lab-dependent live checks

The deployed OpenStack, gateway, directory, TACACS+ and network-device checks are
in [local lab validation](../lab/validation.md). Those procedures can change
access state or interrupt services; they require the configured local lab.

## Certificate integration harness

Run the real OpenBao/OpenSSH certificate policy checks independently on a Docker
engine. This harness enables the otherwise skipped certificate integration test;
it does not require the local Lima lab.

```sh
env -u DOCKER_DEFAULT_PLATFORM docker build -f tests/Dockerfile.certificates -t latch-certificate-test .
env -u DOCKER_DEFAULT_PLATFORM docker run --rm latch-certificate-test
```

## Gateway management integration harness

Run a real Warpgate/OpenBao/OpenSSH management path without the Lima lab:

```sh
docker build -f containers/Dockerfile.warpgate -t latch-warpgate-os-test .
docker build -f tests/Dockerfile.gateway-management -t latch-gateway-management-test .
docker run --rm latch-gateway-management-test
```

This fixture checks bootstrap/actor signing separation, repeated restricted helper
calls, overlapping grants, actor sessions and final account deletion. It also
checks the native RDP listener and browser desktop rejection. It does not run a
Windows guest, Neutron or live Identity. The independent HTTP-filter tests can
run inside a disposable Linux environment with nginx/OpenSSL; they exercise
normalized aliases, methods and WebSocket handling against a real TLS upstream.

## Kubernetes target harness

For the shared Latch grant API/CLI and protected-file test provider, run:

```sh
python3 scripts/kubernetes_grant_poc.py
```

This validates private kubeconfigs, per-grant RBAC, overlapping grants, active
watch revocation, real proxy-token replacement, expiry, restart recovery and
recording attribution. It shares the isolated project below and uses synthetic
Identity actors plus a test-only privileged controller. See the
[API/CLI grant report](reports/2026-12-09-kubernetes-grants.md).

To add a disposable workload node and validate native exec, attach and
port-forward, including active expiry/revocation and persisted audit evidence:

```sh
python3 scripts/kubernetes_grant_poc.py --streaming
# Reuse the built images:
python3 scripts/kubernetes_streaming_poc.py
python3 scripts/kubernetes_tty_poc.py
docker compose -f compose.kubernetes-poc.yaml --profile streaming down
```

Run on the disposable Linux Docker host: this profile requires a privileged k3s
worker. The [streaming report](reports/2026-12-09-kubernetes-streaming.md) records
results and recording limits. The [fixture guide](../lab/kubernetes-target-poc.md#streaming-grant-acceptance)
describes networking, evidence and cleanup. Do not run these harnesses concurrently.

For retained TTY recordings, the separate
[browser replay procedure](../lab/kubernetes-target-poc.md#browser-replay-acceptance)
uses Playwright and installed Chrome to check playback, resize, seeking and
session attribution. It needs the original `grants/tty-results.json` and gateway
recording volume, with only the gateway running.

The isolated [Kubernetes target POC](../lab/kubernetes-target-poc.md) exercises
Warpgate 0.31.1 against a real API-only k3s cluster:

```sh
python3 scripts/kubernetes_poc.py
# Optional matching client path:
python3 scripts/kubernetes_poc.py --no-build --kubectl /path/to/kubectl
python3 scripts/kubernetes_poc.py --down
```

It checks per-user namespace RBAC, native kubectl/watch traffic, request recordings,
cluster audit attribution, explicit revoke and expiring assignments. It creates
and removes synthetic identities and RBAC objects; this is separate from Latch's
production grant API. See the [2026-12-08 report](reports/2026-12-08-warpgate-kubernetes-poc.md)
for results and limits.

## Windows first boot and acceptance

The [vendor-data guide](../guides/vendor-data.md) documents the Windows launch-time
user-data renderer and stock ConfigDriveService/elevated UserDataPlugin.
CA-only SSH requires public CA trust; no fixed target password is preseeded.
Bootstrap must succeed with RDP disabled and must leave RDP settings unchanged.
An RDP grant request must report disabled or misconfigured RDP to the actor;
SSH access must remain usable. A successful RDP session requires an operator-configured
service, NLA/TLS, certificate binding and firewall policy. API and
CLI payloads contain public configuration only; no PFX delivery is supported.
Windows uses config-drive user_data, including
Nova-backed Ironic nodes without HTTP metadata; stock Windows does not consume
the API's vendor_data2.json envelope.
Verify a fresh bootstrap marker and `-ValidateOnly`, not just user-data DONE. Offline tests execute the PowerShell
wrapper against mocked Windows boundaries when `pwsh` is installed; they do not
configure Windows services. Follow the [Windows Server acceptance runbook](../lab/windows-access.md)
for a real target, native client, unsigned/wrong-principal SSH and TLS denial,
temporary SSH actor-account creation/overlap/final-lease deletion, overlapping
temporary RDP accounts, target logoff/deletion on revoke/expiry,
cleanup retry/restart, API-outage sweep and direct-path denial. Prove optional
Nova/Neutron-managed Windows paths with trusted network inventory separately;
explicitly preconfigured reachability does not test that adapter path.

## Recorded evidence

- [Windows RDP desktop and shared accounts — 2026-12-10](reports/2026-12-10-windows-rdp-accounts.md): real Identity, usable native desktop, matching SSH/RDP SID, expiry and final cleanup; recording playback and the full lifecycle matrix remain unverified.

- [Kubernetes TTY browser replay](reports/2026-12-10-kubernetes-replay.md): 61 browser checks across four retained exec/attach recordings; playback, resize/seek restoration and per-grant session attribution.
- [Kubernetes interactive TTY exec and attach](reports/2026-12-09-kubernetes-tty.md): remote terminal allocation/resize, Ctrl-C, persisted terminal input/output and dimensions, active expiry/revocation and grant isolation.
- [Windows SSH deployment — 2026-12-09](reports/2026-12-09-windows-ssh.md): real Identity, Windows Server first boot, pinned CA-only SSH, temporary standard actor, recording and completed cleanup; later desktop evidence is in the RDP report above, while full lifecycle acceptance remains pending.
- [Kubernetes exec, attach and port-forward](reports/2026-12-09-kubernetes-streaming.md): 71 live streaming checks, RBAC, audit/terminal recording and active expiry/revocation; port-forward payload recording is unsupported.
- [Kubernetes API/CLI grants](reports/2026-12-09-kubernetes-grants.md): real-cluster acceptance through the test credential provider; Cloud Environments remains deferred.

- [Warpgate 0.31.1 and Kubernetes target POC — 2026-12-08](reports/2026-12-08-warpgate-kubernetes-poc.md): 26 live Kubernetes checks, database migration, seven gateway integration tests and the 474-test unit suite; Latch Kubernetes grant integration remains future work.
- [Project checkpoint — 2026-12-07](reports/2026-12-07-project-checkpoint.md): full offline suite and documentation checks passed; production durability decisions are documented requirements, and live acceptance limits remain explicit.
- [CLI separation and live acceptance — 2026-12-05](reports/2026-12-05-cli-and-live-acceptance.md): both installed commands and offline checks passed; fresh Linux config-drive boot verified; Identity and Windows acceptance remain incomplete.
- [Documentation audit — 2026-12-04](reports/2026-12-04-documentation-audit.md): repository-wide documentation checks, confirmed corrections and remaining limits; not live acceptance.
- [Documentation and architecture review](reports/2026-11-16-documentation-review.md): corrected instructions, clarified behavior and remaining architectural limits; not a live acceptance report.
- [Current validation status](status.md): latest known coverage and outstanding checks.
- [Network-device acceptance checklist](../lab/network-device-checklist.md): required evidence for full acceptance.
- [October–November baseline](reports/2026-10-30-to-2026-11-04-baseline.md): server, certificate and vendor-data test history.
- [Network-device history](reports/network-device-history.md): earlier topology and policy results.
- [Archived Warpgate validation](../archive/warpgate-validation.md): migration-era evidence.

Historical results apply to the versions and topology tested. Reports under ignored
`.state/` and temporary logs are local artifacts and are not distributed with the repository.

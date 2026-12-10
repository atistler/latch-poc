# Kubernetes target access

Latch's shared grant API and CLI support Kubernetes targets through Warpgate
0.31.1. The current credential provider is an explicitly enabled test fixture.
Cloud Environments integration remains deferred under
[D018](../decisions/kubernetes-cluster-credentials.md).

## Request access

Use the configured Lima deployment and internal Racker authentication, as for
other target grants. The target must advertise Kubernetes transport:

```sh
latch grant --target customer-k8s --transport kubernetes --access-role readonly --ttl 300
latch kubeconfig --grant GRANT_UUID
kubectl --kubeconfig /absolute/path/printed/by/latch.json get pods
latch grant-status --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

`kubeconfig` prints only the path to an owner-only JSON kubeconfig under
`.state/lima/kubeconfigs/`. `connect --grant GRANT_UUID` also prepares this file.
The file contains a short-lived **Warpgate** bearer token, never a cluster
service-account token. Do not share it or commit it. `grant-status` and `revoke`
remove the local kubeconfig when they observe an inactive grant; other copies
must be deleted separately. Kubernetes command/TTY arguments are unsupported by
`connect`; invoke `kubectl` with the file instead.

Grant TTL is 1–300 seconds. Connecting, retrieving credentials and rotating the
upstream token do not renew the grant. The HTTP flow uses the existing
`POST /v1/grants`, owner-scoped status/revocation and
`GET /v1/grants/{grant_id}/credentials` endpoints. Issuance accepts
`transport: kubernetes` and an approved `access_role`; omit `public_key`.
Actor-scoped idempotency keys are supported. Credential responses are noncacheable.

## Trusted inventory

Add a target to the shared server API's inventory and the CLI's
`.state/lima/vm/inventory.json`. Merge authorization into the existing permissions
map; preserve other targets and gateway settings:

```json
{
  "targets": {
    "customer-k8s": {
      "target_type": "kubernetes",
      "transport": "kubernetes",
      "cluster_id": "customer-cluster",
      "cluster_url": "https://cluster-api.example.net:6443",
      "namespace": "customer-workloads",
      "proxy_namespace": "latch-access",
      "proxy_service_account": "proxy",
      "certificate_authority_data": "BASE64_ENCODED_CLUSTER_CA_PEM",
      "access_roles": {
        "readonly": {"kind": "ClusterRole", "name": "view"},
        "operator": {"kind": "Role", "name": "approved-operator"}
      }
    }
  },
  "permissions": {
    "role:Racker": {"customer-k8s": ["readonly"]},
    "APPROVED_ACTOR_ID": {"customer-k8s": ["readonly", "operator"]}
  }
}
```

The namespaces, service account and referenced roles must already exist. Role
names are policy labels: `readonly`, `operator` and `admin` have exactly the
permissions of their configured Role/ClusterRole. Bindings are always namespaced,
including when referencing a ClusterRole. Cluster-wide entitlement is not
implemented. An actor-specific permissions entry replaces the Racker fallback.
Clients cannot choose a namespace, roleRef, cluster URL or credential reference.

Each grant gets a separate `latch-kubernetes-<grant UUID without hyphens>` gateway
username. Latch binds that username to the approved role and permits the proxy
service account to impersonate exactly that username. The proxy service account
must have no independent workload, RBAC-management or broad impersonation rights.
Overlapping grants remain independent, including grants owned by the same actor.

Exec, attach and port-forward require an approved role with the corresponding
`pods/exec`, `pods/attach` and `pods/portforward` subresources, plus pod discovery
permissions. The streaming fixture allows `get` and `create` on those subresources;
the validated WebSocket requests use `get`. A readonly role should omit these
permissions. The label `operator` does not add them automatically. With an
approved grant's kubeconfig, use native commands such as:

```sh
kubectl --kubeconfig /path/to/grant.json -n customer-workloads exec -i POD -- COMMAND
kubectl --kubeconfig /path/to/grant.json -n customer-workloads attach -i POD
kubectl --kubeconfig /path/to/grant.json -n customer-workloads exec -it POD -- /bin/sh
kubectl --kubeconfig /path/to/grant.json -n customer-workloads attach -it POD
kubectl --kubeconfig /path/to/grant.json -n customer-workloads port-forward pod/POD 8080:80
```

Interactive attach requires the container to have stdin and a TTY configured.
Attach connects to the container's existing process; exec starts a new process.

## Test credential provider

The server API reads `/run/server-api/kubernetes.json`. The container entry point
copies it from `/kubernetes-fixture/config.json` if mounted:

```json
{
  "test_credentials_enabled": true,
  "provider": {
    "kind": "test-file",
    "path": "/kubernetes-fixture/credentials.json"
  },
  "gateway": {
    "server": "https://gateway.example.net:9204",
    "certificate_authority_data": "BASE64_ENCODED_GATEWAY_CA_PEM"
  }
}
```

The provider file has this shape. Replace placeholders with real TokenRequest
responses, including their actual expiration timestamps:

```json
{
  "clusters": {
    "customer-cluster": {
      "proxy": {"token": "PROXY_TOKEN", "expires_at": "2030-01-01T00:00:00Z"},
      "controller": {"token": "CONTROLLER_TOKEN", "expires_at": "2030-01-01T00:00:00Z"}
    }
  }
}
```

The file must be regular, owned by the API process (container UID 10001), and
mode 0600 or stricter. Final-path symlinks, expired tokens and oversized files are
rejected. Keep the containing directory private and mount the **directory** so
atomic replacements remain visible. Publish rotations by writing a separate
0600 file, setting its owner, and renaming it over `credentials.json`. Do not put
tokens in command arguments. This provider rereads the file; it does not mint or
renew tokens itself. The operator or acceptance harness supplies replacements.

Proxy and controller credentials are separate. The controller creates and
deletes per-grant ClusterRoles, ClusterRoleBindings and namespaced RoleBindings.
Kubernetes escalation/binding checks also apply to those operations. The live
fixture deliberately uses a **test-only cluster-admin controller**. A production
bootstrap policy, including restrictions on role binding and impersonation-role
creation, still needs design and validation; do not deploy that fixture identity
to a customer cluster.

Reconciliation checks active grants every two seconds and updates their Warpgate
targets when the provider publishes a changed proxy token. It uses the previously
installed token only until its recorded expiration if retrieval/update fails;
then it removes access and retries incomplete cleanup. Controller credentials
are retrieved for every control request. Keep both identities renewed early
enough to allow cleanup. Grant admission and client-token expiry are independent
of the upstream credential lifetime.

## Gateway and connectivity

The optional [Compose overlay](../../compose.kubernetes-targets.yaml) mounts
`.state/vm/kubernetes/` for the API, enables Warpgate's Kubernetes listener on
8443, and publishes loopback port 9204. Apply it explicitly with the base Compose
file when recreating the gateway and server API. The automatic lab lifecycle
does not apply this overlay or synchronize its fixture directory. For Lima,
place the files inside the VM deployment directory and explicitly configure a
Lima port forward for 9204 (or use another approved route); existing VM forwards
do not include it. The advertised gateway URL must be reachable by the client
and covered by the gateway TLS certificate.

Install the customer cluster CA PEM in the overlay's `ca/` directory with a
`.crt` suffix and restart the gateway so its system trust store loads it. The
inventory CA verifies controller requests; Warpgate verifies upstream HTTPS
against its system trust store. Use an empty CA-data string only for certificates
already trusted by the relevant system. TLS verification is always enabled.

The API/controller and Warpgate must reach the Kubernetes API over approved
routes. This adapter does not provision customer network paths. No customer
cluster connection to OpenBao is required.

When a management floating IP differs from the API's certificate FQDN,
[D019](../decisions/kubernetes-upstream-addressing.md) leaves two options open:
gateway-scoped DNS overrides, or adding a separate per-target connection IP to
Warpgate while retaining the FQDN for TLS verification and SNI. The reviewed
Warpgate v0.31.1/v0.32.0 Kubernetes target options do not expose that separate
setting. Neither option is implemented by this guide. Keep certificate and
hostname verification enabled; a client kubeconfig setting does not configure
Warpgate's upstream TLS. Controller and credential-issuer connectivity require
separate planning.

## Revocation, persistence and recording

Revocation removes gateway admission, closes active gateway sessions, then
removes cluster entitlement and impersonation resources. Independent cleanup
barriers are attempted even if another fails. Failures remain `cleanup_pending`
and are retried on startup and reconciliation using durable target snapshots.
The implementation uses one API process per SQLite database set. Preserve
`/data/kubernetes.sqlite` and its private `.credentials` directory across restarts.

The database retains actor, grant, gateway username, namespace/role snapshots and
credential-retrieval/rotation/cleanup events. Client tokens live only in protected
files, not audit rows. Warpgate recording must be enabled before issuance; its
Kubernetes recordings retain request/status details correlated through the
per-grant username. Successful WebSocket exec/attach/port-forward operations
produce structured Warpgate audit events. Exec and attach additionally produce
terminal recordings containing stream input/output and terminal resize events. Port-forward payloads are
not recorded. Successful WebSocket upgrades do not appear as HTTP 101 entries
in the ordinary Kubernetes request recordings. Recordings can contain sensitive Kubernetes data; apply
[recording policy](../decisions/recording-secret-exposure.md).

Revocation follows [D013](../decisions/revocation-enforcement.md): cleanup is
best effort during outages, and Kubernetes RBAC propagation is not instantaneous.
No hard bound on stream termination or administrator-created persistence is
claimed. The isolated [streaming acceptance](../validation/reports/2026-12-09-kubernetes-streaming.md)
validated active exec/attach/port-forward termination and existing forwarded TCP
connection closure on both expiry and explicit revoke. It also verified cached
credential denial and survival of other grants. The subsequent
[interactive TTY acceptance](../validation/reports/2026-12-09-kubernetes-tty.md)
verified exec/attach terminal allocation, resize, Ctrl-C recovery, recorded input/output
and dimensions, and active expiry/revocation. The subsequent
[browser replay acceptance](../validation/reports/2026-12-10-kubernetes-replay.md)
verified all four retained TTY recordings, normal playback and seeking across
resize events, and session attribution through per-grant usernames. Friendly
actor attribution requires correlation with Latch's grant record. Legacy SPDY
and HA remain unvalidated. Closing a stream does not undo completed Kubernetes actions
or establish that every remote process has stopped.

Run `python3 scripts/kubernetes_grant_poc.py` on a Docker host to exercise the real
API/CLI workflow against the isolated cluster and gateway. It uses synthetic
Identity actors, not live Rackspace Identity. See the
[acceptance report](../validation/reports/2026-12-09-kubernetes-grants.md).
Add `--streaming` to build and run the privileged worker fixture, or run
`python3 scripts/kubernetes_streaming_poc.py` to reuse its built images. See the
[fixture instructions](../lab/kubernetes-target-poc.md#streaming-grant-acceptance).
Use `--tty` instead for interactive exec/attach, or reuse built images with
`python3 scripts/kubernetes_tty_poc.py`.

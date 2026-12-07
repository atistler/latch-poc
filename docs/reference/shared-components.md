# Shared Python components

The `latch_common/` package contains dependency-free code used by the laptop CLI, guest tools,
and Latch API containers. It imports only the Python standard library so that
host commands and guest provisioning do not require API dependencies.

| Component | Behavior callers need to know |
| --- | --- |
| `warpgate.Api(address, state, control_plane_host=None)` | Logs in to Warpgate immediately using `state/warpgate/admin-password`. Trusts the exported TLS certificate at `state/warpgate/tls.certificate.pem`. Constructing the client therefore needs files and a reachable gateway. |
| `warpgate.Api.request(method, path, data=None)` | Sends JSON to the admin API by default. Uses a 30-second timeout for each request. On an admin `401`, logs in again and retries once. Other HTTP errors raise `RuntimeError` without the response body, which may contain secrets. This is authentication renewal, not an automatic retry of every failed operation. |
| `account_helper.AccountHelper` | Root-only bounded JSON account leases, durable actor/name/UID ownership, certificate key-ID admission and final account cleanup. Runs on demand; no persistent daemon. |
| `cloud_init.cloud_config(ca)` | Returns a Python dictionary of guest policy. It does not write files, validate the CA key or modify a running guest. The API validates the public key before calling it; provisioning or cloud-init must apply the returned configuration. |
| `windows.validate_windows_profiles` / `windows.render_windows` | Validates trusted image-to-profile configuration and renders the Windows bootstrap payload shared by the vendor-data API and the config-drive user-data renderer. Rendering does not provision a guest. |

The Warpgate client trusts the specific exported self-signed TLS certificate;
it disables hostname comparison because the lab reaches the same gateway through
different hostnames. This differs from the SSH host-key pins used for the gateway
and targets. `control_plane_host` sets the HTTP `Host` header that Warpgate uses
to select its admin context; it does not change where the TCP connection goes.

The cloud-init policy disables password login, root login and ordinary
`authorized_keys` access, and installs SSH user-CA trust. It also configures time
synchronization because certificate validity depends on guest time. This is
bootstrap configuration, not a guest agent or a continuous policy reconciler.

Import these modules directly with `from latch_common...`. Deployment images and
guest sync must include this package alongside `latch_api` or `guest`; the laptop
CLI adds the repository root to Python's module search path at its entry point.

## Access-service composition

The API's shared access modules live in `latch_api/`; they are separate from the
dependency-free bootstrap package above. `target_access.py` registers the three
target adapters. `authentication.py`, `account_strategies.py` and
`network_access.py` compose target authentication, local/LDAP account management
and direct/Neutron DNAT reachability. `management_ssh.py` provides pinned,
certificate-authenticated SSH for the restricted Linux and Windows account
helpers. `gateway.py` shares gateway control operations without coupling an OS
adapter to the network-device implementation. See the
[architecture](../architecture/README.md#target-adapters-and-independent-strategies)
for their boundaries and current implementation limits.

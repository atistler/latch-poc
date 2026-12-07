# Latch API reference

Latch runs three separate HTTP applications. There is no single listener that
serves every route. The generated [OpenAPI contract](../../openapi.yaml) combines
their routes; each operation's `servers` field identifies its application.

| Application | Calls and credentials | Persistent state |
| --- | --- | --- |
| Vendor data | Nova calls this service during provisioning. It reads the **public** SSH CA key without a signing token for Linux; trusted image-ID profiles select Windows configuration. | None. Renders Linux cloud-config or marked Windows PowerShell. |
| OS targets (`server-api`) | The CLI calls this service for Linux SSH and Windows local-account SSH/native RDP. Both OSes use CA-only SSH and restricted management helpers. OpenStack targets use a project-scoped credential for Nova/Neutron paths; both OS types also permit explicit direct preconfigured reachability. Warpgate holds signing integration and upstream credentials. | Separate Linux and Windows SQLite databases in the OS API volume. |
| Network-device targets (`device-api`) | The CLI calls this service. It uses an OpenBao LDAP-secrets token and Warpgate admin credentials. | Network-device target grants in a separate SQLite database. |

All listeners belong on trusted management networks. The applications also serve
their own schema and ReDoc documentation:

Each application exposes `/docs`, `/openapi.json` and `/openapi.yaml` on its
own listener. See [lab API endpoints and documentation access](../lab/api.md)
for local addresses and tunnels. Use the
[grant CLI commands](commands.md#linux-target-grants) for routine access.

Documentation and schemas do not need an API token. Device and server grant operations
require `X-Auth-Token` and enforce actor ownership and trusted
inventory policy. Linux and network-device requests select an authorized access role; Windows requests select an allowed transport. No token,
LDAP password or private SSH key appears in the
schema. ReDoc loads its JavaScript and fonts from external CDNs, so the browser
needs internet access to render the page; downloaded schemas work offline.

## Actor authentication

Install the internal `tok` utility and configure its Racker credentials before
using the access commands. The CLI obtains a token with
`tok --internal --no-clipboard --no-prompt racker` and sends it in `X-Auth-Token`.
The [lab client](../lab/api.md#cli-token-delivery) passes it through the trusted
Lima control channel as request data, not as a command-line argument. The CLI
does not persist the token in Latch state or print it.
The CLI requires `tok`; an old lab bearer token is not a fallback.

On every protected request, both access APIs validate the supplied token using
`GET https://identity-internal.api.rackspacecloud.com/v2.0/tokens/{tokenId}`,
with that same token in `X-Auth-Token`. Validation requires an unexpired token
and an exact `Racker` role in `access.user.roles`. This follows Rackspace's
[v2 token validation protocol](https://docs.rackspace.com/reference/authentication-tokens).
The APIs need HTTPS access to this internal endpoint, including the required
corporate network or VPN connectivity. Validation has a five-second network
timeout, does not follow redirects and does not cache successful results. An
Identity outage therefore blocks new protected API requests, including requests
to inspect or revoke a grant. The background expiry worker does not need a user
token and continues to attempt cleanup.

The validated `access.user.id` is stored as the grant's `actor_id`. Client
request bodies cannot choose that identity. `Racker` admits the actor to the
APIs; trusted inventory and its `role:Racker` policy determine which target IDs
and Linux/network-device access roles or Windows transports can be requested. An entry for a specific
Identity user ID replaces the role default; the API does not merge the two
policies. For Linux and Windows SSH, the validated `access.user.name` supplies the first normalized
OS username; ownership and the durable mapping follow the immutable actor ID,
not a caller-supplied name. Protected names, collisions and unmanaged accounts
are rejected. Actors can inspect and revoke only their own grants. Another actor's
grant returns `404`, just like an unknown grant ID.
Existing grants owned by the old `lab-operator` identity are not reassigned to a
Racker user; their normal expiry and cleanup worker remain responsible for them.

| Status | Authentication result |
| --- | --- |
| `401` | Missing, invalid or expired token. |
| `403` | Valid identity without the exact `Racker` role, or a request outside inventory policy. |
| `503` | Identity service unavailable or its validation response cannot be trusted. |

Liveness, vendor-data delivery and documentation remain separate public
contracts on their existing private management listeners. They do not require
a user token. Internal Identity validates admission to Latch; target SSH still
uses the separate gateway key and temporary target credentials.

The documented Identity protocol includes the token in the request URL. The API
suppresses its HTTP access logs and sanitizes authentication errors. Any added
proxy or tracing system must also redact this URL and `X-Auth-Token`; do not log
either value.

## Operations

| Application | Method and path | Behavior |
|---|---|---|
| All three | `GET /health/live` | Confirm that the process responds. Does not check Identity, Warpgate, OpenStack, LDAP or target SSH. |
| Vendor data | `GET /health/ready` | Check that OpenBao returns a valid public SSH CA key. The access APIs do not have this route. |
| Vendor data | `POST /v1/vendor-data` | Accept Nova instance context; return a JSON **string** containing Linux cloud-config or marked Windows PowerShell, rather than a JSON object. |
| Network-device targets (`device-api`) | `POST /v1/grants` | Check device/role policy, lease LDAP credentials and create an expiring Warpgate grant. |
| Network-device targets (`device-api`) | `GET /v1/grants/{grant_id}` | Read an owned grant; if it has expired, attempt cleanup before responding. |
| Network-device targets (`device-api`) | `DELETE /v1/grants/{grant_id}` | Remove gateway access, close sessions and revoke the LDAP lease. |
| OS targets (`server-api`) | `POST /v1/grants` | Linux: authorize standard/admin, prepare the selected network path and an actor-account lease, then certificate-backed gateway admission. Windows: authorize SSH/RDP, prepare configured OpenStack paths if present, lease a standard actor SSH account or create a temporary RDP account, then configure gateway admission. |
| OS targets (`server-api`) | `GET /v1/grants/{grant_id}` | Read an owned grant; if it has expired, attempt cleanup before responding. |
| OS targets (`server-api`) | `DELETE /v1/grants/{grant_id}` | Close the grant's gateway admission and sessions. Linux releases its account lease and shared network resources when safe; Windows releases its SSH account lease or logs off/deletes the RDP grant account; shared resources remain until safe to release. |
| OS targets (`server-api`) | `GET /v1/grants/{grant_id}/credentials` | Return grant-specific gateway credentials only to the owner of an active RDP grant, with `Cache-Control: no-store`. Never returns the Windows target password. |

## Vendor-data request example

Set `VENDOR_DATA_URL` to the vendor-data service base URL reachable from the
requesting host; see [lab endpoint access](../lab/api.md) for a local example.

With the service reachable at `VENDOR_DATA_URL`, this command sends synthetic Nova
context and displays the cloud-config text. It does not create or change a VM:

```bash
curl --fail-with-body --silent --show-error \
  "$VENDOR_DATA_URL/v1/vendor-data" \
  --header 'Content-Type: application/json' \
  --data '{"instance-id":"11111111-1111-4111-8111-111111111111","project-id":"22222222-2222-4222-8222-222222222222"}' \
  | jq -r .
```

Nova uses the hyphenated names `instance-id` and `project-id`, not `server_id`.
Both are required UUIDs. Optional context includes `image-id`, `hostname`,
`metadata` and `user-data`. Only an operator-controlled image-ID mapping selects
Windows policy; unmapped images receive the Linux profile. Tenant metadata and
user data cannot override it. The API still publishes a Windows vendor-data payload, but stock Cloudbase-Init
does not consume that envelope. Windows launches use the same shared renderer via
`scripts/windows/render-user-data.py`, then supply its self-contained output with
Nova `--use-config-drive --user-data .state/windows-user-data.ps1`. Stock
`ConfigDriveService` and elevated `UserDataPlugin` execute it without HTTP metadata,
including for Nova-backed Ironic nodes. The CLI can optionally deliver trusted
RDP TLS certificate/private material in protected user data; no account password
or SSH CA private key is embedded. See
[vendor-data integration](../guides/vendor-data.md#windows-guest-contract).
These IDs are context, not proof that the caller owns an instance, which
is why the unauthenticated vendor-data listener must remain on trusted management
networks. Nova adds the `cloud-init` target name when it stores the response.

## Request fields and responses

All target grants accept an integer `ttl_seconds` from 1 to 300, defaulting to 300.
TTL means the grant's lifetime in seconds. The clock starts **before** provisioning,
so setup time reduces the time available to connect. A device grant can also end
earlier if OpenBao returns a shorter LDAP lease. There is no renewal endpoint.

| Request field | `linux` grant | `windows` grant | `network_device` grant |
| --- | --- | --- | --- |
| `target_id` | Required target ID from trusted OS inventory. | Required target ID from trusted OS inventory. | Required target ID, such as `freertr`. |
| `transport` | Required: `ssh`. | Required: advertised `ssh` or `rdp`. | Required: `ssh`. |
| `access_role` | Required: `standard` (shell without sudo) or `admin` (full sudo), subject to policy. | Omit; Linux/device roles are rejected. | Required: `readonly`, `operator` or `admin`, subject to target policy. |
| `public_key` | Required client OpenSSH public key for gateway authentication. | Required for SSH; omit for RDP. | Required client OpenSSH public key for gateway authentication. |
| `ttl_seconds` | Optional integer, 1–300. | Same. | Same. |

Both APIs expose the same `/v1/grants` contract on their separate internal
management listeners. Trusted inventory determines the target type and adapter;
clients select the target and transport, not an adapter or account type. Both APIs
reject unknown request fields. Send a public key, never a private key.
For routine requests, use these commands from the laptop:

```bash
latch grant --target TARGET_ID --transport ssh --access-role standard --ttl 300
latch grant --target freertr --transport ssh --access-role readonly --ttl 300
```

The corresponding request bodies are:

```json
{"target_id":"web-01","transport":"ssh","access_role":"standard","public_key":"ssh-ed25519 REPLACE_WITH_PUBLIC_KEY","ttl_seconds":300}
```

```json
{"target_id":"freertr","transport":"ssh","access_role":"readonly","public_key":"ssh-ed25519 REPLACE_WITH_PUBLIC_KEY","ttl_seconds":300}
```

For native RDP, omit both SSH key and access role:

```json
{"target_id":"win-server-acceptance","transport":"rdp","ttl_seconds":300}
```

A successful creation returns HTTP `201` with `grant_id`, `target_id`,
`target_type`, `transport`, expiry and state. Target types are `linux`, `windows`
and `network_device`. SSH responses include `gateway_ssh_username` in Warpgate's
`user:target` format. RDP uses `gateway_username`, `gateway_host` and
`gateway_port`; ordinary grant responses never contain a password.

The OS response includes gateway connection details and, for SSH, its trusted
public host key. The network-device response uses the CLI's configured gateway.
Linux Warpgate connections use short-lived actor-account certificates; clients
receive no target private key or direct target credential. The normalized actor
name determines the initial login, with durable ownership by actor ID. Same-role
overlapping grants share an account on the same physical target; a different
role is rejected until prior leases finish cleanup. Final cleanup removes the
login and managed sudo policy, stops its processes and retains its files and
name/UID reservation. Direct native root/admin/ubuntu and interactive management
`latch` logins are denied. Existing targets require explicit bootstrap cutover.

Linux inventory selects `direct` reachability or its default `neutron_dnat`
OpenStack path. Direct targets can be physical servers or VMs without Nova
coordinates. An explicit stable `server_id` preserves lease identity when their
endpoint moves; otherwise the host/port determines identity. Windows inventory
supplies a pinned SSH endpoint, required for management even with RDP-only actor
policy, and an optional RDP endpoint with verified TLS/NLA. The same SSH endpoint
serves restricted `latch` management; there is no separate `management` object.
RDP certificate validation matches the actual endpoint host, with a typed IP SAN
for a floating-IP endpoint. There is no `tls_server_name` override.
Windows infers `neutron_dnat` from trusted `network` coordinates, otherwise
`direct`; explicit strategy configuration must agree. Both OS adapters share
Nova/Neutron validation and owned forwarding/security-rule coordination for
OpenStack paths. Direct networking requires preconfigured reachability and
performs no firewall mutation. See [inventory configuration](configuration.md).
SSH uses short-lived CA certificates. Each RDP grant creates a separate temporary
local `lat_<16 UUIDhex>` account/password through the restricted management
helper. Windows requests omit Linux privilege roles; these RDP names are derived
from grant UUIDs rather than actor names.
Domain controllers, Active Directory integration and browser RDP are excluded.

For an active owned RDP grant, `GET /v1/grants/{grant_id}/credentials` returns
`grant_id`, `transport`, `expires_at`, `gateway_username` and `password` with
`Cache-Control: no-store`. This is a grant-specific gateway password, separate
from the Windows local-account password. Protect the response and do not log it.
An owned SSH grant returns `422`; an inactive RDP grant returns `409` after any
expiry cleanup; an unknown or other actor's grant returns `404`. The CLI writes
a password-free `.rdp` file plus a separate owner-only credentials file for a
native client. Both client-to-gateway and gateway-to-target RDP require TLS trust;
the target connection also requires NLA. See [Windows access](../guides/windows-access.md).

Invalid fields, TTLs, role/transport combinations or public keys return `422`.
Account conflicts, incomplete legacy cutover and idempotency conflicts return `409`. Dependency failures during grant
creation return `503` after the API attempts to undo partial changes. A successful
creation means the gateway configuration exists; it does not prove that the target
is reachable or that SSH/RDP login will succeed. A real session tests those steps.

## Retries, expiry and cleanup

The shared OS target API accepts an optional `Idempotency-Key` header: 1–128 characters from
`A–Z`, `a–z`, `0–9`, `.`, `_`, `:` and `-`. Reuse the **same key and payload** when
retrying an uncertain Linux or Windows POST. The key belongs to the authenticated actor.
A changed payload returns `409`; a matching retry returns the existing grant's
current state, including `revoked`. It does not extend expiry or create a new grant.
The API checks current inventory permissions again on each retry. Keys share one
actor namespace across Linux and Windows: reusing a Linux key for a Windows
request, or vice versa, returns `409`.

The network device target adapter rejects `Idempotency-Key` with `422`. Repeating its POST creates
another grant. Neither API offers a grant-list endpoint. If a timeout hides the
creation result, the caller may not have a grant ID to inspect or revoke; the
stored grant still expires and the worker attempts cleanup. The CLI creates an
OS target retry key per invocation, so rerunning the CLI command is a new request,
not a retry of the earlier invocation.

Both APIs record `creating → active → revoking → revoked` in SQLite. A failed
cleanup becomes `cleanup_pending`. The expiry worker runs at startup and checks
again every two seconds; it retries unfinished creations and cleanup. Dependency
latency and outages can delay completion, so two seconds is not a guaranteed
revocation deadline. `GET` may also start cleanup for an expired grant; it is not
always a read-only operation. Repeated `DELETE` requests are safe.

`cleanup_pending` means the API has **not** confirmed complete revocation. A
certificate expiry, LDAP lease expiry or deleted forwarding rule alone does not
close established SSH sessions. Linux cleanup confirms gateway removal and
session closure, releases its actor-account lease, then removes the last shared
network rule. Windows cleanup closes gateway admission and sessions, then logs
off the temporary RDP account's Windows sessions and deletes the account. The
final SSH lease removes its actor login. A minute target SYSTEM sweep removes
expired managed SSH/RDP accounts as an outage backstop; unavailable targets can still
delay confirmation. Device cleanup
attempts both gateway removal and LDAP lease revocation, even if one fails.

Run one application process per grant database. Coordination uses locks inside
that process; the POC does not support multiple API replicas sharing a database.
Keep each grant volume across restarts so the worker can find unfinished work.
See [access workflows](../guides/access-workflows.md) for the complete flow and
[troubleshooting](../lab/troubleshooting.md) for cleanup failures.

## Naming migration

The original resource-specific routes and the intermediate account-centric
`/v1/accounts/{account_type}/grants` routes are removed, with no HTTP aliases.
Use `/v1/grants` and `/v1/grants/{grant_id}` on the appropriate internal listener.
Requests use `target_id` and `transport`, plus `access_role` for Linux and
network devices; omit it for Windows.
Responses use `target_id`, `target_type` and `transport`.
Grant persistence uses `actor_id` and `target_id`; migration preserves ownership,
expiry, idempotency keys, gateway namespaces and resource cleanup snapshots.
Target selection does not change external OpenStack server fields, SSH
principals, LDAP attributes or Warpgate user/role/target objects. See the
[naming conventions](../design/naming-conventions.md) and
[inventory migration notes](configuration.md#target-inventory-migration).

## Regenerate the contract

Generate from application factories, without starting services or reading
deployment secrets:

```bash
.state/latch-api-venv/bin/python scripts/export_openapi.py
.state/latch-api-venv/bin/python scripts/export_openapi.py --check
```

The exporter writes readable YAML without an additional runtime dependency.
The drift check runs in the API documentation tests. Add new applications to
`application_schemas()` when their implemented routes become part of Latch.

The runtime documentation uses FastAPI's [ReDoc URL configuration](https://fastapi.tiangolo.com/tutorial/metadata/).

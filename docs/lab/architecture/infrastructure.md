# Local lab infrastructure and access flows

[Documentation index](../../README.md) · [Diagram sources](README.md) · [Command reference](../../reference/commands.md)

Latch gives an actor temporary access through a Warpgate SSH/native RDP gateway.
An actor requests a **grant** binding a target, transport, policy and expiry.
A target is an OS on a physical server or VM, or a network device; its account
is the underlying login username. A grant may admit multiple sessions while
valid. Current authentication accepts Racker Identity tokens. Latch implements
three target access paths. Linux and Windows share CA-only SSH, independently
pinned host keys, restricted management and gateway cleanup. For OpenStack
targets, both coordinate Nova/Neutron rules and forwarding; Windows opts in with
trusted `network` inventory. Their account lifecycles and transports differ:

| Path | What Latch configures | How the target authenticates the connection |
| --- | --- | --- |
| Linux OS | Warpgate admission, restricted OpenStack network path and a temporary actor-account lease with standard/admin privileges | OpenBao signs the gateway key for the managed actor account; the target checks the live lease and signed grant identity |
| Windows OS | CA-only SSH, optional restricted OpenStack network paths and a temporary Identity-named local account shared by its SSH/RDP leases | The gateway uses CA certificates for SSH; restricted management creates/removes RDP accounts; RDP requires target TLS trust and NLA |
| Network device | Warpgate admission and a temporary directory account | The device asks TACACS+ to authenticate the account and authorize commands using LDAP role membership |

The Linux adapter supports the lab's **OpenStack VM** path and explicit direct
reachability to physical servers or VMs without Nova coordinates. Linux supports `standard` (shell without sudo) and
`admin` (full sudo); strict [readonly/operator restrictions](../../design/server-roles.md)
remain deferred. Windows endpoints are operator configured and require a reachable
Windows Server; real Windows Server acceptance is pending.
Network-device `readonly`, `operator` and `admin` roles are implemented. These
access paths are Latch features. See [validation status](../../validation/status.md)
for the difference between implemented behavior and completed live tests.

## System boundaries and dependencies

The **control plane** handles grants and service configuration. The **data plane**
carries the actor's SSH or native RDP session. Latch APIs coordinate access;
session traffic passes through Warpgate, which terminates the client connection
and opens a separate connection to the target.

| Boundary | Runs here | Responsibility and trust |
| --- | --- | --- |
| Actor laptop | Installed `latch` CLI, `tok`, OpenSSH/local keys and a native RDP client | Obtain an Identity token and request a grant. SSH private keys remain local; owner-only grant gateway credentials support native RDP. |
| Latch services | Separate vendor-data, Linux/Windows OS target and network-device adapter containers | Render provisioning configuration or manage grants. The services share a codebase, but have separate listeners, credentials and state. |
| Access gateway | Warpgate and nginx HTTP filter in the gateway container | Check admission, SSH host keys and RDP TLS trust; use upstream credentials and record managed sessions. Browser-desktop routes are denied. The gateway can see decrypted session traffic. |
| Credential services | Core OpenBao; separate LDAP OpenBao and OpenLDAP | Core OpenBao holds the SSH CA private key. LDAP OpenBao creates leased device accounts. Device passwords pass to Warpgate, not to the user. |
| OpenStack | Keystone, Nova, Neutron and supporting services in the Linux host VM | Validate project resources, build tenant VMs and apply floating-IP forwarding and security-group rules. |
| Managed targets | Linux OpenSSH/helper, Windows OpenSSH/RDP and freeRouter SSH | Enforce target login and privileges. Linux runs a restricted root-owned helper on demand; there is no persistent Latch target daemon. |
| External Identity | Internal Rackspace Identity over HTTPS | Validate every protected API request and require the exact `Racker` role. This service is outside the local lab. |

The laptop CLI runs API requests inside the relevant container through Lima's
administrative connection. It does not require a laptop route to a tenant VM
or a public grant API listener. `tok` must be installed and configured on the
laptop; the access API containers need HTTPS connectivity to internal Identity.
See [API authentication and access](../../reference/api.md).

An Identity role admits the caller to the API. Operator-controlled inventory
then limits targets, Linux/device access roles and Windows transports.
The validated Identity user ID becomes `actor_id`, which owns each grant; its validated name seeds the initial Linux username. Identity tokens are not stored
in Latch state. The Linux target adapter uses a separate project-scoped OpenStack
application credential; it does not reuse the user's internal Identity token.

The likely production inventory sources are the
[Nautobot API](https://nautobot.prod.undercloud.rackspace.net/) for network
devices and [Zamboni](https://resources.rackspace.net) for servers. These are
planned external dependencies. The current POC reads local JSON inventories;
neither API integration is implemented.

## Logical service networks

![Logical networks and access flows](network-architecture.svg)

[Open full-size diagram](network-architecture.svg) · [Editable source](render_diagrams.py)

Blue solid arrows show session traffic, purple dotted arrows show trust or
credential delivery, and orange dashed arrows show control requests.
Config-drive delivery is a snapshot taken when Nova creates an instance;
it is not a live network connection from Latch to the tenant.

| Network | Lab subnet | Members and routing |
| --- | --- | --- |
| Gateway transit (`gateway_transit`) | `10.1.1.0/24` | Warpgate `10.1.1.2`; Linux host bridge gateway `.254` |
| Service management (`service_management`) | `10.1.3.0/24` | Warpgate `.10`, TACACS+ `.21`, device-router `.253`; APIs, OpenBao and LDAP use Docker service names; bridge gateway `.254` |
| Device target management (`device_target_management`) | `10.1.4.0/24` | freeRouter `.20`; device-router `.1` provides the permitted SSH and TACACS+ routes |
| OpenStack target management (`latch-target-management`) | `100.64.10.0/24` | Floating IP `.120`, OVS `br-ex` `.1/32`, diagnostic probe `.2`, bridge gateway `.254` |
| Customer tenant (`latch-customer-tenant`) | `192.168.20.0/24` | Neutron router `.1`, VM `.15`; VM SSH accepts only source `10.1.1.2/32` |

The parenthesized Docker network keys above are the current
`compose.lima.yaml` names. Compose normally prefixes its generated network names
with the project name, for example `latch-poc_service_management`. These logical
names do not rename a Linux bridge or change a subnet.

The OpenStack external network is named `latch-target-management`, with subnet
`latch-target-management-subnet`. It supplies the dynamically forwarded target
management endpoints. The underlying Docker/Linux bridge remains
`latch-provider`: Linux interface names are limited to 15 characters, so the
longer OpenStack resource name cannot be used for that bridge. The logical
OpenStack network name does not change its flat provider mapping or IP range.
The tenant subnet is `latch-customer-tenant-subnet`; the Linux target and its
Neutron port are `latch-linux-target` and `latch-linux-target-port`. Resource
names describe their roles; trusted inventory continues to use immutable UUIDs.

`lab-region-1` is the logical region label for the lab architecture. The actual
Keystone service-catalog region remains `RegionOne`, and OpenStack client
configuration must continue to use `RegionOne`. Renaming a logical label does not
migrate service endpoints or existing credentials.

The client network belongs to the user and is not provisioned by Latch.
Authentication, authorization and accounting (AAA) services use **service
management**, rather than a separate AAA network. Warpgate's administration UI
uses the existing loopback publication; its service-management interface does
not imply a separate UI listener there.

Warpgate has interfaces on gateway ingress and service management. It has
**no provider-network interface and no direct tenant route**. It reaches the
floating IP through the Linux host router, using source `10.1.1.2`. That source
address reaches the VM unchanged: the host does not apply source NAT (SNAT).

The floating-IP endpoint is reachable on the provider network. Neutron routing
and destination NAT (DNAT) belong to OpenStack networking and connect the
external network to the tenant network. The logical routing function can use
an L3 agent or OVN. This POC deploys the L3 agent; OVN has not been deployed or
validated here. A logical network box does not locate the routing-agent process.

### Lab routing details

These details explain the deployment diagram; they are not additional product
network requirements:

- OpenStack host management uses `172.20.2.15/24` on the persistent `latch-mgmt`
  dummy interface. Lima supplies separate NAT transport for host administration
  and Internet egress.
- Docker uses provider addresses from `.0/27`, excluding `.1`. Neutron allocates
  floating IPs from `.100–.249`, so the pools do not overlap.
- Warpgate installs `100.64.10.120/32 via 10.1.1.254` with source `10.1.1.2` and
  a device-management route through `10.1.3.253`. It removes Docker's default
  route and disables IP forwarding. Warpgate opens SSH connections; it does not
  route laptop packets.
- The host permits gateway-to-floating-IP TCP `22001` and replies. The tenant
  security group permits SSH from `10.1.1.2/32`. Provider peer `100.64.10.2` and
  ingress peer `10.1.1.3` are diagnostic sources that must be denied.
- The device-router joins `10.1.3.253` and `10.1.4.1`. It forwards gateway
  `10.1.3.10` → freeRouter `10.1.4.20:22`, freeRouter → TACACS+
  `10.1.3.21:49`, and replies, without NAT.

On the server path, packets cross the Linux host, Docker `latch-provider`
bridge, `latch-docker`/`latch-ovs` virtual Ethernet pair, OVS `br-ex` and
`br-int`, then the Neutron router's `qg-*` interface. DNAT sends them through
`qr-*` to the tenant VM. OVS supplies Layer 2 switching; the L3 agent supplies
routing and NAT in a Linux network namespace. Host firewall rules restrict the
forwarded path and handle Docker's return-traffic filtering. `br-ex` uses `.1/32`
to avoid a competing host route for the provider `/24`.

## Local deployment

![ARM64 deployment and network boundaries](architecture.svg)

[Open full-size diagram](architecture.svg) · [Editable source](render_diagrams.py)

The default Lima backend runs OpenStack directly in an ARM64 Ubuntu Linux virtual machine (VM)
on the Mac. OpenStack does **not** run inside a container on this backend.
Controller, network-node and compute roles share that Linux VM; the L3 agent
is not a separate network-node VM. The tenant is a second, nested ARM64 VM.
Latch services and Warpgate run in separate Docker containers inside the host VM.
Docker Desktop is not required for this backend.

DevStack `stable/2025.2` supplies Keystone, Glance, Placement, Nova, Neutron,
MySQL and RabbitMQ. Neutron uses OVS, DHCP, metadata and centralized legacy-mode
L3 agents, with the port-forwarding extension. OVN, Horizon and Cinder are absent.
The Linux tenant has 1 GiB RAM and an 8 GB disk. `latch-lab provision` prepares the
Linux and network-device paths; Windows requires explicit target setup. `latch-lab up` resumes a provisioned deployment. See the
[container reference](../../reference/containers.md) for the full service list.

| Mac | Linux OpenStack host | ARM64 tenant VM |
| --- | --- | --- |
| M1/M2 | Hardware accelerated through Apple VZ | QEMU software emulation (TCG) |
| M3 or later, macOS 15+ | Hardware accelerated through Apple VZ | KVM if the Linux host can initialize an ARM virtual CPU; otherwise TCG |

`LAB_ACCEL=auto` tests nested KVM before using it. `kvm` requires the test to
succeed and fails if acceleration is unavailable; `tcg` forces software emulation.
These settings affect the **tenant**, not the outer Linux host. TCG can boot
slowly, but the ARM64 host avoids translating OpenStack's CPU instructions from
x86. Recorded accelerated runs used an Apple M4; physical M1/M2 testing remains
outstanding. The retained x86 backend has different boundaries; see
[operations](../operations.md#backend-boundaries).

## Adapter composition and network strategies

The [shared architecture](../../architecture/README.md#target-adapters-and-independent-strategies)
separates three target adapters from transport, authentication, account management
and networking. Shared `authentication.py` builds certificate SSH, TACACS+-backed
SSH or ephemeral-password RDP admission. `account_strategies.py` composes local
helpers or LDAP leases; `management_ssh.py` carries restricted OS helper calls.
`network_access.py` validates a typed `NetworkPath` and dispatches `direct` or
`neutron_dnat`. Direct performs no firewall mutation and requires preconfigured
reachability; Neutron uses `openstack.py` for ownership checks and owned paths.
NSX is not implemented. The diagrams below show the concrete lab's Neutron Linux
and routed direct device topology, not a limitation to virtual targets.

Direct Linux targets need no Nova coordinates. Their host/port determines stable
lease identity unless an explicit UUID `server_id` is supplied; use an explicit
stable UUID when that endpoint can move. Existing Neutron inventory and cleanup
snapshots retain their prior defaults and reference-counted release behavior.

## Linux SSH and temporary accounts

![Linux temporary accounts and Windows SSH/native RDP](os-access.svg)

[Open full-size diagram](os-access.svg) · [Editable source](render_diagrams.py)

Actor sessions have two SSH authentication steps:

1. **Laptop → Warpgate:** the local private key proves possession of the public
   key submitted with the grant. The CLI checks the trusted gateway host-key pin.
2. **Warpgate → Linux:** the gateway checks the target host key and presents an
   OpenBao-signed certificate for the actor-named account. Root-run principal
   checks require the exact signed gateway grant identity and an unexpired lease.

Preparation first uses a separate service-only gateway connection and
`latch-bootstrap` certificate to reach the local `latch` account. Its forced
command allows only the root-owned JSON account helper. The helper creates or
reuses an actor account with the requested `standard` or `admin` privileges.
Actors cannot obtain an interactive `latch` shell or native root/admin/ubuntu login.

```mermaid
sequenceDiagram
    actor U as Actor CLI and OpenSSH
    participant API as OS target API
    participant I as Internal Identity
    participant O as Nova and Neutron APIs
    participant W as Warpgate
    participant B as OpenBao SSH CA
    participant H as Linux latch helper
    participant V as Tenant OpenSSH
    U->>API: Grant with token, target, standard/admin, key and TTL
    API->>I: Validate token and exact Racker role
    I-->>API: Immutable actor ID and validated name
    API->>API: Authorize and persist account/grant intent
    API->>O: Verify project and VM; ensure restricted forwarding
    API->>W: Restricted management connection
    W->>B: Sign bootstrap certificate for latch
    W->>H: Forced helper ensures actor account lease
    H-->>API: Account ready
    API->>W: Create isolated grant user, role, target and pin
    API-->>U: Active grant and pinned gateway connection details
    U->>API: Read owned grant by UUID with token
    API->>I: Validate again
    U->>W: SSH selector and local key on port 9202
    W->>B: Sign actor-account certificate with grant key ID
    W->>V: Pinned SSH through floating-IP DNAT
    V->>V: Require exact live lease and signed grant identity
    V-->>U: Recorded standard/admin shell
    API->>W: Revoke or expiry closes grant admission and sessions
    API->>H: Release account lease; final lease deletes login
    API->>O: Final target grant releases owned network resources
```

For the lab's Neutron strategy, the Linux adapter validates instance state, project, Neutron port and SSH
security-group policy, then ensures TCP forwarding from `100.64.10.120:22001`
to `192.168.20.15:22`. The floating IP is not fully associated with the VM port.
Grants share forwarding but have separate gateway admission. Disabled target
objects can remain while another grant still needs their endpoint host-key pin.
Cleanup removes only Latch-owned resources; compatible bootstrap rules can remain.

The normalized Identity name supplies the first username; immutable actor ID
owns its durable target mapping. Protected names, collisions and unmanaged
accounts are rejected. Same-role overlapping grants share an account on a physical
target, including inventory aliases; conflicting privileges are rejected until
all earlier leases finish cleanup. On the final lease, the helper disables the
login, stops its UID processes, removes managed sudo policy and deletes the
account. Homes/files remain protected and username/UID reservations persist for
that actor. Full sudo can create root-level persistence beyond this boundary.

The gateway private key remains in Warpgate and the CA private key in OpenBao.
Actor and bootstrap signing roles have separate permitted principals and a
five-minute certificate maximum. The diagnostic operator role is separate;
its native `ubuntu` certificates cannot log in under the updated target policy.
Tenant `sshd` trusts `/etc/ssh/latch-user-ca.pub`, disables authorized-key,
password and keyboard-interactive actor login, and checks live leases.
Host Chrony and tenant systemd-timesyncd limit certificate clock drift.

Existing native-account inventory remains for cleanup, but new Linux grants
require explicit [bootstrap and inventory cutover](../server-access.md#trusted-linux-target-inventory).
Editing `account_mode` alone does not install the helper or update SSH policy.

## Windows SSH and native RDP

Windows and Linux share CA-only SSH, restricted management and gateway cleanup.
For OpenStack Windows targets, trusted `network` inventory enables Nova/Neutron
validation and gateway-only forwarding/security rules. SSH port forwarding is
shared across both transports for management; RDP forwarding is released after
the final RDP grant. The last SSH path is released after target account cleanup.
Without `network`, Windows requires explicitly preconfigured routed reachability.
Grants select SSH/RDP
without a Linux access role. SSH leases a temporary standard actor-named local
account and connects using a short-lived CA certificate. The API uses a separate restricted `latch`
management account/forced helper over certificate-authenticated, host-key-pinned
SSH to create a temporary account for each RDP grant. A pinned SSH endpoint is
therefore mandatory even when actor policy permits only RDP. No fixed account
password, `credential_file` or target-secret staging path is used.

Each RDP account is `lat_<16 UUIDhex>`, with a random temporary target password.
Concurrent grants have different accounts; one grant does not reset another's
password. The actor receives only separate grant-specific gateway credentials
through its active grant's owner-only no-store endpoint. The CLI writes a
password-free `.rdp` and a separate private gateway credential file. Laptop
`localhost:9203` forwards to gateway TCP `3389`. The client must trust gateway TLS;
Warpgate independently validates target TLS chain/name and requires NLA. An SSH
CA cannot provide passwordless Windows local-account RDP authentication.

Revoke/expiry first removes gateway admission and connections, then logs off that
RDP account's target sessions and deletes the account. API retries and a minute
SYSTEM sweep of protected target leases cover incomplete/expired cleanup; target
outages can still delay completion. SSH actor accounts are removed after their
final lease; the restricted management identity remains. SSH identities lack
RDP group membership; the helper also removes Administrator membership from SSH
actors. No explicit deny-RDP logon right is installed, so review local and domain
policy for other entitlements. Internally generated actor passwords are
discarded; SSH uses certificates. Domain controllers, AD integration
and browser RDP are excluded. The HTTP front end denies browser-desktop routes
while retaining administration/recordings and the native RDP listener.

See [Windows acceptance](../windows-access.md) for setup and required real
SSH/native RDP, concurrent-account, logoff/delete and recovery evidence. Real
Windows first boot and acceptance remain pending.


## Network-device access

![Temporary device credentials and recorded SSH](device-access.svg)

[Open full-size diagram](device-access.svg) · [Editable source](render_diagrams.py)

The network device target adapter authorizes the requested target, transport and access role, persists the grant,
then asks LDAP OpenBao for a temporary account. OpenBao creates that account in
OpenLDAP with the selected role group. The API configures Warpgate with the
account credentials and the caller's public key. It returns connection details,
not the device password.

Warpgate opens SSH to freeRouter on the separate device-management network.
The router sends authentication and command-authorization requests to
tac_plus-ng, which uses LDAP accounts and role membership. Warpgate records the
terminal traffic. The user's grant ID links the gateway identity, temporary
LDAP identity and recording; these identities need not have the same username.

The core OpenBao signs server certificates; **LDAP OpenBao is a separate service**
for device accounts. tac_plus-ng is the lab substitute for the intended Cisco
ISE integration, not a deployed ISE component. The proposed production choice
and the Tacquito alternative still require integration work; see the
[device guide](../network-device-lab.md#production-aaa-direction).

## Grant lifecycle

The OS API keeps separate Linux and Windows SQLite databases; the device API
has its own database. It records intent
before changing other services, then cleans up partial work when a step fails.
This is coordinated recovery across services, not one atomic transaction.

| State | Meaning |
| --- | --- |
| `creating` | Latch has saved the request and is provisioning access. The grant is not ready for connection. |
| `active` | Provisioning completed. Access is usable only before `expires_at` and until revocation; saved state can lag expiry until cleanup runs. |
| `revoking` | Latch is removing gateway access, closing sessions and releasing credentials or network resources. |
| `cleanup_pending` | A cleanup operation failed. Some resources or sessions may remain; do not treat this as completed revocation. |
| `revoked` | The coordinator completed cleanup. The record remains as historical grant state. |

The usual path is `creating → active → revoking → revoked`. Failed creation also
runs cleanup. Incomplete cleanup returns to `cleanup_pending` for another attempt.
The APIs run a startup cleanup pass and repeat it at a default two-second
interval. Dependency calls and outages can take longer; this interval is not a
session-termination guarantee. Reading an expired grant can also trigger cleanup.

Disconnecting SSH leaves the grant active until explicit revocation or expiry.
Certificate or LDAP-credential expiry prevents later authentication; it does not
reliably terminate an existing SSH session. Latch must close that grant's
Warpgate sessions. Linux cleanup confirms gateway cleanup and releases the
account lease before releasing the last shared network path. Windows cleanup
logs off/deletes the temporary RDP grant account or releases the SSH actor-account
lease, removing the login after its final grant. Device cleanup attempts both gateway cleanup and LDAP
lease revocation, and retries if either fails.

## Trade-offs and failure modes

| Decision or failure | Effect and limit |
| --- | --- |
| Agentless gateway | Targets use SSH/RDP and AAA features; Linux adds a restricted on-demand account helper. Warpgate is a trusted point that handles target credentials, decrypted sessions and recordings. Gateway failure interrupts access. |
| Identity validation on every protected request | Token validity is checked without a Latch token cache. An Identity outage blocks grant creation, status reads and user-requested revocation. The API's internal cleanup worker does not require a user token. Identity role removal does not itself close an existing SSH session. |
| Grant API stops | No new managed grants; restart runs cleanup from durable state. Gateway membership expiry limits new admission, but established sessions can outlive the grant until cleanup runs again. |
| OpenBao or AAA becomes unavailable | New Linux certificate/helper requests or new device logins/command checks can fail. Existing sessions do not necessarily end. Check the dependency involved rather than relying on container liveness. |
| Partial provisioning or uncertain HTTP result | Resources may have been created before an error reached the caller. Linux and Windows requests share actor-scoped `Idempotency-Key` handling in the OS API; device requests do not. See [retry behavior](../../reference/api.md) before retrying a creation request. |
| Host key changes | The pinned identity no longer matches, so SSH must fail. Confirm the replacement target through a trusted administrative path before updating inventory or pins. |
| Narrow device `operator` configuration policy | Operators can change only the `loopback99` description and save configuration. TACACS+ checks the router-supplied configuration scope and denies security changes and alternate execution paths. General configuration requires `admin` until additional operator commands are reviewed. Diagnostic output can still reveal secrets, and outbound connections need their own access controls. |
| Single API process per SQLite database | In-process locks protect grant changes and shared forwarding. Multiple workers or replicas are unsupported; a shared SQLite file does not provide distributed coordination. |
| Single-host lab and local storage | There is no high availability. Losing the Lima disk can lose OpenStack state, secrets, grants and recordings together. |
| Config-drive snapshot | Vendor-data API or CA failure blocks new instance creation under the configured fatal policy. Existing instances keep their original trust configuration; reboot does not rotate the CA. |

This POC uses HTTP for private Latch/OpenBao listeners and self-signed HTTPS for
Warpgate. OpenBao automatically unseals using root-only recovery material in its
own volume. These choices simplify local startup; possession of the disk can
expose both encrypted state and its recovery material. They are not a production
secret-management or audit-retention design. Local recordings are persistent,
not independent tamper-resistant audit storage. See
[operations](../operations.md) for recovery and backups and
[troubleshooting](../troubleshooting.md) for failure checks.

## Dynamic vendor data

During instance creation, Nova POSTs instance context to
`http://127.0.0.1:8300/v1/vendor-data` on the Linux host. The vendor-data API
reads OpenBao's **public** SSH CA by service name. It has no signing credential,
OpenStack application credential or grant database.

The API returns a JSON string: Linux cloud-config installs CA trust, certificate
admission, the restricted `latch` management account/helper, local NTP and a
profile revision. An operator-controlled image-ID mapping selects marked Windows
PowerShell instead; tenant metadata and user data cannot select privileged policy.
Nova wraps either payload under `cloud-init` in
`openstack/latest/vendor_data2.json`. Linux cloud-init consumes it at first boot.
Stock Windows does not execute this vendor-data envelope. Instead, the operator
runs `scripts/windows/render-user-data.py` with the trusted profile map and image
ID. The CLI calls the same shared Windows renderer, producing self-contained
PowerShell for Nova `--use-config-drive --user-data`. Stock `ConfigDriveService`
and elevated `UserDataPlugin` execute config-drive `user_data` directly, including
on Nova-backed Ironic nodes without HTTP metadata. No guest fetch bridge, custom
plugin or image configuration change is required. Standalone Ironic is outside
this runbook. The rendered wrapper invokes the
same bootstrap as console provisioning: temporary standard actor-account leases,
restricted management helper, minute SYSTEM sweep, CA-only SSH and scoped SSH
firewall rules. No account password is preseeded. RDP may be enabled or disabled;
bootstrap does not configure its service, listener, certificate or firewall.
RDP grant requests validate local readiness through management SSH and report
disabled or misconfigured RDP to the actor. The customer's management process
owns RDP configuration and target/gateway certificate trust. Both API vendor data
and CLI user data contain public configuration without PFX bundles, private keys,
passphrases or account passwords.
See the complete [Linux/Windows vendor-data contract](../../guides/vendor-data.md),
including the server-create command and first-boot verification. Check a fresh
`C:\ProgramData\Latch\bootstrap.json` and `-ValidateOnly`: Cloudbase-Init can
mark ordinary exit-code-1 user data DONE, with no automatic retry guarantee.
Trusted per-target certificate issuance/selection, gateway trust, secure launch-artifact
delivery and actual first-boot verification remain provisioning responsibilities.

Both `nova-cpu.conf` and `nova.conf` need the provider settings. The configured
target is `cloud-init@http://127.0.0.1:8300/v1/vendor-data`.
`StaticJSON,DynamicJSON`, with no static file path, also supplies an empty legacy
`vendor_data.json` required by this config-drive builder; it supplies no fallback
CA. Dynamic delivery fails instance creation on error, with three-second connect
and five-second read timeouts. The API's public-CA request has a smaller budget.

Rebooting an existing instance does not fetch a new profile or CA. The retained
primary VM still has its original config drive. Use the
[cutover procedure](../vendor-data-cutover.md) for a separately reviewed
replacement; see [validation status](../../validation/status.md#provisioning-and-platform-limits)
for disposable-instance test coverage.

## Ports and persistent state

Default endpoints below assume the Lima backend. Configurable laptop ports are
described in the [configuration reference](../../reference/configuration.md).

| Service | Laptop endpoint | Linux host or container endpoint |
| --- | --- | --- |
| Warpgate administration and recordings | `https://localhost:9200/@warpgate/admin` | Container HTTPS `8888` |
| Warpgate SSH | `127.0.0.1:9202` | Container SSH `2222` |
| Warpgate native RDP | `localhost:9203` | Container TCP `3389` |
| Core OpenBao | `http://127.0.0.1:8200` | Container HTTP `8200` |
| Vendor-data API | No automatic laptop forward | Linux loopback `8300` → container `8300` |
| Linux/Windows OS API | No automatic laptop forward | Linux loopback `8320` → container `8320` |
| Network device target adapter | No host publication | Container `8310` on service management |
| Target SSH/RDP | No direct laptop publication | Linux SSH through floating-IP DNAT; Windows routed TCP 22/3389; device SSH through device-management routing |

The grant endpoints require `X-Auth-Token`. Health, ReDoc `/docs`, OpenAPI and
vendor-data endpoints do not. Network restrictions protect their listeners.
The [API reference](../../reference/api.md) shows how to open the docs and explains
why an access API's `/health/live` does not prove dependency readiness.

| State | Where it persists |
| --- | --- |
| Warpgate database, keys and recordings | Warpgate persistent volume and protected configuration mounts |
| Linux, Windows and device grants, including incomplete cleanup | Linux/Windows databases in the OS API volume; separate device API volume |
| Linux account ownership, leases and retained homes | Root-only target ledger and protected retained files |
| Windows temporary RDP accounts/passwords | Protected target lease state and gateway/API grant state; no fixed upstream password files |
| Windows TLS PFX delivery artifacts | Protected operator input/output and config-drive user data when optional CLI delivery is used |
| SSH CA and LDAP OpenBao state | Separate OpenBao volumes |
| Device accounts and router state | LDAP and freeRouter volumes |
| OpenStack databases, images and tenant disks | Lima VM disk |
| Laptop keys, grant connection cache and bootstrap files | Ignored `.state/lima/` in this checkout |

`latch-lab down` and `latch-lab up` preserve state. Deleting the Lima VM destroys its
disk and contained Docker volumes. Back up the VM disk and protected local
state together; never commit `.state/` or `.env`.

## Verification and exports

See [current validation status](../../validation/status.md) for results,
[validation procedures](../../validation/README.md) for checks and
[diagram sources](README.md) for regeneration commands. The combined API contract
is generated at [openapi.yaml](../../../openapi.yaml); see the
[API reference](../../reference/api.md) before changing it.

## References

- [Lima VZ hardware virtualization](https://lima-vm.io/docs/config/vmtype/vz/)
- [Lima configuration, including nested virtualization](https://github.com/lima-vm/lima/blob/master/templates/default.yaml)
- [DevStack 2025.2 networking](https://docs.openstack.org/devstack/2025.2/networking.html)
- [Neutron floating-IP port forwarding](https://docs.openstack.org/neutron/latest/admin/config-fip-port-forwardings.html)
- [Warpgate SSH targets and OpenBao certificates](https://warpgate.null.page/targets/ssh/)
- [Warpgate session recordings](https://warpgate.null.page/recordings/)
- [Warpgate source and license](https://github.com/warp-tech/warpgate)
- [OpenBao signed SSH certificates](https://openbao.org/docs/secrets/ssh/signed-ssh-certificates/)

# Shared architecture

Latch coordinates privileged access from an actor to an operating system or
network-device target. Actors are Rackspace operators and Rackspace-developed
applications or automation services. Rackspace customers do not use Latch;
their environments contain the managed targets. Permissions for the relevant
CMS account and target govern each actor's access. See the
[definitions](../definitions/README.md) for the distinction between a CMS account,
an actor identity and a target login account.

The intended access model uses **temporary actor-named accounts across Linux,
Windows and network devices**, scoped to authorized grants.
**Zero standing permissions is a primary goal:** actors should retain no access
after their grants end. Transport is a separate choice: Linux and network devices
use SSH; Windows supports SSH and native RDP.

Current implementation details differ from that uniform account model. Linux
and Windows SSH create actor-name-derived temporary accounts. Windows RDP creates
a temporary account named from its grant UUID.
Network devices use dynamically generated leased LDAP logins. These differences
remain implementation gaps against the intended actor-named model. Persistent
restricted management/service identities, cleanup availability and administrator
persistence also limit any claim of complete zero standing permissions.

The Linux and Windows adapters support OpenStack-managed paths or explicit
`direct` reachability to a VM or physical OS. Direct networking does not provision
infrastructure, firewall rules or routes: the operator supplies reachability. Windows provisioning supports Nova VMs and
Nova-backed Ironic nodes through config-drive user data. Real Windows acceptance
remains outstanding; [validation status](../validation/status.md) distinguishes
component checks from full target acceptance.

## Components and trust boundaries

| Component | Responsibility |
| --- | --- |
| Client | Authenticate the actor, request/inspect/revoke grants and connect through the gateway. The current client is `latch`; `latch-lab` separately operates the local test environment. |
| Grant APIs/workers | Validate Identity and inventory policy, persist intent before side effects and retry incomplete cleanup. |
| Trusted inventory | Select target type, allowed transports/roles, endpoints and independent host-key pins/TLS trust. |
| Linux adapter | Manage actor-name-derived temporary account leases with per-grant standard/admin privileges and final-account cleanup. |
| Windows adapter | Manage standard actor-named SSH account leases and temporary RDP account leases, including NLA/TLS, target logoff and deletion. |
| Device adapter | Coordinate leased LDAP credentials, TACACS+ command roles and SSH admission. |
| Gateway | Authenticate client and target independently, verify target identity, enforce admission and carry sessions; Warpgate provides this function. |
| Credential services | Protect SSH signing keys or issue directory leases. OpenBao has separate actor and bootstrap SSH signing roles. |
| Identity provider | Establish immutable actor ID and name. Current protected APIs require internal Rackspace Identity and the exact `Racker` role. |
| Target OS/device | Enforce login and privileges. Linux verifies live certificate leases; Windows uses CA-only SSH or temporary RDP accounts; devices use TACACS+/LDAP. |
| Vendor-data API | Render Linux cloud-config or marked Windows PowerShell selected by trusted image IDs. It holds no signing key, target password or grant database. |

Current APIs use separate SQLite databases with one coordinating process per
service/database. Shared files do not provide distributed grant coordination.
Availability, scaling, key custody and independent audit retention remain
[production design work](../production/README.md).

## Target adapters and independent strategies

`target_access.py` registers the platform adapters over their existing durable
coordinators. Target type selects platform behavior, not the transport or network provider.
The registered adapters are `linux`, `windows` and `network_device`; they retain
their durable grant stores and cleanup snapshots. A request selects a trusted
target and supported transport, rather than supplying arbitrary strategy code.

| Layer | Implementations and responsibility |
| --- | --- |
| Target adapter | Linux account leases, Windows SSH/RDP account leases, or device directory/command-role coordination. |
| Transport | SSH for all three target types; native RDP for Windows. Carries the session independently of account naming. |
| Target authentication | `CertificateSSH` for Linux/Windows; `TacacsSSH` presents leased credentials over SSH to a TACACS+-backed device; `TemporaryPasswordRDP` supplies the temporary target credential with verified TLS/NLA. |
| Account management | `LocalAccountManagement` invokes the platform's restricted helper; `LDAPAccountManagement` issues/revokes directory leases. Creating an account and authenticating a connection are separate operations. |
| Network access | `DirectNetwork` accepts a validated, operator-preconfigured endpoint without probing reachability or mutating the network; `NeutronDnat` coordinates owned OpenStack security rules and forwarding through `OpenStackNetwork`. NSX is future work, with no selectable implementation. |

`authentication.py`, `account_strategies.py`, `network_access.py` and
`management_ssh.py` contain these shared behaviors. `NetworkPath` records the
validated endpoint, strategy and any infrastructure coordinates; unknown or
inconsistent strategies reject before resource changes. Existing cleanup
snapshots retain their inferred legacy strategy when no explicit value exists.

```mermaid
flowchart TD
    Grant["Actor + target + transport + grant policy"] --> Registry["Registered target adapter"]
    Registry --> Linux["linux"]
    Registry --> Windows["windows"]
    Registry --> Device["network_device"]
    Linux --> Local["Local account leases / restricted SSH helper"]
    Windows --> Local
    Device --> LDAP["LDAP account leases"]
    Linux --> Cert["SSH + CA authentication"]
    Windows --> Cert
    Windows --> RDP["Native RDP + temporary password + TLS/NLA"]
    Device --> TACACS["SSH + TACACS+-backed credential"]
    Registry --> Network["Trusted network strategy"]
    Network --> Direct["direct: preconfigured reachability"]
    Network --> Neutron["neutron_dnat: Nova/Neutron validation + owned paths"]
```

## Shared OS access lifecycle

Linux and Windows both use **CA-only SSH**, independently pinned target host
keys, restricted certificate-authenticated management helpers, and grant-scoped
gateway admission/cleanup. An actor's key enters the gateway; the gateway's
short-lived CA certificate authenticates its separate connection to the OS.
The SSH signing key stays in OpenBao. Password and keyboard-interactive SSH
login are disabled on managed OS targets.

For OpenStack targets, both OS adapters validate trusted Nova/Neutron identity and
coordinate gateway-only security rules and port forwarding using `neutron_dnat`.
Linux retains its flat trusted coordinates for compatibility; Windows uses a
trusted `network` object. Both can explicitly select `direct`; Windows without
`network` defaults to direct, while Linux defaults to its historical Neutron path. A Windows RDP grant also needs the shared SSH path for
restricted account management. The RDP path closes after its final RDP grant;
the shared SSH path closes after account cleanup and the final dependent grant.
Platform-specific account lifecycle and transport differences are shown below.

## Provisioning and grant lifecycle

```mermaid
flowchart TD
    Nova["Nova DynamicJSON: trusted image context"] --> Vendor["Vendor-data API: public configuration"]
    Vendor --> LinuxBoot["Linux cloud-init: latch helper + SSH CA policy"]
    Profiles["Trusted Windows profiles"] --> Vendor
    Profiles --> Render["Same shared Windows renderer: render-user-data.py"]
    Render --> Drive["Nova VM or Ironic node: config-drive user_data"]
    Drive --> WinBoot["Stock Cloudbase-Init: SSH bootstrap + RDP readiness checks"]
    TLS["Externally configured RDP: listener, NLA/TLS, certificate and firewall"] --> WinBoot
    Actor["Actor: human, application or automation"] --> API["Grant API: Identity + inventory policy"]
    API --> Intent["Persist grant intent and expiry"]
    Intent --> Linux["Linux: network path + restricted latch management SSH"]
    LinuxBoot -.-> Linux
    Linux --> Account["Temporary actor account: standard or admin"]
    Intent --> Windows["Windows: shared network path; restricted helper leases SSH/RDP accounts"]
    WinBoot -.-> Windows
    Intent --> Device["Device: leased directory account + command role"]
    Account --> Gateway["Per-grant gateway admission"]
    Windows --> Gateway
    Device --> Gateway
    Gateway --> End["Revoke / expiry: close admission and sessions"]
    End --> Release["Linux final lease: delete login, retain protected files and UID reservation"]
    End --> Other["Windows: release lease, close sessions and delete final account; device: revoke directory lease"]
```

Provisioning prepares a target before it becomes eligible. It does not grant an
actor access. Linux vendor data installs a restricted `latch` management identity
and root-owned helper; the first grant creates an actor-name-derived login.
Overlapping same-role grants share that account. Native `root`, `admin`, `ubuntu`
and the management identity are unavailable as actor logins. Standard means a
normal writable shell without sudo; admin means full sudo. Final cleanup removes
the login and kills its processes, retaining protected files and stable identity
reservations. An administrator can establish persistence beyond that boundary.

Windows launches render self-contained PowerShell with the shared renderer CLI
and pass it as Nova config-drive `user_data`. Stock `ConfigDriveService` and
elevated `UserDataPlugin` execute it directly, including on Nova-backed Ironic
nodes without HTTP metadata. Stock Windows does not consume the API's Windows
`vendor_data2.json` envelope. No custom image plugin is required. Bootstrap
installs public SSH CA trust, the restricted `latch` management identity/helper,
a managed SSH actor group and a minute SYSTEM sweep for expired managed
accounts. SSH actor accounts are created on demand; their internally generated
passwords are discarded, and Latch uses certificate authentication. The helper
removes Administrator and Remote Desktop Users memberships from SSH actors; it
does not install an explicit deny-RDP logon right. Review local and domain policy
for any additional logon entitlements.

Each RDP grant uses restricted certificate-authenticated management SSH to create
its own `lat_<16 UUIDhex>` local account and random temporary target password.
Gateway admission credentials are separate. Cleanup logs off that account's
Windows sessions and deletes it, with API retries and the target sweep as an
outage backstop. Other grants keep their own accounts. Windows local-account RDP
requires a password and independently trusted TLS identity; an SSH CA alone
cannot authenticate RDP. RDP must already be enabled and correctly configured
on the Windows target, including its NLA/TLS listener, certificate/private key,
chain trust and firewall. Bootstrap validates local RDP readiness read-only;
Latch configures CA-only SSH and manages temporary accounts. Config-drive user
data contains public configuration, with no certificate private key, passphrase,
SSH CA private key or RDP account password. Domain controllers are unsupported because this workflow
requires local accounts. See the [vendor-data contract](../guides/vendor-data.md).

## Control and session paths

```mermaid
flowchart LR
    Client["Client"] -->|"Identity token + grant request"| API["Grant API"]
    API -->|"Policy, leases and admission"| Services["Inventory / credential services / gateway management"]
    Client ==>|"SSH or native RDP"| Gateway["Warpgate"]
    Gateway ==>|"SSH: independently pinned host key"| SSH["Linux / Windows / network device"]
    Gateway ==>|"RDP: verified TLS + NLA"| RDP["Windows local account"]
```

The API carries control requests; session traffic passes through the gateway.
Actor identity, gateway login and target account are distinct. The caller cannot
choose a different owner, endpoint, pin or target password in a grant request.
RDP gateway credentials are grant-specific and available only through a separate
owner-only, no-store operation. Any temporary upstream RDP password stays private.
Native RDP and HTTP browser desktop access have separate listeners; browser
desktop routes are blocked at the HTTP front end.

Cleanup closes gateway admission/sessions before releasing target resources.
Shared network/account resources remain while another effective grant needs
them. Failure leaves `cleanup_pending`; certificate expiry alone cannot terminate
an established session. Workers retry after recovery, so an outage can delay
active termination. Existing grants retain cleanup snapshots across target
cutover. New legacy direct-account grants are refused.

The gateway handles decrypted traffic and target credentials and is a trusted
component. Local session recordings do not establish a production audit retention
or recovery design. The vendor-data listener, Nova metadata service, trusted
inventory and guest image pipeline are separate provisioning trust boundaries.

## Detailed documentation

- [Production topology and diagrams](../production/diagrams/README.md) and [access sequence diagrams](../production/access-sequences.md): intended production placement, traffic flows and grant lifecycles.
- [Definitions](../definitions/README.md) and [access workflows](../guides/access-workflows.md).
- [Linux](../guides/server-access.md), [Windows](../guides/windows-access.md) and [network-device](../guides/device-access.md) access.
- [Vendor data](../guides/vendor-data.md): Nova envelope, Linux/Windows image prerequisites, secrets, first boot and verification.
- [Local lab topology and diagrams](../lab/architecture/README.md): concrete runtime placement, networks and ports.
- [API contract](../reference/api.md) and [current evidence](../validation/status.md).
- [Open decisions](../decisions/README.md): network requirements, CA scope and production OS-account strategy remain open.

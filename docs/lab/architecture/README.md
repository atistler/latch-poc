# Local lab architecture diagrams

These diagrams describe the local proof of concept. See the
[shared architecture](../../architecture/README.md) for general component
responsibilities and trust boundaries.

Start with the [infrastructure overview](infrastructure.md) for component
responsibilities, external dependencies, access flows and failure modes. Use
the diagrams below to follow one path at a time.

| View | Diagram | Renderer function |
| --- | --- | --- |
| 01 · Local deployment: Mac, Lima, containers and nested VM | [architecture.svg](architecture.svg) | `deployment()` |
| 02 · Logical networks: Linux target grants, SSH, certificate and vendor-data paths | [network-architecture.svg](network-architecture.svg) | `networks()` |
| 03 · Network-device access: LDAP leases and TACACS+ | [device-access.svg](device-access.svg) | `devices()` |
| 04 · OS vendor data, temporary accounts and Windows SSH/native RDP | [os-access.svg](os-access.svg) | `os_access()` |
| 05 · Target adapters, transports, authentication, accounts and network strategies | [target-strategies.svg](target-strategies.svg) | `strategies()` |

All five diagrams have one editable source:
[render_diagrams.py](render_diagrams.py). They describe the implemented access flows;
the concrete Linux topology uses OpenStack DNAT. Direct Linux/Windows strategies
also support preconfigured endpoints; change-management integrations are future work. Windows config-drive provisioning can target
Nova-backed Ironic nodes; real bare-metal acceptance remains outstanding. Both access APIs also depend on HTTPS access to internal
Rackspace Identity: each protected request must validate its `X-Auth-Token` and
the exact `Racker` role. This external control-plane dependency is separate from
the recorded SSH data paths; see [API authentication](../../reference/api.md#actor-authentication).

Read the deployment view for runtime boundaries and the logical view for
service placement. The OS access API tells Warpgate who may connect and asks
the selected network strategy to prepare the path (Neutron DNAT in the local
Linux topology). The SSH session goes through Warpgate;
it does not go through the API.
The logical view separates the routable floating-IP endpoint on the provider
edge from Neutron routing inside OpenStack networking / tenant infrastructure.
Routing is labeled L3 agent or OVN; the deployment view shows the current POC's
L3-agent implementation. These are logical boundaries, not agent process placement.
Warpgate is on gateway ingress and service management only. Its `10.1.1.2`
address reaches the floating-IP endpoint by routing; the tenant security group
permits that source `/32`, preserved without source NAT.
The device view shows freeRouter, tac_plus-ng,
OpenLDAP, LDAP OpenBao and the network device target adapter; it uses temporary passwords rather
than the VM path's SSH certificates. See the
[network-device guide](../network-device-lab.md#logical-architecture)
for policy and [current validation status](../../validation/status.md#network-device-access) for tested coverage.

The device view shows separate gateway and device management networks. Warpgate
uses management IP `10.1.3.10` to reach freeRouter at `10.1.4.20:22`; freeRouter
reaches TACACS+ at `10.1.3.21:49`. The lab device-router joins service management
at `10.1.3.253` and device management at `10.1.4.1`, without NAT. It permits only
these SSH/TACACS+ flows and replies. See the [validation status](../../validation/status.md#network-device-access)
for acceptance coverage.

The OS view shows shared CA-only SSH and restricted management, Linux actor
account leases and temporary Windows native RDP accounts with logoff/deletion.
A minute Windows SYSTEM sweep is an expired-account cleanup backstop. Windows is an operator-configured reachable target, not an automatically
created nested VM. Real Windows acceptance and the updated full Lima/Nova/Identity
flow remain pending; see [validation](../../validation/status.md). The shared
[vendor-data contract](../../guides/vendor-data.md) documents first-boot prerequisites.

## Network names

| Logical network | Purpose |
| --- | --- |
| Client network | User's source network; context, not provisioned by Latch. |
| Gateway ingress | Client SSH/native RDP connectivity to Warpgate; lab `10.1.1.0/24`. |
| Service management | Latch APIs, gateway management, OpenBao, OpenLDAP and TACACS+; lab `10.1.3.0/24`. |
| OpenStack external/provider | Private reachability to floating-IP endpoints; lab `100.64.10.0/24`. |
| Tenant | OpenStack servers' private interfaces; lab `192.168.20.0/24`. |
| Device management | Device SSH management IPs reachable by routing from Warpgate; lab `10.1.4.0/24`, freeRouter `.20`. |

AAA services use service management. Transit describes connectivity, not another
network category. OpenStack host management and Lima transport appear only in
the deployment view as implementation details.

The lab publishes Warpgate's administration UI to laptop loopback. The gateway's
service-management interface does not imply that the UI has a separate listener
on that network. Compose retains the internal names `control` and `management`
for gateway ingress and service management.

The architecture infographics use numbered horizontal bands to separate access
requests, trust or credentials, and runtime connectivity. Orange dashed arrows
show control requests, purple dotted arrows show trust, credentials or AAA, and
blue solid arrows show session traffic. Direct labels accompany the colors.
The logical network view leaves out Lima and Docker wiring; the deployment view
explains those lab boundaries. Dynamic service addresses are not invented.

## Terms used in the diagrams

| Term | Meaning here |
| --- | --- |
| Control plane | API calls that authorize access and configure other services. |
| Data plane | The actor's SSH or native RDP connection through the gateway. |
| Actor | A human Racker, application or automation requesting access; stored as `actor_id`. Current authentication accepts only Racker tokens. |
| Target | An OS on a physical server or VM, or a network device, selected by `target_id`. Current target types are `linux`, `windows` and `network_device`. |
| Account | A subordinate OS or device login. Current examples: temporary actor-named Linux login, temporary actor-named Windows SSH login, per-grant temporary Windows RDP login or leased LDAP login. The intended architecture uses temporary actor-named accounts across target types. |
| Transport | The connection protocol: `ssh` for Linux/devices; `ssh` or `rdp` for Windows. |
| Access role | Linux `standard`/`admin` or network-device `readonly`/`operator`/`admin`; distinct from target type and transport. Windows uses standard temporary actor SSH or temporary RDP accounts and has no grant access-role choice. |
| Grant | A saved authorization for an actor, target, transport, policy and expiry. A grant can allow multiple sessions while valid. |
| Admission | Warpgate's decision to accept a user for the selected target and transport. |
| Floating IP | A Neutron-managed address reachable from outside the tenant subnet. It is private in this lab. |
| DNAT / port forwarding | Rewrite a destination such as `100.64.10.120:22001` to the tenant VM's `192.168.20.15:22`. |
| Host-key pin | A trusted SSH public host key checked when connecting. It identifies a host; it is separate from a user's login certificate. |
| LDAP lease | A temporary directory account that OpenBao creates and can revoke. |
| AAA | Authentication (who may log in), authorization (which commands they may run) and accounting (records of activity). |
| Config drive / vendor data | Nova provisioning configuration for VMs or Ironic nodes. Linux cloud-init consumes vendor_data2.json; stock Windows ConfigDriveService/UserDataPlugin executes self-contained rendered user_data, without HTTP metadata or a custom plugin. |

## Regenerate the diagrams

Regenerate all SVGs from the repository root using Python 3 (standard library
only):

```sh
python3 docs/lab/architecture/render_diagrams.py
```

The renderer validates each SVG as XML before writing it. The 1800 × 1290 SVGs
remain sharp when zoomed and load no external images or fonts. Review edits at
full size. For a PNG preview, install librsvg and run:

```sh
rsvg-convert -w 1800 docs/lab/architecture/network-architecture.svg -o /tmp/latch-network.png
```

Commit the renderer and regenerated SVGs together. The former Graphviz sources
have been replaced by this renderer so there is one source of truth.

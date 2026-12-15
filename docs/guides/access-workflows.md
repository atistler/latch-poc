# Target access workflows

Latch authorizes an actor to reach a trusted target through a recorded gateway
session. Authentication, target eligibility, transport credentials and permission
to run commands are separate checks.

Actors are Rackspace operators and Rackspace-developed applications or automation.
Customer environments contain the managed targets; Rackspace customers do not
use Latch. Permissions for the relevant CMS account and target govern the
Rackspace actor's access.

## Access model

| Term | Meaning |
| --- | --- |
| **Actor** | A Rackspace operator (Racker), Rackspace-developed application or automation service requesting access, identified by `actor_id`. |
| **CMS account** | The ownership and authorization boundary for managed infrastructure; distinct from the actor and target login account. |
| **Target** | An operating system on a physical machine or VM, or a network device, selected by `target_id`. |
| **Transport** | The connection protocol. `ssh` for Linux and network devices; `ssh` or native `rdp` for Windows. |
| **Grant** | Time-bounded authorization binding an actor, target, transport and applicable access policy. |
| **Session** | One connection made under a grant. A grant can authorize zero or multiple sessions. |

An **account** is a subordinate login identity used on a target, such as a
temporary actor-named Linux account or a temporary directory account. It is distinct from
the actor, target and grant.

Trusted inventory defines each target's type, endpoint, host-key pin and permitted
access. An inventory target ID is independent of infrastructure resource IDs or
login usernames. Actors select a target; they cannot replace its endpoint,
host-key pin or login policy in a grant request.

## Request, connect and revoke

The current CLI obtains an internal Identity token through `tok`. Protected API
operations validate that token and require the exact `Racker` role. Latch derives
the actor from the validated identity, checks inventory permissions and enforces
grant ownership. Another actor cannot inspect, connect through the CLI with or
revoke that grant. An actor-specific permission entry replaces the default role
policy for that actor.

```sh
latch grant --target TARGET_ID --transport ssh --ttl 300
latch grant-status --grant GRANT_UUID
latch connect --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

Use the `grant_id` returned by `grant` as `GRANT_UUID`. A grant lasts at most
300 seconds, measured from issuance rather than connection. Connecting never
creates a grant or extends its lifetime. Disconnecting closes that session and
leaves the grant active until revocation or expiry.

For SSH, the client authenticates to Warpgate with its SSH key. Native RDP uses
a separate grant-specific gateway password, retrieved through an owner-only API. Warpgate authenticates
separately to the target, checking its pinned SSH host key or trusted RDP TLS
certificate, and records the session through the selected transport.
Linux targets use a root-owned account helper, with no continuously running Latch agent. Latch APIs coordinate access; they do not carry
session traffic. Upstream target credentials remain within the gateway and credential services.
The RDP gateway password is separate from the Windows local-account password.

A successful grant response confirms that preparation completed through the
control APIs. It does not prove that the target's SSH service or complete network
path is ready.

## Server access

The Linux target adapter supports VMs and physical servers through trusted
OpenStack DNAT or explicit direct reachability. A restricted `latch` management
account provisions a temporary username derived from the validated actor name.
Choose `standard` (ordinary shell, no sudo) or `admin` (full sudo) per grant.
Same-actor grants on the same physical target must use the same role while any
remain effective. The final grant deletes the account, retaining its files and
reserving its name and UID for that actor. See [vendor-data integration](vendor-data.md).

Linux and Windows share CA-only SSH and restricted account management. Windows
SSH creates a temporary standard actor-named local account; each native RDP grant
creates its own temporary UUID-derived account/password, then logs off/deletes
that account during cleanup. Both OS types coordinate Nova/Neutron-managed paths
for trusted OpenStack inventory; both can also use explicit direct reachability.
The intended account model is temporary actor-named accounts across Linux,
Windows and network devices; current Windows RDP and device login naming differs.
Browser RDP and Active Directory integration are excluded; domain controllers
are unsupported because this workflow needs local accounts.
See [Windows access](windows-access.md).

Each grant receives separate gateway admission. Where grants share a target's
network path or host-key pin, cleanup preserves resources still needed by other
grants. See [Linux target access](server-access.md) for the implementation and
credential lifecycle.

## Network-device access

The network device target adapter leases a temporary LDAP account through
OpenBao. Warpgate supplies its password when connecting to the device. The device
uses TACACS+ for login authentication and command authorization.

Request the applicable command policy with `--access-role readonly`,
`--access-role operator` or `--access-role admin`. Both the target's allowed
access roles and the actor's permissions must permit that choice. These policies
apply to network-device grants; they do not select a Linux account or change its
permissions. Policy names alone do not describe every allowed command or guarantee
that diagnostic output hides secrets. See [network-device target access](device-access.md)
for policy boundaries and credential custody.

## Grant state and cleanup

Latch persists grant intent before creating downstream resources. Preparation and
cleanup span multiple services and can fail partway through.

| State | Meaning |
| --- | --- |
| `creating` | Preparation is in progress. Do not connect yet. |
| `active` | Preparation completed; sessions may start before `expires_at`. |
| `revoking` | Latch is closing sessions and removing managed access. |
| `cleanup_pending` | Cleanup failed or remains incomplete. Access may still be active. |
| `revoked` | Managed cleanup completed. Grant metadata and recordings remain. |

Explicit revocation or expiry starts cleanup. The API worker closes managed
gateway sessions, removes grant admission and releases credentials and resources
when safe. It retries unfinished cleanup after failures and service restarts.
For Linux targets, shared network resources remain until the final grant releases
them. For network devices, established routing remains while temporary gateway
admission and the LDAP lease are removed.

Certificate expiry, directory-account expiry or gateway membership expiry alone
does **not** terminate an established SSH session. The cleanup worker must run
and reach its dependencies to close it. Outages can delay termination; a polling
interval is not a guaranteed revocation deadline. Treat `cleanup_pending` as
unfinished until Latch confirms `revoked`.

## Current scope and further detail

Current access supports Linux and network-device SSH and Windows local-account
SSH/native RDP. Linux direct targets can be physical servers or VMs; Windows
config-drive provisioning includes Nova-backed Ironic. Real Windows SSH, native
RDP and temporary-account lifecycle acceptance remains pending. See validation
status for live coverage.

See the [local lab workflow](../lab/access-workflows.md) for deployment topology,
service setup, operational details and verification. The
[definitions](../definitions/README.md) define the shared terms, and
[validation status](../validation/status.md) records tested coverage.

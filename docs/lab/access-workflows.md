# Target access workflows in the local lab

These flows describe the local lab implementation. For the general access model, see [access workflows](../guides/access-workflows.md).

Linux and network devices use SSH through Warpgate; Windows targets support SSH and native RDP. Network reachability, gateway
admission, target authentication and permission to run commands are separate
checks. This guide describes the implemented local POC. See
[current validation status](../validation/status.md) for tested coverage and outstanding checks.

## Read this flow in four steps

A **grant** binds an actor, target, transport, policy and expiry. It can
authorize zero or multiple sessions while valid. Closing a session does not
revoke the grant. **TTL** means the requested lifetime, in seconds.

| Check | Server access | Network-device access |
| --- | --- | --- |
| Who is requesting access? | Internal Identity validates the token from `tok`; Latch requires the `Racker` role. | Same check. |
| Which target may they use? | Latch checks the trusted server inventory and actor permissions. | Latch checks the device inventory and permitted device roles. |
| How does the target accept the login? | Linux: an OpenBao-signed SSH certificate. Windows: a CA certificate for SSH or a temporary shared actor-account password for RDP. | Warpgate supplies a temporary LDAP password; the device checks it through TACACS+. |
| What may they do after login? | Linux: a temporary actor-named account with `standard` or `admin` privileges. Windows: a temporary standard Identity-named account shared across SSH and RDP leases. | TACACS+ authorizes each command for `readonly`, `operator` or `admin`. |

The laptop makes one SSH connection to Warpgate. Warpgate makes a second SSH
connection to the target and records the terminal traffic it handles. The
target needs no Latch agent. The Latch APIs coordinate access; they do not carry
the SSH session traffic.

The local infrastructure is simulated, but user authentication is not: protected
API operations require the internal `tok` utility and access to internal
Identity. A laptop without that access cannot issue, inspect, connect through
the CLI to, or revoke grants. The API's existing expiry worker does not require
the user's token to clean up an expired grant.

## Network-device access

Warpgate connects from management IP `10.1.3.10` to freeRouter at
`10.1.4.20:22` on the separate device-management subnet. The lab device-router
provides routing without NAT; freeRouter calls tac_plus-ng at `10.1.3.21:49`,
which uses LDAPS to OpenLDAP on service management `10.1.3.0/24`. The router publishes no laptop-facing port.
Network reachability is established by deployment, rather than by opening a
per-user firewall rule. A grant creates identity and authorization objects.

1. The administrator runs `latch-lab provision` (or `latch-lab network-up` for device-service maintenance). It configures the directory,
   isolated LDAP OpenBao, network device target adapter, TACACS+ policy and router, and registers
   the router's persistent SSH host key in trusted inventory.
2. The user requests `latch grant --target freertr --transport ssh --access-role readonly --ttl 300`.
   The CLI obtains an internal Identity token from `tok` and sends it in
   `X-Auth-Token`. The API validates the token and its exact `Racker` role,
   derives the caller from `access.user.id`, and checks network-device target inventory
   and actor permissions. The default policy is `role:Racker`; an explicit
   user-ID policy replaces that default for that user. A request body
   cannot select a different caller or override the trusted endpoint.
3. The API requests a unique leased LDAP account from isolated OpenBao. OpenBao
   creates its password and role-group membership in OpenLDAP. The API creates
   a per-grant Warpgate user, role and **SSH target**, registers the laptop's
   gateway public key, pins the device host key and supplies the leased password
   to Warpgate. The response contains grant metadata and a gateway login name;
   it does not expose the password to the laptop.
4. `latch connect --grant GRANT_UUID` reads the grant through the API,
   which validates the caller's token again. The CLI then opens interactive SSH
   to Warpgate through laptop loopback port `9202`, using the returned
   `user:target` selector. Warpgate checks the laptop key and
   target-role assignment, verifies the router host key, starts recording and
   injects the temporary LDAP password into its separate SSH connection.
5. freeRouter asks TACACS+ to authenticate the temporary username/password.
   The LDAP helper validates the directory CA, binds as that user and requires
   exactly one recognized role group. No password cache or permissive local
   login fallback is configured.
6. For each CLI command, freeRouter separately requests TACACS+ authorization.
   Exec requests use `service=shell`; the pinned-source authorization patch
   labels actual configuration-mode requests `service=latch-config` and
   prepends the router's current configuration scope to each command.
   `readonly` permits operational inspection, diagnostics and outbound
   connections; `operator` adds only `loopback99` description changes and saves;
   `admin` permits all commands. See the [full role policy](network-device-lab.md#command-policy)
   for command families and exclusions. Read-only `show running-config` can reveal
   sensitive configuration; this permission does not redact secrets. The
   operator allowlist denies AAA, accounts, management access, configuration
   escapes and other configuration changes. Expanding it requires review.
7. Warpgate retains the terminal recording. `latch revoke --grant GRANT_UUID`
   closes managed sessions, removes temporary gateway objects and revokes the
   LDAP lease. The requested grant lifetime is 1–300 seconds and is bounded by
   the actual lease lifetime. The two-second cleanup worker reconciles expired
   grants and pending cleanup, including after service restart. Gateway role
   expiry and LDAP lease expiry prevent new access; outages can delay forced
   closure of existing sessions until cleanup recovers.

```mermaid
sequenceDiagram
    actor U as Actor / latch
    participant API as Network device target adapter
    participant I as Internal Identity
    participant B as LDAP OpenBao
    participant L as OpenLDAP
    participant W as Warpgate
    participant R as freeRouter
    participant T as tac_plus-ng
    U->>API: X-Auth-Token from tok + target ID + transport + access role + TTL + public key
    API->>I: HTTPS validate token
    I-->>API: Valid user ID, expiry and roles
    API->>API: Require Racker role
    API->>API: Check caller and inventory permissions
    API->>B: Request leased account for role
    B->>L: Create temporary account and role membership
    B-->>API: Lease ID + username + password
    API->>W: Per-grant user/role/SSH target + password + host-key pin
    API-->>U: Grant ID + gateway login (no password)
    U->>API: connect --grant UUID reads grant with X-Auth-Token
    API->>I: Validate token and Racker role again
    API-->>U: Current grant and connection selector
    U->>W: SSH with laptop key, select grant target
    W->>W: Authenticate user, authorize target, start recording
    W->>R: Verify host key, SSH with temporary password
    R->>T: Authenticate username/password
    T->>L: LDAPS password bind + role lookup
    L-->>T: Authentication and role result
    T-->>R: Permit or deny login
    loop Each CLI command
        R->>T: Authorize command with shell or latch-config context
        T-->>R: Permit or deny
    end
    U->>API: Revoke grant with X-Auth-Token
    Note over API: Expiry worker also starts cleanup at the deadline
    API->>W: Close sessions and remove grant objects
    API->>B: Revoke LDAP lease
    B->>L: Remove temporary account
```

The network device target adapter persists grant metadata in SQLite; Warpgate stores the target
password for the grant lifetime. Protect its storage, backups and recordings.
Revocation invalidates credentials but does not securely erase database pages
or backups. Full lifecycle details are in [device access](device-access.md).

## Linux server access

The lab uses Linux VMs with the OpenStack Neutron DNAT strategy. Explicit direct
inventory supports preconfigured physical servers or VMs without Nova coordinates;
it performs no route or firewall mutation. The shared OS access API is published on the Linux
host's loopback `127.0.0.1:8320`; the CLI reaches it through the trusted Lima
control channel. The vendor-data API on port `8300` has only public-CA read
access, without OpenStack or gateway administration credentials.

1. `latch-lab provision` prepares trusted inventory and networking. New Linux VMs
   receive the public CA, restricted `latch` management account, forced account
   helper and certificate-only SSH admission through Nova DynamicJSON vendor
   data. Existing VMs need the explicit [Linux cutover](server-access.md).
2. `latch grant --target TARGET_ID --transport ssh --access-role standard --ttl 300`
   validates the caller's Identity token and exact `Racker` role. Immutable actor
   ID determines ownership; the validated actor name supplies the normalized OS
   account name. Trusted permissions must allow the target and selected role.
   `admin` grants receive full sudo; `standard` grants receive no sudo.
3. The API validates Nova/Neutron ownership and ensures restricted forwarding.
   The lab path is `100.64.10.120:22001` to tenant `192.168.20.15:22`, accepting
   gateway source `10.1.1.2/32`. The floating IP has no full VM-port association.
   Concurrent grants share the forwarding path. Neutron API success can precede
   packet-path readiness; the acceptance harness probes from Warpgate.
4. A service-only management connection passes through Warpgate to `latch` on
   the target. Its separate bootstrap signing role and forced command permit
   bounded helper operations. The helper creates or renews the actor's account
   lease. Existing unmanaged users and conflicting privilege leases are rejected.
5. The API creates per-grant gateway admission with the actor's public key and
   pinned target host key. `latch connect --grant GRANT_UUID` validates ownership
   again and opens the selected gateway target. Warpgate obtains a short-lived
   actor-account certificate; target-side principal admission requires a live
   lease matching the signed grant identity. Direct `root`, `admin`, `ubuntu`
   and interactive `latch` login are denied.
6. Revoke or expiry closes the grant's gateway sessions and admission, then
   releases its account lease. The final lease deletes the actor's login and
   stops its processes. Home files and UID/name tombstones remain protected.
   Network cleanup follows account cleanup and waits for the final target grant.
   Failures remain `cleanup_pending` and are retried after dependency recovery.

```mermaid
sequenceDiagram
    actor A as Actor CLI
    participant API as OS access API
    participant W as Warpgate
    participant B as OpenBao
    participant H as Target latch helper
    participant S as Target SSH server
    A->>API: Target, standard/admin, key, TTL, Identity token
    API->>API: Validate Identity, policy, inventory and network
    API->>W: Restricted management connection
    W->>B: Sign management key for latch
    W->>H: Forced ensure of actor account lease
    H-->>API: Account prepared
    API->>W: Create isolated actor grant admission
    API-->>A: Grant ID and pinned gateway selector
    A->>W: Connect with actor key
    W->>B: Sign actor-account key with grant identity
    W->>S: Pinned SSH and live principal admission
    S-->>A: Recorded standard/admin shell
    Note over API: Revoke or expiry
    API->>W: Close grant sessions and admission
    API->>H: Release lease; delete login on final lease
    API->>API: Remove owned networking on final target grant
```

Disconnecting leaves the grant active. Inspect it with
`latch grant-status --grant GRANT_UUID` and revoke with
`latch revoke --grant GRANT_UUID`. See [commands](../reference/commands.md#linux-target-grants)
and [Linux lifecycle details](../guides/server-access.md).

Warpgate removes an endpoint host-key pin when deleting an SSH target. Latch
retains disabled target objects while another grant needs the same endpoint,
then deletes them together. Retained objects have no actor admission.
Certificate expiry alone does not close established sessions: active termination
requires the API worker and reachable dependencies. Recordings remain after
managed gateway objects are removed. Strict Linux `readonly` and `operator`
policies remain proposals in [server roles](../design/server-roles.md).

## Windows access

Linux and Windows share CA-only SSH, restricted management and grant cleanup.
For either OpenStack OS, trusted inventory enables Nova/Neutron validation and
restricted forwarding/security rules. Windows inventory supplies a pinned SSH
endpoint used for actor and restricted management access, optional verified-TLS/NLA
RDP endpoint and optional OpenStack `network` object. Without `network`, its
reachability must be explicitly preconfigured. SSH uses
short-lived CA certificates and a temporary standard actor-account lease; no
fixed target password is stored. Same-actor SSH and RDP grants share an account until
its final transport lease ends. RDP uses restricted management `latch` SSH and its forced
helper to create or retain that same Identity-named standard account. Overlapping
RDP grants retain one upstream password; per-grant credentials belong to the gateway.
Domain controllers are unsupported because this workflow requires local accounts.

Use `latch grant --target WINDOWS_TARGET --transport ssh --ttl 300` or
`--transport rdp`, then `latch connect --grant GRANT_UUID`. SSH authenticates with
the actor key at the gateway and a CA certificate at the target. RDP uses separate
per-grant gateway credentials through an owner-only no-store API. The actor never
receives the temporary target password. TLS verification is required on both RDP
legs; the laptop listener defaults to `localhost:9203`. Browser RDP is blocked.

Windows provisioning uses the shared renderer to produce self-contained
config-drive `user_data` for stock ConfigDriveService/elevated UserDataPlugin,
including on Nova-backed Ironic without HTTP metadata. No image plugin or fixed
account-password delivery is needed. Bootstrap succeeds with RDP enabled or
disabled and leaves its settings unchanged. When an actor requests RDP, Latch
checks local readiness through management SSH and reports disabled or
misconfigured RDP through the CLI. A usable RDP session requires operator-configured
NLA/TLS, a bound trusted certificate/private key and restricted firewall policy.
The launch artifact
contains public configuration only. Stock Windows does not consume the API's vendor_data2.json envelope.
See [vendor-data integration](../guides/vendor-data.md) and
[Windows acceptance](windows-access.md).

Revoke/expiry closes gateway admission and sessions. Ending the final RDP lease
logs off the actor's Windows sessions and removes its RDP membership while preserving
any SSH lease. Ending the final SSH lease preserves any active RDP desktop.
The final lease across both transports deletes the owned actor account; independent
actors remain usable. API retries and a minute SYSTEM sweep handle incomplete or
expired leases; an unreachable target can delay cleanup. See the
[validation status](../validation/status.md) for recorded acceptance and remaining gaps.

The separate `latch-lab certificate` command is a certificate-policy diagnostic,
not an actor login path. See [API reference](../reference/api.md).

## Grant state and incomplete operations

Both APIs save grant state in SQLite before they create downstream resources.
They run one service process per database. Creating gateway objects, changing
OpenStack networking, provisioning a Linux account lease and leasing an LDAP account are separate operations; they
do not form one database transaction.

| State | Meaning and next action |
| --- | --- |
| `creating` | Latch has saved the request and is preparing resources. Do not connect yet. |
| `active` | Preparation finished. Connect before `expires_at`; that deadline starts when issuance begins. |
| `revoking` | Latch is closing sessions and removing access. |
| `cleanup_pending` | At least one dependency failed during cleanup. Treat access as potentially still active until Latch confirms `revoked`. |
| `revoked` | Latch completed the managed cleanup. Recordings and grant metadata remain. |

On startup and about every two seconds, the API retries unfinished cleanup and
revokes expired grants. Two seconds is the polling interval, not a guaranteed
revocation deadline: dependency calls and outages can take longer. Removing a
certificate, LDAP account or forwarding rule alone does not reliably terminate
an established SSH session.

For Linux targets, account cleanup precedes network cleanup, which waits until no other unreleased grant needs the
same VM. Windows cleanup closes gateway connections and releases the temporary SSH
actor-account lease or ends its RDP membership/sessions; the final transport lease deletes the owned actor account. For devices, routing remains in place; cleanup removes the temporary
gateway admission and LDAP account. A server or device provisioning failure can
therefore leave temporary resources awaiting cleanup even when the CLI reports
failure. Avoid issuing repeated grants to diagnose a dependency outage; inspect
the service logs and restore the failed dependency first. See
[troubleshooting](troubleshooting.md).

A successful grant response confirms that the control APIs accepted the setup.
It does not prove the target has booted, its SSH service is ready, or every
network hop has converged. The live verification commands test those paths;
the [validation status](../validation/status.md) records what has actually passed.

# Windows SSH/RDP and temporary Linux accounts

> Scope update (2026-12-11): RDP readiness is no longer a bootstrap prerequisite.
> Bootstrap prepares SSH/account management with RDP enabled or disabled; RDP
> grant requests validate local readiness and report disabled or misconfigured
> RDP to the actor. The earlier bootstrap requirements below are historical.
> See the current [Windows guide](../../guides/windows-access.md).

> Scope update (2026-12-07): Windows RDP is now an externally configured
> prerequisite. Latch bootstrap validates local RDP readiness read-only; it no
> longer enables/configures RDP or delivers PFX/private keys/passphrases through
> config drives. RDP provisioning statements below describe the earlier design.
> See the current [vendor-data contract](../../guides/vendor-data.md#windows-guest-contract).


Status: **Historical approved design; implementation has since evolved**.

This records the proposal and baseline at design time. In particular, the
"Current implementation" section describes the earlier fixed-login baseline,
not today's implementation. Windows SSH now uses temporary actor-named accounts.
Use the [access guides](../../guides/README.md), [strategy execution record](../plans/2026-12-04-target-strategies.md)
and [validation status](../../validation/status.md) for current behavior and
acceptance limits. The design body is retained as historical context.

## Intent and agreed scope

Resume OS access work after the naming and documentation audit. Actors request
access to targets through a transport. An OS account is the subordinate login,
not the target or actor. Preserve existing network-device access.

The user has selected:

- Windows local accounts, SSH and native-client RDP. No browser RDP or Active
  Directory integration. Domain controllers are excluded because this local-account
  model is not available on them. Include a Windows Server acceptance target.
- Linux vendor data provisions a local `latch` account that can manage temporary
  accounts. Actors do not log in as `latch`, `root`, `admin` or `ubuntu`.
- Temporary Linux accounts derive their names from the authenticated actor's name,
  exist while access is granted, and are deleted after access ends.
- Linux privileges are selected per grant: **standard** (shell without sudo) or
  **admin** (full sudo). Strict readonly/operator command catalogs are deferred.

D003 still records the production account-strategy question. Implementing a lab
capability should not silently close that production decision. D001 network
requirements and D002 production CA scope also remain open.

## Current implementation

`latch_common/cloud_init.py` renders shared static/dynamic cloud-init policy.
Linux grant requests use a fixed `ubuntu` login and an OpenBao signing role that
permits only that principal. The trusted Identity response contains a user name,
but validation currently returns only the stable user ID.

The Linux coordinator persists intent and target snapshots in SQLite before
external operations. Cleanup closes gateway access and sessions before releasing
the final shared Neutron path. Failed cleanup is retried after restart. Grant
TTLs are at most five minutes and include preparation time.

The installed CLI, HTTP models, inventory migration and network adapter currently
accept SSH only. Warpgate is pinned to 0.30.2, which supports native RDP, but the
lab starts only its HTTP and SSH listeners. Existing grants and persisted state
must remain inspectable and cleanable during migration.

## Approaches and implementation order

Retain the existing gateway and durable grant lifecycle. Use a root-owned,
restricted account-management helper invoked over pinned SSH for Linux. This
keeps the agentless model and gives the `latch` service account a narrow operation
interface. A permanently running target agent adds an unnecessary service;
unrestricted bootstrap sudo or shared human logins defeat the requested Linux
account separation.

Implement Linux account management first, then Windows transports and the native
RDP client path, then live acceptance. These are proposed engineering choices,
not claims of completed functionality.

## Temporary Linux accounts

### Bootstrap and trust

Vendor data creates a password-locked `latch` service account. A separate
management credential permits only a forced command invoking the root-owned
helper through a narrowly scoped sudo rule. Disable interactive sessions, PTYs,
forwarding, agent forwarding and arbitrary commands for that account. Target host
keys remain independently pinned. Keep management credentials in protected
service configuration, outside actor responses, command arguments and logs.
Route management SSH through a service-only gateway identity and target using
a separate bootstrap signing role restricted to `latch`. This preserves the
existing gateway-only Neutron source policy. Actors cannot assume that identity
or reach its gateway target; cleanup retains its required path until account
operations finish. Do not open arbitrary service-network ingress to target SSH.

The helper accepts bounded, validated JSON operations over stdin. It locks and
atomically persists a target-local ownership/lease ledger before account changes.
It cannot create protected names, change unmanaged accounts, execute arbitrary
shell strings or accept caller-controlled filesystem paths. Root owns the helper,
ledger, SSH policy and sudo policy. The `latch` account cannot rewrite them.

Exclude native privileged accounts from actor SSH admission. Retain explicit
operator recovery through the lab console; changing cloud-init output does not
update existing VMs. Rebuild or explicitly migrate targets before enabling the
new policy, without deleting unrelated VMs or their state automatically.

### Identity and privileges

Carry a validated actor object containing immutable `actor_id` and the Identity
`name`; accept neither from the grant request body. Preserve ID-based ownership.
Normalize the authenticated name to lowercase ASCII and replace runs of
non-username characters with `-`, trimming surrounding `-`. For example,
`Alice Smith` becomes `alice-smith`. Require the result to start with a letter
and match `[a-z][a-z0-9_-]{0,31}`. Reject empty, overlong, reserved, colliding or
already unmanaged names rather than silently appending an ID or sharing an
account. Keep a stable recorded mapping. Persist the mapping so an Identity
rename cannot change an existing grant's cleanup target.

Lease accounts by physical target identity and actor ID, including aliases in
inventory. Each grant has its own gateway admission and lease. Simultaneous grants
at the same privilege may share the account; remove it after the final effective
grant has released it. Reject a different privilege while any conflicting grant
is non-revoked, including cleanup pending. Sudo privileges belong to the OS
account, so unioning conflicting privileges would break standard access.

Require `access_role=standard|admin` for new Linux grants. Inventory authorizes
actor, target and role; do not convert old target-only policy into admin access.
`standard` has no sudo or privileged supplementary groups. `admin` receives an
explicit, root-owned full-sudo rule. Neither role is described as read-only.

Use the existing lab CA for this capability, with signing policy updated for
managed account principals and bootstrap access kept separate. Warpgate 0.30.2
requests the target username as the certificate principal; it does not expose a
custom grant-principal option. Its signed certificate key ID includes the unique
gateway username and session UUID. A root-owned `AuthorizedPrincipalsCommand`
checks both OS username and certificate key ID against the local grant ledger,
including the exact grant expiry and ownership, before allowing the username
principal. A surviving grant must not make another expired grant usable. Bind
target admission to managed accounts and currently valid leases. Never enable a broad
CA policy that makes native privileged accounts actor-accessible. Per-account
production CA scope remains D002.

### Lifecycle and recovery

Persist actor identity/name mapping, requested privilege, account lease intent,
expiry and trusted target snapshot before performing side effects. Establish the
management path, provision the account, then provision gateway admission. Mark
active only after all required steps complete and expiry has not elapsed.

Expiry, revocation and partial provisioning use the same idempotent cleanup:
close this grant's admission and gateway sessions; release its account lease;
when no effective lease remains, deny login, terminate remaining account
sessions/processes, remove managed sudo/principal policy and delete the account;
release the final shared network path last. Remove only resources whose ownership
matches the durable ledger. Never mark revoked while required cleanup is pending.

An unreachable target delays verified deletion; dependency recovery resumes
cleanup. Do not promise immediate deletion during an outage. No new target agent
or separate target expiry service is introduced in this change. Automatic recursive
deletion of actor files is deferred; account deletion must not delete unrelated
files or silently transfer them to another actor. Protect retained homes against
username/UID reuse and document their retention.

Per-grant gateway sessions are closed even while another grant keeps the account
alive. Arbitrary background processes for a surviving shared account are not
attributed to an individual grant by this version; final-account cleanup terminates
remaining UID processes. A per-grant process-scope model would be separate work.

Full sudo permits persistent root-level changes. A temporary admin account and
session recording do not guarantee rollback of an administrator's actions.

## Windows SSH and native RDP

### Account and target scope

The initial Windows path uses an explicitly configured, dedicated existing local
account. Provision the acceptance account with the Windows bootstrap script;
production operators supply an equivalent local account and protected credential
reference. The acceptance account is a standard local user with the explicit
SSH/RDP login rights it needs, not an administrator. Windows inventory authorizes
transports; Linux standard/admin role selection does not implicitly apply to
Windows grants in this first version. Do not default to the built-in Administrator. Temporary Windows account
creation is a separate capability from the requested temporary Linux accounts.

A target may advertise SSH and RDP simultaneously; transport is selected per
grant. Keep `target_type=windows` independent of transport. Trusted inventory
contains per-transport endpoints and trust material. Separate account references
from credentials and infrastructure IDs. Directly routed Windows targets do not
need fabricated Nova/Neutron resource IDs.

Provide a PowerShell bootstrap/validation script for supported Windows Server
images: verify the machine is not a domain controller, enable/configure OpenSSH
and RDP/NLA, configure the dedicated local account and required login rights, and
limit inbound access to the gateway/management sources. Keep arbitrary OS
administration and Active Directory automation out of the grant path.

### Sessions, credentials and connection UX

Use Warpgate's native SSH and RDP listeners. Disable its browser RDP globally.
Expose the new RDP listener through the existing lab forwarding/configuration
mechanisms with explicit port validation and narrow reachability.

SSH uses the existing client-key admission model. RDP uses a random, per-grant
gateway password and gateway-user/target selector; the upstream Windows password
remains in protected service/gateway configuration and is never returned to the
actor. Deliver client gateway secrets only through a protected local credential
file or client input mechanism, never command arguments, ordinary logs or session
metadata. Avoid persistent secrets in generated `.rdp` connection files.

`latch connect --grant ...` dispatches by transport: SSH keeps its current command
behavior; RDP prepares native-client connection details and launches a supported
installed client when available. Report a missing client clearly while preserving
the valid grant. An RDP connection does not accept SSH command/TTY options.

Verify SSH host keys. Set RDP `verify_tls=true` explicitly: the pinned gateway
default is false. Install the acceptance target issuing CA in the gateway trust
store and require the target hostname/IP to match the certificate SAN. This
version validates a system-root chain and name rather than a per-target
fingerprint pin. Require NLA and reject domain-qualified account identities
for this local-account scope. Trust behavior must be demonstrated with negative
tests before claiming Windows RDP acceptance.

Provision unique gateway resources for each grant, with admission expiry. Revoke
and expiry must prevent reconnection and terminate established SSH/RDP sessions;
merely closing a client window is not sufficient evidence. Retain durable retry
state on failure. Disconnecting leaves the grant usable until expiry/revocation.
Gateway-session termination is distinct from logging off all background Windows
processes; the initial existing-account model does not promise Windows account
deletion or rollback of disconnected desktop application state.

## API, CLI and migration

Extend shared request/response models with `windows`, `rdp` and Linux standard/admin
roles while preserving network-device readonly/operator/admin policy. Validate
transport-specific credentials, connection data and inventory permissions. Do not
require an SSH public key for an RDP-only grant. Keep gateway secrets separate
from ordinary grant status and schema examples. Include transport and role in
idempotency comparisons. Preserve authorization before serving a retry.

Support multiple transport endpoints on one target without duplicating actor or
account identities. Keep existing Linux and device grant IDs, state volumes,
resource markers and cleanup snapshots. Legacy `ubuntu` grants may be drained
and cleaned up; they must not create new native-account sessions after target
migration. Document the explicit target cutover and avoid silent privilege policy
upgrades. The single-process-per-database deployment limit remains.

## Acceptance environment and evidence

Add a Windows Server target and repeatable bootstrap to the lab acceptance
configuration. Use an x64 Windows Server evaluation image obtained from Microsoft;
validate current image requirements before fixing version or disk size. A sparse
virtual disk must meet the guest requirement, even if its host allocation starts
smaller. On this ARM Mac, x64 emulation is a performance constraint; an existing
reachable x64 lab host can run the same acceptance suite. Do not substitute a
Windows 11 run for Windows Server acceptance.

The current filesystem reports about 113 GiB free, but check space again before
image acquisition. Preserve the Linux lab and existing target data. Record the
actual Windows image/version, architecture, VM settings, trust setup and logs.
If an image or reachable target is unavailable, report that limitation without
claiming live acceptance.

Required tests include:

- Linux helper ownership validation, name collisions/reserved names, safe JSON
  handling, repeated operations, partial provisioning and restart recovery.
- Standard privilege denials and admin sudo; concurrent same-role grants,
  conflicting-role rejection, alias sharing and final-account deletion.
- Missing/invalid authenticated actor names, caller spoofing, policy denials,
  legacy database cleanup and idempotency conflicts.
- Real Linux SSH login with the actor account; denial of native privileged
  logins and interactive `latch` access; expiry and explicit revocation while
  sessions are established; cleanup recovery after a target outage.
- Windows local SSH and native RDP, NLA, wrong credentials, incorrect server trust,
  direct-path restrictions, domain-controller rejection, reconnect denial and
  established-session termination on expiry/revocation.
- Windows transport selection on the same target, native-client handling,
  secret-safe responses/logging and persisted cleanup recovery.
- Existing network-device regression and regenerated OpenAPI consistency.

Update general guides, lab runbooks, definitions and validation status only as
behavior is implemented and evidenced. Record remaining production decisions
separately from lab capability acceptance.

## Sources

- [Warpgate native RDP](https://warpgate.null.page/targets/rdp/).
- [Pinned Warpgate 0.30.2 release](https://github.com/warp-tech/warpgate/releases/tag/v0.30.2).
- [Pinned RDP target schema](https://github.com/warp-tech/warpgate/blob/v0.30.2/warpgate-common/src/config/target.rs).
- [Pinned RDP TLS verification](https://github.com/warp-tech/warpgate/blob/v0.30.2/warpgate-protocol-rdp/src/client/tls.rs).
- [Pinned SSH certificate generation](https://github.com/warp-tech/warpgate/blob/v0.30.2/warpgate-protocol-ssh/src/client/certificate.rs).
- [Microsoft Windows Server requirements](https://learn.microsoft.com/en-us/windows-server/get-started/hardware-requirements).
- [Microsoft Windows Server 2025 evaluation](https://www.microsoft.com/en-us/evalcenter/download-windows-server-2025).
- [Open OS account strategy](../../decisions/os-account-strategy.md).
- [Open CA scope](../../decisions/certificate-authority-scope.md).

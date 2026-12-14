# Linux vendor data and Windows config-drive user data

Latch uses one set of shared provisioning renderers with two delivery contracts:
Linux cloud-init consumes Nova vendor data; stock Windows Cloudbase-Init executes
self-contained PowerShell supplied as config-drive **user data**. Grant APIs
subsequently manage access. Delivery alone does not prove guest configuration:
verify the delivered payload and fresh first-boot result before admitting a target.

Nova can provision either a VM or an Ironic-backed bare-metal node. The Windows
procedure below uses `openstack server create --use-config-drive` for both and
does not require an HTTP metadata service. Standalone Ironic deployment without
Nova is outside this runbook; existing machines need an equivalent trusted
provisioning path. Network devices use their own provisioning workflow.

## Delivery contract and trust

Nova calls `POST /v1/vendor-data` on the vendor-data API with its instance context:

```json
{
  "instance-id": "11111111-1111-4111-8111-111111111111",
  "project-id": "22222222-2222-4222-8222-222222222222",
  "image-id": "33333333-3333-4333-8333-333333333333",
  "hostname": "target-01",
  "metadata": {},
  "user-data": null
}
```

The API response is a **JSON string containing a script**, not an object. Nova
wraps that string under the DynamicJSON target name `cloud-init`:

```json
{"cloud-init": "#cloud-config\n..."}
```

Linux cloud-init consumes this `openstack/latest/vendor_data2.json` envelope
through a config drive or the metadata service. The target name must remain
`cloud-init`. See [Nova's vendor-data contract](https://docs.openstack.org/nova/latest/admin/vendordata.html).

For a trusted Windows image-ID mapping the API still publishes marked Windows
PowerShell under the same key. **Stock Cloudbase-Init does not consume this
Windows `vendor_data2.json` payload.** Instead, the operator runs
[render-user-data.py](../../scripts/windows/render-user-data.py) against the same
trusted profile map and shared Windows renderer. Pass its self-contained output
as Nova `--user-data` with `--use-config-drive`. Stock `ConfigDriveService` reads
`openstack/latest/user_data`, and elevated `UserDataPlugin` executes its
`#ps1_sysnative` PowerShell directly. There is no guest fetch bridge, custom
plugin, image-installed Latch code or HTTP metadata requirement.

Only operator-managed profiles select privileged Windows policy. Tenant
`metadata`, `user-data` fields in the vendor-data API request and hostname cannot
choose a profile, supply credentials or override CA/SSH/firewall policy. An
unmapped image gets Linux vendor data from the API; the Windows user-data
renderer requires an explicitly mapped image ID and rejects missing mappings.

The current API has no public authentication layer and no signing credential.
Restrict its listener to authorized Nova/service-management callers. Protect
profile files, rendered user data, Nova requests and config-drive delivery as
provisioning trust boundaries; production network/authentication requirements
remain part of [D001](../decisions/network-requirements.md). API vendor data
and Windows CLI user data contain public configuration only: no account passwords,
private keys, PFX bundles, passphrases or bearer tokens. Bootstrap leaves RDP
settings unchanged and succeeds with RDP disabled. Latch validates local RDP
readiness when an actor requests an RDP grant.

## Nova and service configuration

The lab's [Nova configuration editor](../../guest/vendor_data_config.py) manages:

```ini
[api]
vendordata_providers = StaticJSON,DynamicJSON
vendordata_dynamic_targets = cloud-init@http://127.0.0.1:8300/v1/vendor-data
vendordata_dynamic_connect_timeout = 3
vendordata_dynamic_read_timeout = 5
vendordata_dynamic_failure_fatal = true
```

`StaticJSON` is retained without a configured JSON file, yielding an empty legacy
`vendor_data.json`. DynamicJSON carries the current payload. The loopback URL
above is lab placement: use a reachable protected service endpoint in another
environment. Configure the Nova metadata/API services for HTTP delivery and the
compute services that generate config drives. The lab updates both `nova.conf`
and `nova-cpu.conf` and restarts `n-api-meta`/`n-cpu` through its runbook.

| Vendor-data API setting | Meaning |
| --- | --- |
| `OPENBAO_ADDR` | Public SSH CA source for Linux provisioning and readiness. |
| `LATCH_PROFILE_REVISION` | Operator revision, 1–64 letters, digits, `.`, `_` or `-`; default `openbao-v1`. |
| `LATCH_WINDOWS_PROFILES_FILE` | Operator-owned JSON mapping image UUIDs to Windows profiles; `{}` disables Windows selection. |

Compose mounts `config/windows` read-only into the vendor-data service and reads
`/config/windows/profiles.json`. Rebuild the vendor-data image after changing the
embedded helper or PowerShell bootstrap; restart after changing the profile map.
`/health/ready` checks CA availability and returns the Linux profile revision and
public CA fingerprint. It is not a Windows target readiness probe.

Config drives are snapshots created during instance provisioning. Changing the
API, CA or profile revision does not update an existing drive or rerun guest
initialization. Use an explicit migration/reprovisioning plan. A revision is an
inspection marker, not a remote execution mechanism or automatic rollback.

## Linux guest contract

The current renderer targets Ubuntu-style Linux images with cloud-init,
OpenSSH, Python 3, sudo, user/group management tools and process termination
utilities. Validate another distribution before enabling it. A new image must
allow cloud-init to process OpenStack vendor data, initialize only once per
instance and reach the configured time source. The current time source
`100.64.10.1` is a lab value that must be adapted for another environment.

The shared renderer [cloud_init.py](../../latch_common/cloud_init.py) installs:

| Artifact | Owner/mode and purpose |
| --- | --- |
| `latch` local account | Password locked, member of `latch-management`; SSH is constrained to the account-management forced command. Actors cannot request this username. |
| `latch-actors` group | Identifies managed actor accounts for certificate admission. |
| `/usr/local/libexec/latch-accounts` | Root-owned `0755` helper implementing bounded JSON `ensure`/`release` and SSH principal admission. |
| `/etc/sudoers.d/latch-accounts` | Root-owned `0440`; permits `latch` to invoke only the helper with no command-line arguments. |
| `/etc/ssh/latch-user-ca.pub` | Root-owned public OpenBao SSH CA key. |
| `/etc/ssh/sshd_config.d/00-latch-certificates.conf` | Root-owned SSH CA, forced-command and exact live-grant principal policy; validate the effective configuration on the image. |
| `/etc/systemd/timesyncd.conf.d/latch.conf` | Lab time synchronization configuration. |
| `/etc/latch/bootstrap.json` | Dynamic renderer marker: schema version 1, profile revision and SSH CA fingerprint, mode `0644`. |

The static [target-cloud-init.py](../../guest/target-cloud-init.py) renderer shares
the base Linux configuration; the dynamic API additionally appends the bootstrap
marker. Neither contains a CA private key or creates an actor account at boot.

On a grant, the OS adapter first persists an account lease, opens the required
network path, and uses pinned SSH through Warpgate to the restricted `latch`
identity. A separate `latch-bootstrap` signer role issues short-lived management
certificates. The helper creates the actor-name-derived account and assigns
`standard` (no sudo) or `admin` (full sudo). The gateway's actor certificate must
match an unexpired lease and its signed key ID. Root/admin/ubuntu/latch are
reserved actor names; direct native account login is not the actor workflow.

On revoke/expiry, admission and sessions close before account release. Same-role
overlapping grants share an account; only the final effective lease deletes it.
Conflicting roles are rejected. Retained, root-protected home files and a durable
name/UID reservation prevent another actor inheriting files. Account cleanup
failures retain `cleanup_pending` and the required network path for retries.
See [Linux access](server-access.md) for account naming and lifecycle details.

The image bootstrap alone does not remove every pre-existing cloud account or
operator key. Before making a legacy target eligible, follow the explicit
[lab cutover](../lab/vendor-data-cutover.md), verify the management path, remove
unwanted legacy admission and enable `account_mode: temporary` in trusted
inventory. Existing `legacy` targets remain cleanable but reject new grants.

## Windows guest contract

Use a standalone or member Windows target with Windows PowerShell 5.1 or later
and stock Cloudbase-Init already supporting OpenStack
`ConfigDriveService` and elevated `UserDataPlugin`. Verify those standard image
capabilities and config-drive device support; no custom plugin, image-installed
Latch extension or Cloudbase-Init configuration change is required. See the
[stock config-drive service](https://cloudbase-init.readthedocs.io/en/latest/services.html#openstack-configuration-drive)
and [PowerShell user-data handling](https://cloudbase-init.readthedocs.io/en/latest/userdata.html#powershell).
Nova-backed Ironic nodes use this same config-drive procedure without HTTP metadata.
Standalone Ironic deployment without Nova is outside this runbook.

OpenSSH Server must be present or installable from an available capability source.
See [Microsoft's installation instructions](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse).
Domain controllers lack the local account database required by this integration
and are unsupported. Windows Server acceptance remains distinct from the
Windows 11 Arm lab target; record the actual edition and architecture tested.
Cloudbase-Init's default `CreateUserPlugin` creates an administrator before user
data; its username must differ from `latch` and any actor login. A retained
legacy `account_name`, such as `latch_access`, is only a cleanup marker for an
owned old standing SSH login; it is not a new actor account. Bootstrap refuses
to adopt unmanaged accounts.
Other first-boot plugins must not reset managed accounts, CA policy, certificate
binding or firewall restrictions.

Before launching:

1. Copy [profiles.example.json](../../config/windows/profiles.example.json) to the
   operator-owned profile map. Set its image UUID, SSH **public** CA key,
   gateway/management source CIDRs. Configure the actual RDP endpoint identity
   separately in trusted OS inventory if RDP will be offered.
   No fixed local-account password or `credential_file` is accepted. Bootstrap
   generates and discards internal passwords for the CA-only SSH accounts;
   those values are not used for authentication or delivered to actors.
2. If RDP access is required, enable and configure it through the target's normal
   management process before requesting an RDP grant; this is optional for
   bootstrap and SSH access. RDP access needs a running
   `TermService`, an RDP listener requiring NLA and TLS with high encryption,
   and firewall/routing policy permitting the regional gateways. Restrict target
   management access to Latch and explicitly approved management/break-glass systems.
   Bind a current CA-issued certificate from `LocalMachine\My`, with Server
   Authentication EKU, a private key readable by the RDP service and a SAN matching
   the actual gateway-to-target endpoint. A DNS host requires a DNS SAN; a DNAT
   FIP such as `100.64.10.121` requires that exact typed IP SAN. A textual IP DNS
   SAN is insufficient; there is no TLS-name override. Install target/gateway
   chain trust independently. Runtime checks inspect the certificate actually
   bound to the listener and compare its SAN with the trusted inventory endpoint.
   Latch checks local RDP readiness on RDP grant requests; bootstrap does not
   require it. Disabled or misconfigured RDP is reported to the actor by the CLI.
   Latch does not issue, import or bind certificates, configure RDP services or
   alter RDP firewall rules during bootstrap or actor grants. The separate
   [lab-only RDP setup action](../lab/windows-access.md#enable-rdp-explicitly-in-the-local-lab)
   requires explicit target opt-in and is outside this provisioning contract.
   See [Microsoft's listener certificate guidance](https://learn.microsoft.com/en-us/troubleshoot/windows-server/remote/remote-desktop-listener-certificate-configurations).
3. Verify `ConfigDriveService` can read the drive on the chosen VM/Ironic node
   and `UserDataPlugin` runs elevated. The Nova/Ironic deployment must attach
   or write a config drive in a format that the stock image supports.
4. Independently configure trusted routing, the target SSH host-key pin and RDP
   issuing-CA trust at Warpgate. The script does not configure gateway trust or
   turn an unverified first SSH connection into a trusted pin.

Generate self-contained, public-only user data from the repository root, then
launch. RDP may remain disabled while bootstrap prepares SSH and account
management. Replace all placeholders and use the same image UUID in rendering
and server creation:

```sh
mkdir -p .state
python3 scripts/windows/render-user-data.py \
  --profiles config/windows/profiles.json \
  --image-id 33333333-3333-4333-8333-333333333333 \
  --revision openbao-v1 \
  --output .state/windows-user-data.ps1 && \
openstack server create \
  --image 33333333-3333-4333-8333-333333333333 \
  --flavor WINDOWS_SERVER_OR_BAREMETAL_FLAVOR \
  --network TARGET_NETWORK_ID \
  --use-config-drive \
  --user-data .state/windows-user-data.ps1 \
  WINDOWS_SERVER_NAME
```

The `&&` prevents launch after rendering fails. The output directory must exist;
output is a newly created mode `0600` file, and existing paths are refused. Use a
fresh filename on rerender and change `--user-data` to match. `--revision` defaults
to `openbao-v1`. The CLI uses the same profile validator and
`latch_common.windows.render_windows` renderer as the API, without fetching
metadata or maintaining a second bootstrap implementation. Use a Nova bare-metal
flavor for Ironic; see [Nova config-drive integration](https://docs.openstack.org/ironic/latest/install/configdrive.html).

The renderer accepts no RDP certificate, private-key or passphrase files. The
former `--rdp-pfx-file`, `--rdp-pfx-password-file` and `--rdp-ca-file` options are
removed, as is the `ca_certificate_path` profile field. Provision RDP service,
certificate binding, private-key permissions, chain trust and firewall policy
through the target's existing management process. No Latch SSH CA private key or
RDP account password is embedded. Protect launch-artifact integrity even though
its contents are public configuration. Per-target endpoint identity/profile
selection remains an operator responsibility; the fixed image-ID map alone is
not zero-touch fleet provisioning.

The profile has these fields; unknown fields, inline account passwords and the
removed `credential_file` reject:

| Field | Meaning |
| --- | --- |
| `account_name` | Optional legacy cleanup marker, distinct from `latch`: disable the previously owned standing SSH login. New actor logins derive from actor identity, not this value. |
| `ssh_ca_public_key` | Required OpenSSH SSH user CA public key; never its private key. |
| `gateway_sources` | Required explicit gateway IPs/CIDRs allowed through managed SSH policy; unrestricted sources reject. RDP firewall scope is configured externally. |
| `management_sources` | Required nonempty IPs/CIDRs for restricted management SSH. These do not configure RDP access. |
| `rdp_dns_name` | Optional legacy profile field, validated only when supplied. It is not needed for bootstrap. RDP admission uses the actual endpoint from trusted OS inventory for certificate identity checks. |
| `rdp_certificate_thumbprint` | Optional legacy profile field, validated only when supplied. Bootstrap does not require an RDP certificate; RDP admission checks the certificate actually bound to the listener. |

Stock Cloudbase-Init executes the marked self-contained PowerShell from config-drive
`user_data`. The payload embeds the shared [bootstrap](../../scripts/windows/bootstrap.ps1)
and restricted account helper. Bootstrap creates explicitly owned local identities,
configures CA-only OpenSSH and the managed SSH actor group, restricts `latch` to
its forced helper, and omits RDP membership for management and temporary SSH
actor identities. SSH actor account setup also removes Administrator membership.
This is group-membership enforcement, not an explicit deny-RDP logon right;
review local/GPO logon rights for additional entitlements. Bootstrap starts
`sshd` and replaces the built-in SSH rule with scoped Latch SSH admission.
Additional enabled inbound allow rules overlapping TCP 22 fail validation and
require review. RDP readiness is checked only when RDP access is requested:
enabled RDP, running service, NLA/TLS/high encryption, certificate binding,
current certificate/key, Server Authentication EKU, endpoint SAN and local chain
trust. Failure is reported to the actor and does not trigger an RDP repair.
RDP firewall rules, service private-key permissions, GPO, gateway trust and end-to-end reachability
require independent verification.

The management helper is installed at
`C:\ProgramData\Latch\WindowsAccess\accounts.ps1`, with protected lease state in
`C:\ProgramData\Latch\RdpLeases` for RDP, with protected SSH actor-lease state
managed by the same helper. A minute SYSTEM task sweeps expired managed SSH/RDP
accounts. SSH and RDP grants share the same temporary Identity-named standard
local account, with independent transport leases. RDP admission checks local
readiness before enabling the actor's RDP membership. Overlapping RDP grants
share a temporary upstream password, which is never delivered to the actor.
Immutable actor ID owns the durable name mapping. Final RDP-lease cleanup logs
off the account's desktop sessions and removes RDP membership; final cleanup
across both transports deletes the owned account. API/gateway cleanup immediately
attempts to remove admission and sessions, then target cleanup; failed work is retried. A target outage can delay
confirmed cleanup, so neither sweep nor retry interval is an absolute deadline.

The payload writes a revision marker under `C:\ProgramData\Latch`. Invalid
CA/certificate, unsupported OS/DC, unmanaged account, ACL or script failures leave
provisioning unsuccessful. Cloudbase-Init can still mark ordinary exit-code-1
user data DONE; that status is not success and no automatic retry is guaranteed.
Diagnose protected logs/console; do not erase ownership markers to bypass refusal.

## Verification and failure handling

Before admitting a Linux target:

```sh
cloud-init status --wait --long
sudo cat /etc/latch/bootstrap.json
sudo sshd -t
sudo stat /usr/local/libexec/latch-accounts /etc/sudoers.d/latch-accounts
getent passwd latch
```

Confirm the CA fingerprint against the public signer, effective forced-command
policy, gateway host-key pin and time synchronization. Run a standard grant and
an admin grant separately, overlapping same-role grants, revoke/expiry and final
account deletion. Verify native administrative accounts cannot be reached through
actor grants. Bootstrap status alone does not establish grant lifecycle coverage.

Before admitting a Windows target, inspect protected Cloudbase-Init execution
logs and a **fresh** `C:\ProgramData\Latch\bootstrap.json` matching this launch
and expected profile revision. A stale marker or user-data DONE status is not
proof of success. Then run `bootstrap.ps1 -ValidateOnly` with the same non-secret
parameters from a trusted elevated console. Verify owned account SIDs, the
standard SSH account's group/RDP restrictions, CA-only SSH, forced helper,
minute SYSTEM sweep, `sshd -t` and scoped SSH firewall. For RDP access, also verify
certificate binding, NLA and TLS; a successful bootstrap does not certify RDP
readiness. Obtain the
SSH host key through a trusted console/image pipeline; do not trust an unauthenticated
first connection. Run [Windows acceptance](../lab/windows-access.md) for real SSH
and native RDP, overlapping grant accounts, revoke/expiry logoff and account
deletion, cleanup recovery/sweep, incorrect certificate/TLS trust and direct-path
denial. Offline renderer tests do not establish successful Windows first boot.

For failures, distinguish API/CA health, Nova delivery, guest consumption and
subsequent grant management. Do not replace a failing response with an empty
success or disable host-key/TLS checks. A failed first boot may already have
changed services or created an owned account: use the console and protected
ownership state for repair. Snapshot or reprovision deliberately; changing a
config drive or completion marker is not an automatic rollback or retry.

Implementation entry points: [API](../../latch_api/app.py),
[Linux renderer](../../latch_api/profiles.py),
[Windows renderer](../../latch_common/windows.py),
[Windows user-data renderer CLI](../../scripts/windows/render-user-data.py),
[Nova editor](../../guest/vendor_data_config.py). Validation evidence is recorded
in [current status](../validation/status.md); historical provisioning runs do not
prove the new Windows path.

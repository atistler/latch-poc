# Windows acceptance target

This runbook adds a real Windows target to the lab's OS inventory. The
[inventory template](../../config/windows/inventory.example.json) describes a
target configuration, **not a deployed VM or successful acceptance result**.
Use a reachable Windows edition that supports incoming RDP when desktop access
is required. The Apple Silicon lab is moving to Windows 11 Arm; the recorded
Server 2025 x64 results below describe the previous target. Domain controllers
are unsupported because this workflow requires local accounts. The image
preparation examples below do not automatically download or create a VM.

The [2026-12-09 deployment report](../validation/reports/2026-12-09-windows-ssh.md)
records a deployed local target, `win-server-2025`, with real Identity-backed,
recorded SSH through the gateway. It includes local VM lifecycle commands and
the exact-IP OpenSSH compatibility workaround. The
[RDP account report](../validation/reports/2026-12-10-windows-rdp-accounts.md)
records a usable native RDP desktop as `adam2444` and concurrent SSH with the
same SID. The full lifecycle matrix and RDP recording playback remain unverified.

## Prepare a Windows image

For the Apple Silicon lab, install official Windows 11 Arm media into a fresh
Arm64 image. Use the Lima host's Arm KVM acceleration, UEFI, TPM 2.0 and signed
Arm64 storage/network drivers. Verify the actual Nova guest's architecture,
KVM acceleration, UEFI and TPM before treating the image as ready. The current
Nova/libvirt stack selects firmware with Secure Boot disabled; the presence of
Microsoft-enrolled AAVMF firmware on the host does not establish Secure Boot in
the guest. Record that limitation explicitly. Use the unmodified official
installer; do not bypass setup requirements or enable test signing. An x64 disk
cannot become an Arm64 installation through format conversion. Arm deployment
and desktop acceptance are still pending; preserve the earlier x64 disk for recovery.

The following Server 2025 example documents preparation of the earlier x64 target.
If no suitable target exists, use the official
[Microsoft Windows Server 2025 evaluation ISO or VHDX](https://www.microsoft.com/en-us/evalcenter/download-windows-server-2025).
The evaluation expires after 180 days and requires internet activation within
the first ten days to avoid automatic shutdown. Review the applicable terms;
downloading an evaluation disk does not establish a licensed production image.

The Microsoft VHDX is **not a cloud-ready image**. Converting its disk format does
not install drivers or Cloudbase-Init. Preserve the downloaded disk and prepare
a separate build copy. QEMU supports [VHDX conversion to qcow2](https://www.qemu.org/docs/master/tools/qemu-img.html):

```sh
qemu-img info --output=json Server2025.vhdx
qemu-img convert -p -f vhdx -O qcow2 Server2025.vhdx windows-build.qcow2
```

These are preparation examples, not evidence that this VHDX has booted in the
lab. Inspect its firmware/boot-controller requirements before choosing the build
VM configuration. The [OpenStack Windows image guide](https://docs.openstack.org/openstack-ansible/latest/admin/openstack-operations/building-windows-image.html)
documents the alternative ISO installation and generic preparation sequence:

1. Complete first boot through a trusted console, including license review and
   initial administrator setup. Install the signed VirtIO storage/network drivers
   appropriate to Windows Server 2025 and the final QEMU controller. Verify a
   successful boot using that controller before publishing the image.
2. Install [stock x64 Cloudbase-Init](https://cloudbase.it/cloudbase-init/).
   Configure `metadata_services=cloudbaseinit.metadata.services.configdrive.ConfigDriveService`
   and retain `cloudbaseinit.plugins.common.userdata.UserDataPlugin` in its normal
   elevated plugin sequence. The [config-drive service](https://cloudbase-init.readthedocs.io/en/latest/services.html)
   reads local metadata without HTTP; the [user-data plugin](https://cloudbase-init.readthedocs.io/en/latest/plugins.html)
   runs the supplied PowerShell. No custom Latch plugin is needed.
3. Generalize with Sysprep, shut down, and capture a private image without booting
   it again. Publish it with the verified x64 firmware, disk and network settings,
   then follow the config-drive launch procedure below.

Do not silently suppress license interaction: Microsoft's
[`AcceptEula`](https://learn.microsoft.com/en-us/windows-hardware/customize/desktop/unattend/microsoft-windows-setup-userdata-accepteula)
setting accepts terms, while [`HideEULAPage`](https://learn.microsoft.com/en-us/windows-hardware/customize/desktop/unattend/microsoft-windows-shell-setup-oobe-hideeulapage)
hides their display. Cloudbase's [stock Sysprep answer file](https://github.com/cloudbase/cloudbase-init-installer/blob/master/CloudbaseInitSetup/Unattend.xml)
hides that page and skips OOBE. Review this behavior before using its automated
Sysprep option; unattended initialization without a license step is not verified.

On Apple Silicon, an x64 guest requires QEMU software emulation (TCG), not ARM
hardware acceleration. The local x64 target has booted successfully under TCG;
commands and new-profile setup remain slow despite a verified usable RDP desktop.
Budget memory for both Windows and the running lab, plus disk space
for build, Glance and Nova copies. A suitable x64 host avoids this emulation
constraint; a native RDP client is still required for acceptance.

## Prepare the target

Use a VM or physical server with adequate installed-OS/update storage. The Linux
Lima provisioning flow does not automatically prepare Windows media or install
Windows; a separately prepared local Nova guest or remote target is suitable.
For Nova VMs or Nova-backed Ironic nodes, follow the complete
[Windows guest contract](../guides/vendor-data.md#windows-guest-contract): render
self-contained PowerShell with `scripts/windows/render-user-data.py`, then launch
with `--use-config-drive --user-data`. Stock `ConfigDriveService` and elevated
`UserDataPlugin` must already work in the image. Beyond the generic cloud image
preparation above, no Latch-specific image customization, custom plugin or HTTP
metadata is needed. Standalone Ironic is outside this
procedure. Stock Windows does not execute the API's `vendor_data2.json` envelope.

Supply the SSH **public** CA in the trusted profile, gateway/management source
CIDRs. Trusted OS inventory supplies the endpoint identity for RDP admission.
No account password is preseeded or stored in the
OS API. Bootstrap succeeds whether RDP is enabled or disabled and leaves its
settings unchanged. Before requesting RDP access, configure a running service,
NLA/TLS listener, bound trusted certificate/private key, chain trust, service
private-key permissions and source-restricted RDP firewall rules. RDP grant
requests check local readiness through SSH and the CLI reports disabled or
misconfigured RDP to the actor. The renderer accepts no PFX/passphrase
inputs; user data contains public configuration only. A fixed image-ID map
does not itself provide per-target certificate issuance or identity selection.

Prepare first-login desktop policy independently of Latch bootstrap. The local
Server 2025 target displayed diagnostic-data privacy setup for a new actor;
selecting **Required only**, then **Accept**, allowed desktop use. For ephemeral
actor profiles, an operator can configure Microsoft's
[`DisablePrivacyExperience` policy](https://learn.microsoft.com/en-us/windows/client-management/mdm/policy-csp-privacy#disableprivacyexperience)
from an elevated trusted console:

```powershell
New-Item -Path HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE -Force | Out-Null
New-ItemProperty -Path HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE `
  -Name DisablePrivacyExperience -PropertyType DWord -Value 1 -Force
```

This suppresses privacy setup for new accounts; it does not select diagnostic
data policy. Review image/domain policy and verify a fresh profile. The local
setting was applied after desktop acceptance; fresh-profile behavior with it
remains unverified. Latch bootstrap does not change this desktop policy.

For the deployed Windows OpenSSH version, use exact IPs for gateway and
management sources: CIDR entries in `AllowUsers` failed real authentication.
An exact IP retains the firewall restriction of a single-host `/32`. Broader
subnet patterns require separate Windows OpenSSH verification.

For an existing target, copy both [bootstrap.ps1](../../scripts/windows/bootstrap.ps1)
and [accounts.ps1](../../scripts/windows/accounts.ps1) into the same protected
directory. From an elevated console or independently verified management path:

```powershell
$ca = Get-Content -LiteralPath C:\Provisioning\latch-user-ca.pub -Raw
.\bootstrap.ps1 -SshCaPublicKey $ca `
  -GatewaySources 192.0.2.10 `
  -ManagementSources 192.0.2.20
```

Replace all examples with trusted values. RDP certificates and listener settings
are not prerequisites for this bootstrap. For RDP access, separately install and
bind a current trusted certificate/private key with service key access. The
Cloudbase default administrator username
must differ from `latch` and actor logins; bootstrap rejects unmanaged accounts.
Optional `-AccountName latch_access` is a migration-only cleanup marker for an
owned old standing SSH account; it creates no actor login.
OpenSSH installation may require an available Windows capability source.

Bootstrap owns a restricted management `latch` account and a managed SSH actor
group. It creates no standing actor SSH login; grants create temporary standard
actor accounts. It omits RDP group membership from management and SSH-only actors and
removes Administrator membership from SSH actors. This does not install an
explicit deny-RDP logon right; review local and domain policy for additional logon
entitlements. It installs the forced helper and minute SYSTEM sweep, configures
CA-only SSH and scopes SSH firewall rules. Additional allow rules overlapping TCP
22 fail validation and require review. RDP service, listener, certificate and
firewall configuration are externally managed; bootstrap does not require or
validate RDP readiness. RDP grant requests validate local settings and report
failures through the CLI. Verify RDP reachability, private-key permissions, GPO and
upstream firewalls independently.

Inspect a **fresh** `C:\ProgramData\Latch\bootstrap.json`, then rerun bootstrap
with `-ValidateOnly` and the same parameters. User-data DONE alone is insufficient:
ordinary exit-code-1 user data can be marked DONE and has no automatic retry
guarantee. Verify SIDs/ownership, CA-only SSH, denied interactive management login,
standard SSH/RDP restrictions, helper ACLs and scheduled sweep. Before RDP access,
separately verify certificate binding, services and effective firewall. Preserve ownership markers during repair.

## Enable RDP explicitly in the local lab

The lab provides an operator action for a selected Lima-managed Windows target
with dynamically managed Neutron networking:

```sh
latch-lab windows-enable-rdp --target WINDOWS_TARGET_ID
```

This action is separate from actor grants and ordinary Windows bootstrap. Before
using it, an operator must explicitly opt the target into lab setup by running
bootstrap from a trusted elevated console with `-EnableLabRdpSetup`,
`-LabRdpEndpoint <inventory-RDP-host>` and the normal SSH CA/source parameters.
The protected policy pins that exact inventory endpoint and TCP 3389. That switch installs a protected lab setup policy and
helper; it does not enable RDP. The default bootstrap does not authorize lab RDP
setup. This opt-in is for disposable lab targets; customer RDP configuration
remains under the customer's management process.

Revoke all outstanding Linux, Windows, Kubernetes and device grants and close
active gateway sessions before running the command; setup refuses them. The
command stops the running API services for exclusive setup, restarts the gateway
to reload certificate trust and restores the API services that were running.
This interrupts shared lab gateway availability.
It uses the pinned SSH management path and a temporary SSH DNAT rule to run the
protected helper. It enables the RDP service/listener on TCP 3389, requires
NLA, TLS and high encryption, and scopes the Windows firewall to the gateway
sources from bootstrap policy. Lab setup requires exact gateway IPv4 addresses
or `/32` sources. Overlapping broad inbound allow rules and managed/GPO RDP rules
are rejected; correct their effective policy before retrying. It creates or reuses an owned lab certificate
matching the target endpoint: RSA 3072, twelve-month validity and a non-exportable
private key. It installs the public certificate in the gateway trust store and
persists it under the gateway configuration at
`/config/windows-rdp-ca/<SHA256>.crt`, so gateway startup restores trust. No
private key is copied to the laptop or gateway. It does not create RDP DNAT or
grant actor access. Normal RDP grant requests still
validate readiness and dynamically create the gateway-only RDP path; final-grant
cleanup removes that path. The command cleans up its temporary SSH forwarding.

If setup fails, inspect its error and correct the bootstrap opt-in, supported
Windows edition, pinned SSH path or firewall policy before retrying. Partial
target configuration can remain after failure; this action is not a transaction.
Rerunning reuses an owned valid certificate. Confirm the original API services have restarted and
that temporary forwarding has been removed before proceeding.

A successful setup command is not desktop acceptance. Verify certificate trust at
the gateway, request an RDP grant, open a native client and exercise revoke/expiry
and rule cleanup using the acceptance procedure below.

## Configure Latch

1. Add the Windows template to `.state/lima/vm/inventory.json` alongside Linux
   targets. Retained `username` is compatibility state, not an actor login choice. A trusted
   `transports.ssh` endpoint/host-key pin is mandatory even for RDP-only actor
   policy because management uses SSH. Add the optional `rdp` endpoint with
   `verify_tls: true` and `nla: true`. The RDP certificate must match that
   endpoint's `host`: the example FIP `100.64.10.121` needs typed IP SAN
   `100.64.10.121`. There is no TLS-name override or separate target `management`
   object; restricted principal `latch` uses the same pinned SSH endpoint. Permissions
   independently permit `ssh`/`rdp`. Remove old `credential_file` references;
   no fixed Windows target password or secret staging file is used.
2. Configure the top-level service-reachable `management_gateway` endpoint/pin.
   The `latch` bootstrap signing principal must be permitted independently from
   actor signing. Fetch the target host key through a trusted console/provisioning
   path; do not accept an unauthenticated first connection as its pin.
3. Install the target RDP issuing CA in Warpgate's system trust store. Verify
   gateway-to-target TCP 22/3389 routing and TLS SAN/chain validation. Keep direct
   client paths blocked. For OpenStack-managed targets, supply the template's
   trusted `network` UUIDs/internal IP and reserve external SSH/RDP forwarding
   ports on the same floating IPv4 endpoint. Latch validates Nova/Neutron ownership
   and creates gateway-only rules/forwardings to internal TCP 22/3389. SSH remains
   for management while any grant needs it; the RDP path closes after its final
   grant. Without `network`, infrastructure must supply preconfigured reachability.
4. Deploy through the lab's normal configuration flow. The RDP listener defaults
   to laptop `localhost:9203` → gateway `3389` (`LAB_GATEWAY_RDP_PORT`). The
   client-facing gateway certificate must also be trusted and match `localhost`.
   It is independent of the target TLS certificate.

## Run real acceptance

Install the CLI, configure a working `tok` Racker login and a native RDP client.
From a client outside the permitted target source networks:

```sh
python3 tests/live_windows_gateway.py --run --target win-server-acceptance \
  --check-direct-denial \
  --untrusted-rdp-target win-server-untrusted-cert
```

The negative target is an operator-configured endpoint with incorrect RDP trust;
TLS verification must remain enabled. The harness does not alter that resource.
There is no fixed target-password negative fixture. Direct-path checks only
establish denial when run from outside all allowed source CIDRs.

Required evidence includes the actual Windows edition, architecture and non-DC identity; temporary actor-account
SSH creation, overlap/final-lease deletion with CA authentication and pinned host key; password/unsigned/wrong-principal
SSH denial; SSH revoke/expiry and reconnect denial; real native RDP with NLA and
both TLS boundaries; and rejection of untrusted target TLS and direct paths.
For RDP, prove overlapping same-actor grants use the same Identity-named account
and stable upstream password, and revoking one leaves the other usable. Ending
the final RDP lease must log off its Windows sessions and remove RDP membership
while preserving any SSH lease. Ending the final SSH lease must preserve any
RDP desktop. The final lease across both transports must delete the owned account.
Also verify cleanup retry/restart and
expired-account sweep with the API unavailable. For SSH, prove two same-actor grants share the temporary login,
ending one preserves the peer, and the final lease removes the login. A gateway disconnect alone does
not establish Windows logoff/account deletion. Record what the harness observes
and what requires a trusted console/manual check; do not label unobserved
requirements as passed.

The harness revokes its own grants in `finally` and reports incomplete cleanup.
Protect reports from passwords, TLS private keys and credential artifacts. Update
[validation status](../validation/status.md) only with actual evidence. An open
TCP 3389 listener, PowerShell parsing or mocked Windows commands do not establish
first boot, native desktop interoperability or target account cleanup.

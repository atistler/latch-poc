# Windows Arm deployment retry

Windows Arm deployment and live SSH/RDP acceptance remain blocked on installation
media. This report records the December 13 retry; it does not supersede the
earlier Windows Server 2025 x64 desktop evidence with an Arm success claim.

## Media

The official [Windows 11 Arm download page](https://www.microsoft.com/en-us/software-download/windows11arm64)
was reachable. Its download-link service again returned
`ErrorSettings.SentinelReject` with no download options for the English Arm64
SKU. No Windows Arm ISO was found in local Downloads, temporary staging or the
original checkout's lab state. The staged VirtIO ISO contains drivers, not a
Windows installation. No browser was available through the browser integration
to complete Microsoft's interactive download flow.

Deployment requires official Windows Arm installation media, obtained through
the public download flow or an entitled Microsoft download channel. Validate
its SHA-256 against the corresponding official release before installation.

## Live baseline

- The `latch-arm64` Lima host is running; all ten Latch containers are healthy.
- The Arm KVM probe successfully initialized a virtual CPU.
- Nova lists three existing, shut-off Linux/validation guests and no Windows
  Arm guest. No `latch-windows-target-port` exists.
- The existing floating IP `100.64.10.120` is unbound and has zero Neutron
  port-forwarding entries. The planned Windows address `100.64.10.121` is not
  allocated.
- The existing Linux `latch-ssh` security group retains gateway-only TCP 22
  ingress from `10.1.1.2/32`. This is existing Linux configuration; it was not
  removed as part of the Windows retry.

This is an idle network baseline, not evidence of Windows grant cleanup.
No Windows grants, forwarding rules or VM resources were created by this retry.

All 25 focused Python tests for Windows networking, explicit lab RDP setup,
readiness and the acceptance harness passed. These use fixtures/mocks and do not
establish live Windows connectivity.

## Remaining acceptance

After installing and bootstrapping the Arm target, follow the
[Windows acceptance runbook](../../lab/windows-access.md). Verify actual Arm64
CIM evidence and a standard actor account through gateway SSH; explicitly enable
lab RDP and open a usable native desktop with TLS and NLA. Check Neutron
forwarding and gateway-scoped security-group rules before, during and after
SSH/RDP grants. Exercise overlapping grants, explicit revoke, expiry and failed
RDP admission, including preservation of peer grants and removal after the last
lease. Verify temporary account and gateway session cleanup as well.

The current Nova firmware's Secure Boot limitation remains documented in the
runbook. No installer requirement bypass or test-signing change was attempted.

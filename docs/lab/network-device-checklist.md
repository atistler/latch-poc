# Network-device acceptance checklist

This checklist applies to the local lab. See the [definitions](../definitions/README.md)
for shared access terminology.

This checklist defines required evidence for Warpgate → freeRouter SSH →
tac_plus-ng → OpenLDAP, with temporary LDAP accounts issued by OpenBao. It is
an acceptance contract, not a passing test report. See the [current validation
status](../validation/status.md) for which checks passed on the deployed topology and what
remains unvalidated. [Historical reports](../validation/reports/network-device-history.md)
retain earlier run details and recording IDs.

Configure `tok` and internal Identity access, then run `latch-lab network-up`
followed by `latch-lab network-verify` against the deployed Lima lab. The verifier
uses real services and temporarily interrupts LDAP and TACACS+. Run it when
device sessions may be disrupted. See the [validation procedures](validation.md)
for prerequisites and the [command policy](network-device-lab.md#command-policy)
for the intended role boundaries.

| Area | Required evidence |
| --- | --- |
| User authentication | Valid Racker tokens succeed; missing, expired and non-Racker tokens fail. An Identity outage blocks protected operations. One user cannot inspect or revoke another user's grant. These checks supplement the device harness; do not assume every row is automated. |
| LDAP lifecycle | Unique leased accounts, role groups, password authentication, expiry and explicit revocation |
| Gateway access | Real SSH through Warpgate with a pinned device host key and no direct device host port |
| Readonly commands | Reading running configuration, diagnostics and outbound connections succeed. Configuration changes, saves, reloads, file operations and shell access fail. Output redirection, pastebin and record options also fail. |
| Operator commands | Changing and clearing the `loopback99` description, navigation and saves succeed. AAA, accounts, management access, crypto, aliases, scripts, schedulers, processes, other interfaces, routing, addresses, VRFs and shutdown changes fail. Configuration-mode `do`, `show`, editor and commit also fail. Standalone sleep, reload, file operations and shell access fail. |
| Admin commands | A harmless command reserved for admin succeeds and fails for the other roles. |
| Dependency failure | LDAP and TACACS+ outages deny affected login and command checks instead of falling back to permissive local access. Restored services recover. |
| Grant lifecycle | Revoke and expiry reject new access and terminate managed active sessions |
| Session evidence | Recorded session output contains a known marker; recordings remain readable after gateway restart |
| Persistence | Device host key, trusted inventory and existing grants survive appropriate service restarts |
| Existing VM path | `latch-lab verify` still passes Neutron isolation, certificate policy and recorded server access |

A healthy container or passing offline tests alone does not establish these
outcomes. Review the verifier output and recording evidence before marking a
live run complete.

The original agent task/ownership log is retained in the
[implementation archive](../archive/plans/network-open-source-implementation.md).

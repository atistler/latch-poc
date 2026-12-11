# Current validation status

The [Windows RDP account report](reports/2026-12-10-windows-rdp-accounts.md)
records real Identity authentication, a usable native RDP desktop as `adam2444`
and concurrent SSH with the same account SID. Gateway expiry closed both observed
RDP sessions within a quarter second; all grants completed cleanup with no retained
credential files. The full Windows lifecycle matrix and RDP recording playback
remain unverified. The report separates this acceptance from earlier failed runs.
The isolated Windows branch ran 479 Python tests (473 passed, six skipped) and
36 passing PowerShell account checks.

The [Windows SSH deployment report](reports/2026-12-09-windows-ssh.md) records
Windows Server 2025 first boot, CA-only SSH through pinned gateway/target keys,
a temporary standard actor, replayable SSH recording and completed grant cleanup.
This and the later RDP report supersede the older Identity-token and local Windows
connectivity limitations below. Cloud-image/config-drive deployment and the full
Windows lifecycle matrix remain pending.

The [preconfigured Windows RDP report](reports/2026-12-07-preconfigured-windows-rdp.md)
records the bootstrap contract: RDP is externally configured and checked read-only;
config-drive PFX delivery is removed. See the newer desktop report for live results.

The [2026-12-05 CLI and live-acceptance report](reports/2026-12-05-cli-and-live-acceptance.md)
records the earlier CLI/live checks: the `latch`/`latch-lab` split was built, installed and
checked from outside the checkout; 472 offline tests ran, with 466 passed and six
skipped. Live OpenStack health and a separate Linux config-drive first boot
passed. A synthetic-actor component run established overlapping Linux SSH sessions
and preserved them across API restart, but complete lifecycle acceptance remains
unproven after a cleanup failure in a harness using concurrent coordinators.
Valid internal Identity authentication is still blocked by
the token preflight. Official Windows Server evaluation media is downloaded, but
image preparation and live Windows SSH/RDP acceptance remain pending.

The latest OS-access implementation was checked on 2026-12-04 with the offline
suite and disposable real OpenBao/OpenSSH/Warpgate integration fixtures. See the
[OS-access validation report](reports/2026-12-04-os-access.md) for exact coverage
and remaining acceptance requirements. Real Windows first boot, CA-only SSH and native RDP,
temporary SSH/RDP account cleanup/sweep, and the updated full Lima/Nova/Identity
workflow are not yet live validated. Current Windows uses CA-only SSH and
per-grant temporary RDP accounts; earlier fixed-password evidence does not validate
this design. Optional OpenStack-managed Windows networking and bootstrap's
read-only validation of preconfigured RDP also require real target acceptance.
RDP listener, certificate and firewall provisioning are external prerequisites;
config-drive PFX delivery is no longer supported.

The following dated results describe earlier deployed versions. They establish
historical evidence only, not acceptance of subsequent code changes.

## Internal Identity authentication

The current access APIs require `X-Auth-Token` validation through internal
Rackspace Identity and the exact `Racker` role; the CLI requires `tok`.
Both local access API containers were rebuilt and recreated with this requirement.
Live checks against both containers passed: public liveness, HTTP 401 for missing
tokens, obsolete bearer credentials and invalid tokens, and the updated OpenAPI
security scheme. Invalid-token validation reached internal Identity from both
containers.
The internal Identity endpoint was reachable from the laptop (an unauthenticated
probe returned HTTP 401). The noninteractive `tok` command could not obtain a token;
no valid Racker login is claimed. The older live results below used the previous
authentication path and do not establish acceptance of this change. Live
authentication acceptance requires
configured `tok` Racker credentials and HTTPS connectivity from both access API
containers to internal Identity. Missing/expired tokens, valid non-Racker tokens,
Identity outages and cross-user grant isolation must be checked against this
flow. See [API authentication](../reference/api.md#actor-authentication).

## Offline checks

The 2026-11-17 suite ran 232 tests: 231 passed and one certificate integration
test was skipped. That test requires its real OpenBao/OpenSSH container harness.
Coverage includes internal token validation, exact role checks, expiry, outage
handling, rejection of old bearer credentials, per-user ownership and CLI token
transport. The earlier 2026-11-16 run had the same counts; its log is
`/tmp/latch-identity-unit.log`.
See [validation procedures](README.md) for commands and prerequisites.

## Server access

The historical post-routing `latch verify` regression (now `latch-lab verify`) passed ARM64 KVM, live Neutron forwarding,
network isolation, gateway-only provider access, valid SSH certificates, signing
limits, and rejection of unsigned, wrong-principal and expired credentials. A real
SSH session produced decoded recording `be796c9b-7122-48cd-9edf-9c0d02312bda`.
The local log was `/tmp/latch-routed-server-verify.log`.

The full API-managed server lifecycle last passed at **2026-11-04T15:58:51Z**, before
the device routing changes. It covered concurrent grants and shared forwarding,
independent revocation, API restart recovery, recordings, final-grant cleanup,
active expiry and reconciliation after API outage. Its local report is
`.state/lima/server-verification.json`. This full harness has not been rerun for
the routed-device topology.

## Network-device access

**Partial acceptance; the full routed-device suite has not passed.**

The latest routed run passed:

- Route/interface checks and default-deny forwarding without forwarded NAT.
- Warpgate to device SSH, device to TACACS+, and TACACS+ to LDAP connectivity.
- Denial of TACACS+ to device SSH and device to LDAP traffic.
- Dynamic LDAP issuance, bind, group membership, ACL and revocation for all three roles.
- Real readonly/operator/admin SSH command policy and decoded recordings.
- Explicit revocation closing an established session and rejecting reconnection.

The suite stopped with `Host-key test baseline did not execute a real router command`.
This is an incomplete test baseline, not evidence that host-key enforcement failed.
Host-key rejection/recovery, active expiry and LDAP/TACACS+ outage checks remain
unvalidated on this routed topology. The local log is `/tmp/latch-precommit-network.log`;
older `.state/lima/network-verification.json` results must not be treated as this run.

See the [acceptance checklist](../lab/network-device-checklist.md) for required coverage and
[historical device results](reports/network-device-history.md) for earlier runs.

### Operator policy hardening

The current operator configuration allowlist permits only `loopback99`
description changes, navigation and exec saves. The router patch supplies the
current configuration scope with each TACACS+ request. AAA, accounts,
management access, configuration escapes and other configuration changes are
denied. See the [command policy](../lab/network-device-lab.md#command-policy)
before expanding this POC allowlist. Permitted diagnostics still expose
configuration output and allow outbound connections.

On 2026-11-17, `python3 tests/live_tacacs_policy.py` passed 156 real TACACS+
authorization decisions across readonly, operator and admin. The test uses
the repository's profiles in an isolated container with temporary users; it
does not exercise LDAP, the router's scope generation or SSH through Warpgate.
The separate `python3 tests/live_router_policy.py` check passed 46 real SSH
command checks on the patched router: readonly diagnostics and denials,
operator description changes and saves, denied AAA/management changes and
configuration escapes, and admin command access. It used temporary users and
an isolated internal Docker network with no published ports, then removed its
containers and network. This verifies the router's configuration scope handling;
it does not cover Identity, LDAP, Warpgate or session recording.

The patched router and TACACS+ images were built and deployed to the local lab;
both services passed their health checks. The router's existing host key still
matches trusted inventory. Full grant-to-gateway acceptance of the new policy
still requires a valid `tok` login and a fresh `latch-lab network-verify` run.

## Provisioning and platform limits

The disposable-VM Nova DynamicJSON test passed on 2026-10-30; renderer/readiness smoke
checks were recorded on 2026-11-02. See the [baseline report](reports/2026-10-30-to-2026-11-04-baseline.md).
These earlier Nova checks predate the temporary-account and Windows vendor-data
changes. The separate 2026-12-05 Linux config-drive boot verifies updated payload
delivery; full account lifecycle and Windows first boot still need live acceptance.

Physical M1/M2 hardware has not been tested; the recorded accelerated runs used an
Apple M4. M1/M2 tenant emulation remains a supported configuration path with this
validation limitation. OVN is an architectural alternative, not the deployed backend.
Direct Linux inventory now supports preconfigured physical/VM endpoints without
Nova/Neutron coordinates; live physical-target acceptance remains pending; Windows config-drive provisioning includes Nova-backed Ironic, with live bare-metal acceptance pending. Linux temporary actor accounts now support `standard` and `admin`; strict `readonly` and `operator` policies remain [proposals](../design/server-roles.md). The older `ubuntu` login results above describe historical behavior.

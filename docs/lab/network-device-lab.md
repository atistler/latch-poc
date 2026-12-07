# Network-device access in the local lab

This runbook describes the local routed network-device lab. See the [lab index](README.md) for environment scope.

Network-device access is a standard Latch feature. This lab uses freeRouter as
the SSH device, so you can test access without an appliance image or license.
Warpgate records the SSH session and supplies a temporary password. The device
asks **tac_plus-ng**, its TACACS+ server, to validate the login and authorize
each command. TACACS+ is the protocol used between the device and that server.
OpenBao creates the temporary account in OpenLDAP, the directory that stores
users and role groups. No Latch agent runs on the device.

The lab runs two separate OpenBao services: one signs server SSH certificates;
`ldap-openbao` creates and revokes device accounts. Device access does not
replace or share the server CA's signing credentials.

## Production AAA direction

**AAA** means authentication, authorization and accounting: checking who logged
in, deciding what they may do and recording their activity. The POC uses
tac_plus-ng as a local substitute for Cisco ISE. The intended
production deployment uses Cisco ISE to meet the organization's AAA policy and
compliance requirements; that integration has not been implemented or validated
by this lab. Product selection alone does not establish compliance. LDAP account
lookup, role mapping, command authorization, accounting and failure behavior
must be verified against the deployed policies.

[Tacquito](https://github.com/facebookincubator/tacquito) is another open-source
option to evaluate. Its Go TACACS+ components could support a custom server.
Connecting it to the OpenBao-managed LDAP accounts, mapping Latch roles,
authorizing commands and verifying accounting would require custom code. It is
not the TACACS+ implementation currently deployed here.

## Build and use

Run these commands on the laptop after completing [getting started](getting-started.md).
The Lima lab must be running, `latch-lab provision` must have completed, and the
internal `tok` utility must be configured and able to reach internal Identity.

First, request a grant:

```sh
latch grant --target freertr --transport ssh --access-role readonly --ttl 300
```

Copy the response's `grant_id`, then replace `GRANT_UUID_FROM_PREVIOUS_COMMAND`
below with that value. Connect within the grant's five-minute lifetime. After
exiting the router CLI, revoke the grant:

```sh
latch connect --grant GRANT_UUID_FROM_PREVIOUS_COMMAND
latch revoke --grant GRANT_UUID_FROM_PREVIOUS_COMMAND
```

Use `operator` or `admin` instead of `readonly` to request the corresponding
policy when your inventory permissions allow it. The grant
response contains metadata and a gateway login name, never the LDAP password.
Warpgate injects that password on the outbound SSH connection and checks the
device's pinned host key. The laptop continues to use its existing gateway key.
Use the interactive CLI opened by `connect`: the pinned freeRouter SSH
implementation ignores the payload of SSH remote `exec` requests.

`latch-lab provision` starts this feature automatically. `network-up` also builds
the device containers and starts the directory foundation for maintenance,
registers the router host key through authenticated container administration,
and adds the `freertr` inventory entry. Other device entries are preserved.
`network-up` may recreate the shared gateway to apply routes, interrupting
existing SSH sessions. Run it during maintenance. Generated secrets remain
under ignored `.state/lima/device/` on the laptop and
private `.state/device/` inside Lima. Existing service volumes must be preserved.

## Logical architecture

![Network-device access architecture](architecture/device-access.svg)

```mermaid
flowchart LR
    U["User · OpenSSH"] -->|"Gateway key · selected SSH target"| W
    U -->|"Grant request · token from tok"| API
    API -->|"HTTPS · validate token and Racker role"| ID["Internal Identity · external service"]
    subgraph G["Gateway ingress network"]
        W["Warpgate · recorded SSH"]
    end
    subgraph M["Service management · 10.1.3.0/24"]
        API["Network device target adapter"]
        B["LDAP OpenBao · dynamic accounts"]
        L["OpenLDAP · temporary users and role groups"]
        T["tac_plus-ng · command policy"]
    end
    subgraph D["Device management · 10.1.4.0/24"]
        R["freeRouter · 10.1.4.20:22 · SSH CLI"]
    end
    API -->|"Scoped token · issue/revoke lease"| B
    B -->|"LDAPS 636 · create/delete user"| L
    API -->|"Pinned HTTPS · temporary SSH target and deadline"| W
    W -->|"Routed SSH TCP 22 · temporary password · pinned host key"| R
    R -->|"TACACS+ TCP 49 · login and command authorization"| T
    T -->|"LDAPS 636 · password bind and group lookup"| L
    W --> REC["Persistent terminal recordings"]
```

TACACS+, OpenLDAP, LDAP OpenBao and the network device target adapter use service management.
There is no separate AAA network.

Warpgate reaches freeRouter at `10.1.4.20:22` from management IP `10.1.3.10`.
The device reaches tac_plus-ng at `10.1.3.21:49`; TACACS+ and LDAP remain on
service management. The path uses ordinary routing, without NAT or Neutron
floating-IP forwarding. It adds no laptop-published ports.

The `device-router` container has `10.1.3.253` on service management and
`10.1.4.1` on device management. Warpgate is not attached to the device subnet.
Static routes establish both request and return paths:

| Endpoint | Destination | Next hop |
| --- | --- | --- |
| Warpgate `10.1.3.10` | `10.1.4.0/24` | `10.1.3.253` |
| freeRouter `10.1.4.20` | `10.1.3.0/24` | `10.1.4.1` |
| TACACS+ `10.1.3.21` | `10.1.4.0/24` | `10.1.3.253` |

The lab router permits Warpgate-to-freeRouter TCP 22 and freeRouter-to-TACACS+
TCP 49, plus replies, and rejects other forwarded traffic. This router is lab
infrastructure; a deployed environment can supply the same routes and policy
through its existing network. Other service addresses remain dynamically
allocated. TACACS+ shared-secret protection is not TLS; keep this path private.

## Command policy

The LDAP account role determines the TACACS+ command policy:

| Role | Permitted commands | Denied commands |
| --- | --- | --- |
| `readonly` | Operational diagnostics and outbound connections: `show` (including `show running-config`), `ping`, `traceroute`, `mtr`, `telnet`, `ssh`, `whois`, `lookup`, `help`, `echo` and session navigation | Configuration, saving, reload, file operations, shell access, output `redirect`/`pastebin` and `record` options |
| `operator` | Everything in `readonly`; `configure terminal`; enter `interface loopback99`, set or clear its description, and leave configuration; `write`, `write memory` or `write terminal` | All other configuration changes, including AAA, accounts and management access; configuration-mode `do`, `show`, editor and commit; standalone exec `sleep`, reload, shell and file operations; output `redirect`/`pastebin` and `record` options |
| `admin` | All commands | No command restriction within this role |

`readonly` blocks router configuration changes but permits diagnostics that
send traffic and open outbound connections. Latch does not apply the device's
command policy to a second system reached through `ssh` or `telnet`; that
system needs its own access controls. Telnet also sends its traffic without
encryption. `show running-config` can expose sensitive configuration without
redacting secrets.

The policy lives in [config/network/tacacs.cfg](../../config/network/tacacs.cfg);
changes require rebuilding the TACACS image. Inventory and caller permissions
must both allow the requested role. SSH admission and permission to run each
CLI command are separate checks.
No local login fallback is configured.

All three roles receive device privilege level `15` when opening the shell.
That number alone does not describe their effective permissions: the device
must still obtain TACACS+ approval for each command. Keep command authorization
enabled and verify actual permitted and denied commands when changing policy.

The pinned freeRouter build applies
`containers/freertr-authorization.patch` so configuration-mode TACACS+ requests
carry `service=latch-config`; exec requests retain `service=shell`. This lets
TACACS+ distinguish a command entered in configuration mode from an identically
named command at the normal prompt. The TACACS+ policy also accepts freeRouter's
empty `cmd-arg` attribute on configuration requests. The patch prepends the
router's current configuration scope to the command sent for authorization:
for example, `global interface loopback99` or
`interface loopback99 description maintenance test`. The router supplies this
scope so a bare `description` command cannot receive permission in an unrelated
configuration section.
This check depends on the patched freeRouter image. Other device platforms
need their own reviewed command policy and configuration-context handling.

The operator configuration policy denies commands unless they appear in its
allowlist. Currently it permits only the `loopback99` description workflow and
`exit`/`end` navigation. It denies AAA, local accounts, authentication enforcement,
SSH management, cryptographic keys, aliases, scripts, schedulers and processes.
It also denies routing, addresses, VRFs, shutdown state and other interfaces.
Configuration-mode `do`, `show`, editor and commit are denied because they can
run commands through other execution paths. Run permitted diagnostics from the
normal exec prompt.

This is a deliberately narrow POC: operators can demonstrate a configuration
change and save it, but cannot perform general network administration. Expand
the allowlist only after reviewing the new commands, their configuration scope
and alternate execution paths. This restriction does not remove the sensitive
configuration output and outbound-connection risks described above.

Acceptance for this role model must prove read-only running-configuration
inspection and ping while denying configuration; an operator description
change with arbitrary test text and a save; denial of security changes and
configuration escapes for the operator; and a harmless command available
only to the administrator. These checks use actual device output and recorded SSH sessions; see the
[acceptance checklist](network-device-checklist.md) and
[current validation status](../validation/status.md).

To test authorization decisions independently of Identity and device SSH, run
the following on the laptop after building the lab TACACS image:

```sh
python3 tests/live_tacacs_policy.py
```

This test starts an isolated container with the repository's TACACS+ command
profiles and temporary test users. It does not change running lab services or
prove LDAP authentication, router command handling or recorded gateway access.
Full `latch-lab network-verify` acceptance also requires a valid Identity token.

Access lasts at most five minutes. LDAP expiry blocks new authentication;
Latch's existing cleanup worker also closes Warpgate sessions and removes grant
objects. Removing an LDAP user alone does not terminate an established session.
Outages can delay session cleanup until the services recover. See the
[device lifecycle details](device-access.md) for persistent credential storage
and the local POC's administrative trust assumptions.

The router uses an RSA 3072-bit host key retained in the `network-freertr`
volume. Startup exports its public key for inventory registration; a changed
existing pin is rejected. Runtime configuration is rebuilt from the repository
on restart. An operator's interactive changes and `write memory` saves are
therefore temporary in this lab; edit the repository configuration and rebuild
for a durable lab change. The router
has no configured local login fallback. The TACACS LDAP helper validates the
directory CA, binds with the supplied user password, and requires exactly one
recognized role group. No password cache is enabled.

## Build inputs

The Dockerfiles pin source archives and verify their SHA-256 checksums:

| Component | Source revision |
| --- | --- |
| freeRouter | `653030ace15e8dad869d55c26ad9895f676b8c35` |
| tac_plus-ng | `cdf4ab87040b2a5ee449584c6d6bfda899a996ae` |

The first build downloads Linux packages, a Java runtime and source archives.
Both images build natively on ARM64. This product includes software developed
by Marc Huber (Marc.Huber@web.de). Upstream licenses are retained in the images.

The freeRouter build applies `containers/freertr-timeouts.patch` with zero fuzz
before compilation. It bounds host-stack TCP connection attempts and TACACS+
command-response inactivity to five seconds each. The pinned upstream otherwise
uses the operating system's potentially lengthy TCP connect timeout and a
three-minute command-response timeout. This change makes loss of the TACACS+
server produce a timely authorization denial; it adds no local authentication
fallback. Both the timeout and authorization patches are retained in the image
alongside the upstream license.

## Stop and recover

```sh
latch-lab network-down
latch-lab network-up
```

`network-down` stops freeRouter, TACACS+ and the device-router. It preserves
router identity and directory volumes, and leaves the network device target adapter, LDAP
OpenBao and OpenLDAP running so grant cleanup can continue. Device sessions
will fail while the router is stopped. The existing tenant VM and certificate
path remain separate. Re-run
`latch-lab verify` to verify that path after deployment.

## Validation status

`latch-lab network-verify` exercises LDAP account lifecycle and real device SSH,
including allowed and denied commands. It changes test configuration and
disrupts dependencies during failure checks; use it when no interactive test
session needs the router.

See the [current validation status](../validation/status.md) for the latest
results and outstanding checks, the [acceptance checklist](network-device-checklist.md)
for required evidence, and [dated device reports](../validation/reports/network-device-history.md)
for historical run details and recording IDs.

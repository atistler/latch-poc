# Linux target access roles

Linux grants implement two privilege choices on temporary actor-named local
accounts. These are separate from network-device `readonly`, `operator` and
`admin` roles, and from the Identity `Racker` role used for API eligibility.

## Implemented behavior

| Linux access role | Target enforcement |
| --- | --- |
| `standard` | Normal shell without sudo or privileged supplementary groups. The actor can write files and run programs with that account's permissions. |
| `admin` | Normal shell with a managed full-sudo rule. The actor can obtain root and alter local system policy. |

The CLI defaults Linux grants to `standard`; API requests require the role
explicitly. Trusted inventory must authorize the actor, target and requested
role. Neither an omitted API role nor an unknown role grants administrator access.

Accounts belong to an immutable actor ID on a physical target. Same-role grants
share the account, including grants through inventory aliases. A grant asking
for a different privilege is rejected while any earlier grant still needs
cleanup. There is no privilege union or live account upgrade: all prior grants
must close before the actor switches between standard and admin access.

The local `latch` management account accepts a forced JSON helper command only.
It is separate from actor accounts and cannot provide an interactive actor
shell. A root-owned ledger records ownership, username/UID reservations, leases
and recovery intent. Native `root`, `admin` and `ubuntu` logins, unmanaged
accounts and another actor's reserved username are rejected.

Final-grant cleanup closes gateway admission and sessions, disables the login,
kills remaining UID processes, removes managed sudo policy and deletes the
account. Homes and files remain, and the username/UID stay reserved for the same
actor. Admin access can establish root-level persistence beyond this cleanup
boundary. Recording provides evidence of terminal traffic but cannot prevent an
administrator from changing local audit or system policy.

## Deferred strict roles

Strict Linux `readonly` and bounded `operator` catalogs are deferred. The earlier
proposal was extracted from the
[server-access design](../archive/designs/2026-11-03-server-access.md).

The readonly role would provide a **strict diagnostics interface**. A normal
Linux shell without sudo still permits users to write their files and run
programs, so it cannot meet that requirement.

| Proposed role | Allowed work | How the server would enforce it |
| --- | --- | --- |
| `readonly` | Approved system status, selected logs, service status, IP/route inspection and bounded connectivity probes. | A dedicated account with no sudo. SSH always starts a root-owned dispatcher that accepts only approved commands and arguments. |
| `operator` | Approved changes, such as restarting selected application services or deploying validated application configuration. | A separate account with permission to run specific root-owned wrappers. No unrestricted sudo or arbitrary system configuration writes. |

Readonly must block arbitrary shells, file transfer, SSH forwarding, editors,
command substitution, output redirection and user-selected executables. Each
diagnostic needs limits on its arguments, output, runtime and readable paths.
Log and configuration reads can still expose secrets.

Operator must not have generic `sudo systemctl`, package-manager access, Docker
membership or permission to change SSH, sudo, identity, audit or network policy.
It must not be able to edit the service definitions, binaries or scripts that
its approved actions execute as root. Otherwise an allowed restart could run
operator-controlled code with full privileges.

Admin can change local policy after gaining root. Gateway recording provides
evidence of terminal activity, but does not prevent changes to local auditing
or guarantee a complete record of every action.

## Requirements for a future catalog

Define how any additional roles map to accounts, certificate admission and
enforcement policies. A **principal** is a name in the SSH certificate that the
server maps to an allowed login. Adding a role label to a privileged account's
certificate does not restrict its commands.

Install root-owned policies through the supported bootstrap path, without a
continuously running guest agent. Existing VMs need explicit policy installation or rebuild;
config-drive changes do not update a running VM automatically.

Preserve explicit role authorization for the actor, target and transport.
Requests must not default to admin. Audit records should link the actor, role,
target, grant, certificate identity where available, and session recording.

Before implementation, agree on the exact readonly diagnostics and operator
actions. Then test role-specific allows and denials, attempts to use a different
role's account, shell and file-transfer escapes, and ways to gain root through
operator wrappers. A smaller command interface is easier to enforce and test,
but requires a maintained catalog of supported diagnostics and changes.

See the [Linux guide](../guides/server-access.md) and
[implementation runbook](../lab/server-access.md). The
[production OS account decision](../decisions/os-account-strategy.md) remains
open; the implemented POC does not settle that decision.

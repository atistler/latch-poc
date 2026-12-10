# Latch

Latch is a privileged access management (PAM) proof of concept for Linux and
Windows operating systems, network devices and Kubernetes targets, using SSH,
native RDP and the Kubernetes API.
**Zero standing permissions is a primary goal:** actors should receive access
only for the lifetime of an authorized grant, with admission, sessions and
temporary accounts removed when access ends.

The implementation coordinates temporary actor-named Linux accounts with
standard or administrator privileges, temporary Identity-named Windows accounts
shared by SSH and RDP grants, and leased network
device credentials. Windows domain controllers, Active Directory integration
and browser RDP are outside the current scope.

Zero standing permissions describes the goal, rather than a guarantee that every
target has no persistent identity or privilege. Restricted management identities
and supporting service permissions remain; cleanup depends on available services,
and an administrator can establish
persistence outside managed resources. Local Windows first boot, SSH and native RDP authentication have been observed;
a usable desktop and the full Windows lifecycle matrix remain pending. See the
[Windows report](docs/validation/reports/2026-12-10-windows-rdp-accounts.md).

The package installs two commands: `latch` requests and uses access grants;
`latch-lab` builds, verifies and operates the local test environment. See the
[access command reference](docs/reference/commands.md) and
[lab command reference](docs/lab/commands.md).

Start with the [documentation](docs/README.md), [definitions](docs/definitions/README.md),
[architecture](docs/architecture/README.md) or [local lab setup](docs/lab/getting-started.md).
See [validation status](docs/validation/status.md) for verified behavior and open
acceptance checks, and [production planning](docs/production/README.md) for deployment work.

Kubernetes API/CLI grants, credential rotation, recording, expiry and revocation
have [isolated live acceptance](docs/validation/reports/2026-12-09-kubernetes-grants.md).
See [Kubernetes setup](docs/guides/kubernetes-access.md); Cloud Environments
support remains deferred.

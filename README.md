# Latch

Latch is a privileged access management (PAM) proof of concept for Linux and
Windows operating systems, network devices and Kubernetes targets, using SSH,
native RDP and the Kubernetes API.

Latch is for **Rackspace operators (Rackers) and Rackspace-developed applications
and automation**. Rackspace customers do not use Latch. Operators and automation
receive permission to manage approved targets in customer environments; a
**CMS account** identifies the infrastructure ownership and authorization boundary,
not a Latch user or a target login account.

**Zero standing permissions is a primary goal:** actors should receive access
only for the lifetime of an authorized grant, with admission, sessions and
temporary accounts removed when access ends.

## Access model

An **actor** requests a **grant** to access a **target** over a **transport**.
Actors are Rackspace operators, applications and automation. Targets include
operating systems on physical servers or virtual machines, and network devices. A grant
defines the authorized access period; a session is the actor's interaction with
Latch and the target during that period.

See the [definitions](docs/definitions/README.md) for shared terminology and the
[architecture](docs/architecture/README.md) for components and access flows.

## Target scope

| Target | Transport | Account handling |
| --- | --- | --- |
| Linux | SSH with certificate authentication | Temporary actor-named local accounts with standard or administrator privileges. |
| Windows | SSH with certificate authentication; native RDP | Temporary Identity-named local accounts shared across SSH and RDP grants. |
| Network device | SSH with TACACS+ authentication | Leased network-device credentials backed by temporary LDAP accounts. |
| Kubernetes | Kubernetes API through Warpgate | Per-grant impersonated users and namespaced RBAC; test upstream credential provider. |

Windows domain controllers are outside the current scope because they do not
provide local accounts. Active Directory integration and browser RDP are also
outside scope. Implementation and acceptance status are described below.

## Commands

The package installs two commands:

| Command | Purpose | Reference |
| --- | --- | --- |
| `latch` | Request and use access grants. | [Access commands](docs/reference/commands.md) |
| `latch-lab` | Build, verify and operate the local test environment. | [Lab commands](docs/lab/commands.md) |

## Documentation table of contents

- **Project overview**
  - [Full documentation index](docs/README.md)
  - [Definitions and terminology](docs/definitions/README.md)
  - [Product requirements](docs/requirements/README.md)
- **Architecture and production design**
  - [Shared architecture and trust boundaries](docs/architecture/README.md)
  - [Production planning](docs/production/README.md)
  - [Production diagram guide](docs/production/diagrams/README.md) and [editable draw.io file](docs/production/diagrams/latch-production.drawio)
  - [Network topology](docs/production/diagrams/previews/07-topology.svg)
  - [Backup and recording storage diagram](docs/production/diagrams/previews/08-storage.svg)
  - [Access sequence diagrams and Mermaid source](docs/production/access-sequences.md): [Linux SSH](docs/production/access-sequences.md#linux-ssh), [Windows SSH](docs/production/access-sequences.md#windows-ssh), [Windows native RDP](docs/production/access-sequences.md#windows-native-rdp), [Kubernetes](docs/production/access-sequences.md#customer-kubernetes-access)
  - [Decisions and follow-ups](docs/decisions/README.md)
- **Access and provisioning guides**
  - [Access workflows](docs/guides/access-workflows.md)
  - [Linux SSH](docs/guides/server-access.md)
  - [Windows SSH and native RDP](docs/guides/windows-access.md)
  - [Network-device SSH](docs/guides/device-access.md)
  - [Kubernetes access](docs/guides/kubernetes-access.md)
  - [Vendor-data integration](docs/guides/vendor-data.md)
  - [Terminal demonstrations](docs/guides/terminal-demos.md)
- **Local lab**
  - [Lab runbooks](docs/lab/README.md) and [getting started](docs/lab/getting-started.md)
  - [Lab architecture and diagrams](docs/lab/architecture/README.md)
  - [Configuration](docs/lab/configuration.md)
  - [Operations and recovery](docs/lab/operations.md)
  - [Troubleshooting](docs/lab/troubleshooting.md)
- **CLI, API and implementation reference**
  - [Access CLI commands](docs/reference/commands.md) and [lab commands](docs/lab/commands.md)
  - [API contract](docs/reference/api.md)
  - [Inventory and policy configuration](docs/reference/configuration.md)
  - [Repository layout](docs/reference/repository-layout.md) and [shared components](docs/reference/shared-components.md)
- **Validation and history**
  - [Current validation status](docs/validation/status.md)
  - [Validation procedures and recorded evidence](docs/validation/README.md)
  - [Historical designs and migration records](docs/archive/README.md)

## Project status

This is a proof of concept. Local Windows first boot, SSH and native RDP
authentication have been observed; a usable desktop and the full Windows
lifecycle matrix remain pending. Production HA requirements are documented design inputs.
See the [latest checkpoint](docs/validation/reports/2026-12-07-project-checkpoint.md)
for validation evidence and limits.

Kubernetes API/CLI grants, credential rotation, recording, expiry and revocation
have [isolated live acceptance](docs/validation/reports/2026-12-09-kubernetes-grants.md).
See [Kubernetes setup](docs/guides/kubernetes-access.md); Cloud Environments
support remains deferred.

Zero standing permissions describes the goal. Restricted management identities
and supporting service permissions remain; cleanup depends on available services,
and an administrator can establish persistence outside managed resources.

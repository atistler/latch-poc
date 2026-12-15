# Latch

Latch is a privileged access management (PAM) solution for Windows and Linux
operating systems and network devices. It aims to provide temporary, controlled
access over SSH and RDP, with recorded sessions and automatic cleanup. Actors
are Rackspace operators, Rackspace-developed applications or automation;
targets can be network devices or operating systems running on physical
servers or virtual machines.

Rackspace customers do not use Latch. A **customer environment** is the managed
infrastructure, and a **CMS account** is its ownership and authorization boundary.
Latch checks the Rackspace actor's permissions for that CMS account and target;
recording review and export require separate permissions. A CMS account is
distinct from an actor identity and an OS/device login account.

**Zero standing permissions is a primary goal of Latch.** Access should exist
only while an authorized grant is valid. The current implementation still has
restricted management/service permissions; cleanup can be delayed by outages, and administrator access can leave
persistence outside managed resources. This goal is not a guarantee that every
persistent identity or privilege has already been eliminated.

This repository contains the proof of concept. It currently implements SSH
access to Linux OS targets and network devices, plus Windows local-account SSH and
native RDP. Windows live acceptance still requires a configured Windows Server target.

Kubernetes targets support namespaced per-grant RBAC and private kubeconfig
delivery through a test credential provider. See the
[Kubernetes guide](guides/kubernetes-access.md) and
[API/CLI acceptance evidence](validation/reports/2026-12-09-kubernetes-grants.md).

The goal is to coordinate the whole access lifecycle: authorize a request, make
the target reachable, provide temporary credentials, admit the user through a
gateway, and remove access when the grant expires or is revoked. Actors
connect through Warpgate without installing an agent on the target. The Latch
APIs coordinate access; Warpgate carries and records sessions.

The package installs `latch` for `grant`, `grant-status`, `connect`, `revoke` and
`sessions`, and `latch-lab` for building and operating the local environment.
The tools share checkout configuration and state; the current access client still
uses the configured lab transport. See the [access command reference](reference/commands.md)
and [lab command reference](lab/commands.md).

## How access works

An **actor** is a Rackspace operator (Racker), Rackspace-developed application or
automation service requesting access.
Current authentication accepts only internal Racker tokens. An authenticated actor
requests a grant for an authorized **target**, transport, policy and duration,
then connects using the returned grant ID. A target is a network device or an
operating system on a physical server or VM. An **account** is the subordinate
OS or device login username. Target type and transport are independent; both
Linux and network devices use SSH; Windows offers SSH and native RDP:


- **Linux targets (`linux`):** Trusted inventory selects OpenStack Nova/Neutron
  validation and restricted DNAT, or direct preconfigured VM/physical reachability. Warpgate obtains a short-lived
  SSH user certificate from OpenBao and connects to the VM. The certificate
  authority's public key, restricted `latch` management account and account helper
  are installed through vendor data. Grants create an actor-named OS account with
  standard or administrator privileges; final cleanup deletes the account.
- **Windows targets (`windows`):** Like Linux, use CA-only SSH, restricted management
  and Nova/Neutron coordination when configured as an OpenStack target; other
  Windows targets require preconfigured reachability. SSH creates a temporary actor-named standard local account
  and uses short-lived CA-signed certificates. Each RDP grant gets a temporary local
  account, created through restricted certificate-authenticated management SSH;
  cleanup logs off its sessions and deletes it. RDP requires NLA and a trusted
  target TLS certificate. Domain controllers are unsupported because this
  workflow requires local accounts.
- **Network-device targets (`network_device`):** Latch obtains a temporary LDAP account from OpenBao and
  configures Warpgate to use it. The device delegates login and command
  authorization to TACACS+, backed by OpenLDAP. The lab uses freeRouter with
  readonly, operator and admin policies.

Warpgate verifies target SSH host keys and records terminal sessions. Revocation
and expiry cleanup close managed sessions and remove temporary access resources.
Active-session termination depends on the cleanup services being available;
credential expiry alone does not close an established SSH session.

An **access grant** is Latch's record of which actor may access which target,
with a transport, policy and expiry time. It is separate from a login session: creating a grant prepares
access, connecting starts a session, and exiting the shell leaves the grant
available until it expires or you revoke it.

## What each component does

| Component | Responsibility |
| --- | --- |
| `latch` access client and APIs | Request and authorize grants, coordinate temporary access, and retry cleanup. SSH traffic flows through Warpgate rather than the API. |
| `latch-lab` | Build, provision, verify and operate the local test environment. |
| Warpgate | Carry SSH and native RDP sessions; verify SSH host keys and RDP TLS trust. |
| OpenBao | Sign SSH user certificates for servers or lease temporary directory credentials for devices. The two paths use separate OpenBao services. |
| OpenStack | Nova provisions VMs or Ironic-backed nodes; Neutron supplies trusted target networking and temporary forwarding for configured OpenStack targets. The local lab runs a Linux test VM. |
| OpenLDAP and TACACS+ | Store temporary device users and check their login and command permissions. TACACS+ is the protocol the device uses to ask for those checks. |

**Agentless** means no Latch agent runs on the target. Linux servers need the
SSH CA trust configuration and root-owned account helper. Windows servers need
OpenSSH CA trust, a restricted management helper and a minute SYSTEM cleanup task;
no long-running Latch agent is installed. Devices need SSH, network reachability
and TACACS+ configuration before Latch can grant access.

See [vendor-data integration](guides/vendor-data.md) for Linux cloud-init and
Windows self-contained config-drive user data under stock Cloudbase-Init,
including Nova-backed Ironic, prerequisites and first-boot verification.

## What this repository proves

This repository builds a local lab for testing these workflows end to end. Its
default environment runs OpenStack in an ARM64 Linux VM managed by Lima on an
Apple Silicon Mac, with separate containers for the gateway, APIs and supporting
services. Network-device access includes routed device management,
freeRouter, TACACS+ and the LDAP credential services. The POC uses tac_plus-ng,
which is also the working TACACS+ choice for production planning; see
[production AAA direction](lab/network-device-lab.md#production-aaa-direction).

The broader server access model includes physical servers. The implemented
Linux adapter supports OpenStack VMs; Windows config-drive provisioning includes
Nova-backed Ironic nodes, with real bare-metal acceptance still outstanding. New Linux grants use temporary
actor-named accounts with standard (no sudo) or admin (full sudo) privileges.
Strict Linux readonly/operator command policies remain deferred.
Actor access requires `tok` and an internal Rackspace Identity token with the
`Racker` role. The access APIs validate each request and use the returned user ID
for grant ownership; see [API authentication](reference/api.md#actor-authentication).
The infrastructure runs locally, but user access depends on that external
Identity service and any required corporate network or VPN connection.
Windows local-account SSH and native RDP are implemented with an opt-in Windows
Server acceptance harness; live Windows acceptance remains outstanding.
Change-management integration remains outside the current POC.
See [current validation status](validation/status.md) for tested
coverage and outstanding acceptance checks.

## Explore the project

Start with the [access guides](guides/README.md) for general workflows, or the
[local lab runbooks](lab/README.md) to build and operate the proof of concept.
The [infrastructure overview](lab/architecture/infrastructure.md) describes the lab
deployment. Run setup commands from the repository root. After installation,
`latch` works from any directory while using that checkout's configuration.

`docs/guides/` covers product access workflows. `docs/lab/` contains
environment-specific setup, operations and troubleshooting, including local
addresses, paths and development credentials. Shared components and trust
boundaries are described in [architecture](architecture/README.md).
[Production planning](production/README.md) tracks a potential deployment, with
unresolved choices recorded in [decisions requiring follow-up](decisions/README.md).

## Start with a task

| Task | Guide |
| --- | --- |
| Build the local lab | [Getting started](lab/getting-started.md) |
| Request a grant and connect to a server | [Server access](guides/server-access.md) |
| Request Windows SSH or native RDP access | [Windows access](guides/windows-access.md) |
| Request Kubernetes access | [Kubernetes access](guides/kubernetes-access.md) |
| Integrate Linux and Windows provisioning | [Vendor data](guides/vendor-data.md) |
| Request a grant and connect to a network device | [Network-device access](guides/device-access.md) |
| Set up the local network-device target | [Network-device lab](lab/network-device-lab.md) |
| Understand how access is granted and revoked | [Access workflows](guides/access-workflows.md) |
| Inspect the lab's device credentials and lease cleanup | [Device credential lifecycle](lab/device-access.md) |
| Inspect failures or config-drive files | [Troubleshooting](lab/troubleshooting.md) |
| Stop, resume or recover the lab | [Operations and recovery](lab/operations.md) |
| Replace a tenant for vendor-data changes | [Vendor-data cutover](lab/vendor-data-cutover.md) |
| Check what has actually passed | [Current validation status](validation/status.md) |
| Run tests and acceptance checks | [Validation procedures](validation/README.md) |

## Definitions

[Definitions](definitions/README.md) explains the main nouns and verbs used
throughout the documentation, including actors, targets, accounts, transports,
grants, sessions, authorization, provisioning and cleanup.

## Product requirements

The [product requirements](requirements/README.md) section contains the supplied
Infrastructure Access Management Platform PRD v0.2, preserved as a Word document.
It describes product intent and delivery scope; implementation evidence and
engineering decisions are tracked separately.

## Understand the architecture

- [Shared architecture](architecture/README.md): components, responsibilities and trust boundaries.
- [Production planning](production/README.md): topics to resolve before selecting a deployment.
- [Production diagrams](production/diagrams/README.md): editable draw.io source, [network topology](production/diagrams/previews/07-topology.svg) and [backup/recording storage](production/diagrams/previews/08-storage.svg).
- [Production access sequences](production/access-sequences.md): Linux SSH, Windows SSH, Windows native RDP and customer Kubernetes grant setup, sessions and cleanup, with editable Mermaid source.
- [Decisions requiring follow-up](decisions/README.md): network requirements, CA scope and OS-account strategy.
- [Infrastructure overview](lab/architecture/infrastructure.md): deployment, networks, services and trust paths.
- [Architecture diagrams](lab/architecture/README.md): deployment, logical networks and device access; includes diagram sources and regeneration.

## Reference

- [Interface naming conventions and migration rules](design/naming-conventions.md).
- [Access CLI commands](reference/commands.md) and [lab lifecycle commands](lab/commands.md).
- [API contract and ReDoc](reference/api.md).
- [Inventory and policy configuration](reference/configuration.md) and [local lab settings](lab/configuration.md).
- [Container images and helpers](reference/containers.md).
- [Repository layout and module responsibilities](reference/repository-layout.md).
- [Shared Python components](reference/shared-components.md).
- [Network-device acceptance checklist](lab/network-device-checklist.md).

## Proposed designs and history

[Server roles](design/server-roles.md) describes implemented standard/admin
Linux privileges and the deferred strict readonly/operator command policies.

[Historical designs and migration records](archive/README.md) preserve completed
planning work. [Validation reports](validation/README.md#recorded-evidence) preserve
test history. Use the current [lab runbooks](lab/README.md) for operating the lab.

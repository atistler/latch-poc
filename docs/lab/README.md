# Local lab

These runbooks describe the local proof of concept on an Apple Silicon Mac with
Lima, OpenStack and containerized services. Addresses, ports, `.state/` paths,
development credentials and freeRouter policies in this section belong to that
environment. These are local acceptance and engineering procedures, not
production deployment instructions.

The lab exercises the access model for Rackspace operators and Rackspace-developed
automation. Customer environments are managed infrastructure, not Latch users.
See the [definitions](../definitions/README.md) for actors and CMS accounts.

For the general actor, target, grant and session workflows, start with the
[access guides](../guides/README.md). Linux uses temporary actor-named accounts
with standard shell or administrator privileges per grant. Windows local-account
SSH and native RDP are implemented; real Windows Server acceptance remains
pending. The lab also exercises network-device SSH access.

| Task | Runbook |
| --- | --- |
| Install `latch`/`latch-lab` and build the lab | [Getting started](getting-started.md) |
| Follow the implemented access paths and grant states | [Detailed access workflows](access-workflows.md) |
| Connect to a Linux VM, inspect trust and find recordings | [Linux target access](server-access.md) |
| Configure a Windows Server target and test SSH/native RDP | [Windows acceptance](windows-access.md) |
| Understand device services, inventory and credential leases | [Device credential lifecycle](device-access.md) |
| Build and use the routed network-device target | [Network-device lab](network-device-lab.md) |
| Validate Kubernetes RBAC, recordings and revocation | [Kubernetes target POC](kubernetes-target-poc.md) |
| Stop, resume, back up or recover services | [Operations and recovery](operations.md) |
| Diagnose failures and inspect config-drive data | [Troubleshooting](troubleshooting.md) |
| Replace a VM after vendor-data changes | [Vendor-data cutover](vendor-data-cutover.md) |
| Understand the deployment and network paths | [Lab architecture](architecture/README.md) |
| Configure ports, local state and routing | [Lab configuration](configuration.md) |
| Find lifecycle and maintenance commands | [Lab commands](commands.md) |
| Understand Compose profiles, health and storage | [Lab containers](containers.md) |
| Find API listeners and open ReDoc | [Lab API access](api.md) |
| Run live acceptance checks | [Lab validation](validation.md) |
| Track network-device acceptance | [Network-device checklist](network-device-checklist.md) |

See the [infrastructure overview](architecture/infrastructure.md) for the lab
topology and [inventory and policy reference](../reference/configuration.md) for
target configuration. [Offline tests and recorded evidence](../validation/README.md)
complement the live lab checks. [Validation status](../validation/status.md) records
tested coverage.

Windows Server setup and real SSH/native RDP acceptance are documented in the
[Windows acceptance runbook](windows-access.md). The cross-environment
[vendor-data contract](../guides/vendor-data.md) covers Linux and Windows images.
Native RDP defaults to laptop loopback port `9203`. Domain controllers are
unsupported because Windows access requires local accounts.

Existing Linux targets need an explicit [bootstrap and inventory cutover](server-access.md#trusted-linux-target-inventory)
before new temporary-account grants. See [vendor-data cutover](vendor-data-cutover.md)
when replacing guests with updated bootstrap data; editing inventory alone is
insufficient. Old direct native-account access is refused.

# Access guides

These guides are for Rackspace operators and Rackspace-developed automation.
They explain how actors request access to targets, connect through a
transport, and end access when a grant expires or is revoked. They describe
current behavior and identify planned capabilities separately.

Customer environments contain the targets being managed; their owners do not
use Latch. See the [definitions](../definitions/README.md) for actors, CMS accounts
and target login accounts.

| Task | Guide |
| --- | --- |
| Understand actors, targets, grants and sessions | [Access workflows](access-workflows.md) |
| Review production grant, session and cleanup sequences | [Access sequence diagrams](../production/access-sequences.md) |
| Request access to a Linux operating system | [Linux target access](server-access.md) |
| Request Windows SSH or native RDP access | [Windows target access](windows-access.md) |
| Request Kubernetes access and export a private kubeconfig | [Kubernetes target access](kubernetes-access.md) |
| Integrate Nova provisioning with Linux/Windows images | [Vendor data](vendor-data.md) |
| Request access to a network device and choose an access role | [Network-device access](device-access.md) |
| Record live CLI workflows with account and network evidence | [Terminal demonstrations](terminal-demos.md) |

For environment setup, concrete
addresses, development credentials and recovery procedures, use the
[local lab runbooks](../lab/README.md). See the
[definitions](../definitions/README.md) for shared vocabulary and the
[API reference](../reference/api.md) for the current contract.

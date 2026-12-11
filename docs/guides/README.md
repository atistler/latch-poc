# Access guides

These guides explain how actors request access to targets, connect through a
transport, and end access when a grant expires or is revoked. They describe
current behavior and identify planned capabilities separately.

| Task | Guide |
| --- | --- |
| Understand actors, targets, grants and sessions | [Access workflows](access-workflows.md) |
| Request access to a Linux operating system | [Linux target access](server-access.md) |
| Request Windows SSH or native RDP access | [Windows target access](windows-access.md) |
| Request Kubernetes access and export a private kubeconfig | [Kubernetes target access](kubernetes-access.md) |
| Integrate Nova provisioning with Linux/Windows images | [Vendor data](vendor-data.md) |
| Request access to a network device and choose an access role | [Network-device access](device-access.md) |

For environment setup, concrete
addresses, development credentials and recovery procedures, use the
[local lab runbooks](../lab/README.md). See the
[definitions](../definitions/README.md) for shared vocabulary and the
[API reference](../reference/api.md) for the current contract.

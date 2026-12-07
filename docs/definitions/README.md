# Definitions

Use these meanings throughout the access guides, architecture, lab runbooks and
production proposals. Examples describe the current implementation unless
marked as planned. Field names and migration rules are documented in
[naming conventions](../design/naming-conventions.md).

## Nouns

| Term | Meaning |
| --- | --- |
| Zero standing permissions | A primary Latch goal: actor access exists only during an authorized grant. The intended account model is temporary actor-named accounts across Linux, Windows and devices. Persistent management/service permissions, current account-naming differences and cleanup availability remain implementation limits. |
| Privileged access management (PAM) | Controlling access to systems and their privileged capabilities, including who may connect, what they may do, for how long, and what activity is recorded. |
| Actor | The requester and grant owner: a human Racker, an application or automation. `actor_id` identifies the authenticated actor. Current authentication requires an internal Racker Identity token. |
| Target | The thing an actor requests access to: a network device or an operating system running on a physical server or virtual machine. `target_id` identifies it independently of infrastructure resource IDs and login usernames. |
| Target type | The category of target: `linux`, `windows` or `network_device`. Windows SSH uses temporary standard actor accounts and RDP uses temporary grant accounts; domain controllers are unsupported. Physical versus virtual describes deployment, rather than a transport. |
| Transport | The protocol used to interact with a target. SSH is implemented for Linux, Windows and network devices; native RDP is implemented for Windows. SSH is a transport, not an account type. |
| Account | The OS or device login identity used to access a target. It is subordinate to the target and distinct from the actor. Linux and Windows SSH use temporary actor-named local accounts; Windows RDP uses a temporary UUID-derived account, and devices leased directory accounts. The intended model uses temporary actor-named accounts across all three. A service management account such as local `latch` is separate from the actor login. |
| Policy | Rules that determine whether access is allowed and its limits, including eligible targets, privileges and duration. |
| Access role | A named privilege policy requested for a grant. Linux supports `standard` (shell without sudo) and `admin` (full sudo); network devices support `readonly`, `operator` and `admin`. The same word does not imply identical enforcement on different target types. Strict Linux readonly/operator catalogs are deferred. |
| Identity role | A role supplied by the identity provider, such as `Racker`, used to determine request eligibility. It is separate from a grant's access role. |
| Grant | Time-bounded authorization binding an actor, target, transport, applicable policy and expiry. A grant can authorize zero or multiple sessions. `grant_id` identifies the authorization, rather than a session or account. |
| Session | An interaction between the actor, Latch and the target using a grant. Each connection starts a session; disconnecting ends that session without revoking the grant. Cleanup must close established sessions when a grant ends. |
| Recording | Captured session activity retained for review. A recording is separate from session metadata, the grant record and the target account. |
| Credential | Material used to authenticate, such as an SSH key, certificate, token or password. The actor's API identity, gateway authentication and target login can use different credentials. |
| Inventory | Operator-controlled target definitions and access policy, including trusted endpoints, host keys and actor permissions. A grant request selects inventory; it does not supply a replacement trusted endpoint. |
| Gateway | The component that admits connections, opens the target connection and records session traffic. Warpgate is the current gateway. |
| Adapter | Platform lifecycle coordinator selected by target type: Linux, Windows or network device. It composes transport, authentication, account and network behavior rather than making SSH or OpenStack a target type. |
| Authentication strategy | How the gateway authenticates to a target: SSH CA certificates, a leased credential for TACACS+-backed SSH, or a temporary RDP password. It is separate from actor API authentication. |
| Account management | Creation, leasing and deletion/revocation of local OS accounts or LDAP directory accounts. Account creation does not itself admit a session. |
| Network strategy | Trusted path preparation: `direct` uses preconfigured reachability without firewall changes; `neutron_dnat` validates OpenStack resources and manages owned forwarding/security rules. NSX is future work. |
| Lease | A time-limited allocation of a credential or resource, with an expiry and a way to release it. A credential lease supports a grant but is not the grant itself. |

An actor can request access to multiple targets. A target can have multiple
accounts and grants. A grant can permit multiple sessions, and each session can
have a recording. These are distinct objects even when their identifiers appear
together in logs.

## Verbs

| Term | Meaning |
| --- | --- |
| Authenticate | Verify an identity or possession of a credential. API authentication, gateway authentication and target login are separate checks. |
| Authorize | Check whether the authenticated actor may perform an action on a target under the requested policy. Successful authentication alone does not authorize every target or privilege. |
| Request access | Ask Latch for a grant naming the target, transport, duration and applicable access role. A request can be rejected or fail during preparation. |
| Issue a grant | Authorize the request and prepare managed access resources. An active grant permits connection; issuing it does not itself start a session. |
| Provision | Create or configure a required resource. Lab provisioning builds the test environment; grant preparation configures temporary access, including managed Linux accounts. Installing the Linux bootstrap policy on an existing target is a separate cutover operation. |
| Connect | Start a session using an existing active grant. Connecting does not issue or renew the grant. |
| Inspect | Read grant state or session metadata. An active grant record alone does not prove that the network path or target service is ready. |
| Disconnect | End a session. The grant can still allow another connection until it expires or is revoked. |
| Expire | Reach the end of an authorization or credential's validity period. Grant expiry triggers cleanup; credential expiry alone does not terminate an established SSH session. |
| Revoke | End a grant before its expiry and initiate removal of managed access, including established gateway sessions. Revocation is incomplete while cleanup remains pending. |
| Clean up | Close managed sessions and remove or release grant resources when safe. Shared resources remain while another effective grant needs them; failures are retried. |
| Record | Capture session activity for later review. Listing session metadata is different from reading or replaying a recording. |
| Replay | Review a retained session recording. Current replay is through the gateway's administration interface. |
| Sign | Use a certificate authority's private key to issue a certificate for an allowed identity and validity period. Signing a user certificate does not create an OS account. |
| Pin | Store and check an independently trusted host key so a connection reaches the expected endpoint. Observing a key on an untrusted connection alone does not establish trust. |
| Lease | Allocate a temporary credential or resource that can expire or be explicitly released. Current device grants lease LDAP credentials through OpenBao. |
| Rotate | Replace a credential or trust key through a controlled transition. Editing vendor-data output does not rotate trust on an already provisioned target. |

## Security and architecture

| Term | Meaning |
| --- | --- |
| Control plane | Identity checks, grant APIs, policy decisions and service operations that prepare or remove access. |
| Data plane | The actor's connection and session traffic through the gateway to the target. The grant APIs do not carry this traffic. |
| Trust boundary | A boundary across which identity, credentials or requests must be checked. The gateway handles target credentials and decrypted terminal traffic and is therefore a trusted component. |
| SSH host key | A key identifying an SSH endpoint. It is separate from an actor's key or a certificate authorizing a target account login. |
| Certificate authority (CA) | A service or signing identity trusted to issue certificates. OpenBao holds the current OS SSH user CA private key; targets trust its public key. |
| AAA | Authentication, authorization and accounting: identity checks, permission checks and activity records. Current device access uses TACACS+ backed by LDAP. |
| Vendor data | Operator-controlled provisioning configuration delivered to an instance. Current Nova config drives capture it at instance creation; they are not a live configuration or key-rotation channel. |
| Agentless | No continuously running Latch agent is required on the target. Linux uses a root-owned, on-demand account helper invoked through SSH, in addition to transport and trust configuration. The helper is not a polling daemon. |
| Cleanup pending | Grant state `cleanup_pending`: cleanup is incomplete and access may remain. Service availability and dependency recovery affect when cleanup can finish. |

See [access workflows](../guides/access-workflows.md) for these terms in context,
[lab architecture](../lab/architecture/README.md) for component relationships,
and [validation status](../validation/status.md) for tested capabilities.

The [decision register](../decisions/README.md) separates unresolved architecture
choices from current behavior and accepted designs.

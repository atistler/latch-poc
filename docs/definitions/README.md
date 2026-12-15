# Definitions

Use these meanings throughout the access guides, architecture, lab runbooks and
production proposals. Examples describe the current implementation unless
marked as planned. Field names and migration rules are documented in
[naming conventions](../design/naming-conventions.md).

Latch is used by **Rackspace operators (Rackers) and Rackspace-developed
applications or automation**, not Rackspace customers. Use **customer environment**
for managed infrastructure and **CMS account** for its ownership and authorization
boundary. Permissions belong to the Rackspace actor and apply to specified CMS
accounts, targets and actions; customer ownership does not make a customer a
Latch user.

## Nouns

| Term | Meaning |
| --- | --- |
| Zero standing permissions | A primary Latch goal: actor access exists only during an authorized grant. The intended account model is temporary actor-named accounts across Linux, Windows and devices. Persistent management/service permissions, current account-naming differences and cleanup availability remain implementation limits. |
| Privileged access management (PAM) | Controlling access to systems and their privileged capabilities, including who may connect, what they may do, for how long, and what activity is recorded. |
| Rackspace operator (Racker) | A Rackspace user using Latch to manage authorized targets. Platform administration or recovery of Latch itself is a separate access path. |
| Actor | The requester and grant owner: a human Racker or a Racker-developed application or automation service. External users do not receive Latch access. `actor_id` identifies the authenticated actor. Current authentication requires an internal Racker Identity token. |
| Target | The thing an actor requests access to: a network device or an operating system running on a physical server or virtual machine. `target_id` identifies it independently of infrastructure resource IDs and login usernames. |
| Target type | The category of target: `linux`, `windows` or `network_device`. Windows SSH uses temporary standard actor accounts and RDP uses temporary grant accounts; domain controllers are unsupported. Physical versus virtual describes deployment, rather than a transport. |
| Transport | The protocol used to interact with a target. SSH is implemented for Linux, Windows and network devices; native RDP is implemented for Windows. SSH is a transport, not an account type. |
| CMS account | The infrastructure ownership and authorization scope for targets, grants and recordings. Rackers and Racker-developed applications may receive permissions scoped to it; it does not identify a Latch actor or imply external access. Distinct from an OS/device login account. |
| Customer environment | Infrastructure managed by Rackspace, associated with a CMS account and containing enrolled targets. Its owner is not a Latch user. OpenStack projects, routers and private networks describe infrastructure boundaries within it. |
| Account | The OS or device login identity used to access a target. It is subordinate to the target and distinct from the actor. Linux and Windows SSH use temporary actor-named local accounts; Windows RDP uses a temporary UUID-derived account, and devices leased directory accounts. The intended model uses temporary actor-named accounts across all three. A service management account such as local `latch` is separate from the actor login. |
| Policy | Rules that determine whether access is allowed and its limits, including eligible targets, privileges and duration. |
| Access role | A named privilege policy requested for a grant. Linux supports `standard` (shell without sudo) and `admin` (full sudo); network devices support `readonly`, `operator` and `admin`. The same word does not imply identical enforcement on different target types. Strict Linux readonly/operator catalogs are deferred. |
| Latch permission role | A centrally defined set of Latch permissions in the production design. Initial operational roles are Access requester, Recording reviewer and Recording exporter, explicitly assigned per CMS account. Permission administrator is a separate central assignment for named Rackers with explicit administrative scope. No initial delegation or role inheritance. Distinct from target access roles and identity-provider roles; see [D028](../decisions/actor-identity.md#initial-role-catalog-and-access-policies). |
| Identity role | A role supplied by the identity provider, such as `Racker`, used to determine request eligibility. It is separate from a grant's access role. |
| Grant | Time-bounded authorization binding an actor, target, transport, applicable policy and expiry. A grant can authorize zero or multiple sessions. `grant_id` identifies the authorization, rather than a session or account. |
| Session | An interaction between the actor, Latch and the target using a grant. Each connection starts a session; disconnecting ends that session without revoking the grant. Cleanup must close established sessions when a grant ends. |
| Recording | Captured session activity retained for review. A recording is separate from session metadata, the grant record and the target account. |
| Recording-review permission | An accepted production design permission, explicitly assigned with a CMS account scope and required for every recording playback caller, including actors viewing their own sessions. It is separate from target grants and session participation; historical playback requires current review permission. Runtime mapping and enforcement remain to be implemented and validated under [D006](../decisions/warpgate-least-privilege.md). |
| Recording-export permission | An accepted production design permission, explicitly CMS-account-scoped, required in addition to recording-review permission for both individual downloads and packaged exports. Both permissions must cover every included recording, including the caller's own sessions. It does not authorize alteration or deletion of retained originals, or certify that contents are redacted. Runtime mapping remains to be implemented under [D006](../decisions/warpgate-least-privilege.md#accepted-download-and-packaged-export-authorization). |
| Credential | Material used to authenticate, such as an SSH key, certificate, token or password. The actor's API identity, gateway authentication and target login can use different credentials. |
| AWS customer managed KMS key | AWS's term for a KMS key managed in the resource owner's AWS account. For Latch production, Rackspace manages these keys in the dedicated Latch AWS account; Rackspace customers do not administer them. |
| RRN | Resource identifier selected for Nautobot network devices and OpenStack Nova servers. It identifies a resource, not permission to access it. Exact syntax and resolution must be verified against the [RRN specification](https://docs.pvceng.rax.io/modeling/rrn/). |
| Enrollment | Admission of a target to Latch access workflows, explicitly registered ahead of use or implicitly admitted under configured policy. Enrollment does not itself grant access. |
| Inventory | Authoritative resource metadata remains in Nautobot and OpenStack; Latch does not synchronize those asset inventories. Latch retains explicit registrations, policy, grant/session and cleanup state. RRN-based requests support explicit or policy-controlled implicit enrollment under [D029](../decisions/target-inventory-enrollment.md), with trusted source resolution and authorization. Kubernetes metadata/credentials are planned through Cloud Environments. |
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
| Revoke | End a grant before its expiry and initiate removal of managed access, including established gateway sessions. Durable recording and completed enforcement are distinct; enforcement is incomplete while cleanup remains pending. Production session closure is [best effort with retries](../decisions/revocation-enforcement.md), with no guaranteed termination deadline. |
| Clean up | Close managed sessions and remove or release grant resources when safe. Shared resources remain while another effective grant needs them; failures are retried. |
| Record | Capture session activity for later review. Listing session metadata is different from reading or replaying a recording. |
| Replay | Review a retained session recording. The production design proxies playback through the DFW Latch API and requires explicit CMS-account-scoped recording-review permission, including for one's own sessions. Current lab replay uses the gateway administration interface; production enforcement remains unimplemented. |
| Download a recording | Retrieve one recording in its original stored format through the DFW Latch API under the production design. Requires both review and export permissions for its CMS account scope. Delivered copies leave Latch's access controls. |
| Export recordings | Retrieve a package of selected recordings and associated session metadata through the DFW Latch API under the production design. Requires both review and export permissions for every included recording. Retained originals are preserved; packaging implementation remains open. |
| Sign | Use a certificate authority's private key to issue a certificate for an allowed identity and validity period. Signing a user certificate does not create an OS account. |
| Pin | Store and check an independently trusted host key so a connection reaches the expected endpoint. Observing a key on an untrusted connection alone does not establish trust. |
| Lease | Allocate a temporary credential or resource that can expire or be explicitly released. Current device grants lease LDAP credentials through OpenBao. |
| Rotate | Replace a credential or trust key through a controlled transition. Editing vendor-data output does not rotate trust on an already provisioned target. |

## Security and architecture

| Term | Meaning |
| --- | --- |
| Control plane | Identity checks, grant APIs, policy decisions and service operations that prepare or remove access. |
| Control network | The production boundary for control-plane services, orchestration, gateway administration, databases, identity, credentials and AAA dependencies, using dedicated routed subnets in DFW and each region. Database access is restricted to explicitly authorized services and operators; membership alone grants no access. It is distinct from actor session traffic and target management access. CIDRs, routing and detailed enforcement remain to be designed; centralized services stay in DFW. |
| Data plane | The actor's connection and session traffic through the gateway to the target. The grant APIs do not carry this traffic. |
| Trust boundary | A boundary across which identity, credentials or requests must be checked. The gateway handles target credentials and decrypted terminal traffic and is therefore a trusted component. |
| SSH host key | A key identifying an SSH endpoint. It is separate from an actor's key or a certificate authorizing a target account login. |
| Certificate authority (CA) | A service or signing identity trusted to issue certificates. OpenBao holds the current OS SSH user CA private key; targets trust its public key. |
| AAA | Authentication, authorization and accounting: identity checks, permission checks and activity records. Current device access uses TACACS+ backed by LDAP. |
| Device directory | The LDAP directory holding temporary network-device accounts, used by TACACS+ services. Production placement is centralized in DFW's Control network, with separately scoped authentication/lookup and account-lifecycle permissions. It is distinct from corporate actor Identity; regional deployments and cross-region directory replication are not selected. |
| Vendor data | Operator-controlled provisioning configuration delivered to an instance. Current Nova config drives capture it at instance creation; they are not a live configuration or key-rotation channel. |
| Agentless | No continuously running Latch agent is required on the target. Linux uses a root-owned, on-demand account helper invoked through SSH, in addition to transport and trust configuration. The helper is not a polling daemon. |
| Cleanup pending | Grant state `cleanup_pending`: cleanup is incomplete and access may remain. Service availability and dependency recovery affect when cleanup can finish. |

See [access workflows](../guides/access-workflows.md) for these terms in context,
[lab architecture](../lab/architecture/README.md) for component relationships,
and [validation status](../validation/status.md) for tested capabilities.

The [decision register](../decisions/README.md) separates unresolved architecture
choices from current behavior and accepted designs.

# Production access sequences

- [Linux SSH](#linux-ssh)
- [Windows SSH](#windows-ssh)
- [Windows native RDP](#windows-native-rdp)
- [Customer Kubernetes access](#customer-kubernetes-access)
- [Review notes](#review-notes)

These sequences expand the [network topology](diagrams/previews/07-topology.svg)
into grant preparation, session traffic and cleanup. They describe the intended
production environment, not a deployed production service. Latch users are
Rackspace operators and automation; customer environments contain the targets.
The production Entra ID and Cloud Environments integrations still need
implementation and validation. Current lab authentication and credential files
are deliberately omitted from these production views.

The diagrams assume an authenticated Rackspace identity and an enrolled,
authorized target. The Latch API is HA on Kubernetes behind its private L4
load balancer. Regional Warpgate listeners are behind a separate private L4
load balancer exposed by a Kubernetes Service. Those load balancers forward
connections; they do not issue grants. Database replication and recording
storage are covered by the [topology](diagrams/README.md) and
[backup/recording diagram](diagrams/previews/08-storage.svg).

The topology's external-network pool provides floating IP addresses, while the
Neutron router/private networks carry the translated target traffic. Nova
validates inventory; Neutron programs forwarding and security-group rules.
Session packets do not pass through these APIs.

F identifiers match the topology's traffic classes, rather than step numbers.
`F10 management` uses the same gateway-to-target SSH path as other F10 traffic,
with separate, restricted management admission. Dashed arrows are responses.
Arrows to a participant itself describe local work, rather than another network
connection. Grouping identifies hosting location, not a synchronous execution
boundary. Each cleanup section can start with explicit revocation or expiry.

## Linux SSH

[View SVG](diagrams/previews/sequence-linux-ssh.svg) ·
[View PNG](diagrams/previews/sequence-linux-ssh.png)

Before first access, Linux cloud-init consumes Nova vendor data and installs
the public SSH CA, restricted management account and root-owned account helper
(F17). The CA private key stays in OpenBao. Existing VMs need an explicit
bootstrap cutover; a grant does not install that trust.

```mermaid
sequenceDiagram
    accTitle: Linux SSH access
    accDescr: Production grant preparation, recorded session and cleanup flow
    autonumber
    actor U as Rackspace operator / automation
    box Latch control plane
        participant A as Latch API<br/>via private L4 LB
        participant B as OpenBao<br/>SSH CA signing
    end
    participant C as Cloud Environments
    box Same target region / datacenter
        participant O as Regional OpenStack APIs<br/>Nova / Neutron
        participant G as Warpgate<br/>via private L4 LB
        participant N as Neutron router<br/>management FIP / DNAT
        participant T as Linux VM<br/>private Neutron network
    end

    Note over N,T: Reserved endpoint: 100.64.x.x:port to VM-private-IP:22<br/>Forwarding is enabled only while access / cleanup needs it
    U->>A: F01 - Request SSH grant, target, role and TTL
    A->>A: Validate identity, CMS account and target permissions<br/>Persist grant intent
    A->>C: F16 - Request scoped OpenStack session token
    C-->>A: Temporary service token
    A->>O: F15 / F02 - Verify Nova server identity, project,<br/>region and running state
    A->>O: F02 - Ensure owned Neutron port forwarding<br/>and gateway-source security-group rules
    O->>N: F02 config - Program reserved DNAT mapping
    Note over O,T: Platform owns routers and external networks<br/>Neutron allocates FIPs from the 100.64.x.x pool at enrollment as needed<br/>Latch uses reserved endpoints, no new FIP is required per grant
    A->>G: F03 - Create restricted management SSH admission
    A->>G: F03 - Send account-helper request over management SSH
    G->>B: F05 - Request short-lived management SSH certificate
    B-->>G: Signed certificate, CA private key stays in OpenBao
    G->>N: F10 management - Pinned SSH to reserved endpoint
    N->>T: F10 management - DNAT to SSH 22, run forced helper
    T->>T: Create / retain actor-named account and grant lease<br/>Apply standard or admin role, reject ownership collisions
    T-->>G: Helper result through DNAT
    G-->>A: Account preparation result
    A->>G: F03 - Remove temporary management admission<br/>Create grant-specific actor admission and pinned SSH target
    A->>A: Mark grant active
    A-->>U: Grant ID, expiry and gateway connection details

    U->>G: F01 - latch connect, client SSH key<br/>Verify gateway host key
    G->>G: Check grant admission and recording enabled
    G->>B: F05 - Sign gateway key for actor-account SSH login
    B-->>G: Short-lived user certificate
    G->>N: F10 - SSH to 100.64.x.x:reserved-port<br/>Verify target host-key pin
    N->>T: F10 - DNAT to private-IP:22<br/>Certificate login to leased account
    T->>T: Verify CA, account and exact live grant lease
    T-->>G: Shell output through DNAT
    G-->>U: Recorded SSH session

    opt Explicit revoke or grant expiry
        alt Actor explicitly revokes
            U->>A: F01 - Revoke grant
        else Grant expires
            A->>A: Worker detects grant expiry
        end
        A->>G: F03 - Remove actor admission and close grant sessions
        A->>G: F03 - Restricted management SSH: release account lease
        G->>B: F05 - Obtain management certificate if needed
        G->>N: F10 management - SSH helper cleanup
        N->>T: F10 management - Release this grant lease
        T->>T: On final account lease: disable login, kill processes,<br/>remove sudo policy and delete account, retain files / UID reservation
        T-->>G: Helper result through DNAT
        G-->>A: Account cleanup result
        A->>G: F03 - Remove temporary management admission
        A->>O: F02 - Remove owned forwarding / SG rules<br/>only after final network and account-cleanup dependency
        O->>N: F02 config - Remove released DNAT mapping
        A->>A: Confirm revoked, otherwise cleanup_pending and retry<br/>Keep endpoint reservations until safe unenrollment
    end
```

The helper has no continuously running Latch agent. Overlapping grants retain
shared resources and same-actor accounts while their leases require them.
Certificate expiry alone does not close an established session. Explicit direct
targets use preconfigured reachability in place of the OpenStack/DNAT steps.
See [Linux access](../guides/server-access.md) and
[OpenStack resource ownership](openstack-network.md#accepted-openstack-resource-ownership).

## Windows SSH

[View SVG](diagrams/previews/sequence-windows-ssh.svg) ·
[View PNG](diagrams/previews/sequence-windows-ssh.png)

Windows uses config-drive **user data** from the shared bootstrap renderer,
rather than the Linux vendor-data envelope. First boot installs CA-only SSH,
the restricted management identity and the forced PowerShell account helper.

```mermaid
sequenceDiagram
    accTitle: Windows SSH access
    accDescr: Production grant preparation, recorded session and cleanup flow
    autonumber
    actor U as Rackspace operator / automation
    box Latch control plane
        participant A as Latch API<br/>via private L4 LB
        participant B as OpenBao<br/>SSH CA signing
    end
    participant C as Cloud Environments
    box Same target region / datacenter
        participant O as Regional OpenStack APIs<br/>Nova / Neutron
        participant G as Warpgate<br/>via private L4 LB
        participant N as Neutron router<br/>management FIP / DNAT
        participant T as Windows Server<br/>private Neutron network
    end

    U->>A: F01 - Request Windows SSH grant and TTL
    A->>A: Validate identity, CMS account and SSH permission<br/>Persist intent, resolve durable actor-to-account mapping
    A->>C: F16 - Request scoped OpenStack session token
    C-->>A: Temporary service token
    A->>O: F15 / F02 - Verify Nova server, project, region and running state
    A->>O: F02 - Ensure SSH forwarding and gateway-source SG rules
    O->>N: F02 config - Program reserved SSH DNAT mapping
    A->>G: F03 - Create restricted management SSH admission<br/>Invoke forced account helper
    G->>B: F05 - Request management SSH certificate
    B-->>G: Short-lived certificate
    G->>N: F10 management - Host-key-pinned SSH
    N->>T: F10 management - DNAT to SSH 22, helper request
    T->>T: Create / retain actor-named standard local account<br/>Add SSH lease / membership, exclude Administrators
    T-->>G: Helper result through DNAT
    G-->>A: Account preparation result
    A->>G: F03 - Remove management admission<br/>Create grant-specific actor admission and pinned SSH target
    A->>A: Mark grant active
    A-->>U: Grant ID, expiry and gateway details

    U->>G: F01 - latch connect, client SSH key<br/>Verify gateway host key
    G->>G: Check grant admission and recording enabled
    G->>B: F05 - Sign gateway key for target account login
    B-->>G: Short-lived actor-account SSH certificate
    G->>N: F10 - SSH to 100.64.x.x:reserved-SSH-port<br/>Verify Windows SSH host-key pin
    N->>T: F10 - DNAT to private-IP:22, certificate login
    T->>T: Verify CA / certificate username, SSH membership and account expiry
    T-->>G: PowerShell / shell output through DNAT
    G-->>U: Recorded SSH session

    opt Explicit revoke or grant expiry
        alt Actor explicitly revokes
            U->>A: F01 - Revoke grant
        else Grant expires
            A->>A: Worker detects grant expiry
        end
        A->>G: F03 - Remove actor admission and close grant sessions
        A->>G: F03 - Restricted management SSH: release SSH lease
        G->>B: F05 - Obtain management certificate if needed
        G->>N: F10 management - SSH helper cleanup
        N->>T: F10 management - Release this SSH lease
        T->>T: On final SSH lease: remove SSH membership / SSH processes<br/>Preserve active RDP leases and desktop processes<br/>On final SSH + RDP lease: disable and delete owned account
        T-->>G: Helper result through DNAT
        G-->>A: Account cleanup result
        A->>G: F03 - Remove temporary management admission
        A->>O: F02 - Release owned SSH forwarding / SG rules<br/>after final dependent grant and account cleanup
        O->>N: F02 config - Remove released mapping, retain reservations
        A->>A: Confirm revoked, otherwise cleanup_pending and retry
    end
```

Windows SSH has no Linux `standard`/`admin` selection: the managed account is a
standard local user. SSH-only passwords are generated locally and discarded.
The actor never receives the target's SSH credentials. The restricted `latch`
management identity persists; actor accounts do not persist after their final
lease. See [Windows access](../guides/windows-access.md).

## Windows native RDP

[View SVG](diagrams/previews/sequence-windows-rdp.svg) ·
[View PNG](diagrams/previews/sequence-windows-rdp.png)

The target operator must already have enabled RDP and configured NLA, its TLS
certificate/private key, trust and source-restricted firewall policy. Latch does
not issue or install RDP certificates through bootstrap. Two TLS connections
and two credential sets exist: actor-to-gateway and gateway-to-Windows.

```mermaid
sequenceDiagram
    accTitle: Windows native RDP access
    accDescr: Production grant preparation, recorded session and cleanup flow
    autonumber
    actor U as Rackspace operator / native RDP client
    box Latch control plane
        participant A as Latch API<br/>via private L4 LB
        participant B as OpenBao<br/>SSH CA signing
    end
    participant C as Cloud Environments
    box Same target region / datacenter
        participant O as Regional OpenStack APIs<br/>Nova / Neutron
        participant G as Warpgate<br/>via private L4 LB
        participant N as Neutron router<br/>management FIP / DNAT
        participant T as Windows Server<br/>private Neutron network
    end

    U->>A: F01 - Request native RDP grant and TTL
    A->>A: Validate identity, CMS account and RDP permission<br/>Persist grant intent and actor-to-account mapping
    A->>C: F16 - Request scoped OpenStack session token
    C-->>A: Temporary service token
    A->>O: F15 / F02 - Verify Nova server, project, region and running state
    A->>O: F02 - Ensure management SSH + RDP forwarding<br/>and gateway-source security-group rules
    O->>N: F02 config - Program reserved SSH and RDP DNAT mappings
    A->>A: Generate / retain protected upstream account password<br/>Share it across concurrent RDP leases for this actor / target
    A->>G: F03 - Create restricted management SSH admission<br/>Send RDP account lease and upstream password privately
    G->>B: F05 - Request management SSH certificate
    B-->>G: Short-lived certificate
    G->>N: F10 management - Pinned SSH to management endpoint
    N->>T: F10 management - DNAT to SSH 22, forced helper
    T->>T: Create / retain actor-named standard account<br/>Enable RDP lease and Remote Desktop Users membership<br/>Set shared password, keep Administrators membership absent
    T-->>G: Helper result through DNAT
    G-->>A: Account preparation result
    A->>G: F03 - Remove management admission<br/>Install target account / password and verified TLS policy<br/>Create separate grant-specific gateway RDP credentials
    A->>A: Mark grant active
    A-->>U: Grant ID and expiry, no target password
    U->>A: F01 - latch connect: owner-only gateway credentials request
    A-->>U: Gateway credentials only, no-store response<br/>CLI protects local credential file and prepares password-free .rdp file

    U->>G: F01 - Native RDP via private L4 LB<br/>Trust gateway TLS, authenticate with gateway credentials
    G->>G: Check grant admission and recording enabled
    G->>N: F10 - Separate RDP TLS / NLA connection<br/>to 100.64.x.x:reserved-RDP-port
    N->>T: F10 - DNAT to private-IP:3389<br/>Target account / password used for NLA
    Note over G,T: Gateway verifies target certificate chain and endpoint host<br/>A floating-IP endpoint needs that exact IP SAN, no TLS bypass
    T-->>G: Windows desktop through DNAT
    G-->>U: Recorded native RDP session

    opt Explicit revoke or grant expiry
        alt Actor explicitly revokes
            U->>A: F01 - Revoke grant
        else Grant expires
            A->>A: Worker detects grant expiry
        end
        A->>G: F03 - Remove gateway admission and close grant sessions
        A->>G: F03 - Restricted management SSH: release RDP lease
        G->>B: F05 - Obtain management certificate if needed
        G->>N: F10 management - SSH helper cleanup
        N->>T: F10 management - Release this RDP lease
        T->>T: On final RDP lease: remove RDP membership and log off desktops<br/>Retain account / SSH membership while SSH leases remain<br/>On final SSH + RDP lease: disable and delete account
        T-->>G: Helper result through DNAT
        G-->>A: Account cleanup result
        A->>G: F03 - Remove temporary management admission
        A->>A: Delete protected upstream password after final actor lease
        A->>O: F02 - Remove owned RDP / SSH rules<br/>only when their grant and cleanup dependencies end
        O->>N: F02 config - Remove released mappings, retain reservations
        A->>A: Confirm revoked, otherwise cleanup_pending and retry
    end
```

An RDP grant gets separate **gateway** credentials, not a separate Windows
account. Current Windows SSH and RDP grants share the durable actor-named account
with independent leases. Direct targets use preconfigured routing in place of
Neutron steps. See [Windows access](../guides/windows-access.md) and
[the provisioning contract](../guides/vendor-data.md#windows-guest-contract).

## Customer Kubernetes access

[View SVG](diagrams/previews/sequence-kubernetes.svg) ·
[View PNG](diagrams/previews/sequence-kubernetes.png)

This flow targets a customer cluster. Latch hosting clusters and their OpenBao
TokenReview authentication are outside this diagram. Cloud Environments
Kubernetes credential retrieval is the planned D018 boundary; the provider and
credential-issuer contract are not implemented. Its issuer must be able to
reach the customer Kubernetes API, independently of Warpgate and the Latch
controller. Issuer internals are intentionally omitted.

```mermaid
sequenceDiagram
    accTitle: Customer Kubernetes access
    accDescr: Production grant preparation, recorded session and cleanup flow
    autonumber
    actor U as Rackspace operator / kubectl
    box Latch control plane
        participant A as Latch API / controller<br/>via private API L4 LB
    end
    participant C as Cloud Environments<br/>planned Kubernetes provider
    box Same target region / datacenter
        participant G as Warpgate<br/>via private gateway L4 LB
        participant K as Customer Kubernetes API
    end

    Note over A,K: Preconfigured approved routes and verified TLS for controller, gateway and issuer<br/>No customer-cluster connection to OpenBao, no customer-side renewal agent
    U->>A: F01 - Request Kubernetes grant, target, approved role and TTL
    A->>A: Validate identity, CMS account, trusted cluster,<br/>namespace and role policy
    A->>C: F16 - Retrieve cluster metadata and proxy credential<br/>Controller credential / authorization defined separately
    C-->>A: Scoped credentials and actual expiration metadata<br/>Never returned to the actor
    A->>A: Persist grant intent and unique per-grant username
    A->>K: F14 - Controller credential: create grant-specific impersonation<br/>ClusterRole / binding for only this grant username
    A->>K: F14 - Create namespaced RoleBinding for grant username<br/>Reference only the approved Role / ClusterRole
    Note over A,K: Proxy service account can impersonate only the approved grant usernames<br/>Controller RBAC-management permissions are separate from proxy permissions
    K-->>A: RBAC resources created
    A->>G: F03 - Configure cluster target with proxy token and verified TLS<br/>Enable per-grant username impersonation and recorded admission<br/>Create grant-scoped gateway bearer token
    A->>A: Mark grant active
    A-->>U: Grant ID and expiry, no upstream cluster token
    U->>A: F01 - latch kubeconfig: owner-only credentials request
    A-->>U: Gateway endpoint, namespace, trust and gateway bearer token<br/>CLI writes protected local kubeconfig

    U->>G: F01 - kubectl HTTPS / approved WebSocket stream<br/>Gateway bearer token via private L4 LB
    G->>G: Validate gateway token and grant admission<br/>Record requests and supported streams
    G->>K: F13 - HTTPS with cluster proxy token<br/>Impersonate-User = unique grant username
    K->>K: Authenticate proxy identity, check exact impersonation right<br/>Authorize impersonated user using grant RoleBinding
    K-->>G: Authorized response / stream, deny actions outside role
    G-->>U: Kubernetes response / stream

    opt Upstream credential approaches expiry while grants remain active
        A->>C: F16 - Retrieve replacement upstream credential
        C-->>A: Replacement token and actual expiry
        A->>G: F03 - Update target credential before old token expires
        Note over A,G: Upstream refresh does not extend the actor grant<br/>If refresh cannot complete before expiry, remove access and retry cleanup
    end

    opt Explicit revoke or grant expiry
        alt Actor explicitly revokes
            U->>A: F01 - Revoke grant
        else Grant expires
            A->>A: Worker detects grant expiry
        end
        A->>G: F03 - Remove grant admission, close active sessions / streams<br/>Delete grant gateway credentials and target
        A->>K: F14 - Remove grant RoleBinding and impersonation resources<br/>Use controller credential and resource ownership checks
        A->>A: Delete protected client-token copy<br/>Confirm revoked, otherwise cleanup_pending and retry
        Note over U,K: Other grants remain independent<br/>RBAC propagation and outage cleanup have no guaranteed deadline
    end
```

No Kubernetes `User` object or local OS account is created: the grant username
is an impersonated identity referenced by RBAC. The approved workload access
is namespaced even when its RoleBinding references a ClusterRole. The proxy
identity must have no independent workload or broad impersonation permissions.
The controller needs separately designed, restricted RBAC-management authority.

Kubernetes request/status recording and exec/attach terminal recording are
distinct. Port-forward records audit metadata, not forwarded TCP payloads.
Closing a stream does not undo completed actions or prove that all remote
processes have stopped. These diagrams select no customer API DNS/DNAT solution:
reachability, certificate hostname handling and issuer/controller routing remain
under [D019](../decisions/kubernetes-upstream-addressing.md) and
[D018](../decisions/kubernetes-cluster-credentials.md).
See [Kubernetes access](../guides/kubernetes-access.md).

## Review notes

Grant preparation is not a distributed transaction. A failed step must trigger
cleanup and reconciliation rather than return a usable grant. `cleanup_pending`
means removal has not been confirmed; neither certificate expiry nor a retry
interval guarantees termination of an established session. Shared resources
must remain until all relevant grants and cleanup operations release them.
Production HA also requires the durable coordination described by
[D015](../decisions/gateway-state-postgresql.md); multiple API replicas alone do
not supply it. Recording durability, backups and seal/unseal remain in the
separate backup/recording view.

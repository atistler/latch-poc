# Production architecture diagrams

Open [latch-production.drawio](latch-production.drawio) in draw.io / diagrams.net
using **File > Open From > Device**. It contains eight pages of native, editable
shapes, text and connectors, rather than embedded page images.

Latch users are **Rackspace operators and Rackspace-developed applications and automation**. Rackspace
customers do not use Latch. In these diagrams, a **customer environment** is the
infrastructure being managed. Grants authorize a Rackspace identity to access
approved targets in that environment; recording review and export require
separate permissions. The term **actor** means a Rackspace user or automation
identity, not a customer user. A **CMS account** identifies the infrastructure
ownership and authorization boundary, distinct from an actor identity or a target
login account. See the [definitions](../../definitions/README.md).

The corporate identity integration is **Microsoft Entra ID**, using OAuth 2.0
and OpenID Connect (OIDC) for operator sign-in, and OAuth 2.0 client credentials
for applications and automation. Entra ID is an external identity service; its
placement beside DFW services shows a dependency, not hosting inside DFW.
Actors also need approved HTTPS access to Entra ID. Latch retains CMS account
permissions, grants and recording authorization. Detailed authentication flows
and outage behavior remain open under [D028](../../decisions/actor-identity.md).

For TACACS+, use **tac_plus-ng** as the working production assumption confirmed
on 2026-12-14 under [D004](../../decisions/device-aaa-platform.md). Keep two active
instances in DFW under D025. Production configuration, accounting durability,
device compatibility and validation remain open, as does the inter-datacenter
encryption mechanism under D026.

| Page | Audience and content | SVG preview |
| --- | --- | --- |
| 01 Production environment | Reviewers: placement, trust boundaries and dependencies | [Overview](previews/01-overview.svg) |
| 02 Network architecture | Reviewers and engineers: boundaries, initiating flows and restrictions | [Networks](previews/02-networks.svg) |
| 03 Regional target connectivity | Engineers: OpenStack DNAT, source enforcement and ownership | [Targets](previews/03-targets.svg) |
| 04 Access lifecycle | Both: grant, preparation, login, revocation and cleanup | [Lifecycle](previews/04-lifecycle.svg) |
| 05 Availability and recovery | Both: HA, backup scope, recovery targets and admission gates | [Recovery](previews/05-recovery.svg) |
| 06 Decision register | Both: open choices, deferred work and accepted requirements needing implementation | [Decisions](previews/06-decisions.svg) |
| 07 Network topology | Both: component topology, management pools, customer private networks, device IPs, Kubernetes access, inventory/credential APIs, inline flow legend and glossary | [Topology](previews/07-topology.svg) |
| 08 Backup and recording storage | Both: recording reads/uploads, backup uploads, OpenBao seal/unseal, recovery shares, identity/key separation, glossary and implementation decisions | [Storage](previews/08-storage.svg) |

See the companion [access sequence diagrams](../access-sequences.md) for Linux SSH, Windows SSH, Windows native RDP and customer Kubernetes grant, session and cleanup flows. The editable sources are Mermaid blocks in that document; SVG/PNG previews use the `sequence-` filename prefix. The draw.io generator below does not regenerate these Mermaid previews.

For a visual network walkthrough, start with **page 07**, then use page 02 for
the flow register and page 03 for target-side DNAT details. The topology shows
one outer regional datacenter boundary containing Warpgate and its private
ingress, the regional OpenStack APIs, the floating-IP allocation pool, each
project's Neutron router/private network and the device management network.
The customer Kubernetes API is inside that same boundary. Repeat the whole
regional group per region. DFW control services are below it in a separate
boundary; corporate identity and Rackspace actors remain outside. The Latch API /
orchestration service is shown as HA, with multiple replicas running on Kubernetes
in DFW, fronted by a private L4 load balancer exposed through a Kubernetes
Service. Actor HTTPS requests reach that private load balancer before the API
replicas; outbound orchestration and service dependencies originate at the API.
Control-plane services are aligned by dependency, with separate connector routes
for orchestration, provisioning, inventory, credentials and VM bootstrap. Inline
labels sit on their own connectors without obscuring neighboring routes.
The topology uses darker line colors, heavier green session paths, larger section
headings and reference text, and rounded service cards inside square network
boundaries. Its glossary defines HA, FIP, DNAT, SG, RBAC, CA, RRN and CMS account.
Latch resolves server and network-device RRNs on demand against their source
APIs: **OpenStack Nova** for servers and **Rackspace Nautobot** for devices.
These **F15** inventory lookups are distinct from the **F02** OpenStack access
provisioning calls. Explicit enrollment and policy-permitted implicit enrollment
both validate authoritative identity, CMS account, region, eligibility and
endpoint; Latch does not periodically import or mirror either inventory.
Inventory knowledge and possession of credentials do not authorize actor access.
See [D029](../../decisions/target-inventory-enrollment.md) for source mappings,
enrollment boundaries and remaining integration decisions.

**F16** shows Latch calling **Cloud Environments** for environment metadata and
temporary OpenStack session tokens, without copying underlying OpenStack
passwords. The same component shows the planned customer Kubernetes credential
and metadata retrieval path used before Warpgate/controller access provisioning.
The reviewed Cloud Environments contract has no Kubernetes provider yet; that
extension remains planned under D018/D029. No Cloud Environments-to-cluster issuer
flow is drawn because its implementation is outside this topology's defined
contract. Latch still initiates the depicted F13/F14 customer API paths; customer
clusters need no connection to OpenBao. Cloud Environments and Nautobot appear
outside both datacenter boundaries because their hosting location is unspecified.
Their service authentication is separate from Entra actor authentication.

**F17** adds VM bootstrap to the topology: regional Nova calls the separate,
private Latch vendor-data service, which reads the **public** SSH CA from OpenBao
under F05 and renders Linux cloud-init configuration. Blue dashed Nova-to-VM
connectors show provisioning delivery, not a direct network session to guest
SSH. Linux consumes vendor data and configures `TrustedUserCAKeys`; Windows uses
config-drive **user data** from the shared renderer because stock Cloudbase-Init
does not execute the vendor-data envelope. The target cards distinguish these
paths. The CA private key stays in OpenBao. Bootstrap establishes trust at first
boot; grant-time access uses the existing gateway paths. Delivery alone does not
verify guest readiness, and config-drive changes do not update existing VMs.
See the [provisioning contract](../../guides/vendor-data.md).

The regional management external network supplies floating IPs from a pool within
`100.64.0.0/10`. It is shown separately from each customer project's Neutron
router and private network. Gray dashed allocation arrows associate the pool
with the distinct floating IPs on routers A and B and identify Neutron as the
allocation provider; they do not represent session
traffic. Each private Neutron network contains a separate target VM node with
its private IP and SSH CA bootstrap details. Green session connectors run directly
to each router's FIP/DNAT mapping and then to the VM inside that network; blue
dashed bootstrap connectors also terminate at the VM. Device management IPs use
their separate, directly routed network. Latch calls the regional OpenStack APIs
to provision access: Nova verifies the server, project and running state;
Neutron manages the router external gateway and its external-network IP,
allocates the `100.64.x.x` floating IP from the approved pool, and associates the
floating-IP forwarding configuration with the project router. The router gateway
port IP and the floating IP used as the DNAT endpoint are distinct resources.
Neutron also creates/removes floating-IP port-forwarding rules on the project router
and Latch-owned security group rules on target ports. Those security group rules
restrict access to the regional gateway source and allowed target TCP port.
The labeled blue dashed connector from Regional OpenStack APIs to the external
network pool shows **Neutron allocating 100.64.x.x addresses**. Other blue dashed
connectors show Neutron programming each project's access rules;
these are logical configuration relationships. Session packets follow the green
network path and do not pass through the OpenStack APIs.
Two example customer environments deliberately reuse the same
private subnet/address to show overlap behind DNAT. All depicted target IPs,
private subnets and forwarding ports are illustrative; exact regional allocations
remain open. Management addresses stay unique across regions/customers in the
management routing domain. Pools are private and separate from customer public
floating-IP pools; the entire `/10` is not reserved for Latch. Logical network
boundaries do not prescribe VLANs, VRFs or a physical segmentation product.
Page 07 shows OS SSH/RDP, network-device SSH and two customer Kubernetes API
paths. **F13** runs from Warpgate to the customer API, using a cluster token and
per-grant impersonation to proxy user requests. **F14** runs from the Latch
API/controller to the customer API to create and remove per-grant RBAC bindings.
Latch hosting-cluster APIs and their **F06** OpenBao TokenReview dependency are
omitted from page 07. F06 authenticates workloads from our DFW and regional
Latch hosting clusters to OpenBao; it does not apply to customer Kubernetes
target clusters. It remains documented on page 02 and in D023.
Open/required decision cards are omitted from page 07;
the decision register and other pages retain those details.

The current lab provider reads a protected local test credential file. An
operator or test harness supplies replacement tokens; Latch reads them and
updates Warpgate. The provider does not mint or renew tokens. The planned Cloud
Environments integration would let Latch retrieve credentials from Cloud
Environments, whose issuer needs access to the customer Kubernetes API. Neither
path needs a customer-cluster connection to OpenBao or a customer-side renewal
agent. See the [current provider](../../../latch_api/kubernetes_credentials.py)
and [credential design](../../decisions/kubernetes-cluster-credentials.md).
Local HA DNS/time dependencies are omitted from this topology view; the page 02
infrastructure requirements remain unchanged.

Each shown dependency uses one continuous connector between its source and
destination. Warpgate connects directly to PostgreSQL and OpenBao; the DFW API
connects directly to regional OpenStack APIs; Warpgate and the Latch API/controller
connect directly to the customer Kubernetes API; and devices connect directly
to DFW tac_plus-ng.
Every topology connector has a label attached directly to its route in both the
editable draw.io file and previews. Traffic connectors use F identifiers;
each F label includes a brief description on the connector, such as
**F13 / Kubernetes proxy** or **F14 / Per-grant RBAC**.
Neutron programming relationships use **F02 config**, and allocation relationships
use **F02 / Allocate IP** because they identify address allocation rather than session traffic. The inline legend defines the
flow identifiers. Crossings
are not junctions. Microsoft Entra ID is outside the DFW and regional boundaries.
Green arrows show native session traffic, blue arrows show service/control calls,
and purple arrows show live database dependencies. Backup, recording storage,
AWS identity and OpenBao seal/unseal dependencies are shown separately on
**page 08**. Its OpenBao section shows the direct KMS auto-unseal flow, dedicated
seal key, 3-of-5 independently held recovery shares, and the requirement to retain
both the backup key and original seal key for snapshot restoration. Recovery
shares replace neither key. Bootstrap, key policies, custody and outage validation
remain open. Arrowheads identify connection
initiators, with response traffic implicit; crossings are not junctions. The
F01 grant path leads to DFW; the session paths use F01/F10 for SSH/RDP and F13
for customer Kubernetes access. F14 identifies controller RBAC operations.
The depicted F references are defined in the inline page 07 legend and correspond to the page 02
flow register; they identify traffic classes, not execution order or deployed
rules. F11 is defined in the legend, with its storage and seal/unseal paths drawn
separately on page 08. On page 08, for API recording reads,
the arrow represents the API-initiated S3 request; recording content returns on
that connection and is delivered to authorized actors through the private API.
Page 08 matches the topology's darker colors, rounded service cards, larger headings and inline connector labels. Its glossary defines S3, IAM, OIDC, STS, KMS, SSE-KMS, WAL and Raft snapshots. Control-plane labels use “Latch control plane”; recording review uses Rackspace operator terminology. Amber cards retain unresolved implementation decisions.
Page 08 includes Kubernetes request recordings and exec/attach terminal
recordings. The POC has validated recording and replay; port-forwarding captures
audit metadata, not forwarded TCP payloads. Production Kubernetes credential and
address integration, S3 export and durability validation remain open. D010's
accepted five-second durability policy currently names SSH/RDP; the Kubernetes
durability policy requires explicit definition. See the
[streaming evidence](../../validation/reports/2026-12-09-kubernetes-streaming.md)
and [replay evidence](../../validation/reports/2026-12-10-kubernetes-replay.md).
The larger topology canvas is intended for zooming; it preserves the existing
six pages and their preview filenames. These views show principal component relationships,
not every internal replica, supporting dependency or deployed firewall rule.

The diagrams capture the production planning documents and decision records as
of **2026-12-13**. They describe intended production behavior, not a deployed or
validated environment. Solid shapes represent the documented baseline or its
requirements. **Amber dashed cards** identify open choices, deferred scope and
unresolved implementation work. A baseline decision can therefore have an amber
implementation card. Red cards emphasize required guardrails, not proven controls.
Page 07 omits these decision and guardrail cards to keep the topology focused on
components and flows; this does not change their status or applicability.
The legend appears on every page, and decision cards link to their source Markdown
records. Relative source links require retaining this repository directory layout.

All 27 decision IDs are represented, including a combined historical card for
superseded D011/D012. The decision register remains authoritative for decision
status; changing this diagram does not close a decision.

## Edit and regenerate

Edit the `.drawio` file directly in diagrams.net. For repeatable changes to the
generated version, edit [generate_drawio.py](generate_drawio.py), then run:

```sh
python3 docs/production/diagrams/generate_drawio.py
```

**Regeneration replaces the `.drawio` file and SVG previews.** Changes made in
the diagram editor are not imported back into the generator. Choose one source
of ongoing edits, or save an editor-modified copy under another filename.

The generator uses only Python's standard library. Its artifact checks cover XML
structure, page count, unique IDs, edge references, orthogonal routes, page bounds,
estimated text fit, topology connector-label coverage and placement on routes,
labels overlapping content cards, connectors crossing unrelated content cards, source-link
existence, non-overlapping content cards and decision coverage. SVG previews use the same scene and text as the
native XML; they are companion renders, not diagrams.net exports. This does not
test deployed controls, HA, access paths or recovery objectives.

Generation checks passed for **eight pages, 218 content shapes, 70 connectors and
all 27 decision IDs** on 2026-12-15. The PNG companion renders were visually
reviewed, including the revised flow register and topology connector labels.
The native XML has not been opened in the diagrams.net application;
the SVG/PNG review does not verify that application's HTML text rendering.

PNG previews can be refreshed with installed `rsvg-convert`, for example:

```sh
rsvg-convert -o docs/production/diagrams/previews/01-overview.png docs/production/diagrams/previews/01-overview.svg
```

Review against [production planning](../README.md), its linked network/recovery
documents, and the [decision register](../../decisions/README.md) when the design
changes. Production Kubernetes **hosting** is accepted; production Kubernetes
**target access** remains distinct and deferred/open under D018/D019. No private
subnet allocation, OS account model, telemetry backend, safe-promotion
mechanism or active-recording durability solution is selected by these drawings.

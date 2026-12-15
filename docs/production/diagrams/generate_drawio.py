#!/usr/bin/env python3
"""Generate editable draw.io pages and matching SVG review previews (stdlib only).

Run from any directory: python3 /absolute/path/to/generate_drawio.py
The SVGs are companion renders of this scene, not exports from diagrams.net.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from pathlib import Path
import re
import textwrap
import xml.etree.ElementTree as ET


HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 1920, 1460
PALETTE = {
    "control": ("#eaf2ff", "#4672a8"),
    "session": ("#e9f6ef", "#39815d"),
    "storage": ("#f2edfb", "#8063a9"),
    "open": ("#fff3d6", "#b77c16"),
    "guard": ("#fff0ee", "#b55249"),
    "neutral": ("#f4f6f8", "#7e8a98"),
}
INK = "#172b42"
LEGEND = "BLUE: control / authority   |   GREEN: session path   |   PURPLE: storage / recordings   |   AMBER DASHED: open / deferred work   |   RED: required guardrail"
DECISIONS = {
    "D001": "network-requirements.md", "D002": "certificate-authority-scope.md",
    "D003": "os-account-strategy.md", "D004": "device-aaa-platform.md",
    "D005": "certificate-rotation.md", "D006": "warpgate-least-privilege.md",
    "D007": "management-site-recovery.md", "D008": "recording-secret-exposure.md",
    "D009": "session-retention.md", "D010": "mandatory-recording.md",
    "D011": "datacenter-selection.md", "D012": "control-plane-state-durability.md",
    "D013": "revocation-enforcement.md", "D014": "centralized-control-plane.md",
    "D015": "gateway-state-postgresql.md", "D016": "kubernetes-networking.md",
    "D017": "observability-platform.md", "D018": "kubernetes-cluster-credentials.md",
    "D019": "kubernetes-upstream-addressing.md", "D020": "openbao-ha-recovery.md",
    "D021": "aws-workload-identity.md", "D022": "aws-production-account.md",
    "D023": "openbao-credential-delivery.md", "D024": "storage-encryption-keys.md",
    "D025": "device-aaa-ha.md", "D026": "tacacs-encryption.md",
    "D027": "ldap-backup-recovery.md",
}


def decision_link(ref: str) -> str:
    return "../../decisions/" + DECISIONS[ref]


def wrap(text: str, width: float, size: int) -> list[str]:
    """Conservative Arial wrapping, shared by XML and SVG."""
    columns = max(10, int(width / (size * 0.55)))
    return [line for paragraph in text.split("\n")
            for line in (textwrap.wrap(paragraph, columns, break_long_words=False,
                                       break_on_hyphens=False) or [""])]


@dataclass
class Box:
    id: str
    x: float
    y: float
    w: float
    h: float
    title: str
    body: str = ""
    kind: str = "neutral"
    size: int = 16
    link: str = ""
    panel: bool = False
    label: bool = False

    def lines(self):
        title_size = self.size + (1 if self.label else 2)
        titles = wrap(self.title, self.w - 32, title_size)
        body = wrap(self.body, self.w - 32, self.size) if self.body else []
        return title_size, titles, body

    def html(self):
        size, titles, body = self.lines()
        content = '<div style="font-family:Arial;line-height:1.25;text-align:left;">'
        content += f'<div style="font-size:{size}px;font-weight:bold;">'
        content += "<br>".join(escape(t) for t in titles) + "</div>"
        if body:
            content += f'<div style="font-size:{self.size}px;margin-top:8px;">'
            content += "<br>".join(escape(t) for t in body) + "</div>"
        return content + "</div>"


@dataclass
class Edge:
    id: str
    source: str
    target: str
    kind: str
    out: tuple[float, float]
    into: tuple[float, float]
    via: list[tuple[float, float]] = field(default_factory=list)
    dashed: bool = False
    label: str = ""
    label_at: tuple[float, float] | None = None


class Page:
    def __init__(self, slug, title, subtitle, sources, width=WIDTH, height=HEIGHT):
        self.slug, self.title, self.subtitle = slug, title, subtitle
        self.sources = sources
        self.width, self.height = width, height
        self.legend = LEGEND
        self.palette = PALETTE
        self.card_radius = 0
        self.line_width = 2
        self.session_line_width = 2
        self.panel_size = 16
        self.boxes: list[Box] = []
        self.edges: list[Edge] = []

    def box(self, id, x, y, w, h, title, body="", kind="neutral", size=16,
            ref="", link="", panel=False, label=False):
        box = Box(id, x, y, w, h, title, body, kind, size,
                  decision_link(ref) if ref else link, panel, label)
        self.boxes.append(box)
        return id

    def panel(self, id, x, y, w, h, title, kind="neutral"):
        return self.box(id, x, y, w, h, title, kind=kind, size=self.panel_size, panel=True)

    def note(self, id, x, y, w, h, title, kind="neutral", size=14):
        return self.box(id, x, y, w, h, title, kind=kind, size=size, label=True)

    def edge(self, source, target, kind="control", out=(1, .5), into=(0, .5),
             via=(), dashed=False):
        self.edges.append(Edge(f"edge-{len(self.edges) + 1}", source, target,
                               kind, out, into, list(via), dashed))

    def points(self, edge):
        by_id = {b.id: b for b in self.boxes}
        s, t = by_id[edge.source], by_id[edge.target]
        return [(s.x + s.w * edge.out[0], s.y + s.h * edge.out[1]),
                *edge.via, (t.x + t.w * edge.into[0], t.y + t.h * edge.into[1])]

    def label_fraction(self, edge):
        """Position native connector labels along the same route as the preview."""
        assert edge.label_at is not None, edge.id
        x, y = edge.label_at
        segments = list(zip(self.points(edge), self.points(edge)[1:]))
        total = sum(abs(x2-x1) + abs(y2-y1) for (x1,y1),(x2,y2) in segments)
        distance = 0
        for (x1,y1),(x2,y2) in segments:
            if ((x1 == x2 == x and min(y1,y2) <= y <= max(y1,y2)) or
                    (y1 == y2 == y and min(x1,x2) <= x <= max(x1,x2))):
                return (distance + abs(x-x1) + abs(y-y1)) / total
            distance += abs(x2-x1) + abs(y2-y1)
        raise AssertionError(f"Label is not on its connector: {self.slug}/{edge.id}")


def overview():
    p = Page("01-overview", "Production environment | context and trust",
             "Accepted direction: DFW control plane + regional HA gateways. Single datacenter per region; no stretched cluster or assumed availability zones.",
             "Production README; D006, D010, D014-D016, D020-D026")
    p.box("actors", 40, 220, 360, 155, "Rackspace users / automation",
          "Operators: corporate / VPN.\nAutomation: approved private links.\nCLI requests grants, then connects.", "neutral")
    p.box("guard", 40, 440, 360, 285, "Security boundaries",
          "Private API and actor listeners only.\nActors cannot reach pod/node IPs, Control services, gateway administration, database, LDAP or OpenBao.\nGrants limit access to approved targets; recording permissions are separate.", "guard")
    p.box("regional", 40, 780, 360, 185, "Repeat in every target region",
          "Regional Kubernetes HA group; separate regional target path. DFW may also host a local gateway group.\nCluster ownership / sharing OPEN [D016].", "open", ref="D016")
    p.panel("dfw", 460, 160, 880, 770, "DFW | private Kubernetes control plane, local node HA", "control")
    p.box("api", 500, 220, 390, 155, "Latch API / policy / orchestration",
          "Grant state, ownership checks, regional coordination; recording playback and export via API. Private HTTPS 443.", "control")
    p.box("idp", 930, 220, 370, 155, "Microsoft Entra ID",
          "External IdP: OAuth 2.0 / OIDC.\nOperator sign-in; app / automation client credentials.\nLatch owns permissions and grants.", "neutral", 15,
          link="../../decisions/actor-identity.md")
    p.box("pg", 500, 430, 390, 180, "One shared PostgreSQL HA deployment",
          "CloudNativePG: primary + 2 standbys.\nDedicated Latch DB / credentials; separate DB / credentials per regional gateway group. Verified TLS [D015].", "storage", ref="D015")
    p.box("bao", 930, 430, 370, 180, "OpenBao | 3 Raft voters",
          "Scoped credentials, leases and signing. Agent-rendered protected memory files; direct signing / lease APIs. AWS KMS auto-unseal [D020/D023].", "control", ref="D023")
    p.box("aaa", 500, 680, 390, 165, "Device AAA | 2 active tac_plus-ng",
          "Working assumption: tac_plus-ng. Devices initiate AAA to DFW; no regional fallback. Configuration / protected transport OPEN [D004/D026].", "control", ref="D004")
    p.box("ldap", 930, 680, 370, 165, "Device directory | 2 OpenLDAP peers",
          "Active-active temporary account directory. Stale-node exclusion, independent expiry and reconciliation required [D025].", "control", ref="D025")
    p.panel("region", 460, 975, 880, 275, "One regional datacenter | repeated per region", "session")
    p.box("gw", 500, 1030, 340, 160, "HA Warpgate gateway group",
          "Private actor SSH 22 / RDP 3389. Regional sessions; authoritative state and signing in DFW.", "session")
    p.box("target", 950, 1030, 350, 160, "Own-region targets",
          "Linux / Windows VMs, enrolled physical servers and network devices. Scoped target management endpoints.", "session")
    p.panel("aws", 1400, 160, 480, 1090, "Dedicated production AWS account | us-west-2", "storage")
    p.box("records", 1440, 220, 400, 185, "Private S3 recordings bucket",
          "Direct regional uploads; prefix-scoped roles. Separate API read identity. Latch checks Rackspace review/export permissions per recording. Dedicated recording SSE-KMS key.", "storage")
    p.box("backups", 1440, 510, 400, 180, "Separate private S3 backup bucket",
          "PostgreSQL, OpenBao and LDAP: dedicated prefixes and credentials. One backup SSE-KMS key, separate from recordings. See page 05.", "storage")
    p.box("seal", 1440, 800, 400, 125, "Third key: OpenBao seal KMS key",
          "Kubernetes OIDC -> AWS STS workload roles. Public discovery / JWKS metadata only [D021/D024].", "storage", ref="D024")
    p.box("awsopen", 1440, 1000, 400, 185, "OPEN | AWS operational integration",
          "IAM / refresh, OIDC metadata hosting, key policies and independent recovery access. us-west-2 outage dependency accepted; no initial cross-region recovery [D021/D022/D024].", "open", ref="D021")
    p.edge("actors", "api")
    p.note("api-flow", 408, 237, 84, 34, "443", "control", 13)
    p.edge("api", "idp")
    p.edge("api", "pg", out=(.5, 1), into=(.5, 0))
    p.edge("api", "bao", out=(.8, 1), into=(.5, 0), via=[(812, 400), (1115, 400)])
    p.edge("bao", "ldap", out=(.5, 1), into=(.5, 0))
    p.edge("aaa", "ldap")
    p.edge("actors", "gw", "session", out=(1, .72), via=[(420, 331.6), (420, 1110)])
    p.note("session-flow", 52, 1030, 340, 70, "SESSION: direct actor -> regional gateway", "session")
    p.edge("api", "gw", out=(0, .75), into=(.5, 0),
           via=[(450, 336.25), (450, 1018), (670, 1018)])
    p.note("mgmt-flow", 515, 938, 790, 34, "CONTROL: DFW coordinates regional gateways; session payload bypasses the API", "control", 13)
    p.edge("gw", "target", "session")
    p.edge("gw", "records", "storage", out=(.5, 1), into=(0, .5),
           via=[(670, 1225), (1365, 1225), (1365, 312.5)])
    p.note("upload-flow", 1440, 425, 400, 58, "Regional upload HTTPS 443; API-mediated playback via DFW", "storage", 14)
    p.box("recording-open", 40, 1290, 900, 105, "OPEN IMPLEMENTATION [D010] | active-recording durability",
          "Mandatory SSH/RDP recording; <=5 seconds trailing loss on gateway/node failure. S3 end-of-session upload alone does not establish this bound.", "open", 15, ref="D010")
    p.box("admission", 980, 1290, 900, 105, "Required admission behavior [D015]",
          "Deny new sessions / reconnects if required DFW authority, state, signing or recording health is unavailable. Existing-session isolation behavior remains unvalidated.", "guard", 15, ref="D015")
    return p


def networks():
    p = Page("02-networks", "Network architecture | boundaries and permitted flows",
             "Logical policy boundaries; concrete subnets, endpoint publication, enforcement owners and listeners remain implementation work [D001/D016].",
             "Control, Gateway ingress and Target management network documents; D001/D016/D021/D026",
             height=1790)
    for args in [
        ("private", 40, 360, "Approved actor networks", "Corporate / VPN / private automation. Reach private API and all regional actor entry points; grants restrict target access.", "neutral"),
        ("ingress", 480, 410, "Gateway ingress subnets", "Dedicated private ingress subnets in every region. Actor SSH 22 / RDP 3389. HTTPS 443 to DFW API. No Control service access.", "session"),
        ("control", 980, 420, "Control network", "Dedicated routed DFW + regional subnets. DFW hub; no regional-to-regional Control or DFW transit. Database lives here.", "control"),
        ("facing", 1490, 390, "Target-facing boundary", "Stable regional egress -> own-region management endpoints. Separate OS / device destination policies; no mandatory per-customer gateways.", "session"),
    ]:
        id, x, w, title, body, kind = args
        p.box(id, x, 210, w, 225, title, body, kind)
    p.edge("private", "ingress", "session")
    # Control and target-facing boxes denote separate policies, not a serial session hop.
    p.note("flow-title", 40, 475, 1840, 45,
           "PERMITTED FLOW REGISTER | directions denote initiators; replies are implicit. No additional lateral access is implied.", "control", 16)
    flows = [
        ("F01 | Actors -> DFW API / regional ingress", "Private HTTPS 443 / SSH 22 / RDP 3389. No actor access to Control, admin, pod or node endpoints.", "session"),
        ("F02 | DFW API -> identity / provider services", "Verified HTTPS to Microsoft Entra ID and scoped regional OpenStack Identity / Nova / Neutron APIs. Exact endpoint list OPEN.", "control"),
        ("F03 | DFW orchestration -> regional gateways", "Restricted gateway administration HTTPS and management SSH. Separate management vs actor admission; listener/source policy OPEN.", "control"),
        ("F04 | API + regional gateways -> DFW PostgreSQL", "Verified TLS, dedicated Latch or per-regional-group DB credentials. Production listener and endpoint failover OPEN [D015].", "storage"),
        ("F05 | Authorized workloads -> DFW OpenBao", "Verified HTTPS; scoped Kubernetes auth, Agent secret delivery and direct signing/lease APIs. Endpoint / rotation integration OPEN [D023].", "control"),
        ("F06 | OpenBao -> Latch hosting APIs", "TokenReview for DFW / regional Latch hosting workloads only; excludes customer clusters. Verified HTTPS; endpoints / reviewer refresh OPEN [D023].", "control"),
        ("F07 | Enrolled devices -> DFW TACACS+", "Devices initiate AAA. All inter-datacenter traffic encrypted with authenticated peers and integrity; native TLS vs encrypted network OPEN [D026].", "control"),
        ("F08 | DFW TACACS+ -> DFW OpenLDAP", "Restricted directory lookup / authentication over verified encrypted LDAP. LDAPS vs StartTLS and failover endpoints OPEN [D025].", "control"),
        ("F09 | OpenBao -> DFW OpenLDAP", "Scoped temporary device-account lifecycle. LDAP replication stays within DFW; stale / isolated replicas must be excluded [D025].", "control"),
        ("F10 | Regional gateways -> own-region targets", "SSH 22 / RDP 3389, or explicit per-target nonstandard exceptions. OpenStack uses reserved external DNAT ports; see page 03.", "session"),
        ("F11 | Workloads -> AWS S3 / STS / KMS", "Controlled HTTPS 443 egress, scoped workload roles. Regional recordings direct to S3; DFW backup and authorized playback paths separate.", "storage"),
        ("F12 | Clusters -> approved local infrastructure", "Regional HA DNS and time services; not solely DFW-dependent. Allowlisted HTTPS repositories. General Internet egress is not permitted.", "neutral"),
        ("F13 | Warpgate -> customer Kubernetes API", "Verified HTTPS; upstream cluster token and per-grant impersonation for proxied user requests. Separate from hosting-cluster TokenReview.", "session"),
        ("F14 | Latch controller -> customer Kubernetes API", "Verified HTTPS; create and remove per-grant RBAC bindings. Customer-cluster access does not use OpenBao TokenReview.", "control"),
        ("F15 | Latch -> OpenStack / Nautobot inventory", "Resolve server / device RRNs on demand over verified HTTPS. Validate identity, CMS account, region and endpoint; no inventory mirror. See D029.", "control"),
        ("F16 | Latch -> Cloud Environments", "Verified HTTPS for temporary OpenStack session tokens; planned Kubernetes metadata / credential retrieval. Service identity is separate from actor Entra authentication.", "control"),
        ("F17 | Nova -> vendor-data service; VM bootstrap", "Protected service call for Linux cloud-init + public SSH CA; Nova delivers bootstrap at creation. Windows uses config-drive user data from the shared renderer.", "control"),
    ]
    for i, (title, body, kind) in enumerate(flows):
        p.box(f"f{i+1:02}", 40 + (i % 2) * 940, 540 + (i // 2) * 101,
              900, 90, title, body, kind, 14)
    p.box("encryption", 40, 1510, 590, 210, "OPEN [D001/D026] | inter-site protection",
          "Mandatory encryption, peer authentication and integrity for every inter-datacenter Control flow, including device AAA. Mechanism, termination points, key lifecycle and HA ownership undecided. No unencrypted fallback.", "open", 15, ref="D026")
    p.box("networking", 665, 1510, 590, 210, "OPEN [D001/D016] | implementation",
          "CNI, private load balancers, stable HA egress, IPAM, firewall ownership, source identities, cluster sharing and platform administration entry. No separate State network. No implied VPN / mesh product selection.", "open", 15, ref="D016")
    p.box("monitoring", 1290, 1510, 590, 210, "OPEN [D017/D021] | supporting services",
          "Telemetry platform, collectors, backend placement and outage behavior. Public AWS OIDC discovery / JWKS hosting only; Kubernetes APIs stay private. Local DNS / time upstreams and placement still require design.", "open", 15, ref="D017")
    return p


def topology():
    p = Page("07-topology", "Network topology | session paths and control dependencies",
             "Follow SSH, RDP and Kubernetes requests from left to right. Arrows start at the component making the request; replies are omitted. Blue dashed lines show network setup or VM provisioning. Gray dashed lines show IP allocation. Crossing lines are separate connections.",
             "Control C01-C17; boundary B01-B11; Gateway ingress; Target management; D001/D014-D016/D021/D026/D029",
             width=3500, height=3580)
    p.palette = {**PALETTE,
                 "control": ("#edf4ff", "#245a92"),
                 "session": ("#eaf7ef", "#216b47"),
                 "storage": ("#f2edfb", "#6c4796"),
                 "neutral": ("#f4f6f8", "#657487")}
    p.card_radius = 6
    p.line_width = 2.5
    p.session_line_width = 3.5
    p.panel_size = 18
    p.legend = "GREEN: sessions | BLUE: control calls | BLUE DASHED: provisioning / bootstrap delivery | PURPLE: live database state | GRAY DASHED: IP allocation"
    p.panel("regional-datacenter", 650, 180, 2790, 1420,
            "EACH TARGET REGION | ONE DATACENTER: Warpgate, OpenStack APIs, floating-IP pool and target networks; repeat this boundary per region", "session")
    p.panel("regional-gateway", 680, 380, 1060, 370,
            "Private gateway ingress + regional Warpgate HA group", "session")
    p.box("management-external", 1950, 235, 1440, 120,
          "Regional management external network | floating-IP allocation pool",
          "Neutron allocates 100.64.x.x floating IPs from this regional 100.64.0.0/10 pool and associates them with project routers.\nSeparate from project private networks. Gray dashed: Neutron IP allocation, not session traffic.", "neutral", 16)
    p.panel("customer-a", 1900, 400, 1540, 250,
            "Customer environment A | Neutron router A + private network A", "neutral")
    p.panel("customer-b", 1900, 680, 1540, 250,
            "Customer environment B | Neutron router B + private network B", "neutral")
    p.panel("private-network-a", 2755, 440, 670, 205,
            "Private Neutron network A | 10.0.0.0/24", "session")
    p.panel("private-network-b", 2755, 720, 670, 205,
            "Private Neutron network B | 10.0.0.0/24 (overlapping)", "session")
    p.panel("device-management", 2750, 1270, 690, 240,
            "Device management network | unique 100.64.0.0/10 addresses", "session")
    p.panel("dfw", 40, 1640, 3400, 490,
            "Latch control plane", "control")

    # Actor sessions share private ingress and the regional gateway.
    p.box("actors", 80, 450, 430, 150, "Rackspace operators and automation",
          "Obtain a grant from the Latch API\nUse the grant to log in through Warpgate\nCorporate, VPN or approved private links", size=17)
    p.box("ingress", 700, 450, 390, 150, "Private L4 load balancer — Kubernetes Service",
          "Dedicated private ingress subnets\nSSH :22 / RDP :3389\nOperators and automation", "session", 16)
    p.box("gw", 1220, 450, 480, 150, "Regional HA Warpgate",
          "Proxy SSH, RDP and Kubernetes requests\nSeparate session, admin and target policies\nFixed outbound IPs; targets in this region only", "session", 17)


    p.box("fip", 1950, 450, 600, 150, "Project A | Neutron network access rules",
          "Floating IP via router A: 100.64.1.10\nSSH: :22001 -> 10.0.0.10:22; RDP: :23001 -> :3389\nTarget firewall: allow gateway source IP + target port", "session", 17)
    p.box("fip-b", 1950, 730, 600, 150, "Project B | Neutron network access rules",
          "Floating IP via router B: 100.64.1.11\nSSH: :22001 -> 10.0.0.10:22; separate DNAT mapping\nTarget firewall: allow gateway source IP + target port", "session", 17)
    p.box("os", 2790, 480, 600, 150, "Target VM | Linux / Windows | 10.0.0.10",
          "Private Neutron port; target-port security group\nSSH :22 / Windows RDP :3389\nLinux: cloud-init vendor data -> TrustedUserCAKeys\nWindows: config-drive user data -> public CA trust", "session", 16,
          link="../../guides/vendor-data.md")
    p.box("os-b", 2790, 760, 600, 150, "Target VM | Linux / Windows | 10.0.0.10",
          "Private Neutron port; SSH :22 / Windows RDP :3389\nLinux: cloud-init vendor data -> TrustedUserCAKeys\nWindows: config-drive user data -> public CA trust\nPublic CA only; CA private key stays in OpenBao", "session", 16,
          link="../../guides/vendor-data.md")
    p.box("device", 2790, 1320, 600, 150, "Enrolled device | example 100.64.2.20:22",
          "Direct routed SSH; no Neutron port forwarding\nTemporary login account in OpenLDAP\nDevice checks login with tac_plus-ng (F07)", "session", 17)
    p.note("target-egress", 1950, 1270, 600, 75,
           "Fixed outbound source IPs; targets in this region only\nEnforce network policy outside managed targets", "session", 16)

    p.box("api-lb", 80, 1720, 430, 100, "Private L4 load balancer — Kubernetes Service",
          "Private HTTPS :443", "control", 16)
    p.box("api", 700, 1720, 540, 160, "Latch API / orchestration | HA",
          "Multiple replicas on Kubernetes\nPrivate HTTPS API :443\nIssue grants and manage gateway access", "control", 17)
    p.box("idp", 80, 190, 430, 180, "Microsoft Entra ID\nExternal corporate identity",
          "OAuth 2.0 / OpenID Connect\nHTTPS with certificate verification\nOperator sign-in / automation\nApp client credentials", "control", 16,
          link="../../decisions/actor-identity.md")
    p.box("pg", 1400, 1950, 540, 160, "Shared PostgreSQL HA",
          "Primary + 2 standbys\nSeparate database for Latch and each gateway group\nTLS with certificate verification", "storage", 17, ref="D015")
    p.box("bao", 2070, 1950, 540, 160, "OpenBao | 3-node Raft cluster",
          "Certificate signing and temporary credentials / leases\nSSH CA private key stays in OpenBao\nHTTPS with certificate verification", "control", 17, ref="D023")
    p.box("vendor-data", 1400, 1720, 540, 160, "Latch vendor-data service | private Nova endpoint",
          "Generate first-boot SSH CA configuration\nLinux: cloud-init vendor data\nWindows: config-drive user data\nSeparate from grant and signing APIs", "control", 16,
          link="../../guides/vendor-data.md")
    p.box("aaa", 2070, 1720, 500, 160, "tac_plus-ng | 2 active",
          "Authenticate device logins and authorize commands\nEnrolled devices connect using TACACS+\nCheck temporary accounts in OpenLDAP", "control", 17, ref="D004")
    p.box("ldap", 2810, 1720, 540, 160, "OpenLDAP | 2 peers",
          "Store temporary device login accounts\nEncrypted LDAP authentication and account lookup", "control", 17, ref="D025")
    p.box("provider", 700, 850, 540, 250, "Regional OpenStack APIs | inventory + provisioning",
          "Nova: look up server, project and running state\nNeutron: assign router external gateway IP\nNeutron: allocate / associate 100.64.x.x floating IPs\nNeutron: create / remove port forwarding\nNeutron: create / remove target security-group rules\nAllow gateway source IP + approved target port\nService authentication; HTTPS certificate verification", "control", 17,
          link="../../decisions/target-inventory-enrollment.md")
    p.note("network-rule-programming", 700, 1140, 500, 90,
           "Neutron: floating IPs, forwarding and firewalls\nAllow gateway source IP to approved target port\nSession traffic bypasses OpenStack APIs", "control", 16)


    p.panel("customer-kubernetes", 1900, 960, 1540, 250,
            "Customer Kubernetes environment | customer API access", "neutral")
    p.box("customer-kubernetes-api", 2790, 1020, 600, 140, "Customer Kubernetes API",
          "Warpgate: cluster token + per-grant impersonation\nLatch controller: create / remove grant RBAC bindings\nHTTPS with certificate verification", "session", 17)

    p.panel("shared-services", 40, 2170, 3400, 310,
            "RACKSPACE SHARED SERVICES | inventory and credential APIs; hosting location not specified", "control")
    p.box("cloud-environments", 650, 2240, 1190, 170, "Cloud Environments API | credentials + environment metadata",
          "Temporary OpenStack session tokens; passwords stay with the credential issuer\nCustomer Kubernetes credentials and metadata (planned integration)\nLatch retrieves credentials, then calls OpenStack or customer Kubernetes APIs\nService authentication is separate from operator sign-in through Entra ID", "control", 17,
          link="../../decisions/target-inventory-enrollment.md")
    p.box("nautobot", 2120, 2240, 1230, 170, "Rackspace Nautobot | network-device source of truth",
          "Look up device identity, CMS account, region and management IP by RRN\nValidate ownership, source mappings and target eligibility before granting access\nRegister targets in advance or during policy-approved requests; no inventory mirror\nInventory does not authorize access", "control", 17,
          link="../../decisions/target-inventory-enrollment.md")

    # Continuous component-to-component routes; region-local sessions stay inside.
    p.edge("actors", "ingress", "session")
    p.edge("ingress", "gw", "session")
    p.edge("gw", "fip", "session")
    p.edge("gw", "fip-b", "session", out=(1, .75),
           via=[(1840, 562.5), (1840, 805)])
    p.edge("gw", "customer-kubernetes-api", "session", out=(1, .9),
           via=[(1800, 585), (1800, 1090)])
    p.edge("gw", "device", "session", out=(1, .95),
           via=[(1760, 592.5), (1760, 1395)])
    p.edge("fip", "os", "session", into=(0, .3))
    p.edge("fip-b", "os-b", "session", into=(0, .3))
    p.edge("management-external", "fip", "neutral", out=(.5, 1), into=(1, .2),
           via=[(2670, 480)], dashed=True)
    p.edge("management-external", "fip-b", "neutral", out=(.55, 1), into=(1, .2),
           via=[(2742, 760)], dashed=True)
    p.edge("actors", "api-lb", out=(.5, 1), into=(.5, 0))
    # Separate orchestration / provisioning / inventory lanes above the API.
    p.edge("api", "gw", out=(.1, 0), into=(0, .85),
           via=[(754, 1680), (600, 1680), (600, 700), (1180, 700), (1180, 577.5)])
    p.edge("api", "idp", out=(0, .8), into=(0, .5),
           via=[(55, 1848), (55, 280)])
    p.edge("api", "pg", "storage", out=(1, .8), into=(0, .7),
           via=[(1300, 1848), (1300, 2062)])
    p.edge("api", "bao", out=(1, .6), into=(.3, 0),
           via=[(1360, 1816), (1360, 1925), (2232, 1925)])
    p.edge("gw", "pg", "storage", out=(.1, 1), into=(0, .3),
           via=[(1268, 1998)])
    p.edge("gw", "bao", out=(.25, 1), into=(.5, 0),
           via=[(1340, 1890), (2340, 1890)])
    p.edge("api", "provider", out=(.35, 0),
           via=[(889, 1650), (620, 1650), (620, 975)])
    p.edge("provider", "fip", out=(1, .24), into=(.5, 1),
           via=[(1460, 910), (1460, 625), (2250, 625)], dashed=True)
    p.edge("provider", "fip-b", out=(1, .48), into=(.5, 1),
           via=[(1540, 970), (1540, 915), (2250, 915)], dashed=True)
    p.edge("api", "customer-kubernetes-api", out=(1, .4), into=(.5, 1),
           via=[(1380, 1784), (1380, 1520), (2670, 1520), (2670, 1210), (3090, 1210)])
    p.edge("device", "aaa", out=(.5, 1), into=(.5, 0),
           via=[(3090, 1550), (2320, 1550)])
    p.edge("aaa", "ldap")
    p.edge("bao", "ldap", into=(.5, 1),
           via=[(3080, 2030)])
    p.edge("provider", "management-external", out=(.8, 0),
           via=[(1132, 790), (1200, 790), (1200, 295)], dashed=True)
    p.edge("api-lb", "api", into=(0, .3125))
    p.edge("api", "provider", out=(.65, 0), into=(.95, 1),
           via=[(1051, 1620), (660, 1620), (660, 1300), (1213, 1300)])
    p.edge("api", "cloud-environments", out=(.25, 1),
           via=[(835, 2150), (402.5, 2150), (402.5, 2325)])
    p.edge("api", "nautobot", out=(.75, 1), into=(.5, 1),
           via=[(1105, 2130), (1980, 2130), (1980, 2440), (2735, 2440)])
    p.edge("provider", "vendor-data", out=(1, .75), into=(.5, 0),
           via=[(1720, 1037.5), (1720, 1660), (1670, 1660)])
    p.edge("vendor-data", "bao",
           via=[(2000, 1800), (2000, 2030)])
    p.edge("provider", "os", out=(1, .08), into=(.95, 0),
           via=[(1720, 870), (1720, 380), (3360, 380)], dashed=True)
    p.edge("provider", "os-b", out=(1, .92), into=(.95, 0),
           via=[(1740, 1080), (1740, 665), (3360, 665)], dashed=True)

    p.panel("flow-legend", 40, 2520, 3400, 630,
            "FLOW LEGEND | F identifiers match the flow register", "neutral")
    p.note("flow-legend-help", 60, 2565, 3360, 40,
           "Arrows start at the component making the request; replies are omitted. Blue dashed: network setup or VM provisioning. Gray dashed: IP allocation. Crossing lines are separate connections. F labels identify flow types.", size=17)
    flows = [
        ("F01 | Operator and automation access", "Rackspace operators and automation -> private Kubernetes load balancers -> Latch API (HTTPS 443) or regional Warpgate gateways (SSH 22 / RDP 3389).", "session"),
        ("F02 | Sign-in and network access setup", "Latch -> Entra ID / OpenStack over HTTPS. Nova verifies servers. Neutron configures router gateways, floating IPs, port forwarding and target firewall rules.", "control"),
        ("F03 | Manage gateway access", "Latch API -> regional Warpgate gateways: restricted administration over HTTPS and a separate management SSH connection.", "control"),
        ("F04 | Read and write database state", "Latch API and regional gateways -> PostgreSQL, using TLS with certificate verification and separate database credentials.", "storage"),
        ("F05 | Sign certificates and retrieve credentials", "Authorized services -> OpenBao over HTTPS with certificate verification. Permissions limit access to signing, credentials, leases or public CA keys.", "control"),
        ("F07 | Authenticate and authorize device logins", "Enrolled devices -> tac_plus-ng using TACACS+ to authenticate logins and authorize commands.", "control"),
        ("F08 | Check directory accounts", "tac_plus-ng -> OpenLDAP: authenticate and look up accounts over encrypted LDAP with restricted permissions.", "control"),
        ("F09 | Create and remove temporary accounts", "OpenBao -> OpenLDAP: create and remove temporary device login accounts over encrypted LDAP with restricted permissions.", "control"),
        ("F10 | Connect to regional targets", "Warpgate -> targets in the same region: VM SSH / RDP through Neutron port forwarding; network-device SSH directly to management IPs.", "session"),
        ("F11 | AWS dependencies (page 08)", "Approved workloads -> AWS S3 / STS / KMS over controlled HTTPS 443. Storage and seal/unseal paths are drawn on page 08.", "neutral"),
        ("F13 | Proxy customer Kubernetes requests", "Warpgate -> customer Kubernetes API over HTTPS with certificate verification, using a cluster token and per-grant impersonation.", "session"),
        ("F14 | Create/remove grant permissions", "Latch controller -> customer Kubernetes API over HTTPS with certificate verification. Create and remove RBAC bindings for each grant.", "control"),
        ("F15 | Look up server and device details", "Latch -> Nova / Nautobot: look up targets by RRN; verify CMS account, region and endpoint. Register in advance or during policy-approved requests. No inventory mirror.", "control"),
        ("F16 | Retrieve infrastructure credentials", "Latch -> Cloud Environments: temporary OpenStack tokens; customer Kubernetes credentials and metadata (planned integration). Credentials alone do not authorize access.", "control"),
        ("F17 | Install SSH CA trust at provisioning", "Nova requests Linux vendor data; the service reads the public CA from OpenBao. Linux uses cloud-init vendor data; Windows uses config-drive user data. Trust is installed at first boot.", "control"),
    ]
    for i, (title, body, kind) in enumerate(flows):
        p.box(f"flow-legend-{i + 1:02}", 60 + (i // 4) * 840,
              2620 + (i % 4) * 125, 820, 120, title, body, kind, 16)

    p.panel("glossary", 40, 3190, 3400, 330,
            "GLOSSARY | terms used in this topology", "neutral")
    glossary = [
        ("HA | High availability", "Multiple service instances provide continuity when an instance fails."),
        ("FIP | Floating IP", "An address from an external Neutron network, used here to reach a private target through port forwarding."),
        ("DNAT | Destination network address translation", "Translate an incoming destination IP and port to the private VM IP and target port."),
        ("SG | Security group", "Neutron firewall rules on the VM network port. Allow only approved source IPs and target ports."),
        ("RBAC | Role-based access control", "Kubernetes roles and bindings define allowed actions. Latch creates and removes bindings for each grant."),
        ("CA | Certificate authority", "Signs SSH user certificates. VMs trust its public key; its private signing key stays in OpenBao."),
        ("RRN | Resource identifier", "Identifies a server or device for lookup in its authoritative inventory. An identifier does not authorize access."),
        ("CMS account | Infrastructure ownership scope", "Identifies infrastructure ownership and the permission scope for targets. Separate from an operator identity or VM login account."),
    ]
    for i, (title, body) in enumerate(glossary):
        p.box(f"glossary-{i + 1:02}", 60 + (i % 4) * 840,
              3240 + (i // 4) * 135, 820, 125, title, body, "neutral", 17,
              link="../../definitions/README.md")

    # Native edge labels sit on the routes, rather than in detached callouts.
    labels = {
        ("actors", "ingress"): ("F01\nSession login", (605, 525)),
        ("ingress", "gw"): ("F01\nLogin", (1155, 525)),
        ("gw", "fip"): ("F10\nSSH/RDP", (1780, 525)),
        ("gw", "fip-b"): ("F10\nSSH/RDP", (1890, 805)),
        ("gw", "customer-kubernetes-api"): ("F13\nKubernetes proxy", (2240, 1090)),
        ("gw", "device"): ("F10\nDevice SSH", (2240, 1395)),
        ("fip", "os"): ("F10\nSSH/RDP", (2610, 525)),
        ("fip-b", "os-b"): ("F10\nSSH/RDP", (2610, 805)),
        ("management-external", "fip"): ("F02\nAllocate IP", (2670, 440)),
        ("management-external", "fip-b"): ("F02\nAllocate IP", (2742, 700)),
        ("actors", "api-lb"): ("F01\nRequest grant", (295, 850)),
        ("api-lb", "api"): ("F01\nAPI requests", (605, 1770)),
        ("api", "gw"): ("F03\nGateway orchestration", (950, 700)),
        ("api", "idp"): ("F02\nSign-in", (55, 1300)),
        ("api", "pg"): ("F04\nAPI DB", (1350, 2062)),
        ("api", "bao"): ("F05\nSecrets / signing", (1700, 1925)),
        ("gw", "pg"): ("F04\nDatabase", (1268, 1300)),
        ("gw", "bao"): ("F05\nSecrets", (1340, 1420)),
        ("api", "provider"): ("F02\nProvision access", (760, 1650)),
        ("provider", "fip"): ("F02 config\nConfigure network access", (2130, 625)),
        ("provider", "fip-b"): ("F02 config\nConfigure network access", (2130, 915)),
        ("api", "customer-kubernetes-api"): ("F14\nCreate/remove grant permissions", (2200, 1520)),
        ("device", "aaa"): ("F07\nCheck device login", (2850, 1550)),
        ("aaa", "ldap"): ("F08\nCheck account", (2690, 1800)),
        ("bao", "ldap"): ("F09\nAccount lifecycle", (2850, 2030)),
        ("provider", "management-external"): ("F02 config\nNeutron allocates 100.64.x.x", (1510, 295)),
        ("provider", "vendor-data"): ("F17\nRequest vendor data", (1720, 1460)),
        ("vendor-data", "bao"): ("F05\nPublic CA", (2000, 2000)),
        ("provider", "os"): ("F17 config\nInstall SSH CA trust", (3100, 380)),
        ("provider", "os-b"): ("F17 config\nInstall SSH CA trust", (3100, 665)),
    }
    for edge in p.edges:
        if (edge.source, edge.target) == ("api", "provider") and edge.into == (.95, 1):
            edge.label, edge.label_at = "F15\nLook up server details", (900, 1300)
        elif edge.target == "cloud-environments":
            edge.label, edge.label_at = "F16\nGet credentials", (520, 2325)
        elif edge.target == "nautobot":
            edge.label, edge.label_at = "F15\nLook up device details", (2360, 2440)
        else:
            edge.label, edge.label_at = labels[(edge.source, edge.target)]

    return p


def storage_topology():
    p = Page("08-storage", "Backup and recording storage | OpenBao seal and recovery",
             "Arrows start at the component making the request; replies are omitted. Recording content returns through the Latch API. AWS requests use HTTPS 443 with certificate verification.",
             "Control B04/B05/B08/B10; D006/D009/D010/D015/D020-D024/D027; database recovery",
             width=3000, height=3320)
    p.palette = {**PALETTE, "control": ("#edf4ff", "#245a92"),
                 "session": ("#eaf7ef", "#216b47"),
                 "storage": ("#f2edfb", "#6c4796"),
                 "neutral": ("#f4f6f8", "#657487")}
    p.card_radius, p.line_width, p.panel_size = 6, 2.5, 18
    p.legend = "PURPLE: recording and backup requests | BLUE: review and unseal requests | AMBER DASHED: implementation decisions | RED: access and durability requirements"
    p.panel("region", 40, 180, 1580, 350,
            "EACH REGION | gateway recording upload", "session")
    p.panel("control-plane", 40, 590, 1580, 910,
            "LATCH CONTROL PLANE | recording review and service backups", "control")
    p.panel("aws", 1800, 180, 1150, 2050,
            "AWS us-west-2 | dedicated production account", "storage")
    p.box("gw", 80, 250, 500, 200, "Regional Warpgate gateways",
          "Record SSH and RDP sessions\nRecord Kubernetes requests and exec / attach terminals\nUpload directly with a restricted writer role", "storage", 19)
    p.note("regional-scope", 80, 465, 1460, 50,
           "Kubernetes port-forwarding records audit metadata only; forwarded TCP payloads are not recorded.", "storage", 18)
    p.box("records", 1840, 250, 500, 200, "Private S3 recording bucket",
          "Separate regional prefixes and IAM permissions\nLatch API has its own recording-reader role\nReview and export permissions enforced by Latch", "storage", 19)
    p.box("record-key", 2520, 250, 390, 200, "Recording encryption key",
          "S3 encrypts objects with AWS KMS\nSeparate from backup and OpenBao seal keys", "storage", 19, ref="D024")
    p.box("reviewer", 80, 700, 500, 200, "Authorized Rackspace reviewer",
          "Private API over HTTPS 443\nPlayback requires review permission\nDownload / export also requires export permission", "control", 19)
    p.box("api", 900, 700, 600, 200, "Latch API | recording review",
          "Check permissions for recording and environment\nRead with a separate service identity\nDeliver playback / download / export; audit access", "control", 19, ref="D006")
    p.box("identity", 1840, 620, 1070, 440, "AWS workload identity | implementation decisions [D021/D024]",
          "Workloads exchange a Kubernetes OIDC identity for temporary AWS credentials through STS. Use separate recording-writer, recording-reader, service-backup and OpenBao seal roles. Recovery access is independently authorized.\nS3 uses the relevant encryption key on the caller's behalf. OpenBao calls its seal key directly.\nDecide identity metadata hosting, credential acquisition and refresh, runtime compatibility, IAM / key policies, and independent recovery authentication.", "open", 20, ref="D021")
    p.box("sources", 80, 1200, 500, 220, "Protected service state",
          "PostgreSQL: base backups and WAL\nOpenBao: Raft snapshots\nOpenLDAP: full and pre-change backups", "storage", 20)
    p.box("jobs", 900, 1200, 600, 220, "Service backup workloads",
          "Separate service credentials and object prefixes\nIsolate PostgreSQL, OpenBao and OpenLDAP backups\nUpload through controlled outbound access", "storage", 20)
    p.box("backups", 1840, 1200, 500, 220, "Separate private S3 backup bucket",
          "Service prefixes with separate IAM permissions\n35-day retention for selected backup scopes\nSeparate upload and recovery permissions", "storage", 19)
    p.box("backup-key", 2520, 1200, 390, 220, "Backup encryption key",
          "S3 encrypts objects with AWS KMS\nSeparate from recording and OpenBao seal keys", "storage", 19, ref="D024")
    p.panel("bao-boundary", 40, 1560, 1580, 670,
            "LATCH CONTROL PLANE | OpenBao unseal and independent recovery custody", "control")
    p.box("bao", 80, 1650, 500, 220, "OpenBao | 3-node Raft cluster",
          "Dedicated seal role and temporary AWS credentials\nKMS protects the key that unlocks stored state\nStartup / restart / restore need seal-key access", "control", 19, ref="D020")
    p.box("seal-key", 1840, 1650, 500, 220, "Dedicated OpenBao seal key",
          "Same AWS KMS seal key for all three members\nSeparate from recording and backup encryption\nRetain original key for snapshot recovery", "control", 19, ref="D024")
    p.note("restore-keys", 900, 1875, 600, 65,
           "Restore needs two keys: the backup key decrypts the S3 snapshot; the original seal key unlocks OpenBao state.", "control", 18)
    p.box("shares", 80, 1980, 1420, 190, "Recovery shares | 3 of 5 held by independent custodians",
          "Keep shares outside Latch, OpenBao and the hosting Kubernetes cluster. At least three must remain available after loss of the control-plane datacenter. Shares authorize recovery operations; they replace neither KMS key and are not used for routine auto-unseal.", "control", 20, ref="D020")
    p.box("seal-open", 2520, 1650, 390, 480, "Unseal readiness | implementation decisions",
          "Retain a compatible KMS plugin.\nValidate independent bootstrap and recovery identity.\nTest cold startup, credential / key outages, and behavior while already unsealed.\nChoose custodians and share storage.", "open", 19, ref="D020")
    p.box("guard", 40, 2300, 930, 430, "Recording access and admission requirements",
          "Rackspace operators receive recordings through the API, with no S3 credentials, direct S3 delivery or gateway administration access. A target-access grant does not include recording-review permission.\nSSH / RDP recordings must lose no more than 5 seconds after gateway / node failure. Deny new sessions when durability cannot be met; end active sessions before exceeding that bound. The enforcement mechanism remains undecided [D010].", "guard", 21, ref="D010")
    p.box("retention", 1035, 2300, 930, 430, "Recording policy | implementation decisions",
          "Decide recording retention and deletion [D009]. Regional prefixes alone do not isolate customer environments. Validate storage compatibility, authorized reads / exports, continuity and recovery access [D021/D024].\nKubernetes request and exec / attach replay have POC evidence. Production credential / address integration, S3 export and durability validation remain open [D018/D019]. D010's 5-second policy names SSH / RDP; define Kubernetes durability explicitly.", "open", 20, ref="D009")
    p.box("recovery", 2030, 2300, 920, 430, "Backup isolation and recovery limits",
          "Backup roles cannot read recordings; recording roles cannot read backups. Service isolation within the backup bucket uses prefixes and IAM permissions. Services share the backup encryption key.\nRestore is coordinated across services and requires state reconciliation. Page 05 defines recovery targets and the accepted behavior during backup lag: continue operating and alert [D015/D020/D027]. Initial recovery stays within the selected AWS region.", "storage", 21, ref="D027")
    p.panel("glossary", 40, 2790, 2910, 450,
            "GLOSSARY | terms used in this diagram", "neutral")
    terms = [
        ("S3 | Object storage", "AWS storage service holding recording objects and service backups in separate private buckets."),
        ("IAM | Identity and Access Management", "AWS roles and policies restrict which workload can access a bucket, object prefix or encryption key."),
        ("OIDC | OpenID Connect", "Identity protocol used to prove a workload's Kubernetes identity when requesting temporary AWS credentials."),
        ("STS | Security Token Service", "AWS service that exchanges an approved workload identity for temporary role credentials."),
        ("KMS | Key Management Service", "AWS service managing separate keys for recording encryption, backup encryption and OpenBao auto-unseal."),
        ("SSE-KMS | S3 encryption using KMS", "S3 encrypts and decrypts objects using the selected KMS key. The caller needs the relevant S3 and key permissions."),
        ("WAL | Write-ahead log", "PostgreSQL change records archived with base backups to support recovery to a selected point in time."),
        ("Raft snapshot | OpenBao state backup", "Copy of OpenBao's replicated stored state. Recovery needs both the backup encryption key and original seal key."),
    ]
    for i, (title, body) in enumerate(terms):
        p.box(f"glossary-{i+1:02}", 60+(i%4)*725, 2850+(i//4)*185,
              705, 175, title, body, "neutral", 18)
    # F11 identifies AWS dependencies in the main flow register, not step order.
    def flow(source, target, label, at, kind="storage", **kwargs):
        p.edge(source, target, kind, **kwargs)
        p.edges[-1].label, p.edges[-1].label_at = label, at
    flow("gw", "records", "F11\nUpload recordings", (1100, 350))
    flow("records", "record-key", "F11\nEncrypt", (2430, 350))
    flow("reviewer", "api", "F01\nReview / export", (740, 800), "control")
    flow("api", "records", "F11\nRead recording", (1680, 650),
         into=(.5, 1), via=[(1680,800),(1680,500),(2090,500)])
    flow("jobs", "sources", "Read backup\nService protocol", (740, 1310), out=(0,.5), into=(1,.5))
    flow("jobs", "backups", "F11\nUpload backup", (1670, 1310))
    flow("backups", "backup-key", "F11\nEncrypt", (2430, 1310))
    flow("bao", "seal-key", "F11\nAuto-unseal", (1100, 1760), "control")
    return p


def targets():
    p = Page("03-targets", "Regional target connectivity | routing and ownership",
             "Every gateway group serves its own region. Example IPs/ports below are illustrative reservations, not assigned production addresses.",
             "Target management network; OpenStack network / ownership matrix; D001-D005/D016/D018/D019/D025/D026")
    p.box("gateway", 40, 220, 380, 230, "Regional HA gateway group",
          "Small fixed set of distinct egress IPs, stable across pod/node failure. Shared regional gateways admit each identity only to approved targets.\nHA egress mechanism OPEN [D016].", "session", ref="D016")
    p.box("enforce", 40, 530, 380, 500, "Required external source enforcement",
          "Only approved regional gateway egress and explicitly approved management / break-glass systems may reach target management endpoints.\nEnforce outside guest / device administrator control; host firewall is supplementary.\nWorkstation direct target access denied.\nGlobally unique management floating IPs and device management IPs from 100.64.0.0/10. Customer-private networks may overlap behind DNAT.\nOPEN [D001]: enforcement mechanism, ownership and exact allocations.", "open", 16, ref="D001")
    p.panel("os", 480, 170, 1400, 570, "OPENSTACK OS TARGETS | shared regional management external network; separate public pools", "session")
    p.box("fip", 520, 270, 380, 220, "Management floating IP",
          "One FIP per customer project / Neutron router, shared across targets.\nExample only: 100.64.1.10\nDistinct stable external port reservations per target / transport.", "session")
    p.box("dnat", 960, 270, 380, 220, "Scoped Neutron forwarding",
          "Example TCP mappings:\n:22001 -> Linux A:22\n:22002 -> Windows B:22\n:23002 -> Windows B:3389\nExternal pool 1024-65535; exclusions OPEN.", "session", 16)
    p.box("hosts", 1400, 270, 440, 220, "Linux / Windows targets",
          "SSH 22; Windows RDP 3389. CA-only SSH trust and pinned target verification. RDP trusted TLS + NLA, listener and firewall managed by target operator.\nOS account model OPEN [D003].", "session", ref="D003")
    p.edge("gateway", "fip", "session", out=(1, .5), into=(0, .5), via=[(450, 335), (450, 380)])
    p.edge("fip", "dnat", "session")
    p.edge("dnat", "hosts", "session")
    p.box("latch-owner", 520, 550, 620, 145, "Latch owns scoped lifecycle operations",
          "FIP allocate/release, endpoint reservations and forwarding as grants / cleanup need it. Allocation alone does not authorize forwarding. Keep reservations until safe unenrollment / cleanup.", "control", 15)
    p.box("platform-owner", 1180, 550, 660, 145, "Platform operator owns network / enforcement",
          "External nets, pools, routers, routing, quotas and source enforcement. Latch cannot change platform topology or enforcement policy. Customers cannot self-allocate management FIPs.", "neutral", 15)
    p.panel("device-path", 480, 800, 1400, 280, "DIRECT MANAGEMENT ENDPOINTS | separate OS / network-device destination policies", "session")
    p.box("device", 700, 865, 480, 165, "Enrolled network device",
          "Gateway -> management IP:22.\nOpenBao leases directory identity; password remains gateway-only. Device uses TACACS+ auth and per-command role checks. No local device account creation.", "session", 15)
    p.box("aaa", 1360, 865, 480, 165, "DFW TACACS+ -> DFW OpenLDAP",
          "DEVICE initiates AAA to DFW: 2 active tac_plus-ng (working assumption) / 2 LDAP peers. No regional fallback. Configuration / encryption OPEN [D004/D026].", "control", 15, ref="D026")
    p.edge("gateway", "device", "session", out=(1, .8), via=[(450, 404), (450, 947.5)])
    p.note("direct", 485, 875, 190, 65, "Direct SSH\n(no Neutron DNAT)", "session", 14)
    p.edge("device", "aaa", "control")
    p.note("aaa-flow", 1195, 867, 150, 65, "Device -> DFW AAA", "control", 13)
    p.box("physical", 40, 1120, 590, 260, "Other enrolled targets / endpoint lifecycle",
          "Physical / Ironic OS paths require independent validation, including DNAT and external restrictions; VM coverage does not prove physical coverage.\nReplacement server = new enrollment. Same-owner router changes require safe revalidation / endpoint update. Customer transfers OPEN [D002].", "neutral", 16, ref="D002")
    p.box("capacity", 665, 1120, 590, 260, "OPEN [D001] | capacity and implementation",
          "Per-project / router endpoint limits, exclusions, scoped service identities and source-enforcement realization. Grow at enrollment within approved limits; on exhaustion refuse new enrollment and alert while preserving existing endpoints.\nForwarding lifetime includes account cleanup, not grant expiry alone.", "open", 16, ref="D001")
    p.box("k8s", 1290, 1120, 590, 260, "DEFERRED / OPEN [D018/D019] | Kubernetes targets",
          "Kubernetes hosting of Latch is accepted. Production target-access integration is distinct: Cloud Environments credential retrieval / refresh is deferred; upstream connection IP vs verified hostname unresolved. No selected production Neutron path or TLS bypass.", "open", 16, ref="D019")
    return p


def lifecycle():
    p = Page("04-lifecycle", "Access lifecycle | grant, provision, login and revoke",
             "Logical sequence and authority boundaries. The CLI command syntax and implemented account behavior belong to the access guides, not this production design.",
             "Production README; D002/D003/D006/D008/D010/D013/D015/D018/D023/D025")
    columns = [("actor", 40, 350, "RACKSPACE USER / AUTOMATION"), ("dfw", 430, 480, "DFW AUTHORITY / ORCHESTRATION"),
               ("gw", 950, 440, "REGIONAL GATEWAY"), ("target", 1430, 450, "TARGET / TRUST")]
    for id, x, w, title in columns:
        p.note("col-" + id, x, 175, w, 56, title, "control" if id == "dfw" else "neutral", 16)
    p.box("request", 40, 275, 350, 180, "1 | Request a grant",
          "Authenticate Rackspace identity. Choose customer environment / target, transport, role and duration. Submit to private API over HTTPS 443.", "control")
    p.box("authorize", 430, 275, 480, 180, "Validate and durably record intent",
          "Ownership / inventory / policy checks. Latch DB transaction uses shared synchronous PostgreSQL policy. Grant / actor / customer / target IDs bind subsequent work.", "control")
    p.box("prereq", 950, 275, 440, 180, "Required authoritative dependencies [D015]",
          "New admission / reconnect needs DFW authorization, state and signing plus recording health. No autonomous regional cached admission.", "guard", ref="D015")
    p.box("trust", 1430, 275, 450, 180, "OPEN [D002/D003/D005] | trust / accounts",
          "Production OS account strategy, CA scope across customer environments, rotation and transfers. Temporary actor-account POC evidence does not select the production account model.", "open", ref="D003")
    p.edge("request", "authorize")
    p.box("not-ready", 40, 530, 350, 220, "Do not report ready on partial success",
          "Coordinate provisioning, record failures, retry idempotently and track cleanup_pending. Detailed transaction / concurrency implementation OPEN [D015].", "open", ref="D015")
    p.box("prepare", 430, 530, 480, 220, "2 | Coordinate scoped preparation",
          "When applicable, request scoped Neutron forwarding. OS lifecycle: restricted management SSH THROUGH regional gateway. Device account: OpenBao lease -> DFW LDAP. Create separate actor gateway admission.", "control")
    p.box("management", 950, 530, 440, 220, "Restricted gateway management path",
          "DFW -> regional gateway -> target latch account / protected helper. Management and actor admissions remain separate. Scoped credentials / signing via OpenBao. No direct DFW-to-target SSH.", "control")
    p.box("provision", 1430, 530, 450, 220, "Apply authorized account / role",
          "OS helper model illustrates lifecycle; production choice remains D003. Device: leased directory identity, not local user creation. Independently verify SSH host / RDP TLS trust and readiness.", "control")
    p.edge("authorize", "prepare", out=(.5, 1), into=(.5, 0))
    p.edge("prepare", "management")
    p.edge("management", "provision")
    p.box("login", 40, 835, 350, 180, "3 | Use the ready grant",
          "CLI connects to private regional SSH / RDP gateway. Actor, target, role, grant expiry and transport must match the admission.", "session")
    p.box("session", 950, 835, 440, 180, "Admit + record SSH / RDP",
          "OpenBao holds signing keys; scoped short-lived credentials. Record actor / grant / CMS account association. Regional recording uploads go directly to private S3.", "session")
    p.box("target-login", 1430, 835, 450, 180, "Target enforces the selected role",
          "Gateway independently verifies target trust. Device initiates DFW TACACS+ AAA / command checks. Session payload follows actor -> gateway -> target.", "session")
    p.edge("login", "session", "session")
    p.note("bypass", 445, 847, 450, 62, "SESSION PATH | regional gateway; payload bypasses the DFW API", "session", 14)
    p.box("recording", 430, 940, 480, 110, "OPEN IMPLEMENTATION [D010]",
          "<=5s trailing recording loss on gateway/node failure; deny admissions / terminate before durability guarantee is exceeded.", "open", 14, ref="D010")
    p.edge("management", "session", out=(.5, 1), into=(.5, 0))
    p.edge("session", "target-login", "session")
    p.box("expire", 40, 1130, 350, 175, "4 | Revoke or reach expiry",
          "Actor / operator revocation, or existing grant expiry policy. Expose distinct status for revocation, session closure and account cleanup.", "control")
    p.box("revoke", 430, 1130, 480, 175, "Durably record revocation",
          "Persist intent in authoritative state. Trigger closure and cleanup; retain retries and pending age across failures and recovery. Durable acknowledgement is not completed termination.", "control")
    p.box("close", 950, 1130, 440, 175, "Best-effort close [D013]",
          "Disable admission and attempt session closure promptly. Retry failures after gateway / connectivity recovery. No guaranteed termination deadline.", "control", ref="D013")
    p.box("cleanup", 1430, 1130, 450, 175, "Reconcile accounts / leases / network",
          "Track cleanup_pending separately. Account / process cleanup may lag session closure. Release forwarding / endpoint resources only when lifecycle rules allow.", "control")
    p.edge("expire", "revoke")
    p.edge("revoke", "close")
    p.edge("close", "cleanup")
    p.box("review", 40, 1340, 1840, 75, "Independent recording access [D006/D008]",
          "DFW API checks Rackspace reviewer permissions for the recording and its customer environment; downloads/exports also require export permission. No direct S3 links / credentials; no redaction guarantee.", "storage", 14, ref="D006")
    return p


def recovery():
    p = Page("05-recovery", "Availability and recovery | targets, dependencies and gates",
             "All RPO/RTO values are accepted design targets, not measured production guarantees. No regional admission fallback or prepared alternate site is implied.",
             "Database recovery; D007/D010/D013/D015/D020-D027")
    p.box("pg", 40, 220, 590, 290, "DFW PostgreSQL | 1 primary + 2 standbys [D015]",
          "Separate worker nodes / independent storage. Commit requires primary + >=1 synchronous standby for Latch AND gateway databases.\nPause writes if synchronous replication or safe promotion cannot be established; no asynchronous fallback.\nOPEN: supported promotion-safety mechanism, storage and application coordination.", "storage", 16, ref="D015")
    p.box("bao", 665, 220, 590, 290, "DFW OpenBao | 3 Raft voters [D020]",
          "Separate workers / independent encrypted volumes. Two-member quorum tolerates one member failure. AWS KMS auto-unseal using separate seal key.\n3-of-5 recovery shares: independent custody and DFW-loss availability required.\nOPEN: custodians, key / identity controls, storage and failure validation.", "control", 16, ref="D020")
    p.box("ldap", 1290, 220, 590, 290, "DFW device AAA | 2 TACACS+ + 2 LDAP [D025]",
          "Two active tac_plus-ng services (working assumption) and active-active OpenLDAP peers on separate workers; LDAP independent encrypted volumes.\nExclude stale / isolated peers, enforce account expiry independently.\nOPEN: replication / partition eligibility policy, endpoint publication, encryption and configuration.", "control", 16, ref="D025")
    p.panel("bucket", 40, 565, 1840, 280, "ONE PRIVATE BACKUP BUCKET | us-west-2 | separate from recordings | dedicated backup SSE-KMS key [D024]", "storage")
    p.box("pgbackup", 75, 625, 520, 170, "PostgreSQL backup scope",
          "Daily physical base backup + continuous WAL; 35-day PITR window. Separate prefix / credentials. Continue writes and alert on archive lag: restore RPO may exceed target.", "storage", 16)
    p.box("baobackup", 700, 625, 520, 170, "OpenBao backup scope",
          "Snapshot every 5 minutes, 35-day retention. Dedicated prefix / credentials. Continue operations and alert during snapshot lag; recovery loss may exceed target.", "storage", 16)
    p.box("ldapbackup", 1325, 625, 520, 170, "LDAP backup scope [D027]",
          "Full backup every 5 minutes + pre-change copies, 35-day retention. Dedicated prefix / credentials. Continue operations and alert on lag. Quarterly restore exercises.", "storage", 16, ref="D027")
    p.edge("pg", "bucket", "storage", out=(.5, 1), into=(295 / 1840, 0))
    p.edge("bao", "bucket", "storage", out=(.5, 1), into=(.5, 0))
    p.edge("ldap", "bucket", "storage", out=(.5, 1), into=(1545 / 1840, 0))
    cards = [
        ("pg-objective", "PostgreSQL recovery targets", "Covered node failure:\nRPO 0 acknowledged writes / RTO 5 min.\nS3 restore with DFW usable:\nRPO 5 min / RTO 1 hour.\nArchive lag may exceed restore RPO; local synchronous safety still applies.", "storage"),
        ("bao-objective", "OpenBao recovery targets", "Covered node failure with quorum:\nRPO 0 acknowledged writes / RTO 5 min.\nSnapshot restore with DFW usable:\nRPO 15 min / RTO 1 hour.\nBackup lag may exceed snapshot RPO.", "control"),
        ("ldap-objective", "LDAP recovery targets", "Eligible surviving peer:\nRTO 5 min; no zero-loss guarantee.\nBackup restore with DFW usable:\nRPO 15 min / RTO 1 hour.\nReconcile directory before reopening AAA; lag may exceed backup RPO.", "control"),
        ("recording-objective", "Recording is a separate durability gate", "SSH and RDP: <=5 sec trailing loss for abrupt gateway/node failure.\nOPEN [D010]: crash-safe storage, enforcement and recovery testing. Scratch + upload at session end is insufficient alone. Site-loss recording RPO still OPEN.", "open"),
    ]
    for i, (id, title, body, kind) in enumerate(cards):
        p.box(id, 40 + i * 470, 900, 430, 275, title, body, kind, 15,
              ref="D010" if i == 3 else "")
    p.box("site", 40, 1230, 900, 165, "DFW site loss [D007] | safe control plane within 24 hours",
          "OPEN: recovery location, prepared capacity, connectivity to every region and independent AWS/KMS / recovery-share access. us-west-2 dependence accepted; no initial AWS cross-region recovery. PostgreSQL target RPO 5 min, subject to archive-lag exception.", "open", 15, ref="D007")
    p.box("reconcile", 980, 1230, 900, 165, "Recovery gate | do not resurrect permissions",
          "PostgreSQL, OpenBao and LDAP restores are not atomic. Reconcile expired / revoked grants and uncertain accounts before reopening access. Fail closed / reprovision when validity cannot be established. Existing-session isolation behavior and best-effort closure remain unvalidated.", "guard", 15)
    return p


def decisions():
    p = Page("06-decisions", "Decision register | open choices and implementation gates",
             "Amber marks unresolved choices, deferred scope or open implementation work. BASELINE means accepted intent, not built or proven. Click a card for its source record.",
             "Decision register and individual records, snapshot 2026-12-13; superseded D011/D012 retained for traceability")
    records = [
        ("D001", "OPEN | Network enforcement / ownership", "Exact flows, IPAM, external target restrictions, source identities, platform administration entry and implementation owners."),
        ("D002", "OPEN | CA scope and customer transfers", "Evaluate CAs per customer environment, compromise isolation and ownership-transfer trust / grant lifecycle."),
        ("D003", "OPEN | Production OS account strategy", "Choose on-demand actor, shared or native OS identities; roles, concurrency, attribution and cleanup per OS."),
        ("D004", "ASSUMPTION / OPEN WORK | Device AAA", "Use tac_plus-ng for planning. Validate configuration, compatibility, Security / compliance and operating costs."),
        ("D005", "OPEN | CA rotation / crypto agility", "Routine / emergency rotation, target trust updates, migration and future cryptographic requirements."),
        ("D006", "OPEN | Gateway lockdown / recording access", "Least-privilege runtime mapping, API review / export implementation, limits, audit and stream revocation."),
        ("D007", "TARGETS ACCEPTED / RECOVERY OPEN", "24h safe site recovery; PG 5min target loss with archive-lag exception. Site, capacity and independent access TBD."),
        ("D008", "DEFERRED | Sensitive recording contents", "Redaction and original-versus-derived delivery undecided. Recordings / exports carry no sanitization guarantee."),
        ("D009", "OPEN | Retention policy", "Indefinite retention is a preference only. Final scope, archival, costs, access and exceptions need agreement."),
        ("D010", "BASELINE / OPEN WORK | Recording", "Mandatory; <=5s trailing loss on gateway/node failure. Crash-safe mechanism / enforcement unselected; no unrecorded mode."),
        ("D013", "BASELINE / OPEN WORK | Revocation", "Best-effort close + retries, no deadline. Validate delayed termination, pending cleanup and recovery behavior."),
        ("D014", "BASELINE / OPEN WORK | Placement", "DFW control plane and regional Kubernetes HA gateways. Select failure domains, cluster ownership and recovery design."),
        ("D015", "BASELINE / OPEN WORK | Shared HA PG", "Primary + 2 standbys; primary + >=1 sync commit. Safe-promotion mechanism, storage and coordination still open."),
        ("D016", "OPEN | Kubernetes networking", "CNI, private LB and stable regional HA target-facing egress IPs. No implementation mechanism selected."),
        ("D017", "OPEN | Observability", "OpenTelemetry tooling, Datadog or both; collector/backend topology and outage behavior undecided."),
        ("D018", "DEFERRED IMPLEMENTATION | K8s credentials", "Cloud Environments direction accepted; credential contract, refresh, bootstrap and connectivity implementation deferred."),
        ("D019", "OPEN | K8s upstream addressing", "Choose gateway DNS override vs separate connect-IP. Preserve verified hostname / CA; no production path selected."),
        ("D020", "BASELINE / OPEN WORK | OpenBao HA", "3 Raft voters / KMS seal / snapshots / 3-of-5 shares. Select custody, storage, key controls and test recovery."),
        ("D021", "BASELINE / OPEN WORK | AWS identity", "Kubernetes OIDC -> STS. Public metadata hosting, scoped IAM mapping, refresh and independent recovery auth open."),
        ("D022", "BASELINE / OPEN WORK | AWS account", "Dedicated production account / us-west-2, separate labs. Governance and outage / recovery runbooks remain open."),
        ("D023", "BASELINE / OPEN WORK | Credential delivery", "OpenBao custody, cluster auth, Agent memory files / signing APIs. Rotation, TokenReview and outage integration open."),
        ("D024", "BASELINE / OPEN WORK | Three KMS keys", "Separate seal, recording and backup keys. Policies, rotation, lifecycle and independent recovery validation open."),
        ("D025", "BASELINE / OPEN WORK | Device AAA HA", "2 TACACS+ / 2 LDAP in DFW. Endpoint, stale-peer / partition safeguards, expiry and reconciliation implementation open."),
        ("D026", "DEFERRED CHOICE | TACACS+ protection", "Native TLS vs network encryption undecided. Every inter-site flow still requires peer auth, integrity and encryption."),
        ("D027", "BASELINE / OPEN WORK | LDAP recovery", "5min + pre-change backups / 35 days. Tooling, non-atomic restore reconciliation and failure exercises remain open."),
    ]
    # Column-major reading order; each native card remains individually editable.
    for i, (ref, title, body) in enumerate(records):
        col, row = divmod(i, 9)
        p.box(ref, 40 + col * 625, 215 + row * 130, 590, 119,
              f"{ref}  {title}", body, "open", 14, ref=ref)
    p.box("superseded", 1290, 1125, 590, 119, "D011 / D012 | SUPERSEDED",
          "Three management sites / cross-site commit are historical. D014/D015 replace that topology; D007 sets current recovery targets.", "neutral", 14, link="../../decisions/README.md")
    p.box("review-use", 1290, 1255, 590, 119, "Review / implementation handoff",
          "Agree owners and acceptance evidence for open work in the source records. No diagram callout closes a decision or establishes production validation.", "control", 14, link="../../decisions/README.md")
    return p


def write_drawio(pages):
    root = ET.Element("mxfile", {"host": "app.diagrams.net", "type": "device",
                                "compressed": "false",
                                "modified": "2026-12-14T00:00:00.000Z",
                                "agent": "Latch production diagram generator"})
    for page in pages:
        d = ET.SubElement(root, "diagram", {"id": page.slug, "name": f"{pages.index(page)+1:02} " + page.title.split(" | ")[0]})
        model = ET.SubElement(d, "mxGraphModel", {"dx": str(page.width), "dy": str(page.height), "grid": "1",
            "gridSize": "10", "guides": "1", "tooltips": "1", "connect": "1", "arrows": "1",
            "fold": "1", "page": "1", "pageScale": "1", "pageWidth": str(page.width),
            "pageHeight": str(page.height), "math": "0", "shadow": "0", "background": "#ffffff"})
        cells = ET.SubElement(model, "root")
        ET.SubElement(cells, "mxCell", {"id": "0"})
        ET.SubElement(cells, "mxCell", {"id": "1", "parent": "0"})
        # Panels first, connectors next, opaque content last.
        for b in [b for b in page.boxes if b.panel]:
            xml_box(cells, b, page.palette, page.card_radius)
        for e in page.edges:
            color = page.palette[e.kind][1]
            line_width = page.session_line_width if e.kind == "session" else page.line_width
            style = (f"edgeStyle=none;rounded=0;html=1;strokeColor={color};strokeWidth={line_width};"
                     "endArrow=block;endFill=1;"
                     f"exitX={e.out[0]};exitY={e.out[1]};exitPerimeter=0;"
                     f"entryX={e.into[0]};entryY={e.into[1]};entryPerimeter=0;")
            if e.dashed:
                style += "dashed=1;dashPattern=6 4;"
            if e.label:
                style += (f"fontFamily=Arial;fontSize=18;fontStyle=1;fontColor={color};"
                          "labelBackgroundColor=#ffffff;align=center;verticalAlign=middle;")
            cell = ET.SubElement(cells, "mxCell", {"id": e.id, "parent": "1", "edge": "1",
                "source": e.source, "target": e.target, "style": style})
            g = ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
            if e.label:
                cell.set("value", escape(e.label).replace("\n", "<br>"))
                g.set("x", str(2 * page.label_fraction(e) - 1))
                g.set("y", "0")
            if e.via:
                a = ET.SubElement(g, "Array", {"as": "points"})
                for x, y in e.via:
                    ET.SubElement(a, "mxPoint", {"x": str(x), "y": str(y)})
        for b in [b for b in page.boxes if not b.panel]:
            xml_box(cells, b, page.palette, page.card_radius)
        xml_box(cells, Box("title", 40, 28, page.width - 80, 55, page.title, size=28, label=True))
        xml_box(cells, Box("subtitle", 40, 90, page.width - 80, 60, page.subtitle + "\n" + page.legend, size=14, label=True))
        xml_box(cells, Box("footer", 40, page.height - 43, page.width - 80, 35,
            f"{pages.index(page)+1:02} / {len(pages):02}  |  DESIGN BASELINE - NOT DEPLOYED / VALIDATED  |  2026-12-13  |  Sources: {page.sources}",
            size=11, label=True, link="../README.md"))
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(HERE / "latch-production.drawio", encoding="utf-8", xml_declaration=True)


def xml_box(parent, b, palette=PALETTE, card_radius=0):
    fill, stroke = palette[b.kind]
    if b.panel:
        style = (f"rounded=0;html=1;whiteSpace=wrap;fillColor={fill};fillOpacity=35;"
                 f"strokeColor={stroke};strokeWidth=1;verticalAlign=top;align=left;"
                 "spacingTop=14;spacingLeft=16;spacingRight=16;")
    elif b.label:
        style = ("text;html=1;whiteSpace=wrap;fillColor=none;strokeColor=none;"
                 "verticalAlign=top;align=left;spacing=0;")
    else:
        style = (f"rounded=0;html=1;whiteSpace=wrap;fillColor={fill};strokeColor={stroke};"
                 "strokeWidth=1.5;verticalAlign=top;align=left;spacingTop=14;"
                 "spacingLeft=16;spacingRight=16;spacingBottom=12;")
        if card_radius:
            style = style.replace("rounded=0;", f"rounded=1;absoluteArcSize=1;arcSize={card_radius * 2};", 1)
        if b.kind == "open":
            style += "dashed=1;dashPattern=6 3;"
    style += f"fontFamily=Arial;fontColor={INK};fontSize={b.size};overflow=hidden;"
    attrs = {"id": b.id, "label": b.html(), "tooltip": b.title + "\n" + b.body}
    if b.link:
        attrs["link"] = b.link
    obj = ET.SubElement(parent, "object", attrs)
    c = ET.SubElement(obj, "mxCell", {"parent": "1", "vertex": "1", "style": style})
    ET.SubElement(c, "mxGeometry", {"x": str(b.x), "y": str(b.y), "width": str(b.w),
                                   "height": str(b.h), "as": "geometry"})


def svg_box(b, palette=PALETTE, card_radius=0):
    fill, stroke = palette[b.kind]
    content = []
    if not b.label:
        attrs = f'x="{b.x}" y="{b.y}" width="{b.w}" height="{b.h}" fill="{fill}" stroke="{stroke}"'
        if b.panel:
            attrs += ' fill-opacity="0.35" stroke-width="1"'
        else:
            attrs += ' stroke-width="1.5"'
            if card_radius:
                attrs += f' rx="{card_radius}"'
        if b.kind == "open" and not b.panel:
            attrs += ' stroke-dasharray="6 3"'
        content.append(f"<rect {attrs}/>")
    title_size, titles, body = b.lines()
    x = b.x + (0 if b.label else 16)
    y = b.y + (title_size if b.label else 14 + title_size)
    for line in titles:
        content.append(f'<text x="{x}" y="{y}" font-size="{title_size}" font-weight="700">{escape(line)}</text>')
        y += title_size * 1.25
    if body:
        y += 8 + b.size - title_size
        for line in body:
            content.append(f'<text x="{x}" y="{y}" font-size="{b.size}">{escape(line)}</text>')
            y += b.size * 1.25
    result = "\n".join(content)
    if b.link:
        result = f'<a href="{escape("../" + b.link, quote=True)}">{result}</a>'
    return f'<g><title>{escape(b.title + " - " + b.body)}</title>{result}</g>'


def edge_label_bounds(edge):
    x, y = edge.label_at
    lines = edge.label.splitlines()
    width = max(map(len, lines)) * 18 * .63 + 12
    height = len(lines) * 22 + 6
    return x-width/2, y-height/2, width, height


def write_svg(page, index, total):
    content = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{page.width}" height="{page.height}" viewBox="0 0 {page.width} {page.height}">',
               f'<title>{escape(page.title)}</title>',
               f'<desc>{escape(page.subtitle)} This is a design baseline, not a built or validated production environment.</desc>',
               '<defs>']
    for kind, (_, stroke) in page.palette.items():
        content.append(f'<marker id="arrow-{kind}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="{stroke}"/></marker>')
    content += ['</defs>', f'<rect width="{page.width}" height="{page.height}" fill="white"/>',
                f'<g font-family="Arial, sans-serif" fill="{INK}">']
    for b in page.boxes:
        if b.panel:
            content.append(svg_box(b, page.palette, page.card_radius))
    for e in page.edges:
        points = " ".join(f"{x},{y}" for x, y in page.points(e))
        dash = ' stroke-dasharray="6 4"' if e.dashed else ""
        line_width = page.session_line_width if e.kind == "session" else page.line_width
        content.append(f'<polyline points="{points}" fill="none" stroke="{page.palette[e.kind][1]}" stroke-width="{line_width}" marker-end="url(#arrow-{e.kind})"{dash}/>')
    for b in page.boxes:
        if not b.panel:
            content.append(svg_box(b, page.palette, page.card_radius))
    for e in page.edges:
        if e.label:
            x, y, w, h = edge_label_bounds(e)
            cx, cy = e.label_at
            content.append(f'<g><title>{escape(e.label + ": " + e.source + " -> " + e.target)}</title>'
                           f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="white"/>')
            lines = e.label.splitlines()
            for i, line in enumerate(lines):
                baseline = cy + 6 + (i - (len(lines)-1)/2) * 22
                content.append(f'<text x="{cx}" y="{baseline}" text-anchor="middle" font-size="18" '
                               f'font-weight="700" fill="{page.palette[e.kind][1]}">{escape(line)}</text>')
            content.append('</g>')
    content.append(svg_box(Box("title", 40, 28, page.width - 80, 55, page.title, size=28, label=True)))
    content.append(svg_box(Box("subtitle", 40, 90, page.width - 80, 60, page.subtitle + "\n" + page.legend, size=14, label=True)))
    content.append(svg_box(Box("footer", 40, page.height - 43, page.width - 80, 35,
        f"{index:02} / {total:02}  |  DESIGN BASELINE - NOT DEPLOYED / VALIDATED  |  2026-12-13  |  Sources: {page.sources}", size=11, label=True)))
    content += ["</g>", "</svg>"]
    (HERE / "previews" / f"{page.slug}.svg").write_text("\n".join(content) + "\n")


def validate(pages):
    """Artifact checks, including stable decision coverage and source references."""
    seen_refs = set()
    for page in pages:
        ids = [b.id for b in page.boxes] + [e.id for e in page.edges]
        assert len(ids) == len(set(ids)), f"Duplicate ids on {page.slug}"
        for b in page.boxes:
            assert b.x >= 0 and b.y >= 0 and b.x + b.w <= page.width and b.y + b.h <= page.height, b.id
            size, titles, body = b.lines()
            text_height = len(titles) * size * 1.25
            if body:
                text_height += 8 + len(body) * b.size * 1.25
            assert b.panel or text_height + (0 if b.label else 26) <= b.h, \
                f"Text overflow: {page.slug}/{b.id}: {text_height + 26:.0f} > {b.h}"
            if b.link:
                assert (HERE / b.link).resolve().is_file(), f"Missing source {b.link}"
            seen_refs.update(re.findall(r"D\d{3}", b.title + " " + b.body))
        cards = [b for b in page.boxes if not b.panel]
        for i, a in enumerate(cards):
            for b in cards[i+1:]:
                overlap = (max(a.x, b.x) < min(a.x + a.w, b.x + b.w) and
                           max(a.y, b.y) < min(a.y + a.h, b.y + b.h))
                assert not overlap, f"Overlapping content cells: {page.slug}/{a.id}/{b.id}"
        for edge in page.edges:
            assert edge.source in ids and edge.target in ids
            if page.slug == "07-topology":
                assert edge.label, f"Unlabeled topology connector: {edge.id}"
            if edge.label:
                page.label_fraction(edge)
                x, y, w, h = edge_label_bounds(edge)
                assert 0 <= x and 0 <= y and x+w <= page.width and y+h <= page.height
                for b in cards:
                    assert not (max(x,b.x) < min(x+w,b.x+b.w) and
                                max(y,b.y) < min(y+h,b.y+b.h)), \
                        f"Edge label overlaps content: {page.slug}/{edge.id}/{b.id}"
            pts = page.points(edge)
            assert all(x1 == x2 or y1 == y2 for (x1, y1), (x2, y2) in zip(pts, pts[1:])), \
                f"Non-orthogonal edge: {page.slug}/{edge.id}: {pts}"
            for b in page.boxes:
                if b.panel or b.label or b.id in (edge.source, edge.target):
                    continue
                for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                    crosses = ((x1 == x2 and b.x < x1 < b.x + b.w and
                                max(min(y1, y2), b.y) < min(max(y1, y2), b.y + b.h)) or
                               (y1 == y2 and b.y < y1 < b.y + b.h and
                                max(min(x1, x2), b.x) < min(max(x1, x2), b.x + b.w)))
                    assert not crosses, f"Connector crosses cell: {page.slug}/{edge.id} -> {b.id}"
    assert set(DECISIONS) <= seen_refs, f"Unrepresented decisions: {set(DECISIONS) - seen_refs}"
    doc = ET.parse(HERE / "latch-production.drawio")
    assert len(doc.findall("diagram")) == len(pages)
    for diagram in doc.findall("diagram"):
        root = diagram.find("mxGraphModel/root")
        assert root is not None
        all_ids = {e.get("id") for e in root if e.get("id")}
        assert len(all_ids) == len(root)
        for edge in root.findall("mxCell[@edge='1']"):
            assert edge.get("source") in all_ids and edge.get("target") in all_ids
    print(f"Validated {len(pages)} pages, {sum(len(p.boxes) for p in pages)} editable content cells, "
          f"{sum(len(p.edges) for p in pages)} connectors and all 27 decision IDs.")


def main():
    pages = [overview(), networks(), targets(), lifecycle(), recovery(), decisions(), topology(), storage_topology()]
    (HERE / "previews").mkdir(parents=True, exist_ok=True)
    write_drawio(pages)
    for i, p in enumerate(pages, 1):
        write_svg(p, i, len(pages))
    validate(pages)


if __name__ == "__main__":
    main()

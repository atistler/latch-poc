# D026: TACACS+ over TLS versus network encryption

Status: **Open**. Explicitly deferred on 2026-12-13. Inter-datacenter
encryption remains mandatory; no protection mechanism is selected or validated.

## Scope and unchanged requirements

Enrolled regional network devices initiate AAA connections to two active
TACACS+ instances in DFW. Regional Warpgate gateways carry actor SSH sessions;
they do not originate the device's AAA exchange. Preserve the centralized
placement and failure safeguards in [D025](device-aaa-ha.md).

[D001](network-requirements.md) and Control requirement
[CN07](../production/control-network.md) require confidentiality, integrity and
authenticated cryptographic peers across every inter-datacenter AAA path.
Private routing and traditional TACACS+ shared-secret obfuscation alone do not
satisfy that requirement. Do not permit unencrypted fallback during connection,
certificate, key, routing or failover failures.

## Options and tradeoffs

| Option | Protection and limits | Operational complexity and dependencies |
| --- | --- | --- |
| Native TACACS+ over TLS | TLS terminates on the network device and DFW TACACS+ server, protecting AAA between those endpoints. RFC 9887 specifies TLS 1.3, mutual authentication and a default TCP port of 300. Certificate authentication identifies devices and servers; temporary actor-account authentication and permissions still require the LDAP/AAA policy. | Requires compatible device models, firmware and server implementations. Certificate-based deployment adds device/server enrollment, protected private keys, trust distribution, renewal, revocation and expiry monitoring. Fleet-wide automation can be significant work; support and interoperability must be demonstrated. |
| Network encryption, such as IPsec with encryption and integrity protection | Protects the traffic between the chosen encryption endpoints. A site-to-site deployment protects the inter-datacenter segment but does not inherently protect device-to-encryptor or decryptor-to-server segments. Document and secure those local segments and their trust boundaries. Traditional TACACS+ may remain in use inside this protected path. | May accommodate devices without native TLS and reuse an existing suitable encrypted interconnect. A new encryption layer adds HA endpoints, routing and traffic-selection policy, key rotation, MTU/performance considerations, monitoring and network-team ownership. It can be significant operational work; private WAN connectivity alone is insufficient. |

These are alternatives to evaluate, not mutually exclusive technologies. A
mixed fleet might need both, but no mixed deployment is selected. A generic TLS
proxy does not provide native device-to-server protection for a device that
cannot originate TLS; its unprotected segment and termination boundary would
need explicit review.

The native-TLS protocol details above come from [RFC 9887](https://www.rfc-editor.org/rfc/rfc9887.html).
Network-layer protection and gateway boundaries are described in
[RFC 4301](https://www.rfc-editor.org/rfc/rfc4301.html). Complexity estimates are
planning assessments for Latch, not evidence of deployed capabilities.

## Evidence needed before choosing

- Inventory device models and firmware, and test native TLS interoperability
  with tac_plus-ng, the working [AAA platform](device-aaa-platform.md). Do not infer
  fleet-wide support from one vendor or release.
- Determine whether suitable network encryption already exists or is planned.
  Identify its coverage, termination points, authenticated peers, owners and
  availability dependencies; do not assume a dedicated new tunnel is necessary.
- Define certificate/key custody, provisioning, rotation and compromise recovery,
  including dependencies on OpenBao and recovery during DFW outages. X.509 TLS
  certificates and Latch SSH certificates require distinct integration work.
- Define approved destinations, sources, listeners and firewall rules for both
  DFW instances and every normal and failover route. Test endpoint identity,
  expired/invalid credentials, server loss, encryption-path loss and denial of
  unencrypted bypass. Preserve D025 fail-closed behavior.
- Compare lifecycle effort, upgrades, monitoring, incident response, capacity and
  total cost. Assign operational ownership before accepting either option.

## Outcome

Neither native TLS nor network encryption is selected. Encryption remains a
production prerequisite. Update the Control service matrix and deployment
procedures after selection; accepting this record does not deploy protection.

Related: [D004](device-aaa-platform.md), [D005](certificate-rotation.md),
[D025](device-aaa-ha.md), [production architecture](../production/README.md).

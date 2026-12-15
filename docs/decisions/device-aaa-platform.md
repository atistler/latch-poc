# D004: Device AAA platform

Status: **Working assumption** confirmed on **2026-12-14**: use **tac_plus-ng**
for production planning. Production configuration, integration and validation
remain open; this is not a completed deployment or compliance approval.

## Decision to make

Proceed with tac_plus-ng for network-device authentication, authorization and
accounting (AAA). Use it in the production architecture and implementation plan
unless this assumption is explicitly revisited. Validate the design against
compliance requirements, Security's perspective and total cost of ownership.

## Current behavior

The [device access lab](../lab/device-access.md) uses tac_plus-ng to check
temporary OpenLDAP accounts and role groups. This lab implementation does not
establish production readiness or compliance approval. The working production
assumption now uses the same TACACS+ implementation.

The accepted production placement in [D001](network-requirements.md#accepted-control-network-directory-placement)
is centralized TACACS+ and LDAP for temporary device accounts in DFW's Control
network. Validate tac_plus-ng against that placement, restricted device-to-DFW
AAA connectivity, scoped account-lifecycle access and DFW HA requirements.
[D025](device-aaa-ha.md) selects two active-active OpenLDAP nodes and two active
TACACS+ instances in DFW, with replication-health, expiry and reconciliation
safeguards. OpenLDAP is selected for the target-account directory; the TACACS+
implementation is tac_plus-ng for planning; exact endpoint design and safeguard
implementation remain open.

D001 also requires encryption for all inter-datacenter Control traffic,
including device AAA. Evaluate device and server compatibility with the chosen
protection mechanism, its termination points, peer authentication, key lifecycle
and HA behavior. Private connectivity alone does not satisfy this requirement;
unencrypted inter-datacenter fallback is prohibited. The encryption mechanism
is explicitly deferred in [D026](tacacs-encryption.md), which compares native
TACACS+ over TLS with network encryption and their operational tradeoffs.

## Alternatives if the assumption is revisited

The earlier comparison included the alternatives below. Comparing or integrating
them is not required to proceed with the tac_plus-ng working assumption.

| Option | Questions to resolve |
| --- | --- |
| Cisco ISE | Does it meet the required device administration and integration needs? What licenses, infrastructure and support would be required, and how much would they cost? |
| [Tacquito](https://github.com/facebookincubator/tacquito) | Is it a viable option for this use case? Assess capabilities, maintenance, support, integration effort and operational readiness. |

## Follow-up work

- **Compliance:** Identify the applicable policies and obligations with the
  compliance owners. Determine how they affect the tac_plus-ng deployment, including
  authentication, command authorization, audit evidence, retention, access
  reviews and any required approvals. Assess gaps in the working design.
- **Security's perspective:** Consult Security about its preferred approach,
  concerns and acceptance criteria. Review trust boundaries, credential
  handling, privileged access, patching, failure behavior and audit visibility.
- **Operations and cost:** Define tac_plus-ng support, maintenance, patching,
  capacity, infrastructure costs and operational ownership.
- Validate integration with Latch's temporary accounts, role mapping and grant
  lifecycle. Define ownership and acceptance tests for authorization, account
  expiry, audit records, outages and recovery.

## Outcome

Use tac_plus-ng as the working TACACS+ platform. Apply D025 topology and
safeguards, and retain D026's open encryption decision. Record production
validation, Security and compliance input, cost evidence and any change to the
assumption here. Resolve network dependencies with
[D001](network-requirements.md) and keep device AAA policy consistent with the
platform boundaries in [D003](os-account-strategy.md). Document the accepted
deployment under [production planning](../production/README.md).

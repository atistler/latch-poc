# D004: Device AAA platform

Status: **Open**. The production device AAA platform has not been selected.

## Decision to make

Decide whether to use tac_plus-ng or Cisco ISE for network-device
authentication, authorization and accounting (AAA), and determine whether
[Tacquito](https://github.com/facebookincubator/tacquito) is a viable option.
Evaluate the choice against compliance requirements, Security's perspective
and total cost of ownership.

## Current behavior

The [device access lab](../lab/device-access.md) uses tac_plus-ng to check
temporary OpenLDAP accounts and role groups. This lab implementation does not
establish the production platform choice or compliance approval.

## Options to evaluate

| Option | Questions to resolve |
| --- | --- |
| tac_plus-ng | Does the current approach meet production requirements? What support, maintenance and operational ownership would it require? |
| Cisco ISE | Does it meet the required device administration and integration needs? What licenses, infrastructure and support would be required, and how much would they cost? |
| [Tacquito](https://github.com/facebookincubator/tacquito) | Is it a viable option for this use case? Assess capabilities, maintenance, support, integration effort and operational readiness. |

## Follow-up work

- **Compliance:** Identify the applicable policies and obligations with the
  compliance owners. Determine how they affect platform selection, including
  authentication, command authorization, audit evidence, retention, access
  reviews and any required approvals. Assess gaps for each option.
- **Security's perspective:** Consult Security about its preferred approach,
  concerns and acceptance criteria. Review trust boundaries, credential
  handling, privileged access, patching, failure behavior and audit visibility.
- **Cisco ISE cost:** Obtain a quote for the intended deployment size and
  required device administration features. Confirm licensing, subscriptions,
  support, infrastructure, redundancy and implementation costs, including any
  existing entitlements. Compare initial and recurring costs with the other
  options.
- **Tacquito viability:** Review the linked project and validate its fit for
  the required device fleet, authentication sources, authorization policies
  and accounting needs. Identify feature gaps and any proof-of-concept work
  needed before treating it as a production candidate.
- Compare integration with Latch's temporary accounts, role mapping and grant
  lifecycle. Define ownership and acceptance tests for authorization, account
  expiry, audit records, outages and recovery.

## Outcome

No option selected. Record Security and compliance input, cost evidence and
the accepted rationale here. Resolve network dependencies with
[D001](network-requirements.md) and keep device AAA policy consistent with the
platform boundaries in [D003](os-account-strategy.md). Document the accepted
deployment under [production planning](../production/README.md).

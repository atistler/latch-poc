# Decisions and follow-ups

Use this section to track design choices that need investigation or agreement.
An open record describes a question and its follow-up work; it does not change
implemented behavior. Use the shared [definitions](../definitions/README.md)
when comparing options.

## Open decisions

| ID | Decision | Status | Follow-up |
| --- | --- | --- | --- |
| D001 | [Network requirements and boundaries](network-requirements.md) | Open | Define the purpose, permitted flows and operational requirements of each logical network. |
| D002 | [Certificate authority scope](certificate-authority-scope.md) | Open | Evaluate a CA per CMS customer account, compromise isolation and VM transfers between customer environments. |
| D003 | [OS account strategy](os-account-strategy.md) | Open | Compare on-demand actor accounts, a shared `racker` account and native privileged accounts. |
| D004 | [Device AAA platform](device-aaa-platform.md) | Open | Compare tac_plus-ng, Cisco ISE and Tacquito; assess compliance, Security's perspective and costs. |
| D005 | [CA rotation and cryptographic agility](certificate-rotation.md) | Open | Plan routine and emergency rotation, target trust updates and migration as quantum-computing risks evolve. |
| D006 | [Warpgate least privilege and recording access](warpgate-least-privilege.md) | Open | Lock down gateway administration, evaluate OpenBao credential custody and broker recording access through Latch. |
| D007 | [Management-site failure and second-site recovery](management-site-recovery.md) | Open | Cross-site HA and zero loss of acknowledged grant/revocation/policy changes are required; select placement, quorum/fencing, replication, RTO and other state RPOs. |
| D008 | [Secret exposure in session recordings](recording-secret-exposure.md) | Open | Prevent script secrets entering recorded channels; evaluate capture controls, redaction limits and sensitive-workflow policy. |
| D009 | [Session and recording retention](session-retention.md) | Open | Current preference: retain indefinitely; confirm scope, access, archival, key custody, costs and exceptions. |
| D011 | [Management datacenter selection and interconnect](datacenter-selection.md) | Open | Select three independent sites and validate the provisional assumption of less than 50 ms RTT between each pair. |

## Accepted decisions

| ID | Decision | Status | Implementation and validation |
| --- | --- | --- | --- |
| D010 | [Mandatory session recording](mandatory-recording.md) | Accepted | Production requirement only; durability enforcement and failure testing remain outstanding. No unrecorded emergency mode. |
| D012 | [Durability of acknowledged access and policy changes](control-plane-state-durability.md) | Accepted | Zero loss of acknowledged grant, revocation and policy changes after any one management-site failure; pause updates when cross-site durability is unavailable. Implementation and failure testing remain outstanding. |

## Follow-ups

- Talk to Johan Van Zyl about the current state of next-generation bastions.

## Record a decision

Give each record a stable ID, status, scope, current behavior, options, follow-up
work and related decisions. Capture the selected option and rationale only when
the decision is accepted. Until then, keep the outcome explicitly open.

Use **Open**, **Accepted** or **Superseded** for decision status. Track
implementation and validation separately: agreement does not establish that a
capability has been built or tested. When a decision changes, preserve its
history and link the replacement rather than silently rewriting the outcome.

Accepted deployment decisions should inform the
[production architecture](../production/README.md). Link implementation and test
claims to the relevant source and [validation evidence](../validation/README.md).

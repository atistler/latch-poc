# D003: OS account strategy

Status: **Open** for production. The POC implements temporary Linux actor
accounts; that implementation does not select the production account strategy.

## Decision to make

Choose which OS account an actor uses when Latch grants access to a target:
an account created on demand for that actor, a shared administrative `racker`
account, or an existing native privileged account such as `root`, `admin` or
`ubuntu`, according to the target image and OS.

An OS account is separate from the actor, grant and gateway identity. Account
names alone do not specify the privileges or restrictions to apply.

## Current behavior and existing proposal

New Linux grants use a local `latch` management account to create temporary
actor-named accounts, with per-grant `standard` (no sudo) or `admin` (full sudo)
privileges. The bootstrap account accepts only a forced JSON helper command,
not an interactive actor shell. Native `root`, `admin` and `ubuntu` actor logins
are excluded. Existing targets need explicit bootstrap cutover before new grants.

The validated Identity name supplies the first normalized username; immutable
actor ID and physical target identity own its durable mapping. Colliding,
protected and unmanaged accounts are rejected. Same-role overlapping grants
share one account; conflicting privileges are rejected until all previous grants
complete cleanup. The final grant removes the login and managed sudo policy,
terminates remaining UID processes and retains the home/files. Username and UID
reservations persist for the same actor. Cleanup intents survive interruption
and retry; an outage can delay active session termination.

These are implemented and tested POC behaviors, rather than the selected
production strategy. Strict Linux readonly/operator catalogs remain deferred.
The intended architecture uses temporary actor-named accounts for Linux, Windows
and network devices. Linux and Windows SSH create temporary actor-named local
accounts; Windows SSH is standard-only. RDP uses temporary grant-UUID-derived accounts, logs off their sessions and deletes
them, with API retries and a minute SYSTEM sweep. Device LDAP login names are
leased/generated. Those naming differences remain implementation gaps, and Windows
grants do not adopt Linux standard/admin role semantics.

## Options to evaluate

| Option | Questions to resolve |
| --- | --- |
| On-demand account per actor | How are actor names normalized, collisions avoided, grants with different privileges coordinated, and pre-existing accounts protected? When can an account be removed safely? |
| Shared administrative `racker` account | How are actor attribution, per-grant privileges, concurrent sessions and credential lifecycle enforced when multiple actors share one OS identity? |
| Native privileged account | Which account is appropriate on each platform, which privileges does it actually have, and how are actor attribution and grant-specific restrictions enforced? |

Evaluate these choices separately for Linux SSH and Windows SSH/RDP.
Current network-device access uses directory-backed accounts and needs its own
platform policy; it does not establish an OS-local account strategy.

## Follow-up work

- Evaluate the POC's per-grant privileges and how targets enforce them, including privilege
  elevation and simultaneous grants for the same actor or account.
- Define OS-level and gateway audit attribution for humans, applications and
  automation, including how records correlate to `actor_id` and `grant_id`.
- Review bootstrap and account-management authority, including whether a local
  `latch` service account is needed and which operations it may perform.
- Define credential issuance, expiry and revocation, session termination,
  account removal or retention, and recovery from partial failures or outages.
- Review home-directory, file-ownership and process handling, and ensure cleanup
  cannot delete or change unrelated pre-existing accounts.
- For Windows, preserve the local-account-only scope. Active Directory
  integration and browser RDP remain out of scope. Domain controllers are
  excluded from that scope because they do not provide the local accounts the
  design requires.
- Specify acceptance tests for privilege boundaries, concurrent grants,
  attribution, failed provisioning, expiry, revocation and restart cleanup.

## Outcome

No production option selected. The POC supplies evidence for temporary actor
accounts, including real OpenBao/OpenSSH acceptance tests of privilege boundaries,
overlapping grants, expiry, process cleanup, account deletion and retained-home
reuse. It does not establish production suitability or validate every gateway
deployment. Production account naming and lifetime remain subject to this
decision; CA scope remains open in [D002](certificate-authority-scope.md).
Record accepted behavior in the [production design](../production/README.md)
and keep [current access guides](../guides/README.md) explicit about implemented
behavior and its validation limits.

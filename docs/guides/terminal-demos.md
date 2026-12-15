# Record terminal demonstrations

Use `scripts/terminal_demos.py` to capture live Latch CLI workflows as offline
HTML playback and asciicast (`.cast`) files. The four scenarios are Linux SSH,
Windows SSH, network-device SSH and Kubernetes access. These demonstrations show
Rackspace operators requesting a grant, connecting through the gateway and
revoking access, with independent inspections before, during and after access.

The recorder executes the real CLI and records its output. It does not generate
example terminal output or bypass operator authentication. Each scenario requests
a five-minute grant and attempts revocation even if a command or evidence check
fails. An unsuccessful run is marked **INCOMPLETE** in both the recording and its
metadata; it must not be presented as a successful demonstration.

## Prepare the lab

Start from an existing, working lab and authenticated Rackspace operator session.
The runner does not bootstrap targets, alter inventory, replace credentials or
convert legacy targets to the current access model. Use the relevant
[lab runbooks](../lab/README.md) before recording.

Copy `config/terminal-demos.example.json` into a private local location, for
example `.state/terminal-demos.plan.json`, and select the enrolled target IDs and
appropriate evidence hooks. The example describes the existing lab integrations;
a Kubernetes target must already be enrolled with valid cluster credentials.
The selected Linux target must support the grant API; a legacy certificate-only
target cannot demonstrate this workflow. Grant roles and target permissions must
allow the configured demonstration commands.

Run the preflight first, then record one scenario at a time:

```sh
python3 scripts/terminal_demos.py --plan .state/terminal-demos.plan.json --check
python3 scripts/terminal_demos.py --plan .state/terminal-demos.plan.json --scenario linux-ssh
python3 scripts/terminal_demos.py --plan .state/terminal-demos.plan.json --scenario windows-ssh
python3 scripts/terminal_demos.py --plan .state/terminal-demos.plan.json --scenario network-device-ssh
python3 scripts/terminal_demos.py --plan .state/terminal-demos.plan.json --scenario kubernetes
```

Use the scenario names from your plan if they differ. Omit `--scenario` to run
every configured scenario, or repeat it to select several. A failure stops the
run. `--output /absolute/path` selects a different output directory; the default
is `.state/terminal-demos`.

`--check` validates plan structure and executable availability without creating a
grant. A plan's optional `authentication_probe` runs a read-only authentication
check. Without it, preflight obtains an operator token privately through `tok`;
actual API authentication and authorization are enforced when requesting the
grant. Preflight does not certify target health or evidence results.

Open the generated `.html` file directly in a browser for local playback. The
matching `.cast` file can be played with asciinema-compatible players. Read the
metadata beside each recording to confirm completion, checks and grant cleanup.
Playback requires no hosted service. Files and their output directory are
private by default. Review recordings before sharing: terminal commands and
target output can disclose infrastructure details.

## What the recordings establish

Every scenario runs `latch grant`, `latch grant-status`, the applicable connection
workflow and `latch revoke`. It verifies actual active and revoked states from
the CLI's JSON responses. Only selected grant metadata is recorded; tokens,
private keys and kubeconfig contents are excluded. Kubernetes uses
`latch kubeconfig --grant ...` followed by real `kubectl` commands through the
gateway. SSH uses `latch connect --grant ...` in a terminal and sends the configured
commands after detecting the target prompt.

| Scenario | Account or authorization evidence | Network evidence |
| --- | --- | --- |
| Linux SSH | Inspect the grant's temporary operating-system account and its removal | Inspect the grant-specific forwarding and security rules, then establish SSH through the approved path |
| Windows SSH | Inspect the temporary Windows local account and its removal | Inspect provisioned rules when available; explicitly identify a directly routed lab target as using preconfigured networking |
| Network-device SSH | Inspect the temporary directory identity used by TACACS+ and its removal; no device-local account is expected | Inspect gateway authorization and establish a session; distinguish preconfigured management routing from newly provisioned network rules |
| Kubernetes | Inspect the per-grant RBAC binding, its subject and its removal; Kubernetes does not create a local user account | Establish the gateway API path with the generated kubeconfig and verify the permitted namespace operations |

A shell login alone does not prove a new firewall rule was installed. Configure
`network_mode: "provisioned"` only when evidence inspects the actual provisioned
network resources. Use `"preconfigured"` for direct or previously routed lab
targets; the recording states that distinction. For Kubernetes, a successful API
request demonstrates reachability through the gateway, while an RBAC inspection
establishes authorization. A denied request can reflect authorization rather than
network isolation, so evidence should state exactly what was checked.

## Plan and evidence contract

The version-one plan has a `latch` executable argv list, optional
`authentication_probe` argv list and a `scenarios` object. Each scenario supplies
`title`, `target`, `kind`, `network_mode`, `commands` and `evidence`. `kind` is one
of `linux`, `windows`, `network_device` or `kubernetes`. Optional `access_role`
defaults to `standard` for Linux and `readonly` for devices and Kubernetes;
Windows grants do not take a role. `username` may identify the expected operator
login for inspections, but the hook must derive the actual grant login from the
grant or target state rather than assume an account name.

SSH `commands` are single-line strings interpreted by the target's actual shell.
Choose short, read-only commands that work on that target. Set `prompt` to a
Python regular expression matching the actual shell prompt when the default
ending in `$`, `#` or `>` is insufficient. The runner appends `exit`. Kubernetes
`commands` are argv lists passed to `kubectl`; optional `kubectl` selects its
executable. Neither SSH commands nor hooks should print secrets.

Each of `evidence.before`, `evidence.during` and `evidence.after` must contain at
least one hook. For example:

```json
{
  "title": "Inspect target identity and network path",
  "argv": ["python3", "scripts/demo_evidence.py"],
  "expect": ["ACCOUNT_CHECK=PASS", "NETWORK_CHECK=PASS"],
  "reject": ["CHECK=FAIL"],
  "timeout": 60
}
```

Hook commands run from the checkout root with `shell=False`; `argv` is an array,
not a shell command. Keep credentials in existing protected configuration or
environment variables, never in argv. Hook stdout is recorded. Hook stderr and
authentication-probe output are kept out of the recording. A nonzero exit, a
missing `expect` expression or a matching `reject` expression fails the scenario.
All patterns are Python regular expressions. The sample pass markers above are
a hook interface: only an inspection that verified the real state should print
them.

`LATCH_DEMO_CONTEXT` points to a temporary, owner-only JSON file. Read it inside
the hook rather than passing credentials or grant details on the command line:

```json
{
  "phase": "during",
  "target": "enrolled-target-id",
  "kind": "linux",
  "network_mode": "provisioned",
  "username": "operator-login",
  "grant_id": "actual-grant-uuid",
  "grant": {"grant_id": "actual-grant-uuid", "state": "active"}
}
```

Before the grant, `grant_id` and `grant` are null. During and after, the context
contains the issued grant's allowlisted metadata. Hooks can keep their own
private baseline keyed by target or grant ID when they need to compare rule sets
or verify cleanup. Read credentials through an existing administrative inspection
channel; do not use the new grant as the only evidence that its own account or
network rule exists. After revocation, use that independent channel to inspect
removal. Inspection access is separate from the operator login demonstrated in
the recording.

If cleanup is not confirmed, the recording and metadata say **CLEANUP REQUIRED**.
Inspect the grant and revoke it through the CLI before retrying. The five-minute
TTL bounds access, but does not replace verifying removal of accounts, RBAC and
temporary network resources.

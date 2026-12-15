# Project checkpoint — 2026-12-07

This checkpoint covers the pending target/account strategy work, Linux and
Windows access paths, `latch`/`latch-lab` CLI separation, documentation
reorganization and production architecture decisions.

## Checks performed

- Full offline suite using `.state/latch-api-venv/bin/python -m unittest discover
  -s tests -p 'test_*.py' -v`: **472 tests, 466 passed and six skipped**.
  Separate service fixtures are still required for the skipped checks.
- `.state/latch-api-venv/bin/python scripts/export_openapi.py --check`:
  generated OpenAPI matches the applications.
- Local Markdown file references resolve. This check does not validate heading
  fragments, external URLs or Mermaid rendering.
- All four configuration JSON files and five documentation SVG files parse.
- `git diff --check`: no whitespace errors.

## Production design status

**Later design updates:** [D014](../../decisions/centralized-control-plane.md)
supersedes D012 with a centralized DFW control plane and regional HA gateways.
[D013](../../decisions/revocation-enforcement.md) selects best-effort revocation
without a termination deadline. The paragraph below preserves this checkpoint's
earlier design snapshot; its test results do not validate either production topology.


[D012](../../decisions/control-plane-state-durability.md) accepts zero loss of
acknowledged grant, revocation and policy changes after any one management-site
failure, including pausing updates when durable cross-site replication cannot
be maintained. The production architecture and its logical diagram reflect
this requirement. Replication, safe promotion, fencing and failure testing are
not implemented or validated by these documentation changes. Maximum
authorization staleness and revocation enforcement deadlines remain open.

## Live acceptance limits

No live acceptance was rerun for this checkpoint. The
[2026-12-05 report](2026-12-05-cli-and-live-acceptance.md) remains the evidence
for partial OpenStack/Linux results and incomplete Windows and Identity
acceptance. This offline pass does not establish a complete grant lifecycle,
live Windows functionality or production readiness.

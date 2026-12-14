# Preconfigured Windows RDP — 2026-12-07

> Scope update (2026-12-11): RDP readiness is no longer a bootstrap prerequisite.
> Bootstrap prepares SSH/account management with RDP enabled or disabled; RDP
> grant requests validate local readiness and report disabled or misconfigured
> RDP to the actor. The earlier bootstrap requirements below are historical.
> See the current [Windows guide](../../guides/windows-access.md).

Windows RDP is an external prerequisite. Latch bootstrap configures CA-only
SSH and temporary-account management, and validates existing local RDP readiness
before making bootstrap changes and again at completion. It does not enable RDP,
change its service/listener/firewall, import trust or deliver certificates and
private keys. Config-drive PFX/passphrase delivery and `ca_certificate_path`
are removed. See the [provisioning contract](../../guides/vendor-data.md#windows-guest-contract).

## Automated checks

- Full suite: **474 tests run, 468 passed, six skipped**, using
  `.state/latch-api-venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`.
  Skips cover service integration, the nginx HTTP filter and gateway YAML dependencies.
- Windows tests: **70 passed**, including executable PowerShell validators,
  config-drive rendering and mocked Windows boundaries. RDP cases cover disabled
  or absent configuration, missing listener, NLA/TLS/encryption requirements,
  certificate binding, running service, private key, expiry, EKU and chain trust.
  Firewall tests permit externally managed RDP rules while retaining SSH scope checks.
- PowerShell account lifecycle fixture: **29 passed** with
  `pwsh -NoLogo -NoProfile -File tests/windows-accounts-tests.ps1`.
- API documentation and generated OpenAPI checks: **seven passed** after updating
  the vendor-data endpoint description and regenerating `openapi.yaml`.
- Rebuilt and ran the disposable `tests/Dockerfile.gateway-management` fixture:
  **seven integration tests passed** with real OpenBao, OpenSSH, Warpgate and nginx.
  Coverage includes CA persistence after restart, temporary Linux account leases
  and cleanup, separate management/actor signing roles, overlapping grants,
  browser-RDP API filtering and native-RDP gateway configuration. This fixture
  does not contain a Windows guest or establish a live RDP session.
- The OS-access SVG was regenerated and visually inspected. Local Markdown file
  references in changed documents resolve; fragments and external URLs were not checked.
- `git diff --check` passed.

## Acceptance limits

The PowerShell fixtures stub Windows-specific OS boundaries. They do not prove
that an actual Windows RDP service can read its private key or accept a gateway
connection. Target service identity/private-key ACLs, RDP firewall/routing, gateway
CA trust and endpoint verification still need live acceptance. There is no
Windows Server target available for this run. These checks do not establish
updated live OpenStack/Identity acceptance or validate the production topology.

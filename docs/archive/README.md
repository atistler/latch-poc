# Historical designs and validation

These records preserve earlier decisions and test evidence. Status, component
names, commands and pending work describe their original implementation stage;
they are not the current deployment inventory. Start with the
[current documentation](../README.md) for operating the lab.

## Completed migrations

- [Warpgate migration](warpgate-migration.md) and
  [validation evidence](warpgate-validation.md).
- [ARM64 lab design](plans/2026-10-29-arm64-lab.md).
- [Vendor-data implementation plan](plans/vendor-data-plan.md).
- [Historical implementation checklist](plans/implementation-status.md).
- [Server-access implementation plan](plans/2026-11-03-server-access.md) and
  [implemented design](designs/2026-11-03-server-access.md): API coordination,
  certificate-backed grants and the explicit server grant/connect CLI.

The strict Linux `readonly` and `operator` [role catalogs](../design/server-roles.md)
remain proposals outside the archive; Linux `standard` and `admin` are implemented.
For current test coverage,
use the [validation status](../validation/status.md).

The current network-device path has its own [guide and acceptance status](../lab/network-device-lab.md).

- [Network-device implementation coordination](plans/network-open-source-implementation.md): original task ownership and interface notes.

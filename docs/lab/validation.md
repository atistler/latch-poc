# Local lab validation

These procedures exercise the deployed local proof of concept. They are not
portable product acceptance guarantees. See the [definitions](../definitions/README.md)
for shared access terminology and [current validation status](../validation/status.md)
for recorded evidence and outstanding checks. Commands below are procedures,
not pass claims. Run them from the repository root.

## Run live checks

Run these from the laptop checkout after provisioning the lab. They exercise
real services. The isolated policy checks use temporary local users in place of
LDAP accounts; the full device check also covers Identity, LDAP and Warpgate.

| Check | Command or harness | Requires |
| --- | --- | --- |
| Isolated TACACS+ command profiles | `python3 tests/live_tacacs_policy.py` | Running Lima VM and built lab TACACS image; temporary local users, no Identity or LDAP calls |
| Isolated freeRouter SSH command enforcement | `python3 tests/live_router_policy.py` | Running Lima VM and built lab TACACS/freeRouter images; disposable containers and network, no live lab changes |
| OpenStack tenant and certificate access | `latch-lab verify` | Provisioned cloud, tenant VM, core services and configured `tok` |
| Real device SSH, command authorization and lifecycle | `latch-lab network-verify` | `latch-lab network-up` and configured `tok`; invokes `tests/live_network_device.py` after foundation checks |
| API-managed Linux target grant lifecycle | `.state/latch-api-venv/bin/python tests/live_server_gateway.py` | Provisioned Lima cloud and Linux target adapter with no existing grants; creates grants and sessions and restarts/stops the Linux target adapter to test recovery and expiry |
| Windows Server SSH and native RDP | `python3 tests/live_windows_gateway.py --run --target win-server-acceptance` | Real Windows Server, trusted inventory/SSH CA/RDP TLS, native client and `tok`; verify temporary-account cleanup; see [Windows acceptance](windows-access.md) |
| Gateway control-plane contract | `python3 tests/live_device_gateway.py` | Configured Warpgate and local gateway key; creates and removes temporary target/user/role/pin objects without SSH or LDAP traffic |

Live checks can change access state or interrupt services. See the
[lab command reference](commands.md), [network acceptance checklist](network-device-checklist.md)
and current [network-device status](../validation/status.md#network-device-access).

Protected target adapter API calls now require `tok`, configured Racker credentials
and access from the API containers to internal Rackspace Identity. Offline auth
tests can mock Identity responses; those tests do not establish live internal
Identity connectivity. Historical bearer-token acceptance does not validate
the current authentication flow. See [API authentication](../reference/api.md#actor-authentication).

## Portable checks and evidence

Run the [offline suite and Docker certificate harness](../validation/README.md)
without provisioning this lab. Historical reports and their limits remain in the
[validation index](../validation/README.md#recorded-evidence).

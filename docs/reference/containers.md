# Containers and service boundaries

All service image definitions live under `containers/`. This catalog describes
build inputs and the responsibilities and limits of the implemented services;
it does not prescribe a production deployment. See
[local container operations](../lab/containers.md) for Compose profiles, topology,
startup and stored-data handling, and the [definitions](../definitions/README.md)
for access terminology.

| Image definition | Runtime helpers and responsibility |
| --- | --- |
| `Dockerfile.warpgate` | `warpgate.sh`: SSH/native RDP gateway, restricted routing and nginx HTTP filtering of browser-desktop routes |
| `Dockerfile.openbao` | `openbao.sh`: OpenBao that stores the SSH certificate-authority key and signs user certificates. |
| `Dockerfile.latch-api` | Vendor-data API from `latch_api/`; reads only the public CA key and renders guest configuration. |
| `Dockerfile.server-api` | Linux/Windows target adapter with Nova/Neutron integration, temporary actor-account management and CA-only SSH for both OS types, per-grant Windows RDP accounts and persistent cleanup; the application drops privileges before serving requests |
| `Dockerfile.ldap` | `ldap.sh`: TLS-enabled OpenLDAP foundation |
| `Dockerfile.openbao-ldap` | `openbao-ldap.sh`: separate OpenBao instance that creates and expires temporary LDAP accounts. It is not the SSH certificate authority. |
| `Dockerfile.device-api` | Network device target adapter from `latch_api/`, using the shared Warpgate client |
| `Dockerfile.tacacs` | `tacacs-start.py` and `tacacs-ldap.py`: tac_plus-ng configuration and LDAP authentication/health integration |
| `Dockerfile.freertr` | `freertr.sh`: native JVM freeRouter with persistent SSH identity |
| `Dockerfile.device-router` | `device-router.sh`: routes service management to device management with a default-deny forwarding policy and no forwarded NAT |
| `openstack/Dockerfile` | `openstack/entrypoint.sh`: legacy x86 QEMU runner; retained local backend |

Service images use the repository root as their build context,
so their `COPY` instructions can include `config/`, API packages and helpers.
The legacy runner uses `containers/openstack/` as its build context.
Checked-in policy/templates belong in [`config/`](../../config); host installation
and tenant/network lifecycle scripts belong in [`guest/`](../../guest). Runtime
secrets and generated configuration belong in ignored `.state/` or service
volumes, not beside Dockerfiles.

## Service health and coordination limits

The access API health endpoint `/health/live` reports process liveness. The
vendor-data endpoint `/health/ready` also checks the public CA. A healthy access
API can still fail to reach Identity, Warpgate, OpenStack or LDAP; health checks
do not prove that a complete access request works.

Linux, Windows and network-device access keep separate SQLite grant
databases so cleanup can resume after restart. They need different credentials
and cleanup logic. Their locks coordinate work inside one process; multiple
replicas sharing one database are unsupported. This implementation does not
provide high availability.

## Network-device build behavior

freeRouter and tac_plus-ng are built from commit- and checksum-pinned source
archives. `freertr-timeouts.patch` is applied with no fuzz during the freeRouter
build and retained in the image for inspection. It bounds TCP connection setup
and TACACS+ command-response inactivity to five seconds each, so a missing
TACACS+ service rejects commands promptly. It preserves the device's
fail-closed authorization behavior. Review the patch against the selected source
revision when updating the pin; see the [network-device build notes](../lab/network-device-lab.md#build-inputs).

See the [validation procedures](../validation/README.md)
for offline and live verification. Building an image alone does not establish
SSH, LDAP, command authorization or recording acceptance.

`freertr-authorization.patch` labels configuration-mode TACACS+ requests with
`service=latch-config` while exec requests retain `service=shell`. It prepends
the router's current configuration scope to configuration commands, so the
TACACS+ policy can distinguish `loopback99` from unrelated configuration
sections. The operator allowlist permits only that interface's description
changes, navigation and exec saves. AAA, accounts, management access,
configuration escapes and other configuration changes are denied. Review both
scope handling and policy when expanding this allowlist. See the
[command policy](../lab/network-device-lab.md#command-policy) and
[current validation status](../validation/status.md#network-device-access).

The gateway enables native RDP on TCP 3389. Warpgate's HTTPS backend listens only
on loopback; nginx exposes HTTPS and blocks browser-desktop API and WebSocket
paths. Administration, terminal SSH and recording routes remain proxied. This
filter is necessary because the pinned gateway release has no browser-RDP disable
switch. See [validation status](../validation/status.md) for the exercised paths.

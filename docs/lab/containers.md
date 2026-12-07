# Local lab containers

This page covers the local POC deployment. The
[image and service catalog](../reference/containers.md) documents build inputs,
service boundaries and implementation limits. See the
[infrastructure overview](architecture/README.md) for topology and
[operations runbook](operations.md) for stop, resume and recovery procedures.

The default Lima backend uses
[`compose.lima.yaml`](../../compose.lima.yaml); LDAP/device services are
selected through its `device` and `network` profiles. Provisioning enables the
separate Linux/Windows OS target adapter through the `servers` profile and starts the device
profiles as part of the standard environment. Profiles group lifecycle operations;
they do not make device access an optional product feature. The retained x86 backend uses
[`compose.legacy.yaml`](../../compose.legacy.yaml).

The default setup runs Docker **inside** the Lima Linux VM. OpenStack runs on
that VM's host OS, outside these service containers. The tenant server is a
separate virtual machine managed by OpenStack. Run `latch` on the laptop to
operate this setup; a plain `docker compose` on the laptop may address a different
Docker daemon.

## Startup, health and stored data

Compose waits for selected dependencies before starting a service. These checks
do not prove that a complete access request works. The access API checks test
`/health/live`, which reports process liveness. The vendor-data API check uses
`/health/ready`, which also checks the public CA. A healthy access API can still
fail to reach Identity, Warpgate, OpenStack or LDAP. Validate those paths with the
[live acceptance procedures](validation.md).

Container replacement keeps named volumes. The server and device grant volumes
hold separate SQLite databases; they let cleanup resume after a restart. Warpgate
stores recordings and configuration in its volume. OpenBao and LDAP have their
own persistent volumes. Removing those volumes can lose recordings, CA identity,
credentials or the records needed to clean up active grants. Do not add `--volumes`
to a Compose teardown as a routine restart step.

Run a single process for each access API database. Their locks coordinate work
inside one process; running multiple replicas against the same database is not
supported. The two APIs are separate because they need different credentials and
cleanup logic, not because the POC provides high availability.

## Compose files

There are two alternative backend definitions. Use `latch` for routine lifecycle
work; it selects the backend and enables the required service profiles.

| File | Purpose |
| --- | --- |
| `compose.lima.yaml` | Default services inside Lima: Warpgate, SSH-CA OpenBao and vendor-data Latch API; OpenStack runs on the Linux host. The Linux/Windows OS target adapter is enabled after provisioning through the `servers` profile; device services are also enabled during provisioning. |
| `compose.legacy.yaml` | Retained Docker/QEMU backend, including the OpenStack host container and core services; unused by the default backend |

Profiles in `compose.lima.yaml`:

| Profile | Services and CLI |
| --- | --- |
| Default (no profile) | Core Warpgate, OpenBao and Latch API, managed by `latch-lab up` |
| `servers` | Linux/Windows OS target adapter with isolated OpenStack/Warpgate credentials, enabled by `latch-lab provision` and resumed by `latch-lab up` |
| `device` | OpenLDAP, a separate LDAP-secrets OpenBao and network device target adapter; enabled by `latch-lab provision`, resumed by `latch-lab up`, or managed with `latch-lab network-up` |
| `network` | freeRouter, tac_plus-ng and the restricted device-router; `latch-lab provision` and `latch-lab network-up` enable both `device` and `network` |
| `diagnostics` | Ingress and provider probes used to verify that unauthorized sources cannot reach server SSH. |

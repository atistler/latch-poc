# Lab operations and recovery

These procedures apply to the local proof of concept. See the [lab index](README.md) for environment scope.

Run `latch-lab` commands on the laptop with the project's Python environment active.
The installed `latch-lab` tool locates the checkout, so these commands also work outside the
repository directory. This guide assumes installation and provisioning have
already succeeded; use [getting started](getting-started.md) for a new lab.

## Stop and resume

```sh
latch-lab down
latch-lab up
latch-lab verify
```

Run `down` to stop the lab and `up` when you want to resume. `verify` creates a
temporary server grant when needed, checks SSH and certificate policy, and
revokes a grant it created. It requires working `tok` authentication. Run
`latch-lab network-verify` to check device access too; this changes test router
configuration as part of the role checks. See [validation](../validation/README.md)
before running either check alongside an interactive session.

`down` removes supporting containers, preserves their volumes, and stops Lima.
OpenStack disks, service volumes and the SSH certificate authority (CA) remain
inside Lima. Laptop keys and inventory remain in `.state/lima/`. While the lab
is stopped, access and cleanup workers are unavailable.

`up` restores routing, starts the installed OpenStack services, and resumes the
existing tenant VM. It also restores Linux target and network device target adapter services when their
local inventories exist, so persisted expiry and cleanup work can continue.
It may rebuild images and download dependencies; it is not a guarantee of
offline startup. Warpgate's database, host keys and recordings remain in its
volume.

Use `latch-lab provision` when configuration needs to be applied again, rather than
as a routine restart step. It manages named OpenStack resources, refreshes
gateway setup and starts the device feature. It can interrupt shared gateway
sessions and can refuse changed inventory or host-key pins. It does not
recreate an existing VM's config drive.

Provisioning migrates the old OpenStack network `latch-provider` and subnet
`latch-provider-subnet` to `latch-target-management` and
`latch-target-management-subnet` in place. Their UUIDs, router gateway and existing
floating IPs are preserved. New labs use the new names. If old and new resources
both exist, provisioning stops for explicit reconciliation instead of creating
or replacing resources. An interrupted migration can be rerun. The Docker/Linux
bridge stays `latch-provider` because the new OpenStack name exceeds Linux's
15-character interface-name limit.

The same provisioning pass renames tenant network/subnet `latch-tenant` /
`latch-tenant-subnet` to `latch-customer-tenant` /
`latch-customer-tenant-subnet`, and VM/port `latch-vm` / `latch-vm-port` to
`latch-linux-target` / `latch-linux-target-port`. These changes also preserve
UUIDs and attachments, refuse conflicting old/new resources and tolerate a
partially completed rename. For an older stopped lab, run `latch-lab up` first;
startup can resume the legacy `latch-vm` name. Then run `latch-lab provision` to
migrate names before relying on the updated operational commands. Startup refuses
ambiguous current/legacy target names instead of starting either VM.

Compose networks now use `service_management`, `gateway_transit` and
`device_target_management`. For an existing lab, finish active grants and
sessions, then run `latch-lab down` followed by `latch-lab up`. Startup removes
retired network names and their stopped Compose containers before creating the
replacement networks on the same subnets. Named volumes are retained. Migration
refuses running services, unmanaged attachments or anonymous volumes rather
than interrupting or discarding them.

## What startup checks

`up` checks API responses, Nova compute, Neutron agents and the existing Neutron
router namespace. In this L3-agent lab, the namespace is a Linux network stack
used by the tenant router. If APIs respond but agents or the namespace are
still missing after 90 seconds, recovery restarts Neutron RPC and its L3, DHCP
and Open vSwitch agents once. That service-recovery stage has a ten-minute
deadline.

The next stage starts `latch-linux-target` if Nova reports `SHUTOFF` and waits for both Nova
`ACTIVE` and a running libvirt guest. That stage has a separate polling budget
of up to 180 iterations with two-second pauses, plus command timeouts. A VM in
`ERROR` stops recovery for investigation. Neither Nova `ACTIVE` nor a running
guest proves SSH is ready; `latch-lab verify` checks actual access.

## Time synchronization

Short-lived certificates require correct clocks. After laptop sleep, a tenant
clock can drift enough to reject a fresh certificate as “not yet valid.” The
Linux host runs Chrony, a time-synchronization service, on
`100.64.10.1:123/UDP`. New tenants use that source through systemd-timesyncd,
polling every 16–32 seconds. They need no Internet time-server access.

The host follows upstream time servers and can temporarily serve its own clock
while offline. This fallback does not guarantee accurate UTC time. Check host,
gateway and tenant clocks if certificates fail. Tenants created before this
configuration was added need their timesyncd settings updated inside the VM;
rerunning provisioning does not rerun cloud-init on an existing disk.

## Backend boundaries

Lima is the supported CLI deployment backend for OS and network-device access. It uses
`compose.lima.yaml`, laptop state under `.state/lima/`, and service volumes
inside the Linux VM. Existing x86 disks and CA data are retained separately;
they are not imported into ARM64.

The retained legacy backend runs an x86 QEMU guest through Docker. It requires
Docker Engine/Desktop with Compose v2 and at least 8 GiB allocated to Docker;
guest defaults are four CPUs, 6 GiB memory and a 64 GB disk. Its host management
uses QEMU networking at `172.20.2.15`, with gateway `.2` and DNS `.3`.
It does not deploy Latch APIs or support the current API-managed server and
device flows. Its state and service volumes are separate from Lima.

To inspect that retained environment, stop Lima first because the backends
share laptop ports:

```sh
LAB_BACKEND=legacy latch-lab up
LAB_BACKEND=legacy latch-lab status
```

## Preserve identity during recovery

Deleting a Lima VM destroys its OpenStack disk and Docker volumes, including the
CA. Before a deliberate reset, stop the lab and back up the VM disk together
with `.state/lima/`. Preserve service secret files and their matching volumes;
deleting a secret file to regenerate it can break access to existing data.
A new CA requires updating trust on every affected target. Never commit
`.state/` or `.env`.

For an SSH failure, first use the targeted checks in
[troubleshooting](troubleshooting.md). Repeated provisioning or deleting volumes
can remove the evidence needed to distinguish a network, identity or trust
failure.

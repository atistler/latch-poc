# Troubleshooting

These checks apply to the local proof of concept. See the [lab index](README.md) for environment scope.

Run `latch` and `limactl` commands on the laptop with the project's Python
environment active. Commands in a Linux host or tenant shell are labeled below.
Use [getting started](getting-started.md) to check installation order.

## Start with the failing layer

| Symptom | What to check first |
| --- | --- |
| `tok is required` or `Could not obtain an internal token` | Install/configure the internal `tok` utility and run `tok rackersetup`. The CLI uses a noninteractive token request; it cannot prompt for missing credentials. |
| API HTTP `401` | The token is missing, invalid or expired. Check `tok` setup and access to internal Identity. Static bearer tokens are no longer accepted. |
| API HTTP `403` | The validated token needs the exact `Racker` role, and inventory policy must allow the target, transport and applicable Linux/device access role. A Racker token does not bypass inventory policy. |
| API HTTP `404` for a known grant | Grants belong to the validated Identity user ID. Confirm that `tok` is using the account that issued it; knowing a grant UUID does not transfer ownership. |
| API HTTP `503` | Identity validation or a provisioning dependency failed. Inspect the relevant API logs before issuing another grant. A failed issuance can leave resources waiting for cleanup. |
| `Grant is not active` | It may have expired during provisioning or before connection. Inspect it with `latch grant-status --grant GRANT_UUID`, or revoke it to retry cleanup, then request a new grant after resolving the cause. |
| SSH timeout | Check the target's boot state and routing from Warpgate. An `active` grant confirms setup, not end-to-end reachability. |
| SSH `Permission denied (publickey)` | For a server, inspect certificate trust, principal and time. For gateway admission, check that this laptop has the key registered when the grant was issued. |
| Host-key conflict or changed inventory | Verify the replacement key through a trusted administration channel. Do not delete the saved pin just to silence the error. |
| `cleanup_pending` after revoke | Cleanup is incomplete; sessions may still exist. Restore the failed dependency and repeat the same revoke command. The worker also retries automatically. |

To inspect any target grant or retry revocation, replace `GRANT_UUID` with its
actual ID:

```sh
latch grant-status --grant GRANT_UUID
latch revoke --grant GRANT_UUID
```

These commands work for all three target adapters. Successful cleanup returns
`state: revoked`; HTTP success alone does not prove this. Repeat the same revoke
command if cleanup remains incomplete. Grant status is separate from
`latch-lab status`, which inspects lab infrastructure. Disconnecting an SSH session
does not revoke its grant. See [grant states](access-workflows.md#grant-state-and-incomplete-operations).

## Inspect services from the laptop

`latch-lab logs` follows the **installation** journal. It does not collect every
running service log. For service failures, use the Linux VM's Docker daemon:

```sh
limactl list latch-arm64
limactl shell latch-arm64 -- sudo docker compose -f /home/stack/latch/compose.lima.yaml ps
limactl shell latch-arm64 -- sudo docker compose -f /home/stack/latch/compose.lima.yaml logs --tail 100 server-api device-api warpgate
```

For device login or command-authorization failures:

```sh
limactl shell latch-arm64 -- sudo docker compose -f /home/stack/latch/compose.lima.yaml logs --tail 100 tacacs freertr ldap-openbao openldap
```

The device path needs both Warpgate-to-device SSH and device-to-TACACS+
connectivity. TACACS+ must also reach LDAP over TLS. An authorization denial can
be the intended role policy; loss of TACACS+ or LDAP should also deny access.
The pinned freeRouter build ignores SSH remote-command payloads, so test device
commands in the interactive shell opened by `latch connect`.

Inspect gateway routes without assigning it a provider-network address:

```sh
limactl shell latch-arm64 -- sudo docker compose -f /home/stack/latch/compose.lima.yaml exec warpgate ip route
```

For server traffic, expect `100.64.10.120/32` through `10.1.1.254`. For device
traffic, expect `10.1.4.0/24` through `10.1.3.253`. Return routes and firewall
rules must also permit replies. The target VM should observe source
`10.1.1.2`, because the host preserves Warpgate's source address.

## Inspect OpenStack inside the Linux host

Run `latch-lab host-shell` on the laptop, then run these commands in the opened host shell:

```sh
cat /opt/latch/acceleration.json
source /opt/stack/devstack/openrc admin admin
/opt/stack/data/venv/bin/openstack network agent list
/opt/stack/data/venv/bin/openstack server show latch-linux-target
/opt/stack/data/venv/bin/openstack console log show latch-linux-target
sudo virsh list --all
sudo ip netns list
sudo ovs-vsctl show
sudo journalctl -u devstack@q-l3 -n 100
```

Nova `ACTIVE` means the hypervisor started the guest; it does not mean cloud-init
or SSH has finished. `virsh` inspects the guest process, `ip netns` shows Neutron
network namespaces, and `ovs-vsctl` shows Open vSwitch bridges and ports. These
network-agent commands describe the current L3-agent lab; an OVN deployment
would need different checks.

If installation fails, inspect `latch-lab logs` and
`/opt/stack/logs/stack.sh.log` in the host, correct the error and rerun
`latch-lab install`. Systemd rejects concurrent installs. Provisioning reuses named
resources but does not roll back every partial OpenStack change. Inspect an
incomplete resource before retrying. If the negative connectivity test fails,
inspect security groups and address translation before accepting the network
restriction.

## Check vendor-data delivery

From the laptop, check whether the vendor-data API can read its public CA:

```sh
limactl shell latch-arm64 -- curl -fsS http://127.0.0.1:8300/health/ready
limactl shell latch-arm64 -- sudo docker compose -f /home/stack/latch/compose.lima.yaml logs --tail 100 latch-api openbao
```

Readiness should return `status: ready`, a profile revision and the CA
fingerprint. Server/device `/health/live` endpoints only confirm the API process
is running; they do not check Identity, gateway or target availability.

Inside a newly created **tenant VM**, inspect the read-only config drive, which
holds the provisioning data Nova attached when it created the VM:

```sh
sudo mkdir -p /mnt/config-drive
sudo mount -o ro /dev/disk/by-label/config-2 /mnt/config-drive
sudo cat /mnt/config-drive/openstack/latest/vendor_data2.json
sudo cloud-init status --long
ssh-keygen -lf /etc/ssh/latch-user-ca.pub
sudo umount /mnt/config-drive
```

The `vendor_data2.json` file should have one `cloud-init` key containing a string
of cloud-config. The public CA fingerprint should match the API's readiness
response. Tenant metadata cannot override platform policy. This lab makes
vendor-data delivery failure fatal to new VM builds; existing config drives do
not change when the API response changes or a VM reboots. See
[vendor-data cutover](vendor-data-cutover.md) for replacement and recovery.

For this Nova version, providers are `StaticJSON,DynamicJSON` with no static
file path. The older `vendor_data.json` contains only `{}`; Latch supplies the
CA and policy through `vendor_data2.json`. Compute and metadata services read
separate configuration files (`nova-cpu.conf` and `nova.conf`), so both need the
provider settings.

For a certificate rejected as “not yet valid” or expired, compare clocks on the
host, gateway and tenant. Inside the tenant, inspect `timedatectl status` and
`timedatectl timesync-status`. For a rejected principal or CA, inspect the
tenant's SSH service logs and `/etc/ssh/sshd_config.d/00-latch-certificates.conf`.
See [time synchronization](operations.md#time-synchronization).

The POC trusts the Linux host and private management network. Vendor-data and
health routes are intentionally public on those private listeners. Keep them
private; see [architecture boundaries](architecture/infrastructure.md) before
deploying the services elsewhere.

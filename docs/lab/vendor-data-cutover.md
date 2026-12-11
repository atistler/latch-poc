# Vendor-data cutover and recovery

This engineering procedure applies to the local OpenStack lab. See the [lab index](README.md) for environment scope.

Use this engineering checklist when replacing a VM to test changed vendor data.
It is not an automated `latch` workflow. Nova attaches the **config drive**, a
read-only disk containing provisioning data, when it creates a VM. Updating the
API response, rebooting the VM or rerunning `latch-lab provision` does not replace
that disk or rerun cloud-init with new data.

The current provisioning helper expects one primary `latch-linux-target` and rejects
unexpected inventory changes. The lab firewall also fixes the allowed external
SSH port at `22001`. A parallel replacement therefore needs reviewed inventory,
gateway and firewall changes; assigning another forwarding port alone is not
enough. There is no CLI command to cut over an existing grant to another VM.

Target IDs and server UUIDs are separate. Keep the selected `targets` entry
and its explicit `server_id`, `username` and trusted network/host-key fields
consistent during replacement. Follow the
[target inventory migration](../reference/configuration.md#target-inventory-migration)
when upgrading an older inventory; do not infer a server UUID from its target ID.

## Validate before switching

1. Record the original server UUID, Neutron port, floating IP, forwarding rule
   and trusted host key. Back up the trusted inventory. Keep the original VM
   and disk available throughout validation and rollback.
2. Check the vendor-data API's `/health/ready` response and expected public CA
   fingerprint. Confirm the effective provider configuration of both Nova
   compute and metadata services; they can read different files.
3. Create a replacement with a different name and fixed address, config drive
   enabled and no user data. Use the approved image, flavor and gateway-only
   SSH security policy. Do not rebuild the original VM for this test.
4. Inspect `openstack/latest/vendor_data2.json` on the replacement's config
   drive. Check its `cloud-init` response, CA fingerprint and
   `/etc/latch/bootstrap.json` revision after cloud-init completes. Confirm
   that the CA came from vendor data, not user data. The commands in
   [troubleshooting](troubleshooting.md#check-vendor-data-delivery) show where
   to inspect these files.
5. Prepare an isolated test path with its own forwarding port, trusted
   inventory entry and grant. Review the corresponding route and firewall
   policy so it permits only the gateway source `10.1.1.2`. Do not modify
   production grant objects by hand while the API manages them.
6. Collect the replacement's SSH host key through the hypervisor console or
   another trusted administration channel, then register that pin. Verify
   cloud-init completion, certificate-only SSH, synchronized clocks and the
   expected source address. Reject unsigned, wrong-principal and expired
   certificates. Keep test host-key state separate from the primary endpoint.

## Switch after approval

Schedule a maintenance window. Stop new grants and explicitly revoke existing
ones, confirming `revoked` before changing the endpoint. Merely changing a
forwarding rule may leave an established SSH session alive.

Update the primary endpoint and trusted inventory together: the replacement has
a different server UUID, Neutron port and host key. Restart the API to load the
reviewed inventory, then issue a fresh grant and test through Warpgate. Do not
reuse an old grant or weaken host-key checking. Keep the original VM and port
until the agreed retention period ends. These are manual engineering changes;
the current CLI does not perform or roll back this cutover.

## Roll back

Revoke replacement grants first. Restore the recorded original endpoint,
inventory and host-key pin together, restart the API and verify a new grant to
the original VM. Remove only replacement test resources after confirming
primary access. Do not delete the original disk or OpenBao data during recovery.

## Restore Nova provider configuration

The configuration helper saves the first pre-change copies in
`/opt/latch/config-backup/` inside Lima:

| Backup | Original file |
| --- | --- |
| `nova.conf.before-dynamic-json` | `/etc/nova/nova.conf` |
| `nova-cpu.conf.before-dynamic-json` | `/etc/nova/nova-cpu.conf`, when present |

Inspect a backup before restoring it; a first-change backup may predate later
unrelated configuration changes. Restore the matching settings and restart only
the affected compute/metadata services. Check their actual command lines and
configuration paths. Restoring provider settings changes future delivery; it
does not rewrite an existing config drive.

## Recover an interrupted management-network migration

Migration recovery is separate from replacing a tenant VM. Inside `latch-lab host-shell`,
inspect the protected recovery record if it exists:

```sh
sudo cat /opt/latch/backups/mgmt/pending.json
```

Its `backup` field identifies a timestamped directory containing
`rollback-compose.json`, `network.json` and a cold OpenBao volume archive. The
migration also prints that path on failure. After a successful migration,
`pending.json` is removed; timestamped backups and `verified.json` remain.
Use those durable host backups rather than relying on a laptop's ignored
validation report.

Review the saved Compose configuration before using it: it captures the
services and subnet at migration time. Restore service attachments without
deleting the original OpenBao volume, compare the public CA fingerprint and
verify gateway connectivity. Never use `docker compose down -v` as recovery;
it would remove the persistent data this procedure is intended to preserve.

"""Exercise OpenStack network-name migration without replacing existing resources."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FAKE_OPENSTACK = r'''#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path
p = Path(os.environ['OPENSTACK_TEST_STATE'])
s = json.loads(p.read_text())
a = sys.argv[1:]
s['calls'].append(a)
kind, action = a[:2]
items = s[kind]
def arg(flag):
    return a[a.index(flag)+1]
if action == 'show':
    found = [v for v in items if v['name'] == a[2] or v['id'] == a[2]]
    p.write_text(json.dumps(s))
    if len(found) != 1:
        sys.exit(1)
    print(found[0]['id'])
elif action == 'list':
    found = [v for v in items if
             (re.search(arg('--name'), v['name']) if kind == 'server' else v['name'] == arg('--name'))
             and ('--network' not in a or v['network_id'] == arg('--network'))]
    print('\n'.join(v['id'] for v in found))
elif action == 'set':
    item = next(v for v in items if v['id'] == a[-1])
    item['name'] = arg('--name')
elif action == 'create':
    item = {'id': kind+'-new', 'name': a[2]}
    if kind == 'subnet':
        item['network_id'] = arg('--network')
    items.append(item)
    print(item['id'])
else:
    raise RuntimeError(a)
p.write_text(json.dumps(s))
'''


class ProvisionNetwork(unittest.TestCase):
    def run_provision_network(self, state, phase_name="management"):
        # Run the exact network phase of the production shell script, with only
        # the external OpenStack CLI replaced. Later VM/image work is unrelated.
        script = (ROOT / 'guest/provision.sh').read_text()
        if phase_name == 'management':
            phase = script.split('# OpenStack names are independent', 1)[1]
            phase = '# OpenStack names are independent' + phase.split(
                '# Migrate names using immutable IDs', 1)[0]
        else:
            phase = script.split('# Migrate names using immutable IDs', 1)[1]
            phase = '# Migrate names using immutable IDs' + phase.split(
                '# End resource name migration.', 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            executable = directory / 'openstack'
            executable.write_text(FAKE_OPENSTACK)
            executable.chmod(0o755)
            state_file = directory / 'state.json'
            state_file.write_text(json.dumps(state))
            result = subprocess.run(['bash', '-euo', 'pipefail', '-c', phase],
                env={**os.environ, 'PATH': str(directory)+os.pathsep+os.environ['PATH'],
                     'OPENSTACK_TEST_STATE': str(state_file)},
                capture_output=True, text=True)
            return result, json.loads(state_file.read_text())

    def initial_state(self, name='latch-provider', subnet='latch-provider-subnet'):
        return {'network': [{'id': 'network-original', 'name': name}],
                'subnet': [{'id': 'subnet-original', 'name': subnet,
                            'network_id': 'network-original'}],
                'router': {'external_network_id': 'network-original'},
                'floating_ips': [{'id': 'fip-original', 'network_id': 'network-original'}],
                'calls': []}

    def test_existing_network_and_subnet_are_renamed_in_place_and_rerun_is_noop(self):
        original = self.initial_state()
        result, state = self.run_provision_network(original)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(state['network'], [{'id': 'network-original',
                                           'name': 'latch-target-management'}])
        self.assertEqual(state['subnet'], [{'id': 'subnet-original',
            'name': 'latch-target-management-subnet', 'network_id': 'network-original'}])
        self.assertEqual(state['router'], original['router'])
        self.assertEqual(state['floating_ips'], original['floating_ips'])
        self.assertFalse(any(call[1] == 'create' for call in state['calls']))
        state['calls'] = []
        result, again = self.run_provision_network(state)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(call[1] in ('create', 'set') for call in again['calls']))
        self.assertEqual(again['network'], state['network'])
        self.assertEqual(again['subnet'], state['subnet'])

    def test_fresh_install_creates_only_new_names_and_rerun_does_not_duplicate(self):
        result, state = self.run_provision_network({'network': [], 'subnet': [], 'calls': []})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(state['network'][0]['name'], 'latch-target-management')
        self.assertEqual(state['subnet'][0]['name'], 'latch-target-management-subnet')
        self.assertEqual(state['subnet'][0]['network_id'], state['network'][0]['id'])
        state['calls'] = []
        result, again = self.run_provision_network(state)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(call[1] == 'create' for call in again['calls']))

    def test_partial_migration_finishes_subnet_rename(self):
        result, state = self.run_provision_network(self.initial_state(name='latch-target-management'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(state['subnet'][0]['name'], 'latch-target-management-subnet')
        self.assertEqual(state['subnet'][0]['id'], 'subnet-original')
        self.assertFalse(any(call[1] == 'create' for call in state['calls']))

    def test_duplicate_network_names_fail_without_mutating_either_network(self):
        state = self.initial_state()
        state['network'].append({'id': 'network-other', 'name': 'latch-target-management'})
        result, after = self.run_provision_network(state)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('resolve the duplicate explicitly', result.stderr)
        self.assertFalse(any(call[1] in ('set', 'create') for call in after['calls']))

    def test_duplicate_same_name_networks_fail_without_mutation(self):
        state = self.initial_state()
        state['network'].append({'id': 'network-other', 'name': 'latch-provider'})
        result, after = self.run_provision_network(state)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('resolve the duplicate explicitly', result.stderr)
        self.assertFalse(any(call[1] in ('set', 'create') for call in after['calls']))

    def test_duplicate_subnets_fail_without_replacing_resources(self):
        state = self.initial_state(name='latch-target-management')
        state['subnet'].append({'id': 'subnet-other', 'name': 'latch-target-management-subnet',
                                'network_id': 'network-original'})
        result, after = self.run_provision_network(state)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('resolve the duplicate explicitly', result.stderr)
        self.assertFalse(any(call[1] in ('set', 'create') for call in after['calls']))


    def tenant_state(self):
        return {'network': [{'id': 'tenant-original', 'name': 'latch-tenant'}],
                'subnet': [{'id': 'tenant-subnet-original', 'name': 'latch-tenant-subnet',
                            'network_id': 'tenant-original'}],
                'port': [{'id': 'port-original', 'name': 'latch-vm-port',
                          'network_id': 'tenant-original', 'device_id': 'vm-original'}],
                'server': [{'id': 'vm-original', 'name': 'latch-vm'}],
                'router': {'interfaces': ['tenant-subnet-original']}, 'calls': []}

    def test_customer_tenant_and_linux_target_rename_preserves_attachments_and_rerun(self):
        original = self.tenant_state()
        result, state = self.run_provision_network(original, 'tenant')
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = {'network': 'latch-customer-tenant',
                    'subnet': 'latch-customer-tenant-subnet',
                    'port': 'latch-linux-target-port', 'server': 'latch-linux-target'}
        for kind, name in expected.items():
            self.assertEqual(state[kind], [{**original[kind][0], 'name': name}])
        self.assertEqual(state['router'], original['router'])
        self.assertFalse(any(call[1] == 'create' for call in state['calls']))
        state['calls'] = []
        result, again = self.run_provision_network(state, 'tenant')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(call[1] in ('create', 'set') for call in again['calls']))

    def test_tenant_partial_rename_recovers_and_server_filter_is_exact(self):
        state = self.tenant_state()
        state['network'][0]['name'] = 'latch-customer-tenant'
        state['server'].append({'id': 'unrelated', 'name': 'latch-vm-backup'})
        result, after = self.run_provision_network(state, 'tenant')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(after['server'][0]['name'], 'latch-linux-target')
        self.assertEqual(after['server'][1], state['server'][1])
        self.assertEqual(after['subnet'][0]['id'], 'tenant-subnet-original')
        self.assertFalse(any(call[1] == 'create' for call in after['calls']))

    def test_conflicting_tenant_and_target_names_are_never_replaced(self):
        for kind, name in [('network', 'latch-customer-tenant'),
                           ('subnet', 'latch-customer-tenant-subnet'),
                           ('port', 'latch-linux-target-port'),
                           ('server', 'latch-linux-target')]:
            with self.subTest(kind=kind):
                state = self.tenant_state()
                conflicting = {**state[kind][0], 'id': 'other', 'name': name}
                state[kind].append(conflicting)
                result, after = self.run_provision_network(state, 'tenant')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('resolve the duplicate explicitly', result.stderr)
                self.assertEqual(after[kind], state[kind])
                self.assertFalse(any(call[1] == 'create' for call in after['calls']))

    def test_fresh_customer_tenant_uses_new_names(self):
        state = {'network': [], 'subnet': [], 'port': [], 'server': [], 'calls': []}
        result, after = self.run_provision_network(state, 'tenant')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(after['network'][0]['name'], 'latch-customer-tenant')
        self.assertEqual(after['subnet'][0]['name'], 'latch-customer-tenant-subnet')
        self.assertEqual(after['subnet'][0]['network_id'], after['network'][0]['id'])


if __name__ == '__main__':
    unittest.main()

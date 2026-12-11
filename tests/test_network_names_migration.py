"""Network renaming must preserve data and never interrupt running sessions."""
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    'network_names_migration', Path(__file__).resolve().parents[1] / 'guest/network-names-migrate.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class NetworkNamesMigration(unittest.TestCase):
    def setUp(self):
        self.networks = {}
        self.containers = {}
        self.calls = []

    def network(self, key, attachments=()):
        name = f'latch-poc_{key}'
        self.networks[name] = {
            'Labels': {'com.docker.compose.project': 'latch-poc', 'com.docker.compose.network': key},
            'Containers': {identifier: {} for identifier in attachments},
        }
        return self.networks[name]

    def container(self, identifier='service', running=False):
        value = {'Id': identifier, 'State': {'Running': running},
                 'Config': {'Labels': {'com.docker.compose.project': 'latch-poc',
                                       'com.docker.compose.service': identifier}},
                 'Mounts': [{'Type': 'volume', 'Name': 'latch-poc_openbao'}]}
        self.containers[identifier] = value
        return value

    def command(self, *command):
        self.calls.append(command)
        if command[:3] == ('docker', 'network', 'ls'):
            return '\n'.join(self.networks)
        if command[:3] == ('docker', 'network', 'inspect'):
            return json.dumps([self.networks[command[-1]]])
        if command[:2] == ('docker', 'inspect'):
            return json.dumps([self.containers[command[-1]]])
        return ''

    def changes(self):
        return [call for call in self.calls if call[:2] == ('docker', 'rm')
                or call[:3] == ('docker', 'network', 'rm')]

    def test_fresh_and_already_migrated_labs_are_noops(self):
        for key in module.RENAMES.values():
            self.network(key)
        with patch.object(module, 'run', side_effect=self.command):
            module.migrate()
        self.assertFalse(self.changes())

    def test_empty_legacy_networks_removed_without_touching_other_networks(self):
        for key in [*module.RENAMES, 'provider', 'service_management']:
            self.network(key)
        with patch.object(module, 'run', side_effect=self.command):
            module.migrate()
        self.assertEqual(self.changes(), [('docker', 'network', 'rm', f'latch-poc_{key}')
                                         for key in module.RENAMES])

    def test_stopped_service_on_multiple_networks_removed_once_and_volumes_retained(self):
        self.network('management', ['service'])
        self.network('control', ['service'])
        self.container()
        with patch.object(module, 'run', side_effect=self.command):
            module.migrate()
        self.assertEqual(self.changes()[0], ('docker', 'rm', 'service'))
        self.assertEqual(self.changes().count(('docker', 'rm', 'service')), 1)
        self.assertFalse(any('-v' in call or '--force' in call or 'volume' in call for call in self.calls))

    def test_all_networks_preflighted_before_any_mutation(self):
        self.network('management', ['stopped'])
        self.network('control', ['live'])
        self.container('stopped')
        self.container('live', running=True)
        with patch.object(module, 'run', side_effect=self.command):
            with self.assertRaisesRegex(RuntimeError, 'latch-lab down'):
                module.migrate()
        self.assertFalse(self.changes())

    def test_unmanaged_network_and_container_are_rejected(self):
        self.network('management')['Labels'] = {}
        with patch.object(module, 'run', side_effect=self.command):
            with self.assertRaisesRegex(RuntimeError, 'not a managed'):
                module.migrate()
        self.network('management', ['unknown'])
        self.container('unknown')['Config']['Labels'] = {}
        with patch.object(module, 'run', side_effect=self.command):
            with self.assertRaisesRegex(RuntimeError, 'Unmanaged container'):
                module.migrate()
        self.assertFalse(self.changes())

    def test_anonymous_volume_refused_before_container_removal(self):
        self.network('management', ['service'])
        self.container()['Mounts'][0]['Name'] = 'a' * 64
        with patch.object(module, 'run', side_effect=self.command):
            with self.assertRaisesRegex(RuntimeError, 'anonymous volume'):
                module.migrate()
        self.assertFalse(self.changes())

    def test_docker_failure_is_not_treated_as_network_absence(self):
        with patch.object(module, 'run', side_effect=subprocess.CalledProcessError(1, ['docker'])):
            with self.assertRaises(subprocess.CalledProcessError):
                module.migrate()


if __name__ == '__main__':
    unittest.main()

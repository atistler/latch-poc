"""Backend safety and capability selection, without creating a VM."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import lima_backend as lima


class PortOptionMigration(unittest.TestCase):
    def test_legacy_names_migrate_without_mutating_input_or_adding_defaults(self):
        options = {'LAB_API_PORT': '19200', 'LAB_WORKER_PORT': '19202', 'LAB_ACCEL': 'tcg'}
        self.assertEqual(lima.normalize_port_options(options), {
            'LAB_GATEWAY_API_PORT': '19200', 'LAB_GATEWAY_SSH_PORT': '19202', 'LAB_ACCEL': 'tcg'})
        self.assertEqual(options, {
            'LAB_API_PORT': '19200', 'LAB_WORKER_PORT': '19202', 'LAB_ACCEL': 'tcg'})
        self.assertEqual(lima.normalize_port_options({}), {})

    def test_equal_aliases_collapse_to_the_canonical_names(self):
        options = {'LAB_API_PORT': '19200', 'LAB_GATEWAY_API_PORT': '19200',
                   'LAB_WORKER_PORT': '19202', 'LAB_GATEWAY_SSH_PORT': '19202'}
        self.assertEqual(lima.normalize_port_options(options), {
            'LAB_GATEWAY_API_PORT': '19200', 'LAB_GATEWAY_SSH_PORT': '19202'})

    def test_conflicting_aliases_fail_in_each_direct_helper(self):
        for old, new in lima.PORT_ALIASES.items():
            for helper in (lima.normalize_port_options,
                           lambda options: lima.configuration(options, 'Apple M4', '15.3'),
                           lambda options: lima.compose_command(['ps'], options)):
                with self.subTest(old=old, helper=helper), self.assertRaisesRegex(
                        ValueError, f'{old} and {new} specify different ports'):
                    helper({old: '19200', new: '29200'})


class LimaConfiguration(unittest.TestCase):
    def test_m1_m2_disable_nested_and_m4_enables_it(self):
        for chip, version, expected in [('Apple M1', '15.3.2', False),
                                        ('Apple M2 Pro', '15.3', False),
                                        ('Apple M4', '15.3.2', True),
                                        ('Apple M4', '14.7', False)]:
            config = lima.configuration({}, chip, version)
            self.assertEqual(config['nestedVirtualization'], expected)
            self.assertEqual(config['arch'], 'aarch64')
            self.assertEqual(config['vmType'], 'vz')

    def test_explicit_tcg_and_unavailable_kvm(self):
        self.assertFalse(lima.configuration({'LAB_ACCEL': 'tcg'}, 'Apple M4', '15.3')['nestedVirtualization'])
        with self.assertRaisesRegex(ValueError, 'M3'):
            lima.configuration({'LAB_ACCEL': 'kvm'}, 'Apple M1', '15.3')
        with self.assertRaises(ValueError):
            lima.configuration({'LAB_ACCEL': 'typo'}, 'Apple M4', '15.3')

    def test_remote_compose_does_not_inherit_desktop_socket_or_platform(self):
        command = lima.compose_command(['ps'], {'LAB_GATEWAY_API_PORT': '19200'})
        self.assertEqual(command[:4], ['limactl', 'shell', 'latch-arm64', '--'])
        self.assertIn('DOCKER_HOST', command)
        self.assertIn('DOCKER_DEFAULT_PLATFORM', command)
        self.assertIn('LAB_GATEWAY_API_PORT=19200', command)
        self.assertIn('/home/stack/latch/compose.lima.yaml', command)

    def test_only_requested_loopback_ports_are_forwarded(self):
        config = lima.configuration({}, 'Apple M1', '15.3')
        self.assertEqual([p['guestPort'] for p in config['portForwards'][:-1]], [9200, 9202, 9203, 8200])
        self.assertEqual(len(config['portForwards']), 5)
        self.assertTrue(all(p['hostIP'] == '127.0.0.1' and not p.get('ignore', False)
                            for p in config['portForwards'][:-1]))
        # guestIP alone only suppresses wildcard binds. Without the explicit
        # false flag, Lima's implicit fallback still publishes localhost ports.
        self.assertEqual(config['portForwards'][-1], {
            'guestIP': '0.0.0.0', 'guestIPMustBeZero': False, 'proto': 'any',
            'guestPortRange': [1, 65535], 'ignore': True,
        })
        self.assertEqual(json.loads(json.dumps(config))['mounts'], [])

    def test_custom_port_forward_matches_compose_published_port(self):
        for api, ssh in [('LAB_GATEWAY_API_PORT', 'LAB_GATEWAY_SSH_PORT'),
                         ('LAB_API_PORT', 'LAB_WORKER_PORT')]:
            options = {api: '19200', ssh: '19202', 'LAB_BAO_PORT': '18200'}
            with self.subTest(options=options):
                config = lima.configuration(options, 'Apple M4', '15.3')
                forwards = config['portForwards'][:-1]
                self.assertEqual([p['guestPort'] for p in forwards], [19200, 19202, 9203, 18200])
                self.assertEqual([p['hostPort'] for p in forwards], [19200, 19202, 9203, 18200])
                self.assertTrue(all(p['hostIP'] == '127.0.0.1' for p in forwards))
                command = lima.compose_command(['ps'], options)
                self.assertIn('LAB_GATEWAY_API_PORT=19200', command)
                self.assertIn('LAB_GATEWAY_SSH_PORT=19202', command)
                self.assertFalse(any(arg.startswith(('LAB_API_PORT=', 'LAB_WORKER_PORT='))
                                     for arg in command))

    def test_invalid_resources_fail_before_vm_creation(self):
        for options in ({'LAB_MEMORY': '0'}, {'LAB_MEMORY': 'bad'},
                        {'LAB_CPUS': '0'}, {'LAB_CPUS': '2; touch /tmp/bad'},
                        {'LAB_DISK': '80'}, {'LAB_DISK': '80G; touch /tmp/bad'}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                lima.configuration(options, 'Apple M4', '15.3')

    def test_custom_resources_are_native_vm_units(self):
        config = lima.configuration({'LAB_MEMORY': '12288', 'LAB_CPUS': '8', 'LAB_DISK': '100G'},
                                    'Apple M4', '15.3')
        self.assertEqual(config['memory'], '12288MiB')
        self.assertEqual(config['cpus'], 8)
        self.assertEqual(config['disk'], '100GiB')


@unittest.skipUnless(shutil.which('docker'), 'Docker Compose is required to validate interpolation')
class DirectComposePorts(unittest.TestCase):
    def test_both_compose_files_preserve_legacy_and_canonical_custom_ports(self):
        root = Path(__file__).resolve().parents[1]
        cases = [({'LAB_GATEWAY_RDP_PORT': '39203'}, ['9200', '9202', '39203']),
                 ({}, ['9200', '9202', '9203']),
                 ({'LAB_API_PORT': '19200', 'LAB_WORKER_PORT': '19202'}, ['19200', '19202', '9203']),
                 ({'LAB_GATEWAY_API_PORT': '29200', 'LAB_GATEWAY_SSH_PORT': '29202'},
                  ['29200', '29202', '9203']),
                 # Direct Compose interpolation prefers canonical settings;
                 # Python entry points additionally reject conflicting aliases.
                 ({'LAB_API_PORT': '19200', 'LAB_WORKER_PORT': '19202',
                   'LAB_GATEWAY_API_PORT': '29200', 'LAB_GATEWAY_SSH_PORT': '29202'},
                  ['29200', '29202', '9203'])]
        for filename in ('compose.lima.yaml', 'compose.legacy.yaml'):
            for options, expected in cases:
                with self.subTest(filename=filename, options=options):
                    env = {key: value for key, value in os.environ.items() if not key.startswith('LAB_')}
                    env.update(options)
                    result = subprocess.run(
                        ['docker', 'compose', '--env-file', os.devnull, '-f', str(root / filename),
                         'config', '--format', 'json'],
                        cwd=root, env=env, capture_output=True, text=True, check=True, timeout=20)
                    ports = json.loads(result.stdout)['services']['warpgate']['ports']
                    self.assertEqual([str(port['published']) for port in ports], expected)
                    self.assertTrue(all(port['host_ip'] == '127.0.0.1' for port in ports))


class LimaDeploymentArchive(unittest.TestCase):
    def test_synced_archive_contains_every_api_dockerfile_copy_source(self):
        root = Path(__file__).resolve().parents[1]
        archived = set()

        def remote_command(command, **kwargs):
            # Consume the real tar producer at the remote extraction boundary;
            # never run Lima or replace the packaging process with a mock.
            if 'stdin' in kwargs:
                with tarfile.open(fileobj=kwargs['stdin'], mode='r|') as archive:
                    for member in archive:
                        archived.add(member.name.rstrip('/'))
            return subprocess.CompletedProcess(command, 0)

        with tempfile.TemporaryDirectory() as directory, \
             patch.object(lima.subprocess, 'run', side_effect=remote_command):
            lima.sync(root, Path(directory), {})

        dockerfiles = sorted((root / 'containers').glob('Dockerfile.*api'))
        self.assertTrue(dockerfiles, 'No API Dockerfiles found to check')
        for dockerfile in dockerfiles:
            self.assertTrue(dockerfile.relative_to(root).as_posix() in archived,
                            f'Archive is missing {dockerfile.relative_to(root)}')
            for line in dockerfile.read_text().splitlines():
                instruction, _, arguments = line.strip().partition(' ')
                if instruction.upper() != 'COPY':
                    continue
                parts = shlex.split(arguments)
                if any(part.startswith('--from=') for part in parts):
                    continue  # Build-stage/image sources are outside the local context.
                while parts and parts[0].startswith('--'):
                    parts.pop(0)
                if arguments.startswith('['):
                    parts = json.loads(arguments)
                for source in parts[:-1]:
                    matches = list(root.glob(source))
                    self.assertTrue(matches, f'{dockerfile.name}: missing local COPY source {source}')
                    for path in matches:
                        paths = [path, *path.rglob('*')] if path.is_dir() else [path]
                        for copied in paths:
                            with self.subTest(dockerfile=dockerfile.name, source=source,
                                              path=copied.relative_to(root).as_posix()):
                                self.assertTrue(copied.relative_to(root).as_posix() in archived,
                                                f'Archive is missing COPY source {copied.relative_to(root)}')


class LimaExistingVm(unittest.TestCase):
    def start_existing(self, state):
        listing = Mock(stdout=json.dumps({'name': lima.NAME}) + '\n')
        with patch.object(lima.platform, 'system', return_value='Darwin'), \
             patch.object(lima.platform, 'machine', return_value='arm64'), \
             patch.object(lima.platform, 'mac_ver', return_value=('15.3', (), '')), \
             patch.object(lima.shutil, 'which', return_value='/opt/homebrew/bin/limactl'), \
             patch.object(lima.subprocess, 'check_output', return_value='Apple M1\n'), \
             patch.object(lima.subprocess, 'run', return_value=listing) as run, \
             patch('builtins.print'):
            try:
                lima.start(state.parent, state, {})
            finally:
                self.commands = run.call_args_list

    def test_unregistered_existing_vm_is_never_started(self):
        with tempfile.TemporaryDirectory(prefix='latch test ') as directory:
            with self.assertRaisesRegex(RuntimeError, 'not registered'):
                self.start_existing(Path(directory))
        self.assertEqual(len(self.commands), 1)
        self.assertEqual(self.commands[0].args[0], ['limactl', 'list', '--json'])

    def test_changed_vm_settings_are_rejected_before_start(self):
        with tempfile.TemporaryDirectory(prefix='latch test ') as directory:
            state = Path(directory)
            config = lima.configuration({'LAB_CPUS': '8'}, 'Apple M1', '15.3')
            (state / 'lima.yaml').write_text(json.dumps(config))
            with self.assertRaisesRegex(RuntimeError, 'settings changed'):
                self.start_existing(state)
        self.assertEqual(len(self.commands), 1)

    def test_matching_recorded_vm_can_restart(self):
        with tempfile.TemporaryDirectory(prefix='latch test ') as directory:
            state = Path(directory)
            (state / 'lima.yaml').write_text(json.dumps(lima.configuration({}, 'Apple M1', '15.3')))
            self.start_existing(state)
        self.assertEqual(self.commands[1].args[0], ['limactl', 'start', lima.NAME, '--tty=false'])


if __name__ == '__main__':
    unittest.main()

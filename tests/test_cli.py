"""Regressions for the laptop SSH command, including paths containing spaces."""
from pathlib import Path
from contextlib import ExitStack
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cli as commands
import lab_cli as lab_commands


ACCESS_COMMANDS = ('grant', 'grant-status', 'revoke', 'connect', 'sessions', 'kubeconfig')
LAB_COMMANDS = ('up', 'install', 'provision', 'status', 'logs', 'host-shell',
                'certificate', 'verify', 'down', 'doctor', 'network-up',
                'network-verify', 'network-down', 'windows-enable-rdp')


class CommandBoundary(unittest.TestCase):
    def test_help_exposes_only_its_own_command_vocabulary(self):
        for module, expected in ((commands, ACCESS_COMMANDS), (lab_commands, LAB_COMMANDS)):
            with self.subTest(module=module.__name__), patch('sys.stdout', new_callable=io.StringIO) as output:
                with self.assertRaises(SystemExit) as error:
                    module.main(['--help'])
                self.assertEqual(error.exception.code, 0)
                # argparse's choices are the executable command vocabulary.
                self.assertIn('{' + ','.join(expected) + '}', output.getvalue())
                other = LAB_COMMANDS if module is commands else ACCESS_COMMANDS
                for name in other:
                    self.assertNotIn(name, output.getvalue().split('{', 1)[1].split('}', 1)[0].split(','))

    def test_wrong_entrypoint_rejects_before_environment_or_resource_work(self):
        hooks = ('backend', 'settings', 'prepare', 'sync', 'run', 'management_host',
                 'gateway_api', 'grant_request', 'connect', 'issue', 'grant_routes', 'target_adapter')
        with ExitStack() as stack:
            mocks = [stack.enter_context(patch.object(commands, name)) for name in hooks]
            for name in LAB_COMMANDS:
                # A command after access options must receive the same migration error.
                for argv in ([name], ['--ttl', '60', name]):
                    with self.subTest(argv=argv), patch('sys.stderr', new_callable=io.StringIO) as output:
                        with self.assertRaises(SystemExit) as error:
                            commands.main(argv)
                        self.assertEqual(error.exception.code, 2)
                        self.assertIn('use latch-lab ' + name, output.getvalue())
            for name in ACCESS_COMMANDS:
                with self.subTest(lab_rejects=name), patch('sys.stderr'):
                    with self.assertRaises(SystemExit) as error:
                        lab_commands.main([name])
                    self.assertEqual(error.exception.code, 2)
            for mock in mocks:
                mock.assert_not_called()


class ConnectCommand(unittest.TestCase):
    def test_legacy_connect_refuses_native_account_before_running_ssh(self):
        for interactive in (True, False):
            with self.subTest(interactive=interactive), \
                 patch.object(commands, 'backend', return_value='legacy'), \
                 patch.object(commands, 'run') as run, \
                 patch.object(commands, 'grant_request') as grant, \
                 self.assertRaisesRegex(RuntimeError, 'Lima.*temporary'):
                commands.connect(interactive=interactive)
            run.assert_not_called()
            grant.assert_not_called()

    def test_legacy_configuration_refuses_before_reading_or_creating_credentials(self):
        with patch.object(commands, 'backend', return_value='legacy'), \
             patch.object(commands, 'gateway_exec') as gateway, \
             patch.object(commands, 'run') as run, \
             self.assertRaisesRegex(RuntimeError, 'Lima.*temporary'):
            commands.configure_gateway()
        gateway.assert_not_called()
        run.assert_not_called()

    def test_legacy_provision_refuses_before_modifying_the_lab(self):
        with patch.object(sys, 'argv', ['latch-lab', 'provision']), \
             patch.object(commands, 'backend', return_value='legacy'), \
             patch.object(commands, 'sync') as sync, \
             patch.object(commands, 'management_host') as host, \
             self.assertRaisesRegex(RuntimeError, 'Lima.*temporary'):
            lab_commands.main()
        sync.assert_not_called()
        host.assert_not_called()


class ManagedCertificateVerification(unittest.TestCase):
    def test_actor_grant_is_positive_control_and_native_certificate_is_rejected(self):
        credentials = (Path('/unused/key'), Path('/unused/cert'))
        grant_id = '11111111-1111-1111-1111-111111111111'
        def issue(*args, **kwargs):
            if kwargs.get('principal') == 'root' or kwargs.get('ttl') == '1h':
                raise commands.BaoError(400, 'rejected')
            return credentials
        with patch.object(commands, 'issue', side_effect=issue), \
             patch.object(commands, 'bao_address', return_value='http://bao'), \
             patch.object(commands, 'connect') as connect, \
             patch.object(commands, 'certificate_probe', return_value=Mock(returncode=255,
                          stderr='Permission denied (publickey)')) as probe, \
             patch.object(commands, 'grant_request', return_value={'gateway_ssh_username': 'grant:target'}), \
             patch.object(commands, 'gateway_api'), \
             patch.object(commands.warpgate, 'verify_recording', return_value={'recording_id': 'recording'}), \
             patch.object(commands.time, 'sleep'), patch('builtins.print'):
            commands.verify_certificates(grant_id)
        connect.assert_any_call(interactive=False, grant_id=grant_id)
        for username in ('ubuntu', 'root', 'admin'):
            probe.assert_any_call(credentials, username)

    def test_native_certificate_acceptance_fails_verification(self):
        def issue(*args, **kwargs):
            if kwargs.get('principal') == 'root' or kwargs.get('ttl') == '1h':
                raise commands.BaoError(400, 'rejected')
            return (Path('/unused/key'), Path('/unused/cert'))
        with patch.object(commands, 'issue', side_effect=issue), \
             patch.object(commands, 'bao_address'), patch.object(commands, 'connect'), \
             patch.object(commands, 'certificate_probe', return_value=Mock(returncode=0)), \
             patch.object(commands.time, 'sleep'), patch('builtins.print'), \
             self.assertRaisesRegex(RuntimeError, 'native ubuntu'):
            commands.verify_certificates('11111111-1111-1111-1111-111111111111')


class LinuxTargetConnectLifecycle(unittest.TestCase):
    def setUp(self):
        self.grant = {'grant_id': '11111111-1111-1111-1111-111111111111', 'state': 'active', 'target_type': 'linux', 'transport': 'ssh'}
        self.stack = __import__('contextlib').ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(commands, 'backend', return_value='lima'))
        self.stack.enter_context(patch.object(commands, 'settings', return_value={}))
        self.issue = self.stack.enter_context(patch.object(commands.server_integration, 'issue', return_value=self.grant))
        self.current = self.stack.enter_context(patch.object(commands.server_integration, 'current'))
        self.request = self.stack.enter_context(patch.object(commands, 'grant_request', return_value=self.grant))
        self.ssh = self.stack.enter_context(patch.object(commands.server_integration, 'ssh_command', return_value=['ssh', 'target']))
        self.revoke = self.stack.enter_context(patch.object(commands.server_integration, 'revoke', return_value={'state': 'revoked'}))
        self.run = self.stack.enter_context(patch.object(commands, 'run', return_value=Mock(stdout='10.1.1.2 40000 192.168.20.15 22')))
        self.stack.enter_context(patch('builtins.print'))

    def test_connect_requires_explicit_grant_without_creating_or_reusing_one(self):
        with self.assertRaisesRegex(RuntimeError, 'requires --grant'):
            commands.connect()
        self.issue.assert_not_called()
        self.current.assert_not_called()
        self.request.assert_not_called()
        self.run.assert_not_called()
        self.revoke.assert_not_called()

    def test_explicit_grant_is_preserved_after_success(self):
        commands.connect(grant_id=self.grant['grant_id'])
        self.issue.assert_not_called()
        self.current.assert_not_called()
        self.revoke.assert_not_called()

    def test_explicit_grant_is_preserved_if_pin_validation_fails(self):
        self.ssh.side_effect = RuntimeError('Gateway pin conflicts')
        with self.assertRaisesRegex(RuntimeError, 'pin conflicts'):
            commands.connect(grant_id=self.grant['grant_id'])
        self.run.assert_not_called()
        self.revoke.assert_not_called()

    def test_explicit_grant_is_preserved_even_when_ssh_fails(self):
        self.run.side_effect = subprocess.CalledProcessError(255, ['ssh'])
        with self.assertRaises(subprocess.CalledProcessError):
            commands.connect(grant_id=self.grant['grant_id'])
        self.request.assert_called_once_with(self.grant['grant_id'])
        self.issue.assert_not_called()
        self.revoke.assert_not_called()

    def test_cli_rejects_connect_without_grant(self):
        for command in ('connect',):
            with self.subTest(command=command), patch.object(sys, 'argv', ['latch', command]), \
                 patch('sys.stderr'), self.assertRaises(SystemExit) as error:
                commands.main()
            self.assertEqual(error.exception.code, 2)
        self.issue.assert_not_called()
        self.request.assert_not_called()

    def test_verify_passes_one_explicit_grant_and_cleans_it_on_failure(self):
        self.current.return_value = None
        with patch.object(sys, 'argv', ['latch-lab', 'verify']), \
             patch.object(commands, 'sync'), patch.object(commands, 'management_host'), \
             patch.object(commands, 'verify_gateway_network'), \
             patch.object(commands.server_integration, 'remember'), \
             patch.object(commands, 'grant_routes'), \
             patch.object(commands, 'verify_certificates', side_effect=RuntimeError('acceptance failed')) as verify:
            with self.assertRaisesRegex(RuntimeError, 'acceptance failed'):
                lab_commands.main()
        verify.assert_called_once_with(grant_id=self.grant['grant_id'])
        self.revoke.assert_called_once_with(commands.STATE, {}, self.grant['grant_id'])

    def test_verify_preserves_existing_grant(self):
        self.current.return_value = self.grant
        with patch.object(sys, 'argv', ['latch-lab', 'verify']), \
             patch.object(commands, 'sync'), patch.object(commands, 'management_host'), \
             patch.object(commands, 'verify_gateway_network'), \
             patch.object(commands, 'verify_certificates') as verify:
            lab_commands.main()
        verify.assert_called_once_with(grant_id=self.grant['grant_id'])
        self.issue.assert_not_called()
        self.revoke.assert_not_called()


class SupportedCommands(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='Latch CLI ')
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        self.state_patch = patch.object(commands, 'STATE', self.state)
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.grant_id = '11111111-1111-1111-1111-111111111111'

    def invoke(self, *arguments):
        with patch.object(sys, 'argv', ['latch', *arguments]), patch('builtins.print'):
            commands.main()

    def inventory(self, directory, target_id, target_type):
        import json
        path = self.state / directory / 'inventory.json'
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({'targets': {target_id: {'target_type': target_type, 'transport': 'ssh',
            **({'server_id': self.grant_id} if target_type == 'linux' else {})}}}))
        return path

    def test_removed_commands_and_options_are_rejected(self):
        arguments = [(name,) for name in ('server-grant', 'server-status', 'server-connect',
                     'server-revoke', 'device-grant', 'device-connect', 'device-revoke',
                     'account-grant', 'account-status', 'account-connect', 'account-revoke',
                     'recordings', 'ssh')]
        arguments += [('grant', '--target', 'web', option, 'value') for option in
                      ('--server', '--instance', '--device', '--role', '--account', '--account-type', '--type')]
        for argv in arguments:
            with self.subTest(argv=argv), patch('sys.stderr'), self.assertRaises(SystemExit) as error:
                self.invoke(*argv)
            self.assertEqual(error.exception.code, 2)

    def test_sessions_lists_gateway_session_metadata(self):
        api = Mock()
        api.request.return_value = {'items': []}
        with patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands, 'gateway_api', return_value=api):
            self.invoke('sessions')
        api.request.assert_called_once_with('GET', '/sessions?limit=100')

    def test_host_shell_opens_management_host(self):
        with patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands, 'run') as run:
            lab_commands.main(['host-shell'])
        run.assert_called_once_with(commands.lima.shell('sudo', '-H', '-u', 'stack', 'bash', '-l'))

    def test_linux_target_id_is_independent_of_resource_uuid_and_route_survives_restart(self):
        import json
        self.inventory('vm', 'web-01', 'linux')
        grant = {'grant_id': self.grant_id, 'target_id': 'web-01', 'target_type': 'linux', 'transport': 'ssh'}
        with patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands, 'settings', return_value={}), \
             patch.object(commands.server_integration, 'issue', return_value=grant) as issue, \
             patch.object(commands.server_integration, 'remember') as remember:
            self.invoke('grant', '--target', 'web-01', '--ttl', '60')
        issue.assert_called_once_with(self.state, {}, 'web-01', 60, transport='ssh', access_role='standard')
        remember.assert_called_once_with(self.state, grant)
        path = self.state / 'grant-routes.json'
        self.assertEqual(json.loads(path.read_text()), {self.grant_id: 'linux'})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with patch.object(commands.server_integration, 'request', return_value=grant) as request, \
             patch.object(commands.device_integration, 'request') as other, \
             patch.object(commands, 'settings', return_value={}):
            self.assertEqual(commands.grant_request(self.grant_id), grant)
        request.assert_called_once_with({}, 'GET', '/v1/grants/' + self.grant_id)
        other.assert_not_called()

    def test_network_commands_need_no_type_selector(self):
        self.inventory('device', 'freertr', 'network_device')
        (self.state / 'gateway_ed25519.pub').write_text('ssh-ed25519 public-key\n')
        grant = {'grant_id': self.grant_id, 'target_id': 'freertr', 'target_type': 'network_device',
                 'transport': 'ssh', 'state': 'active', 'gateway_ssh_username': 'grant:target'}
        with patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands, 'settings', return_value={}), \
             patch.object(commands.device_integration, 'request', return_value=grant) as request:
            self.invoke('grant', '--target', 'freertr', '--transport', 'ssh', '--access-role', 'admin')
        request.assert_called_once_with({}, 'POST', '/v1/grants', {'target_id': 'freertr',
            'transport': 'ssh', 'access_role': 'admin', 'ttl_seconds': 300, 'public_key': 'ssh-ed25519 public-key'})
        for operation in ('grant-status', 'revoke', 'connect'):
            with self.subTest(operation=operation), \
                 patch.object(commands, 'backend', return_value='lima'), \
                 patch.object(commands, 'settings', return_value={}), \
                 patch.object(commands.device_integration, 'request', return_value=grant) as request, \
                 patch.object(commands.warpgate, 'ssh_command', return_value=['ssh', 'old']) as ssh, \
                 patch.object(commands, 'run') as run:
                self.invoke(operation, '--grant', self.grant_id)
            request.assert_called_once_with({}, 'DELETE' if operation == 'revoke' else 'GET', '/v1/grants/' + self.grant_id)
            if operation == 'connect':
                run.assert_called_once_with(['ssh', 'grant:target@127.0.0.1'])
            else:
                ssh.assert_not_called()
                run.assert_not_called()

    def test_target_selection_validation_precedes_io(self):
        invalid = [('grant',), ('grant', '--target', '../escape'), ('grant', '--target', 'a' * 81),
                   ('grant', '--target', 'web', '--transport', 'telnet'), ('grant', '--target', 'web', '--ttl', '301'),
                   ('grant-status', '--target', 'web'), ('grant-status',), ('connect',), ('revoke',),
                   ('grant', '--target', 'web', '--grant', self.grant_id),
                   ('grant-status', '--grant', 'invalid'), ('connect', '--grant', self.grant_id, '--transport', 'ssh')]
        with patch.object(commands, 'backend') as backend:
            for arguments in invalid:
                with self.subTest(arguments=arguments), patch('sys.stderr'), self.assertRaises(SystemExit) as error:
                    self.invoke(*arguments)
                self.assertEqual(error.exception.code, 2)
        backend.assert_not_called()

    def test_linux_rejects_device_role_and_ambiguous_targets_never_issue(self):
        self.inventory('vm', 'shared', 'linux')
        with patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands.server_integration, 'issue') as issue, \
             patch.object(commands.device_integration, 'request') as request:
            with patch('sys.stderr'), self.assertRaises(SystemExit):
                self.invoke('grant', '--target', 'shared', '--access-role', 'operator')
            self.inventory('device', 'shared', 'network_device')
            with self.assertRaisesRegex(RuntimeError, 'Ambiguous target'):
                self.invoke('grant', '--target', 'shared')
        issue.assert_not_called()
        request.assert_not_called()

    def test_old_grant_discovery_accepts_only_404_and_persists_found_route(self):
        missing = commands.server_integration.APIRequestError('not found', 404)
        grant = {'grant_id': self.grant_id, 'target_type': 'network_device'}
        with patch.object(commands.server_integration, 'request', side_effect=missing) as linux, \
             patch.object(commands.device_integration, 'request', return_value=grant) as network, \
             patch.object(commands, 'settings', return_value={}):
            self.assertEqual(commands.grant_request(self.grant_id, 'DELETE'), grant)
        linux.assert_called_once_with({}, 'GET', '/v1/grants/' + self.grant_id)
        self.assertEqual(network.call_args_list, [call({}, 'GET', '/v1/grants/' + self.grant_id),
                                                call({}, 'DELETE', '/v1/grants/' + self.grant_id)])
        self.assertEqual(commands.grant_routes()[self.grant_id], 'network_device')

    def test_discovery_never_treats_unavailable_or_unauthorized_as_missing(self):
        for error in (RuntimeError('connection failed'), commands.server_integration.APIRequestError('unavailable', 503),
                      commands.server_integration.APIRequestError('forbidden', 403)):
            with self.subTest(error=error), \
                 patch.object(commands.server_integration, 'request', side_effect=error), \
                 patch.object(commands.device_integration, 'request') as other, \
                 self.assertRaisesRegex(RuntimeError, 'Cannot safely discover'):
                commands.grant_request(self.grant_id, 'DELETE')
            other.assert_not_called()
        self.assertFalse((self.state / 'grant-routes.json').exists())

    def test_discovery_requires_both_services_even_when_first_has_grant(self):
        with patch.object(commands.server_integration, 'request', return_value={'grant_id': self.grant_id}) as linux, \
             patch.object(commands.device_integration, 'request', side_effect=RuntimeError('offline')), \
             self.assertRaisesRegex(RuntimeError, 'Cannot safely discover'):
            commands.grant_request(self.grant_id, 'DELETE')
        self.assertEqual(linux.call_args.args[1], 'GET')
        self.assertFalse((self.state / 'grant-routes.json').exists())

    def test_duplicate_grants_and_registry_collision_do_not_overwrite_route(self):
        with patch.object(commands.server_integration, 'request', return_value={}), \
             patch.object(commands.device_integration, 'request', return_value={}), \
             self.assertRaisesRegex(RuntimeError, 'Ambiguous grant'):
            commands.grant_request(self.grant_id, 'DELETE')
        commands.grant_routes(self.grant_id, 'linux')
        before = (self.state / 'grant-routes.json').read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'Ambiguous grant'):
            commands.grant_routes(self.grant_id, 'network_device')
        self.assertEqual((self.state / 'grant-routes.json').read_bytes(), before)

    def test_retired_appliance_commands_are_rejected(self):
        for command in ('ise-up', 'ise-verify', 'ise-plan'):
            with self.subTest(command=command), patch('sys.stderr'), self.assertRaises(SystemExit) as error:
                self.invoke(command)
            self.assertEqual(error.exception.code, 2)


class ComposeBackendSelection(unittest.TestCase):
    def test_legacy_uses_explicit_file_and_clears_platform_override(self):
        with patch.object(commands, 'backend', return_value='legacy'), \
             patch.dict(os.environ, {'DOCKER_DEFAULT_PLATFORM': 'linux/amd64'}), \
             patch.object(commands.subprocess, 'run') as run:
            commands.run(['docker', 'compose', 'ps'])
        self.assertEqual(run.call_args.args[0], [
            'docker', 'compose', '-f', str(commands.ROOT / 'compose.legacy.yaml'), 'ps'])
        self.assertNotIn('DOCKER_DEFAULT_PLATFORM', run.call_args.kwargs['env'])
        self.assertEqual(run.call_args.kwargs['cwd'], commands.ROOT)

    def test_lima_uses_remote_compose_without_legacy_file(self):
        with patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands, 'settings', return_value={}), \
             patch.object(commands.subprocess, 'run') as run:
            commands.run(['docker', 'compose', 'ps'])
        command = run.call_args.args[0]
        self.assertEqual(command[:4], ['limactl', 'shell', 'latch-arm64', '--'])
        self.assertIn('/home/stack/latch/compose.lima.yaml', command)
        self.assertNotIn(str(commands.ROOT / 'compose.legacy.yaml'), command)


class LabPreparation(unittest.TestCase):
    def test_legacy_sync_packages_sources_for_management_host(self):
        members = []

        def receive_archive(_arguments, *, stdin):
            with tarfile.open(fileobj=stdin, mode='r|') as archive:
                members.extend(member.name for member in archive)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('guest/common.sh', 'config/example.json', 'latch_common/__init__.py'):
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text('fixture')
            with patch.object(commands, 'ROOT', root), \
                 patch.object(commands, 'backend', return_value='legacy'), \
                 patch.object(commands, 'management_host'), \
                 patch.object(commands, 'management_ssh_args', return_value=['ssh']), \
                 patch.object(commands, 'run', side_effect=receive_archive):
                commands.sync()
        for name in ('guest/common.sh', 'config/example.json', 'latch_common/__init__.py'):
            self.assertIn(name, members)

    def test_lima_prepares_gateway_without_legacy_guest_seed(self):
        with tempfile.TemporaryDirectory(prefix='Latch POC ') as directory:
            state = Path(directory)
            with patch.object(commands, 'STATE', state), \
                 patch.object(commands, 'backend', return_value='lima'), \
                 patch.object(commands.warpgate, 'prepare') as prepare_gateway, \
                 patch.object(commands, 'run') as run:
                commands.prepare()
            prepare_gateway.assert_called_once_with(state)
            run.assert_not_called()
            self.assertEqual(state.stat().st_mode & 0o777, 0o700)
            for name in ('host_ed25519', 'user-data', 'meta-data'):
                self.assertFalse((state / name).exists())

    def test_legacy_preserves_existing_ssh_key_and_renders_cloud_init(self):
        with tempfile.TemporaryDirectory(prefix='Latch POC ') as directory:
            state = Path(directory)
            (state / 'host_ed25519').write_text('existing private key')
            (state / 'host_ed25519.pub').write_text('ssh-ed25519 existing-public-key\n')
            with patch.object(commands, 'STATE', state), \
                 patch.object(commands, 'backend', return_value='legacy'), \
                 patch.object(commands.warpgate, 'prepare') as prepare_gateway, \
                 patch.object(commands, 'run') as run:
                commands.prepare()
            run.assert_not_called()
            prepare_gateway.assert_called_once_with(state)
            self.assertEqual((state / 'host_ed25519').read_text(), 'existing private key')
            self.assertIn('ssh-ed25519 existing-public-key', (state / 'user-data').read_text())
            self.assertIn('instance-id: latch-openstack-001', (state / 'meta-data').read_text())


class LabSettings(unittest.TestCase):
    def test_legacy_ports_are_normalized_before_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.env').write_text('LAB_API_PORT=19200\nLAB_WORKER_PORT=19202\n')
            with patch.object(commands, 'ROOT', root), patch.dict(os.environ, {}, clear=True):
                options = commands.settings()
        self.assertEqual(options['LAB_GATEWAY_API_PORT'], '19200')
        self.assertEqual(options['LAB_GATEWAY_SSH_PORT'], '19202')
        self.assertNotIn('LAB_API_PORT', options)
        self.assertNotIn('LAB_WORKER_PORT', options)

    def test_environment_overrides_file_across_alias_spellings(self):
        for file_key, env_key in [('LAB_API_PORT', 'LAB_GATEWAY_API_PORT'),
                                  ('LAB_GATEWAY_API_PORT', 'LAB_API_PORT')]:
            with self.subTest(file_key=file_key), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / '.env').write_text(file_key + '=19200\n')
                with patch.object(commands, 'ROOT', root), \
                     patch.dict(os.environ, {env_key: '29200'}, clear=True):
                    self.assertEqual(commands.settings()['LAB_GATEWAY_API_PORT'], '29200')

    def test_conflicting_aliases_in_either_source_are_rejected(self):
        conflict = {'LAB_API_PORT': '19200', 'LAB_GATEWAY_API_PORT': '29200'}
        for source in ('file', 'environment'):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                if source == 'file':
                    (root / '.env').write_text(''.join(key + '=' + value + '\n' for key, value in conflict.items()))
                with patch.object(commands, 'ROOT', root), \
                     patch.dict(os.environ, conflict if source == 'environment' else {}, clear=True), \
                     self.assertRaisesRegex(ValueError, 'specify different ports'):
                    commands.settings()

    def test_environment_overrides_file_and_shared_port_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.env').write_text('LAB_GATEWAY_API_PORT=19200\nLAB_MEMORY=12288\nLAB_BACKEND=legacy\n')
            with patch.object(commands, 'ROOT', root), \
                 patch.dict(os.environ, {'LAB_GATEWAY_API_PORT': '29200', 'LAB_BACKEND': 'lima'}, clear=True):
                options = commands.settings()
        self.assertEqual(options['LAB_GATEWAY_API_PORT'], '29200')
        self.assertEqual(options['LAB_BACKEND'], 'lima')
        self.assertEqual(options['LAB_MEMORY'], '12288')
        self.assertEqual(options['LAB_GATEWAY_SSH_PORT'], commands.lima.PORTS['LAB_GATEWAY_SSH_PORT'])

    def test_invalid_or_duplicate_ports_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(commands, 'ROOT', Path(directory)):
            for environment in ({'LAB_GATEWAY_API_PORT': 'invalid'}, {'LAB_GATEWAY_API_PORT': '80'},
                                {'LAB_GATEWAY_API_PORT': '9202'}):
                with self.subTest(environment=environment), \
                     patch.dict(os.environ, environment, clear=True), self.assertRaises(ValueError):
                    commands.settings()


class LimaResume(unittest.TestCase):
    def test_provision_also_prepares_network_device_access(self):
        with patch.object(sys, 'argv', ['latch-lab', 'provision']), \
             patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands, 'settings', return_value={}), \
             patch.object(commands, 'sync'), patch.object(commands, 'management_host'), \
             patch.object(commands, 'configure_gateway') as gateway, \
             patch.object(commands.network_integration, 'up') as devices, patch('builtins.print'):
            lab_commands.main()
        gateway.assert_called_once_with()
        devices.assert_called_once_with(commands.ROOT, commands.STATE, {})

    def test_up_restores_installed_services_after_provider_network(self):
        with patch.object(sys, 'argv', ['latch-lab', 'up']), \
             patch.object(commands, 'prepare'), \
             patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands, 'settings', return_value={}), \
             patch.object(commands.lima, 'start'), patch.object(commands, 'sync'), \
             patch.object(commands.server_integration, 'retire_legacy_api'), \
             patch.object(commands.network_integration, 'up') as devices, \
             patch.object(commands, 'run'), patch('builtins.print'), \
             patch.object(commands, 'management_host', return_value=Mock(returncode=0)) as guest:
            lab_commands.main()
        self.assertEqual(guest.call_args_list, [
            call('sudo env LAB_BAO_PORT=8200 python3 /home/stack/latch/guest/management-migrate.py prepare'),
            call('sudo python3 /home/stack/latch/guest/network-names-migrate.py'),
            call('sudo env LAB_BAO_PORT=8200 python3 /home/stack/latch/guest/management-migrate.py verify'),
            call('test -f /opt/latch/install-complete', check=False),
            call('sudo install -m 755 /home/stack/latch/guest/network.sh /usr/local/sbin/latch-network'),
            call('sudo systemctl restart latch-network'),
            call('sudo /bin/bash /home/stack/latch/guest/resume.sh'),
        ])


class LabCommandDispatch(unittest.TestCase):
    def test_network_commands_dispatch_only_the_requested_operation(self):
        for name in ('network-up', 'network-verify', 'network-down'):
            with self.subTest(name=name), \
                 patch.object(commands, 'backend', return_value='lima'), \
                 patch.object(commands, 'settings', return_value={'fixture': 'options'}), \
                 patch.object(commands, 'sync') as sync, \
                 patch.object(commands, 'network_integration') as network:
                lab_commands.main([name])
                getattr(network, name.removeprefix('network-')).assert_called_once_with(
                    commands.ROOT, commands.STATE, {'fixture': 'options'})
                self.assertEqual(network.mock_calls, [
                    getattr(call, name.removeprefix('network-'))(
                        commands.ROOT, commands.STATE, {'fixture': 'options'})])
                self.assertEqual(sync.call_count, int(name == 'network-up'))

    def test_install_status_and_logs_keep_their_lab_dispatch(self):
        expected = {
            'install': 'sudo systemd-run --unit=latch-install --collect /bin/bash /home/stack/latch/guest/install.sh',
            'status': 'sudo /bin/bash /home/stack/latch/guest/status.sh',
            'logs': 'sudo journalctl -u latch-install -n 100 -f',
        }
        for name, remote in expected.items():
            with self.subTest(name=name), patch.object(commands, 'sync') as sync, \
                 patch.object(commands, 'management_host') as host, \
                 patch.object(commands, 'run') as run, patch('builtins.print'):
                lab_commands.main([name])
            host.assert_called_once_with(remote)
            self.assertEqual(sync.call_count, int(name == 'install'))
            self.assertEqual(run.call_args_list, [call(['docker', 'compose', 'ps'])] if name == 'status' else [])

    def test_certificate_is_a_lab_diagnostic(self):
        with patch.object(commands, 'bao_address', return_value='https://bao'), \
             patch.object(commands, 'issue', return_value=(Path('/key'), Path('/certificate'))) as issue, \
             patch.object(commands, 'run') as run, patch('builtins.print'):
            lab_commands.main(['certificate'])
        issue.assert_called_once_with('https://bao', commands.STATE)
        run.assert_called_once_with(['ssh-keygen', '-L', '-f', '/certificate'])

    def test_down_stops_lima_without_deleting_persistent_state(self):
        with patch.object(commands, 'backend', return_value='lima'), \
             patch.object(commands, 'settings', return_value={}), \
             patch.object(commands.device_integration, 'compose', return_value=['compose-down']) as compose, \
             patch.object(commands, 'run') as run, patch('builtins.print'):
            lab_commands.main(['down'])
        compose.assert_called_once_with(['--profile', 'network', '--profile', 'servers', 'down'], {})
        self.assertEqual(run.call_args_list, [call(['compose-down']), call(['limactl', 'stop', commands.lima.NAME])])

    def test_doctor_checks_legacy_host_with_mocked_tools(self):
        import json
        info = {'Architecture': 'aarch64', 'NCPU': 4, 'MemTotal': 12 * 2 ** 30}
        with patch.object(commands, 'backend', return_value='legacy'), \
             patch.object(commands, 'run', return_value=Mock(stdout=json.dumps(info))) as run, \
             patch('builtins.print'):
            lab_commands.main(['doctor'])
        self.assertEqual(run.call_args_list, [
            call(['docker', 'info', '--format', '{{json .}}'], capture_output=True, text=True),
            call(['docker', 'compose', 'config', '--quiet']), call(['ssh', '-V'])])


if __name__ == '__main__':
    unittest.main()

"""OS client routing and secret-safe native RDP preparation."""
import json
from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
import sys
import tempfile
import subprocess
import unittest
import urllib.error
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cli
import lima_backend as lima
import server_integration as servers


class OSClient(unittest.TestCase):
    def test_rdp_readiness_body_survives_remote_http_client(self):
        message = 'RDP is not enabled on the target server'
        def remote(arguments, **options):
            output, errors = io.StringIO(), io.StringIO()
            response = urllib.error.HTTPError('http://api/v1/grants', 409, 'Conflict', {},
                io.BytesIO(json.dumps({'detail': message}).encode()))
            with patch.object(sys, 'stdin', io.StringIO(options['input'])), \
                 patch('urllib.request.urlopen', side_effect=response), redirect_stdout(output), redirect_stderr(errors):
                with self.assertRaises(SystemExit) as exit_:
                    exec(arguments[-1], {})
            self.assertEqual(exit_.exception.code, 1)
            raise subprocess.CalledProcessError(1, arguments, output=output.getvalue(), stderr=errors.getvalue())
        with patch.object(servers.identity_client, 'internal_token', return_value='token'), \
             patch.object(servers, 'compose', side_effect=lambda arguments, options: arguments), \
             patch.object(servers.subprocess, 'run', side_effect=remote):
            with self.assertRaisesRegex(servers.APIRequestError, '^'+message+'$'):
                servers.request({}, 'POST', '/v1/grants', {})

    def test_rdp_readiness_api_errors_reach_actor_without_other_upstream_details(self):
        for detail in ('RDP is not enabled on the target server',
                       'RDP is not configured correctly on the target server', 'private upstream detail'):
            failure = subprocess.CalledProcessError(1, ['docker'],
                output=json.dumps({'rdp_readiness': detail}), stderr='Linux target adapter HTTP 409\n')
            with self.subTest(detail=detail), patch.object(servers.identity_client, 'internal_token', return_value='private-token'), \
                 patch.object(servers, 'compose', return_value=['docker']), \
                 patch.object(servers.subprocess, 'run', side_effect=failure):
                with self.assertRaises(servers.APIRequestError) as error:
                    servers.request({}, 'POST', '/v1/grants', {})
                self.assertEqual(error.exception.status_code, 409)
                expected = detail if detail.startswith('RDP ') else 'Linux target adapter request failed: HTTP 409'
                self.assertEqual(str(error.exception), expected)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='Latch OS ')
        self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name)
        (self.state / 'vm').mkdir()
        self.id = '11111111-1111-1111-1111-111111111111'
        self.windows = {'target_type': 'windows', 'transports': {'ssh': {}, 'rdp': {}}}

    def inventory(self, targets):
        (self.state / 'vm/inventory.json').write_text(json.dumps({'targets': targets}))

    def test_windows_both_transports_preserve_account_and_have_no_linux_defaults(self):
        target = {**self.windows, 'account': 'windows-lab'}
        result = servers.migrate_inventory({'targets': {'win': target}})
        self.assertEqual(result['targets']['win'], target)
        with patch.object(cli, 'STATE', self.state):
            self.inventory({'win': target})
            self.assertEqual(cli.target_adapter('win', 'rdp'), 'windows')
            self.assertEqual(cli.target_adapter('win', 'ssh'), 'windows')

    def test_rdp_issue_does_not_read_ssh_key_or_send_linux_role(self):
        self.inventory({'win': self.windows})
        with patch.object(servers, 'request', return_value={}) as request:
            servers.issue(self.state, {}, 'win', 60, transport='rdp')
        self.assertEqual(request.call_args.args[3], {
            'target_id': 'win', 'transport': 'rdp', 'ttl_seconds': 60})

    def test_linux_defaults_to_standard_and_rejects_device_roles(self):
        self.inventory({'linux': {'target_type': 'linux', 'transport': 'ssh'}})
        (self.state / 'gateway_ed25519.pub').write_text('ssh-ed25519 public')
        with patch.object(servers, 'request', return_value={}) as request:
            servers.issue(self.state, {}, 'linux')
        self.assertEqual(request.call_args.args[3]['access_role'], 'standard')
        with patch.object(servers, 'request') as request, self.assertRaises(ValueError):
            servers.issue(self.state, {}, 'linux', access_role='operator')
        request.assert_not_called()

    def test_connect_routes_rdp_and_rejects_ssh_options_before_fetching_secrets(self):
        grant = {'grant_id': self.id, 'target_type': 'windows', 'transport': 'rdp', 'state': 'active'}
        with patch.object(cli, 'STATE', self.state), patch.object(cli, 'backend', return_value='lima'), \
             patch.object(cli, 'grant_request', return_value=grant), \
             patch.object(cli.server_integration, 'request', return_value={'username': 'a:b', 'password': 'secret'}) as request, \
             patch.object(cli.rdp, 'connect') as connect:
            cli.connect(grant_id=self.id)
            connect.assert_called_once()
            self.assertTrue(request.call_args.args[2].endswith('/credentials'))
            request.reset_mock()
            with self.assertRaisesRegex(RuntimeError, 'SSH'):
                cli.connect(grant_id=self.id, remote_command='whoami')
            request.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, 'SSH'):
                cli.connect(grant_id=self.id, interactive=False)

    def test_windows_grant_route_survives_new_cli_process(self):
        with patch.object(cli, 'STATE', self.state), patch.object(cli, 'settings', return_value={}), \
             patch.object(servers, 'request', return_value={'target_type': 'windows'}) as request:
            cli.grant_routes(self.id, 'windows')
            self.assertEqual(cli.grant_request(self.id), {'target_type': 'windows'})
        request.assert_called_once_with({}, 'GET', '/v1/grants/' + self.id)

    def test_rdp_forward_port_validation_and_collisions(self):
        for options in ({'LAB_GATEWAY_RDP_PORT': '0'}, {'LAB_GATEWAY_RDP_PORT': 'invalid'},
                        {'LAB_GATEWAY_RDP_PORT': '9202'}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                lima.configuration(options, 'Apple M4', '15.3')
        config = lima.configuration({'LAB_GATEWAY_RDP_PORT': '19203'}, 'Apple M4', '15.3')
        self.assertIn({'guestPort': 19203, 'hostPort': 19203, 'hostIP': '127.0.0.1'}, config['portForwards'])

    def test_windows_fixed_password_inventory_is_rejected_before_deployment(self):
        inventory = {'targets': {'win': {**self.windows,
            'credential_file': '/run/server-api/windows/lab.password'}}}
        with self.assertRaisesRegex(RuntimeError, 'CA-only SSH'):
            servers.migrate_inventory(inventory)


class RDPPreparation(unittest.TestCase):
    def setUp(self):
        self.rdp = __import__('rdp')
        temporary = tempfile.TemporaryDirectory(prefix='Latch RDP ')
        self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name)
        self.grant = {'grant_id': '11111111-1111-1111-1111-111111111111',
                      'target_type': 'windows', 'transport': 'rdp', 'state': 'active',
                      'gateway_host': '127.0.0.1', 'gateway_port': 9203,
                      'gateway_username': 'grant:target'}
        self.credentials = {'username': 'grant:target', 'password': 'NOT-IN-ARGV-or-RDP'}

    def test_preparation_keeps_password_only_in_private_file_and_launches_no_secret(self):
        with patch.object(self.rdp, 'client_command', return_value=['client', 'connection']) as client, \
             patch.object(self.rdp.subprocess, 'run') as run, patch('builtins.print') as print_:
            result = self.rdp.connect(self.state, self.grant, self.credentials)
        self.assertEqual(result['credentials'].stat().st_mode & 0o777, 0o600)
        self.assertEqual(result['credentials'].parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(json.loads(result['credentials'].read_text()), self.credentials)
        self.assertNotIn(self.credentials['password'], result['connection'].read_text())
        self.assertIn('authentication level:i:2', result['connection'].read_text())
        self.assertIn('enablecredsspsupport:i:0', result['connection'].read_text())
        self.assertNotIn(self.credentials['password'], str(run.call_args))
        self.assertNotIn(self.credentials['password'], str(print_.call_args_list))

    def test_freerdp_uses_gateway_tls_and_default_certificate_verification(self):
        with patch.object(self.rdp.platform, 'system', return_value='Linux'), \
             patch.object(self.rdp.shutil, 'which', side_effect=lambda name: '/bin/xfreerdp' if name == 'xfreerdp' else None):
            command = self.rdp.client_command(Path('connection.rdp'), 'localhost', 9203, 'grant:target')
        self.assertEqual(command, ['/bin/xfreerdp', '/v:localhost:9203', '/u:grant:target', '/sec:tls', '/from-stdin:force'])

    def test_freerdp_receives_password_only_through_stdin(self):
        command = ['/bin/xfreerdp', '/sec:tls', '/from-stdin:force']
        with patch.object(self.rdp, 'client_command', return_value=command), \
             patch.object(self.rdp.subprocess, 'run') as run, patch('builtins.print') as print_:
            self.rdp.connect(self.state, self.grant, self.credentials)
        run.assert_called_once_with(command, check=True, input=self.credentials['password'] + '\n', text=True)
        self.assertNotIn(self.credentials['password'], str(command))
        self.assertNotIn(self.credentials['password'], str(print_.call_args_list))

    def test_missing_client_prepares_files_and_keeps_grant_valid(self):
        with patch.object(self.rdp, 'client_command', return_value=None), patch('builtins.print') as print_:
            result = self.rdp.connect(self.state, self.grant, self.credentials)
        self.assertFalse(result['launched'])
        self.assertTrue(result['connection'].exists())
        self.assertIn('No supported native RDP client', str(print_.call_args_list))

    def test_inactive_or_injected_connection_data_writes_nothing(self):
        for changes in ({'state': 'revoked'}, {'gateway_host': 'host\npassword:s:secret'},
                        {'gateway_username': 'a\nredirectclipboard:i:1'}, {'gateway_port': 0}):
            with self.subTest(changes=changes), self.assertRaises((ValueError, RuntimeError)):
                self.rdp.connect(self.state, {**self.grant, **changes}, self.credentials)
        self.assertEqual(list(self.state.iterdir()), [])

    def test_credential_username_must_match_admission(self):
        with self.assertRaises(ValueError):
            self.rdp.connect(self.state, self.grant, {**self.credentials, 'username': 'other'})
        self.assertEqual(list(self.state.iterdir()), [])


if __name__ == '__main__':
    unittest.main()

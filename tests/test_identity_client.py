"""tok is mandatory and credentials only cross the private request stdin."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import identity_client
import device_integration
import server_integration


class InternalToken(unittest.TestCase):
    def test_invocation_uses_internal_endpoint_without_clipboard_or_prompt(self):
        with patch.object(identity_client.subprocess, 'run', return_value=Mock(stdout='opaque-token\n')) as run:
            self.assertEqual(identity_client.internal_token(), 'opaque-token')
        self.assertEqual(run.call_args.args[0],
                         ['tok', '--internal', '--no-clipboard', '--no-prompt', 'racker'])
        self.assertEqual(run.call_args.kwargs['stdin'], subprocess.DEVNULL)
        self.assertTrue(run.call_args.kwargs['capture_output'])
        self.assertEqual(run.call_args.kwargs['timeout'], 60)

    def test_errors_never_echo_tok_output(self):
        for error in (FileNotFoundError(),
                      subprocess.CalledProcessError(1, ['tok'], output='secret-token', stderr='secret-password'),
                      subprocess.TimeoutExpired(['tok'], 60, output='secret-token'), OSError()):
            with self.subTest(error=type(error).__name__), \
                 patch.object(identity_client.subprocess, 'run', side_effect=error), \
                 self.assertRaises(RuntimeError) as raised:
                identity_client.internal_token()
            self.assertNotIn('secret', str(raised.exception))

    def test_malformed_output_rejected_without_echo(self):
        for output in ('', 'contains space', 'line1\nline2', 'x\rInjected: secret', 'x' * 8193, 'ümlaut'):
            with self.subTest(output_length=len(output)), \
                 patch.object(identity_client.subprocess, 'run', return_value=Mock(stdout=output)), \
                 self.assertRaisesRegex(RuntimeError, 'invalid token'):
                identity_client.internal_token()

    def test_legacy_permissions_migrate_without_mutating_source(self):
        permissions = {'lab-operator': {'router': ['readonly']}, 'custom-user': {}}
        migrated = identity_client.migrate_permissions(permissions)
        self.assertEqual(migrated, {'role:Racker': {'router': ['readonly']}, 'custom-user': {}})
        self.assertIn('lab-operator', permissions)
        self.assertEqual(identity_client.migrate_permissions(migrated), migrated)

    def test_ambiguous_permissions_fail_closed(self):
        with self.assertRaisesRegex(RuntimeError, 'review permissions'):
            identity_client.migrate_permissions({'lab-operator': {}, 'role:Racker': {}})


class ClientTransport(unittest.TestCase):
    def test_device_token_uses_stdin_and_retrieval_does_not_expose_errors(self):
        with patch.object(identity_client, 'internal_token', return_value='private-tok-token'), \
             patch.object(device_integration.subprocess, 'run', return_value=Mock(stdout='{"state":"active"}')) as run:
            self.assertEqual(device_integration.request({}, 'POST', '/v1/grants', {}), {'state': 'active'})
        self.assertNotIn('private-tok-token', str(run.call_args.args))
        self.assertIn("headers['X-Auth-Token']", run.call_args.args[0][-1])
        self.assertEqual(json.loads(run.call_args.kwargs['input'])['token'], 'private-tok-token')

    def test_public_liveness_does_not_require_tok(self):
        for client in (device_integration, server_integration):
            with self.subTest(client=client.__name__), \
                 patch.object(identity_client, 'internal_token') as token, \
                 patch.object(client.subprocess, 'run', return_value=Mock(stdout='{"status":"alive"}')):
                self.assertEqual(client.request({}, 'GET', '/health/live'), {'status': 'alive'})
                token.assert_not_called()

    def test_device_http_error_is_sanitized(self):
        error = subprocess.CalledProcessError(1, ['secret-command'], stderr='private detail\nNetwork device target adapter HTTP 401\n')
        with patch.object(identity_client, 'internal_token', return_value='private-tok-token'), \
             patch.object(device_integration.subprocess, 'run', side_effect=error), \
             self.assertRaisesRegex(RuntimeError, '^Network device target adapter request failed: HTTP 401$'):
            device_integration.request({}, 'GET', '/v1/grants/id')


if __name__ == '__main__':
    unittest.main()

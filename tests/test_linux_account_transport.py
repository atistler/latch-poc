"""Account helper traffic uses private gateway admission and pinned SSH."""
from pathlib import Path
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


class ManagementTransport(unittest.TestCase):
    def test_management_identity_is_private_pinned_and_cleaned_after_failure(self):
        from latch_api.linux_accounts import GatewayAccountManager
        key = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        gateway = Mock()
        runner = Mock(return_value=SimpleNamespace(returncode=0, stdout='{"ok":true}'))
        target = SimpleNamespace(server_id='11111111-1111-1111-1111-111111111111',
                                 host='100.64.10.120', port=22001, host_public_key=key, username='')
        lease = {'grant_id': '22222222-2222-2222-2222-222222222222', 'actor_id': 'alice',
                 'username': 'alice', 'access_role': 'standard', 'expires': 2000,
                 'gateway_name': 'latch-server-'+'2'*32}
        with tempfile.TemporaryDirectory() as temporary:
            manager = GatewayAccountManager(gateway, temporary,
                       {'host': 'warpgate', 'port': 2222, 'host_public_key': key}, runner=runner)
            manager.ensure(target, lease)
            args = runner.call_args.args[0]
            self.assertIn('StrictHostKeyChecking=yes', args)
            self.assertIn('BatchMode=yes', args)
            self.assertEqual(json.loads(runner.call_args.kwargs['input']), dict(lease, operation='ensure'))
            self.assertEqual(Path(temporary, 'management_ed25519').stat().st_mode & 0o777, 0o600)
            self.assertEqual(gateway.provision_management.call_args.args[1].username, 'latch')
            name = gateway.provision_management.call_args.args[0]
            self.assertTrue(name.startswith('latch-bootstrap-'))
            gateway.cleanup.assert_called_with(name)
            runner.side_effect = RuntimeError('credential-sensitive stderr')
            with self.assertRaisesRegex(Exception, '^Linux account operation failed$'):
                manager.release(target, lease)
            gateway.cleanup.assert_called_with(name)


if __name__ == '__main__':
    unittest.main()

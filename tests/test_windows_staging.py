"""No fixed Windows target password; helper payload travels only over pinned SSH."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from uuid import NAMESPACE_URL, uuid5

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from latch_api.device_access import AccessError
from latch_api.windows_access import WindowsTarget
from latch_api.windows_accounts import WindowsAccountManager


class WindowsManagementTransport(unittest.TestCase):
    def test_ssh_lease_uses_explicit_password_free_helper_operation(self):
        key = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        target = WindowsTarget('latch_access', {'ssh': {'host': 'win.test', 'port': 22, 'host_public_key': key}})
        runner=Mock(return_value=SimpleNamespace(returncode=0, stdout='{"ok":true}'))
        lease={'transport':'ssh','grant_id':'22222222-2222-2222-2222-222222222222',
               'actor_id':'immutable-alice','username':'alice','expires_at':2000}
        with tempfile.TemporaryDirectory() as directory:
            manager=WindowsAccountManager(Mock(), directory,
                {'host':'gateway','port':2222,'host_public_key':key}, runner=runner)
            for operation in ('ensure','release'):
                getattr(manager,operation)(target,lease)
                self.assertEqual(json.loads(runner.call_args.kwargs['input']),
                                 {**{k:v for k,v in lease.items() if k!='transport'}, 'operation':operation+'_ssh'})

    def test_password_only_on_stdin_and_management_admission_is_cleaned(self):
        key = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        target = WindowsTarget('latch_access', {'ssh': {'host': 'win.test', 'port': 22, 'host_public_key': key}})
        gateway, runner = Mock(), Mock(return_value=SimpleNamespace(returncode=0, stdout='{"ok":true}'))
        lease = {'grant_id': '22222222-2222-2222-2222-222222222222',
                 'username': 'lat_' + '2'*16, 'expires_at': 2000, 'password': 'Private-Temporary-Password!9'}
        with tempfile.TemporaryDirectory() as directory:
            manager = WindowsAccountManager(gateway, directory,
                {'host': 'gateway', 'port': 2222, 'host_public_key': key}, runner=runner)
            manager.ensure(target, lease)
            args, options = runner.call_args.args[0], runner.call_args.kwargs
            self.assertNotIn(lease['password'], ' '.join(args))
            self.assertEqual(json.loads(options['input']), dict(lease, operation='ensure'))
            self.assertIn('StrictHostKeyChecking=yes', args)
            self.assertIn('-T', args)
            self.assertEqual(gateway.provision_management.call_args.args[1].username, 'latch')
            name = gateway.provision_management.call_args.args[0]
            self.assertEqual(name, 'latch-bootstrap-'+uuid5(NAMESPACE_URL,'latch:windows:win.test:22').hex)
            self.assertFalse(hasattr(gateway.provision_management.call_args.args[1], 'server_id'))
            gateway.cleanup.assert_called_with(name)
            self.assertNotIn(lease['password'], ''.join(p.read_text() for p in Path(directory).iterdir()))
            runner.side_effect = RuntimeError('sensitive stderr')
            with self.assertRaisesRegex(AccessError, '^Windows account operation failed$'):
                manager.release(target, {k: v for k, v in lease.items() if k != 'password'})
            gateway.cleanup.assert_called_with(name)

    def test_old_target_password_reference_is_rejected(self):
        with self.assertRaises(TypeError):
            WindowsTarget(username='latch_access', credential_file='/old/password', transports={})

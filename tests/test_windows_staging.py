"""No fixed Windows target password; helper payload travels only over pinned SSH."""
import json
from dataclasses import replace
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
from latch_api.windows_accounts import WindowsAccountManager, WindowsRdpUnavailable


class WindowsManagementTransport(unittest.TestCase):
    def test_readiness_rejections_are_allowlisted_and_management_is_always_cleaned(self):
        key = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        target = WindowsTarget('latch_access', {
            'ssh': {'host': 'win.test', 'port': 22, 'host_public_key': key},
            'rdp': {'host': 'desktop.test', 'port': 3389, 'verify_tls': True, 'nla': True}})
        for code, message in [('rdp_disabled', 'RDP is not enabled on the target server'),
                              ('rdp_misconfigured', 'RDP is not configured correctly on the target server')]:
            with self.subTest(code=code), tempfile.TemporaryDirectory() as directory:
                gateway = Mock()
                runner = Mock(return_value=SimpleNamespace(returncode=0, stdout=json.dumps({'ok': False, 'error': code})))
                manager = WindowsAccountManager(gateway, directory,
                    {'host': 'gateway', 'port': 2222, 'host_public_key': key}, runner=runner)
                with self.assertRaisesRegex(WindowsRdpUnavailable, '^'+message+'$') as error:
                    manager.check_rdp(target)
                self.assertEqual(error.exception.status_code, 409)
                self.assertEqual(json.loads(runner.call_args.kwargs['input']),
                                 {'operation': 'check_rdp', 'name': 'desktop.test', 'port': 0})
                self.assertEqual(gateway.cleanup.call_count, 2)
                for output in ({'ok': False, 'error': 'private diagnostic'},
                               {'ok': False, 'error': code, 'private': 'secret'}):
                    runner.return_value.stdout = json.dumps(output)
                    with self.assertRaisesRegex(AccessError, '^Windows account operation failed$'):
                        manager.check_rdp(target)
                runner.return_value = SimpleNamespace(returncode=1, stdout=json.dumps({'ok': False, 'error': code}))
                with self.assertRaisesRegex(AccessError, '^Windows account operation failed$'):
                    manager.check_rdp(target)

    def test_readiness_checks_managed_internal_port_without_assuming_direct_forwarding(self):
        key = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        target = WindowsTarget('latch_access', {
            'ssh': {'host': '100.64.10.121', 'port': 22002, 'host_public_key': key},
            'rdp': {'host': '100.64.10.121', 'port': 23389, 'verify_tls': True, 'nla': True}})
        managed = replace(target, network={
            'server_id': '11111111-1111-1111-1111-111111111111',
            'project_id': '22222222-2222-2222-2222-222222222222',
            'port_id': '33333333-3333-3333-3333-333333333333',
            'floating_ip_id': '44444444-4444-4444-4444-444444444444',
            'security_group_id': '55555555-5555-5555-5555-555555555555',
            'internal_ip': '192.168.20.16'})
        runner = Mock(return_value=SimpleNamespace(returncode=0, stdout='{"ok":true}'))
        with tempfile.TemporaryDirectory() as directory:
            manager = WindowsAccountManager(Mock(), directory,
                {'host': 'gateway', 'port': 2222, 'host_public_key': key}, runner=runner)
            for candidate, port in ((target, 0), (managed, 3389)):
                with self.subTest(port=port):
                    manager.check_rdp(candidate)
                    self.assertEqual(json.loads(runner.call_args.kwargs['input']),
                        {'operation': 'check_rdp', 'name': '100.64.10.121', 'port': port})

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

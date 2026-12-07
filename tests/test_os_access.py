"""One OS API dispatches real durable Linux/Windows grants with private secrets."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from latch_api.device_access import AccessError
from latch_api.grant_app import create_grant_app
from latch_api.identity import Actor
from latch_api.os_access import OSTargetAccess
from latch_api.server_access import OpenStackLinuxTarget, ServerTargetAccess
from latch_api.windows_access import WindowsTarget, WindowsTargetAccess


class OSAccess(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.key = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        secret = self.root / 'upstream'
        secret.write_text('Upstream-Private-Password!7')
        secret.chmod(0o600)
        self.linux_target = OpenStackLinuxTarget(
            '11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222',
            '33333333-3333-3333-3333-333333333333', '44444444-4444-4444-4444-444444444444',
            '100.64.10.120', 22001, self.key, '192.168.20.15', '55555555-5555-5555-5555-555555555555')
        self.windows_target = WindowsTarget('latch_access', {
            'ssh': {'host': 'win.example.test', 'port': 22, 'host_public_key': self.key},
            'rdp': {'host': 'win.example.test', 'port': 3389, 'verify_tls': True, 'nla': True}})
        self.permissions = {'role:Racker': {'linux': ['standard', 'admin'], 'windows': ['ssh', 'rdp']}}
        self.connection = {'host': 'gateway.example.test', 'port': 2222, 'host_public_key': self.key}
        self.now = 1000
        self.network, self.linux_gateway, self.accounts, self.windows_gateway = Mock(), Mock(), Mock(), Mock()
        self.router = self.coordinator()
        self.client = TestClient(create_grant_app(self.router, 'os', authenticator=lambda token: Actor(token, token)))

    def coordinator(self):
        linux = ServerTargetAccess(self.root / 'linux.sqlite', {'linux': self.linux_target}, self.permissions,
            self.network, self.linux_gateway, self.connection, clock=lambda: self.now, accounts=self.accounts)
        windows = WindowsTargetAccess(self.root / 'windows.sqlite', {'windows': self.windows_target},
            self.permissions, self.windows_gateway,
            {'ssh': self.connection, 'rdp': {'host': 'gateway.example.test', 'port': 3389}}, clock=lambda: self.now, accounts=self.accounts)
        return OSTargetAccess(linux, windows)

    def issue(self, target, key=None, actor='alice'):
        body = {'target_id': target, 'transport': 'rdp' if target == 'windows' else 'ssh'}
        if target == 'linux':
            body.update(public_key=self.key, access_role='standard')
        headers = {'X-Auth-Token': actor}
        if key is not None:
            headers['Idempotency-Key'] = key
        return self.client.post('/v1/grants', json=body, headers=headers)

    def test_shared_http_model_dispatches_and_credentials_are_owner_only_uncacheable(self):
        linux = self.issue('linux').json()
        windows = self.issue('windows').json()
        self.assertEqual((linux['target_type'], windows['target_type']), ('linux', 'windows'))
        path = '/v1/grants/' + windows['grant_id']
        credentials = self.client.get(path + '/credentials', headers={'X-Auth-Token': 'alice'})
        self.assertEqual(credentials.status_code, 200)
        self.assertEqual(credentials.headers['Cache-Control'], 'no-store')
        self.assertEqual(credentials.json()['gateway_username'], windows['gateway_username'])
        self.assertNotIn(credentials.json()['password'], str(windows))
        for suffix in ('', '/credentials'):
            self.assertEqual(self.client.get(path + suffix, headers={'X-Auth-Token': 'bob'}).status_code, 404)
        self.assertEqual(self.client.delete(path, headers={'X-Auth-Token': 'bob'}).status_code, 404)
        self.assertEqual(self.client.get(path + '/credentials').status_code, 401)
        self.assertEqual(self.client.get('/v1/grants/' + linux['grant_id'] + '/credentials',
                                        headers={'X-Auth-Token': 'alice'}).status_code, 422)
        self.assertEqual(self.client.delete(path, headers={'X-Auth-Token': 'alice'}).json()['state'], 'revoked')
        self.assertEqual(self.client.get(path + '/credentials', headers={'X-Auth-Token': 'alice'}).status_code, 409)

    def test_cross_platform_retry_key_conflicts_in_both_orders_and_survives_restart(self):
        for first, second in (('linux', 'windows'), ('windows', 'linux')):
            with self.subTest(first=first):
                key = first + '-retry'
                grant = self.issue(first, key)
                self.assertEqual(grant.status_code, 201)
                self.assertEqual(self.issue(first, key).json()['grant_id'], grant.json()['grant_id'])
                self.assertEqual(self.issue(second, key).status_code, 409)
                restarted = self.coordinator()
                with self.assertRaises(AccessError) as conflict:
                    restarted.issue(Actor('alice', 'alice'), second,
                                    self.key if second == 'linux' else None,
                                    idempotency_key=key,
                                    access_role='standard' if second == 'linux' else None,
                                    transport='ssh' if second == 'linux' else 'rdp')
                self.assertEqual(conflict.exception.status_code, 409)
                self.assertEqual(self.issue(second, key, actor='bob').status_code, 201)

    def test_concurrent_cross_platform_retry_creates_only_one_grant(self):
        gate = threading.Barrier(2)
        def issue(target):
            gate.wait(timeout=5)
            try:
                return self.router.issue(Actor('alice', 'alice'), target,
                    self.key if target == 'linux' else None, idempotency_key='race',
                    access_role='standard' if target == 'linux' else None,
                    transport='ssh' if target == 'linux' else 'rdp')['state']
            except AccessError as error:
                return error.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(issue, ('linux', 'windows')))
        self.assertCountEqual(results, ['active', 409])
        self.assertEqual(self.linux_gateway.provision.call_count + self.windows_gateway.provision.call_count, 1)

    def test_platform_transport_and_role_constraints_precede_provisioning(self):
        for body in ({'target_id': 'linux', 'transport': 'rdp'},
                     {'target_id': 'windows', 'transport': 'ssh', 'public_key': self.key, 'access_role': 'standard'},
                     {'target_id': 'windows', 'transport': 'rdp', 'public_key': self.key},
                     {'target_id': 'windows', 'transport': 'ssh'}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post('/v1/grants', json=body,
                    headers={'X-Auth-Token': 'alice'}).status_code, 422)
        self.linux_gateway.provision.assert_not_called()
        self.windows_gateway.provision.assert_not_called()

    def test_lookup_falls_back_only_on_absence_and_sweep_attempts_both(self):
        for operation in ('get', 'revoke'):
            with patch.object(self.router.linux, operation, side_effect=AccessError('Unavailable', 503)), \
                 patch.object(self.router.windows, operation) as windows:
                with self.assertRaises(AccessError) as failure:
                    getattr(self.router, operation)('alice', 'unused')
                self.assertEqual(failure.exception.status_code, 503)
                windows.assert_not_called()
        with patch.object(self.router.linux, 'sweep', side_effect=AccessError('Unavailable', 503)), \
             patch.object(self.router.windows, 'sweep', return_value=2) as windows:
            with self.assertRaises(AccessError):
                self.router.sweep()
            windows.assert_called_once()

    def test_ambiguous_target_inventory_is_rejected(self):
        self.router.windows.inventory['linux'] = self.windows_target
        with self.assertRaises(ValueError):
            OSTargetAccess(self.router.linux, self.router.windows)


if __name__ == '__main__':
    unittest.main()

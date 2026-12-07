"""Authenticated Linux target grant HTTP boundary and expiry worker."""
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

AVAILABLE = all(importlib.util.find_spec(name) for name in ('fastapi', 'httpx', 'cryptography'))
if AVAILABLE:
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    from latch_api.device_access import AccessError
    from latch_api.server_app import create_app


@unittest.skipUnless(AVAILABLE, 'Install latch_api/requirements.txt')
class ServerHTTP(unittest.TestCase):
    token = 'test-token-' + 'x' * 40

    def test_configured_app_reads_original_and_account_inventories_without_rewriting(self):
        from latch_api.server_app import configured_app
        resource_id = '11111111-1111-1111-1111-111111111111'
        for collection in ('vms', 'servers', 'accounts'):
            with self.subTest(collection=collection), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                target_id = 'web' if collection == 'accounts' else resource_id
                target = {'host_public_key': 'preserved-pin'}
                if collection == 'accounts':
                    target.update(server_id=resource_id, account_type='linux_local',
                                  connection_protocol='ssh', username='ubuntu')
                else:
                    target['login'] = 'ubuntu'
                original = json.dumps({collection: {target_id: target},
                                       'permissions': {'lab-operator': [target_id]},
                                       'gateway': {'host_public_key': 'gateway-pin'}})
                (directory / 'inventory.json').write_text(original)
                (directory / 'openstack.json').write_text('{}')
                with patch('latch_api.server_app.OpenStackLinuxTarget') as model, \
                        patch('latch_api.server_app.ServerTargetAccess') as access, \
                        patch('latch_api.server_app.ServerGateway'), \
                        patch('latch_api.openstack.OpenStackNetwork'), \
                        patch('latch_common.warpgate.Api'), \
                        patch('latch_api.windows_access.WindowsTargetAccess'), \
                        patch('latch_api.os_access.OSTargetAccess'), \
                        patch('latch_api.server_app.create_app'):
                    configured_app(directory)
                model.assert_called_once_with(server_id=resource_id, username='ubuntu',
                                              target_type='linux', transport='ssh', account_mode='legacy',
                                              host_public_key='preserved-pin')
                self.assertEqual(access.call_args.args[2], {'role:Racker': [target_id]})
                self.assertEqual(access.call_args.args[5], {'host_public_key': 'gateway-pin'})
                self.assertEqual((directory / 'inventory.json').read_text(), original)

    def test_configured_app_rejects_conflicts_before_creating_adapters(self):
        from latch_api.server_app import configured_app
        for configuration in (
                {'permissions': {'lab-operator': [], 'role:Racker': []}},
                {'targets': {'web': {'server_id': 'one'}}, 'accounts': {'web': {'server_id': 'two'}}},
                {'accounts': {'web': {'account_type': 'network_device'}}},
                {'accounts': {'web': {'transport': 'ssh', 'connection_protocol': 'rdp'}}}):
            with self.subTest(configuration=configuration), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                (directory / 'inventory.json').write_text(json.dumps(configuration))
                with patch('latch_api.openstack.OpenStackNetwork') as network, \
                        patch('latch_common.warpgate.Api') as gateway:
                    with self.assertRaises(ValueError):
                        configured_app(directory)
                network.assert_not_called()
                gateway.assert_not_called()

    def setUp(self):
        self.access = Mock()
        self.instance = '11111111-1111-1111-1111-111111111111'
        self.grant_id = '22222222-2222-2222-2222-222222222222'
        self.grant = {'grant_id': self.grant_id, 'target_id': self.instance, 'target_type': 'linux', 'transport': 'ssh', 'state': 'active',
                      'expires_at': '2030-01-01T00:00:00Z', 'gateway_host': '127.0.0.1',
                      'gateway_port': 9202, 'gateway_host_public_key': 'ssh-ed25519 example',
                      'gateway_ssh_username': 'latch-server-example:latch-server-example'}
        self.access.issue.return_value = self.grant
        self.access.get.return_value = self.grant
        self.access.revoke.return_value = dict(self.grant, state='revoked')
        self.headers = {'X-Auth-Token': self.token}
        self.authenticator = Mock(return_value='identity-user-id')
        self.payload = {'transport': 'ssh', 'target_id': self.instance, 'public_key': 'ssh-ed25519 ' + 'A' * 40}

    def client(self, **kwargs):
        return TestClient(create_app(self.access, authenticator=self.authenticator, **kwargs))

    def test_all_grant_operations_require_identity_before_coordinator(self):
        with self.client() as client:
            for method, path, data in [('POST', '/v1/grants', self.payload),
                                       ('GET', '/v1/grants/' + self.grant_id, None),
                                       ('DELETE', '/v1/grants/' + self.grant_id, None)]:
                self.assertEqual(client.request(method, path, json=data).status_code, 401)
            self.assertEqual(client.get('/health/live').status_code, 200)
        self.access.issue.assert_not_called()
        self.access.get.assert_not_called()
        self.access.revoke.assert_not_called()

    def test_identity_is_server_controlled_and_retry_key_forwarded(self):
        with self.client() as client:
            result = client.post('/v1/grants', headers=dict(self.headers, **{'Idempotency-Key': 'retry-1'}),
                                 json=self.payload)
            self.assertEqual(result.status_code, 201)
            self.assertEqual(result.json(), self.grant)
            self.authenticator.assert_called_once_with(self.token)
            self.access.issue.assert_called_once_with('identity-user-id', self.instance,
                                                     self.payload['public_key'], 300, 'retry-1',
                                                     access_role=None, transport='ssh')
            for field, value in [('caller', 'admin'), ('actor_id', 'admin'), ('host', 'attacker'), ('role', 'admin')]:
                result = client.post('/v1/grants', headers=self.headers,
                                     json=dict(self.payload, **{field: value}))
                self.assertEqual(result.status_code, 422)

    def test_target_selection_accepts_inventory_names_and_rejects_legacy_contract(self):
        self.access.issue.return_value = dict(self.grant, target_id='ubuntu.operations')
        with self.client() as client:
            response = client.post('/v1/grants', headers=self.headers,
                                   json=dict(self.payload, target_id='ubuntu.operations'))
            self.assertEqual(response.status_code, 201)
            self.assertEqual(self.access.issue.call_args.args[1], 'ubuntu.operations')
            self.assertEqual(client.post('/v1/server-grants', headers=self.headers,
                                         json=self.payload).status_code, 404)
            self.assertEqual(client.post('/v1/accounts/linux_local/grants', headers=self.headers,
                                         json=self.payload).status_code, 404)
            for field in ('server_id', 'account_id'):
                legacy = dict(self.payload)
                legacy[field] = legacy.pop('target_id')
                self.assertEqual(client.post('/v1/grants', headers=self.headers,
                                             json=legacy).status_code, 422)

    def test_transport_is_required_and_unknown_request_fields_are_rejected(self):
        with self.client() as client:
            for update in ({'transport': 'rdp'}, {'transport': 'https'}, {'transport': None},
                           {'access_role': 'superuser'}, {'target_type': 'linux'},
                           {'account_type': 'linux_local'}, {'connection_protocol': 'ssh'}):
                self.assertEqual(client.post('/v1/grants', headers=self.headers,
                                             json=dict(self.payload, **update)).status_code, 422)
            missing = {key: value for key, value in self.payload.items() if key != 'transport'}
            self.assertEqual(client.post('/v1/grants', headers=self.headers, json=missing).status_code, 422)
        self.access.issue.assert_not_called()

    def test_bearer_does_not_replace_identity_header(self):
        with self.client() as client:
            result = client.post('/v1/grants', json=self.payload,
                                 headers={'Authorization': 'Bearer ' + self.token})
        self.assertEqual(result.status_code, 401)
        self.authenticator.assert_not_called()
        self.access.issue.assert_not_called()

    def test_identity_rejection_precedes_coordinator_and_never_echoes_token(self):
        for status in (401, 403, 503):
            with self.subTest(status=status):
                self.authenticator.side_effect = HTTPException(status, 'Identity rejected')
                with self.client() as client:
                    result = client.post('/v1/grants', json=self.payload, headers=self.headers)
                self.assertEqual(result.status_code, status)
                self.assertNotIn(self.token, result.text)
        self.access.issue.assert_not_called()

    def test_ownership_and_dependency_errors_are_preserved(self):
        self.access.get.side_effect = AccessError('Grant not found', 404)
        self.access.issue.side_effect = AccessError('Server access provisioning failed; cleanup scheduled')
        with self.client() as client:
            self.assertEqual(client.get('/v1/grants/' + self.grant_id,
                                        headers=self.headers).status_code, 404)
            response = client.post('/v1/grants', json=self.payload, headers=self.headers)
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json(), {'detail': 'Server access provisioning failed; cleanup scheduled'})

    def test_validated_identifiers_ttl_and_no_arbitrary_endpoints(self):
        with self.client() as client:
            for update in ({'target_id': '../bad'}, {'ttl_seconds': 301},
                           {'ttl_seconds': True}, {'ttl_seconds': '30'}, {'host': '127.0.0.1'}):
                self.assertEqual(client.post('/v1/grants', json=dict(self.payload, **update),
                                             headers=self.headers).status_code, 422)
            self.assertEqual(client.get('/v1/grants/not-a-uuid', headers=self.headers).status_code, 422)
        self.access.issue.assert_not_called()

    def test_revoke_returns_pending_honestly(self):
        self.access.revoke.return_value = dict(self.grant, state='cleanup_pending')
        with self.client() as client:
            response = client.delete('/v1/grants/' + self.grant_id, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['state'], 'cleanup_pending')

    def test_documentation_has_identity_security_without_runtime_credentials(self):
        with self.client() as client:
            self.assertEqual(client.get('/docs').status_code, 200)
            self.assertIn('<redoc', client.get('/docs').text)
            self.assertEqual(client.get('/openapi.yaml').status_code, 200)
            schema = client.get('/openapi.json').json()
        for path, method in [('/v1/grants', 'post'), ('/v1/grants/{grant_id}', 'get'),
                             ('/v1/grants/{grant_id}', 'delete')]:
            self.assertEqual(schema['paths'][path][method]['security'], [{'RackspaceIdentity': []}])
        self.assertNotIn(self.token, str(schema))
        self.access.issue.assert_not_called()

    def test_expiry_worker_retries_after_sanitized_failure(self):
        self.access.sweep.side_effect = [0, RuntimeError('upstream-private-secret'), 1, 0, 0, 0]
        with self.assertLogs('uvicorn.error', level='ERROR') as logs:
            with self.client(sweep_interval=0.02):
                deadline = time.monotonic() + 1
                while self.access.sweep.call_count < 3 and time.monotonic() < deadline:
                    time.sleep(0.01)
        self.assertGreaterEqual(self.access.sweep.call_count, 3)
        self.assertNotIn('upstream-private-secret', ''.join(logs.output))


if __name__ == '__main__':
    unittest.main()

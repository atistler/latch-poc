"""Authenticated HTTP boundary and durable expiry worker integration."""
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
    from latch_api.device_app import create_app
    from latch_api.device_access import AccessError


@unittest.skipUnless(AVAILABLE, 'Install latch_api/requirements.txt')
class DeviceHTTP(unittest.TestCase):
    token = 'test-token-' + 'x' * 40

    def test_configured_app_reads_original_and_account_inventories_without_rewriting(self):
        from latch_api.device_app import configured_app
        for collection in ('devices', 'accounts'):
            with self.subTest(collection=collection), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                target = {'host_public_key': 'preserved-pin', 'host': 'router', 'port': 22}
                if collection == 'accounts':
                    target.update(account_type='network_device', connection_protocol='ssh',
                                  access_roles=['readonly'])
                else:
                    target['roles'] = ['readonly']
                original = json.dumps({collection: {'router': target},
                                       'permissions': {'lab-operator': {'router': ['readonly']}}})
                (directory / 'inventory.json').write_text(original)
                with patch('latch_api.device_app.NetworkDeviceTarget') as model, \
                        patch('latch_api.device_app.DeviceTargetAccess') as access, \
                        patch('latch_api.device_app.OpenBaoLDAP'), \
                        patch('latch_api.device_app.WarpgateGateway'), \
                        patch('latch_api.device_app.TargetAccess'), \
                        patch('latch_common.warpgate.Api'), \
                        patch('latch_api.device_app.create_app'):
                    configured_app(directory)
                model.assert_called_once_with(host='router', port=22, host_public_key='preserved-pin',
                                              access_roles=['readonly'], target_type='network_device',
                                              transport='ssh')
                self.assertEqual(access.call_args.args[2], {'role:Racker': {'router': ['readonly']}})
                self.assertEqual((directory / 'inventory.json').read_text(), original)

    def test_configured_app_rejects_conflicts_before_creating_adapters(self):
        from latch_api.device_app import configured_app
        for configuration in (
                {'permissions': {'lab-operator': {}, 'role:Racker': {}}},
                {'devices': {'router': {'host_public_key': 'old'}},
                 'targets': {'router': {'host_public_key': 'new'}}},
                {'accounts': {'router': {'roles': ['admin'], 'access_roles': ['readonly']}}},
                {'accounts': {'router': {'target_type': 'network_device', 'account_type': 'linux_local'}}}):
            with self.subTest(configuration=configuration), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                (directory / 'inventory.json').write_text(json.dumps(configuration))
                with patch('latch_api.device_app.OpenBaoLDAP') as bao, \
                        patch('latch_common.warpgate.Api') as gateway:
                    with self.assertRaises(ValueError):
                        configured_app(directory)
                bao.assert_not_called()
                gateway.assert_not_called()

    def setUp(self):
        self.access = Mock()
        self.grant_id = '22222222-2222-2222-2222-222222222222'
        self.grant = {'grant_id': self.grant_id, 'target_id': 'freertr',
                      'target_type': 'network_device', 'transport': 'ssh', 'access_role': 'readonly',
                      'state': 'active', 'expires_at': '2030-01-01T00:00:00Z',
                      'gateway_ssh_username': 'latch-device-example:latch-device-example'}
        self.access.issue.return_value = self.grant
        self.headers = {'X-Auth-Token': self.token}
        self.authenticator = Mock(return_value='identity-user-id')
        self.payload = {'transport': 'ssh', 'target_id': 'freertr', 'access_role': 'readonly', 'public_key': 'ssh-ed25519 ' + 'A' * 40}

    def client(self, **kwargs):
        return TestClient(create_app(self.access, authenticator=self.authenticator, **kwargs))

    def test_all_operations_require_authentication_before_coordinator(self):
        with self.client() as client:
            for method, path, data in [('POST', '/v1/grants', self.payload),
                                       ('GET', '/v1/grants/' + self.grant_id, None),
                                       ('DELETE', '/v1/grants/' + self.grant_id, None)]:
                response = client.request(method, path, json=data)
                self.assertEqual(response.status_code, 401)
            self.assertEqual(client.get('/health/live').status_code, 200)
        self.access.issue.assert_not_called()
        self.access.get.assert_not_called()
        self.access.revoke.assert_not_called()

    def test_identity_comes_from_token_and_body_cannot_override_it(self):
        with self.client() as client:
            response = client.post('/v1/grants', headers=self.headers, json=self.payload)
            self.assertEqual(response.status_code, 201)
            self.assertEqual(self.access.issue.call_args.args[0], 'identity-user-id')
            self.authenticator.assert_called_once_with(self.token)
            for field in ('principal', 'actor_id'):
                response = client.post('/v1/grants', headers=self.headers,
                                       json=dict(self.payload, **{field: 'admin'}))
                self.assertEqual(response.status_code, 422)

    def test_legacy_routes_and_request_fields_are_rejected(self):
        with self.client() as client:
            self.assertEqual(client.post('/v1/device-grants', headers=self.headers,
                                         json=self.payload).status_code, 404)
            self.assertEqual(client.post('/v1/accounts/network_device/grants', headers=self.headers,
                                         json=self.payload).status_code, 404)
            for old, new in [('device_id', 'target_id'), ('account_id', 'target_id'), ('role', 'access_role')]:
                legacy = dict(self.payload)
                legacy[old] = legacy.pop(new)
                self.assertEqual(client.post('/v1/grants',
                                             headers=self.headers, json=legacy).status_code, 422)
        self.access.issue.assert_not_called()

    def test_transport_and_network_access_role_are_required_and_retry_header_rejected(self):
        with self.client() as client:
            for update in ({'transport': 'rdp'}, {'transport': None}, {'access_role': None},
                           {'target_type': 'network_device'}, {'account_type': 'network_device'},
                           {'connection_protocol': 'ssh'}):
                self.assertEqual(client.post('/v1/grants', headers=self.headers,
                                             json=dict(self.payload, **update)).status_code, 422)
            for field in ('transport', 'access_role'):
                missing = {key: value for key, value in self.payload.items() if key != field}
                self.assertEqual(client.post('/v1/grants', headers=self.headers, json=missing).status_code, 422)
            self.assertEqual(client.post('/v1/grants', json=self.payload,
                headers=dict(self.headers, **{'Idempotency-Key': 'retry'})).status_code, 422)
            self.assertEqual(client.get('/v1/grants/not-a-uuid', headers=self.headers).status_code, 422)
        self.access.issue.assert_not_called()

    def test_response_is_the_common_target_contract_without_null_fields(self):
        with self.client() as client:
            response = client.post('/v1/grants', headers=self.headers, json=self.payload)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), self.grant)
        self.assertNotIn('gateway_host', response.json())
        self.assertFalse(any(key.startswith('account_') for key in response.json()))

    def test_bearer_does_not_replace_identity_header(self):
        with self.client() as client:
            result = client.post('/v1/grants', json=self.payload,
                                 headers={'Authorization': 'Bearer ' + self.token})
        self.assertEqual(result.status_code, 401)
        self.authenticator.assert_not_called()
        self.access.issue.assert_not_called()

    def test_identity_rejection_precedes_coordinator(self):
        for status in (401, 403, 503):
            with self.subTest(status=status):
                self.authenticator.side_effect = HTTPException(status, 'Identity rejected')
                with self.client() as client:
                    result = client.post('/v1/grants', json=self.payload, headers=self.headers)
                self.assertEqual(result.status_code, status)
                self.assertNotIn(self.token, result.text)
        self.access.issue.assert_not_called()

    def test_admin_role_is_validated_and_authorization_denial_preserved(self):
        payload = dict(self.payload, access_role='admin')
        with self.client() as client:
            response = client.post('/v1/grants', headers=self.headers, json=payload)
            self.assertEqual(response.status_code, 201)
            self.assertEqual(self.access.issue.call_args.args[:3], ('identity-user-id', 'freertr', 'admin'))
            self.access.issue.side_effect = AccessError('Role not permitted', 403)
            response = client.post('/v1/grants', headers=self.headers, json=payload)
            self.assertEqual(response.status_code, 403)
            response = client.post('/v1/grants', headers=self.headers,
                                   json=dict(payload, access_role='superadmin'))
            self.assertEqual(response.status_code, 422)

    def test_coordinator_ownership_denial_is_preserved(self):
        self.access.get.side_effect = AccessError('Grant not found', 404)
        with self.client() as client:
            response = client.get('/v1/grants/' + self.grant_id, headers=self.headers)
        self.assertEqual(response.status_code, 404)
        self.access.get.assert_called_once_with('identity-user-id', self.grant_id)

    def test_worker_reconciles_on_startup_and_retries_after_failure(self):
        self.access.sweep.side_effect = [0, RuntimeError('private-upstream-secret'), 1, 0, 0, 0]
        with self.assertLogs('uvicorn.error', level='ERROR') as logs:
            with self.client(sweep_interval=0.02):
                deadline = time.monotonic() + 1
                while self.access.sweep.call_count < 3 and time.monotonic() < deadline:
                    time.sleep(0.01)
        self.assertGreaterEqual(self.access.sweep.call_count, 3)
        self.assertNotIn('private-upstream-secret', ''.join(logs.output))


if __name__ == '__main__':
    unittest.main()

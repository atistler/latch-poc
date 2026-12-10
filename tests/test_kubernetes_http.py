import unittest
from unittest.mock import Mock

from fastapi.testclient import TestClient

from latch_api.grant_app import create_grant_app
from latch_api.identity import Actor
from latch_api.target_access import KubernetesTargetAdapter, LinuxTargetAdapter, TargetAccess
from tests import test_kubernetes_access as fixtures
from tests.test_target_access import Coordinator


class KubernetesHTTPTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.KubernetesAccessTests('test_owner_only_credentials_audit_mapping_and_restart')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.linux = Coordinator('linux')
        self.registry = TargetAccess([LinuxTargetAdapter(self.linux), KubernetesTargetAdapter(self.fixture.access)])
        self.client = TestClient(create_grant_app(self.registry, 'os', authenticator=lambda token: Actor(token, token)))
        self.headers = {'X-Auth-Token': 'alice', 'Idempotency-Key': 'retry'}
        self.payload = {'target_id': 'kube', 'transport': 'kubernetes', 'access_role': 'readonly'}

    def test_shared_contract_credentials_ownership_revocation_and_no_cluster_token(self):
        response = self.client.post('/v1/grants', json=self.payload, headers=self.headers)
        self.assertEqual(response.status_code, 201, response.text)
        grant = response.json()
        self.assertEqual(grant['target_type'], 'kubernetes')
        self.assertEqual(grant['namespace'], 'customer')
        self.assertNotIn('token', grant)
        self.assertEqual(self.client.post('/v1/grants', json=self.payload, headers=self.headers).json(), grant)
        path = '/v1/grants/' + grant['grant_id']
        credentials = self.client.get(path + '/credentials', headers=self.headers)
        self.assertEqual(credentials.status_code, 200, credentials.text)
        self.assertEqual(credentials.headers['Cache-Control'], 'no-store')
        self.assertIn('gateway-secret-', credentials.json()['token'])
        self.assertNotIn('cluster-secret', credentials.text)
        for method, suffix in (('get', ''), ('get', '/credentials'), ('delete', '')):
            self.assertEqual(getattr(self.client, method)(path + suffix,
                headers={'X-Auth-Token': 'bob'}).status_code, 404)
        self.assertEqual(self.client.get(path + '/credentials').status_code, 401)
        self.assertEqual(self.client.delete(path, headers=self.headers).json()['state'], 'revoked')
        self.assertEqual(self.client.get(path + '/credentials', headers=self.headers).status_code, 409)

    def test_rejects_untrusted_parameters_and_cross_adapter_retry_key(self):
        for changes in ({'public_key': 'ssh-ed25519 ' + 'A' * 40}, {'namespace': 'other'},
                        {'cluster_url': 'https://evil'}, {'access_role': 'standard'}, {'transport': 'rdp'}):
            result = self.client.post('/v1/grants', json={**self.payload, **changes}, headers=self.headers)
            self.assertEqual(result.status_code, 422, result.text)
        self.client.post('/v1/grants', json=self.payload, headers=self.headers)
        self.assertEqual(self.client.post('/v1/grants', json={'target_id': 'linux', 'transport': 'ssh',
            'access_role': 'standard', 'public_key': 'ssh-ed25519 ' + 'A' * 40}, headers=self.headers).status_code, 409)

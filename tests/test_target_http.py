"""The production device registry uses the same request contract as OS adapters."""
import unittest
from fastapi.testclient import TestClient

from latch_api.grant_app import create_grant_app
from latch_api.identity import Actor
from latch_api.target_access import NetworkDeviceTargetAdapter, TargetAccess
from tests.test_target_access import Coordinator
from tests import test_device_access as device_fixtures


class TargetHTTP(unittest.TestCase):
    def test_device_registry_preserves_identity_role_key_and_ttl(self):
        class Device(Coordinator):
            def issue(self, *args, **kwargs):
                return dict(super().issue(*args, **kwargs), expires_at='2099-01-01T00:00:00Z')
        device = Device('network_device')
        registry = TargetAccess([NetworkDeviceTargetAdapter(device)])
        actor = Actor('identity-id', 'Alice')
        with TestClient(create_grant_app(registry, 'network_device', authenticator=lambda token: actor)) as client:
            payload = {'target_id': 'network_device', 'transport': 'ssh', 'access_role': 'operator',
                       'public_key': 'ssh-ed25519 ' + 'A' * 40, 'ttl_seconds': 60}
            result = client.post('/v1/grants', json=payload, headers={'X-Auth-Token': 'test'})
            self.assertEqual(result.status_code, 201, result.text)
            self.assertEqual(device.calls, [(('identity-id', 'network_device', 'operator', payload['public_key'], 60), {})])
            result = client.post('/v1/grants', json=payload,
                                 headers={'X-Auth-Token': 'test', 'Idempotency-Key': 'retry'})
            self.assertEqual(result.status_code, 422)
            self.assertEqual(len(device.calls), 1)


class DeviceAdapterHTTP(unittest.TestCase):
    """Legacy coordinators and inventory registries expose the same HTTP policy."""
    def client(self, registered, actor):
        fixture = device_fixtures.DeviceGrants('test_target_metadata_and_independent_target_id')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        access = fixture.service
        if registered:
            access = TargetAccess([NetworkDeviceTargetAdapter(access)])
        client = TestClient(create_grant_app(access, 'network_device', authenticator=lambda token: actor))
        return client, fixture

    def test_device_grants_keep_owner_role_ttl_and_revocation(self):
        for registered in (False, True):
            for actor in ('alice', Actor('alice', 'Alice Smith')):
                with self.subTest(registered=registered, actor=actor):
                    client, fixture = self.client(registered, actor)
                    payload = {'target_id': 'freertr', 'transport': 'ssh', 'access_role': 'readonly',
                               'public_key': fixture.public, 'ttl_seconds': 60}
                    response = client.post('/v1/grants', json=payload, headers={'X-Auth-Token': 'test'})
                    self.assertEqual(response.status_code, 201, response.text)
                    grant = response.json()
                    self.assertEqual(grant['access_role'], 'readonly')
                    self.assertEqual(grant['expires_at'], '1970-01-01T00:17:40Z')
                    self.assertEqual(fixture.service.get('alice', grant['grant_id'])['state'], 'active')
                    self.assertEqual(len(fixture.gateway.grants), 1)
                    path = '/v1/grants/' + grant['grant_id']
                    self.assertEqual(client.get(path, headers={'X-Auth-Token': 'test'}).status_code, 200)
                    self.assertEqual(client.delete(path, headers={'X-Auth-Token': 'test'}).json()['state'], 'revoked')
                    self.assertFalse(fixture.gateway.grants)

    def test_invalid_device_requests_do_not_provision_credentials(self):
        for registered in (False, True):
            client, fixture = self.client(registered, Actor('alice', 'Alice Smith'))
            base = {'target_id': 'freertr', 'transport': 'ssh', 'access_role': 'readonly',
                    'public_key': fixture.public}
            for changes in ({'access_role': None}, {'access_role': 'standard'},
                            {'transport': 'rdp', 'public_key': None, 'access_role': None},
                            {'transport': 'kubernetes', 'public_key': None}):
                with self.subTest(registered=registered, changes=changes):
                    response = client.post('/v1/grants', json={**base, **changes}, headers={'X-Auth-Token': 'test'})
                    self.assertEqual(response.status_code, 422, response.text)
            for key in ('retry', ''):
                response = client.post('/v1/grants', json=base,
                    headers={'X-Auth-Token': 'test', 'Idempotency-Key': key})
                self.assertEqual(response.status_code, 422, response.text)
            denied = client.post('/v1/grants', json={**base, 'access_role': 'operator'},
                                 headers={'X-Auth-Token': 'test'})
            self.assertEqual(denied.status_code, 403)
            self.assertFalse(fixture.bao.leases)
            self.assertFalse(fixture.gateway.grants)


if __name__ == '__main__':
    unittest.main()

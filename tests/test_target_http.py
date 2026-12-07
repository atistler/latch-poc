"""The production device registry uses the same request contract as OS adapters."""
import unittest
from fastapi.testclient import TestClient

from latch_api.grant_app import create_grant_app
from latch_api.identity import Actor
from latch_api.target_access import NetworkDeviceTargetAdapter, TargetAccess
from tests.test_target_access import Coordinator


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


if __name__ == '__main__':
    unittest.main()

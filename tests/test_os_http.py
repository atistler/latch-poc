"""OS grants require transport-specific credentials and trusted actor names."""
import unittest
from unittest.mock import Mock
from fastapi.testclient import TestClient
from latch_api.identity import Actor
from latch_api.server_app import create_app
from latch_api.windows_accounts import WindowsRdpUnavailable

class OSHTTP(unittest.TestCase):
    def setUp(self):
        self.access=Mock()
        self.actor=Actor('immutable','Alice Smith')
        self.client=TestClient(create_app(self.access,authenticator=lambda token:self.actor))
        self.headers={'X-Auth-Token':'opaque'}
        self.identifier='11111111-1111-1111-1111-111111111111'
        self.base={'grant_id':self.identifier,'target_id':'web','target_type':'linux','transport':'ssh',
                   'state':'active','expires_at':'2030-01-01T00:00:00Z','gateway_ssh_username':'user:target'}
        self.access.issue.return_value=self.base

    def test_linux_role_and_identity_are_forwarded(self):
        response=self.client.post('/v1/grants',headers=self.headers,json={
            'target_id':'web','transport':'ssh','public_key':'ssh-ed25519 '+'A'*40,'access_role':'standard'})
        self.assertEqual(response.status_code,201)
        self.assertEqual(self.access.issue.call_args.args[0],self.actor)
        self.assertEqual(self.access.issue.call_args.kwargs,{'access_role':'standard','transport':'ssh'})

    def test_rdp_has_no_ssh_key_requirement_and_credentials_are_separate(self):
        self.access.issue.return_value=dict(self.base,target_type='windows',transport='rdp',gateway_username='g:t')
        response=self.client.post('/v1/grants',headers=self.headers,json={'target_id':'win','transport':'rdp'})
        self.assertEqual(response.status_code,201)
        self.assertNotIn('password',response.json())
        self.access.credentials.return_value={'gateway_username':'g:t','password':'random-client-secret'}
        credentials=self.client.get('/v1/grants/'+self.identifier+'/credentials',headers=self.headers)
        self.assertEqual(credentials.status_code,200)
        self.assertEqual(credentials.json()['password'],'random-client-secret')
        self.assertEqual(credentials.headers['cache-control'],'no-store')
        self.access.credentials.assert_called_once_with('immutable',self.identifier)
        self.assertEqual(self.client.get('/v1/grants/'+self.identifier+'/credentials').status_code,401)

    def test_rdp_readiness_failure_has_actor_readable_conflict_response(self):
        message = 'RDP is not enabled on the target server'
        self.access.issue.side_effect = WindowsRdpUnavailable(message, 409)
        response = self.client.post('/v1/grants', headers=self.headers,
                                    json={'target_id': 'win', 'transport': 'rdp'})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {'detail': message})

    def test_wrong_transport_inputs_never_reach_coordinator(self):
        for payload, field in (({'transport':'ssh'}, 'public_key'),
                               ({'transport':'ssh','public_key':None}, 'public_key'),
                               ({'transport':'rdp','public_key':'ssh-ed25519 '+'A'*40}, 'public_key'),
                               ({'transport':'rdp','access_role':'admin'}, 'access_role'),
                               ({'transport':'kubernetes','public_key':'ssh-ed25519 '+'A'*40}, 'public_key')):
            with self.subTest(payload=payload):
                response=self.client.post('/v1/grants',headers=self.headers,json=dict(target_id='win',**payload))
                self.assertEqual(response.status_code,422)
                self.assertIsInstance(response.json()['detail'], list)
                self.assertIn(['body', payload['transport'], field],
                              [error['loc'] for error in response.json()['detail']])
        self.access.issue.assert_not_called()

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cli
import kubernetes_client
import server_integration


class KubernetesCLITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.id = str(uuid.uuid4())
        name = 'latch-kubernetes-' + uuid.UUID(self.id).hex
        self.grant = {'grant_id': self.id, 'target_id': 'kube', 'target_type': 'kubernetes',
            'transport': 'kubernetes', 'state': 'active', 'expires_at': '2030-01-01T00:00:00Z',
            'gateway_username': name, 'namespace': 'customer'}
        self.credentials = {key: self.grant[key] for key in
            ('grant_id', 'transport', 'expires_at', 'gateway_username', 'namespace')}
        self.credentials.update(token='gateway-private', server='https://gateway:8443/' + name,
                                certificate_authority_data='')

    def test_private_kubeconfig_contains_gateway_credential_and_pinned_endpoint(self):
        path = kubernetes_client.write_kubeconfig(self.state, self.grant, self.credentials)
        config = json.loads(path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(config['clusters'][0]['cluster']['server'], self.credentials['server'])
        self.assertEqual(config['users'][0]['user'], {'token': 'gateway-private'})
        self.assertEqual(config['contexts'][0]['context']['namespace'], 'customer')
        self.assertNotIn('insecure-skip-tls-verify', str(config))
        kubernetes_client.remove_credentials(self.state, self.id)
        self.assertFalse(path.exists())

    def test_rejects_mismatched_owner_response_and_untrusted_connection_options(self):
        for changes in ({'grant_id': str(uuid.uuid4())}, {'namespace': 'other'},
                        {'server': 'http://gateway/target'}, {'token': 'a\nb'},
                        {'certificate_authority_data': 'not-a-ca'}):
            with self.assertRaises(RuntimeError):
                kubernetes_client.write_kubeconfig(self.state, self.grant, {**self.credentials, **changes})

    def test_kubeconfig_command_outputs_path_and_never_token(self):
        with patch.object(cli, 'STATE', self.state), patch.object(cli, 'backend', return_value='lima'), \
             patch.object(cli, 'grant_request', return_value=self.grant), \
             patch.object(cli.server_integration, 'request', return_value=self.credentials), \
             patch('sys.stdout', new_callable=io.StringIO) as output:
            cli.main(['kubeconfig', '--grant', self.id])
        self.assertNotIn('gateway-private', output.getvalue())
        self.assertTrue(Path(output.getvalue().strip()).exists())

    def test_issue_kubernetes_needs_no_ssh_key_and_migration_preserves_definition(self):
        definition = {'target_type': 'kubernetes', 'transport': 'kubernetes', 'namespace': 'customer'}
        inventory = {'targets': {'kube': definition}, 'permissions': {'role:Racker': {'kube': ['readonly']}}}
        path = self.state / 'vm/inventory.json'
        path.parent.mkdir()
        path.write_text(json.dumps(inventory))
        with patch.object(server_integration, 'request', return_value=self.grant) as request:
            server_integration.issue(self.state, {}, 'kube', 100, transport='kubernetes', access_role='readonly')
        payload = request.call_args.args[3]
        self.assertEqual(payload, {'target_id': 'kube', 'transport': 'kubernetes', 'access_role': 'readonly', 'ttl_seconds': 100})
        self.assertEqual(server_integration.migrate_inventory(inventory), inventory)
        with patch.object(cli, 'STATE', self.state):
            self.assertEqual(cli.target_adapter('kube', 'kubernetes'), 'kubernetes')
            cli.grant_routes(self.id, 'kubernetes')
            self.assertEqual(cli.grant_routes()[self.id], 'kubernetes')

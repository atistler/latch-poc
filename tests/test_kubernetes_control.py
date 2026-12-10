import unittest
from unittest.mock import Mock

from latch_api.access import AccessError
from latch_api.kubernetes_control import KubernetesCluster, KubernetesGateway
from tests import test_kubernetes_access as fixtures


class ClusterControlTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.KubernetesAccessTests('test_owner_only_credentials_audit_mapping_and_restart')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.target = fixture.target
        self.cluster = KubernetesCluster(fixtures.Provider())
        self.name = 'latch-kubernetes-' + 'a' * 32

    def test_proxy_only_impersonates_exact_grant_user_and_binding_is_namespaced(self):
        self.cluster._request = Mock(return_value={})
        self.cluster.ensure(self.target, self.name, 'readonly')
        objects = [call.args[3] for call in self.cluster._request.call_args_list]
        self.assertEqual(objects[0]['rules'], [{'apiGroups': [''], 'resources': ['users'],
            'verbs': ['impersonate'], 'resourceNames': [self.name]}])
        self.assertEqual(objects[1]['subjects'], [{'kind': 'ServiceAccount', 'name': 'proxy', 'namespace': 'latch'}])
        self.assertEqual(objects[2]['metadata']['namespace'], 'customer')
        self.assertEqual(objects[2]['roleRef']['name'], 'reader')
        self.assertEqual(objects[2]['subjects'][0]['name'], self.name)

    def test_cleanup_does_not_delete_foreign_resource(self):
        self.cluster._request = Mock(return_value={'metadata': {'name': self.name, 'uid': 'foreign'}})
        with self.assertRaises(AccessError):
            self.cluster.cleanup(self.target, self.name)
        self.assertFalse(any(c.args[1] == 'DELETE' for c in self.cluster._request.call_args_list))


class GatewayControlTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.KubernetesAccessTests('test_owner_only_credentials_audit_mapping_and_restart')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.target, self.credential = fixture.target, fixture.provider.value
        self.api = Mock()
        self.api.request.side_effect = self.request
        self.api.user_token.return_value = 'gateway-only-token'
        self.gateway = KubernetesGateway(self.api)
        self.name = 'latch-kubernetes-' + 'a' * 32

    def request(self, method, path, data=None):
        if path == '/parameters':
            return {'recordings_enable': True}
        if method == 'GET':
            return []
        return {'id': path.strip('/') + '-id'}

    def test_token_and_role_expiry_are_bound_to_grant_and_proxy_token_stays_upstream(self):
        token = self.gateway.provision(self.name, self.target, self.credential, '2030-01-01T00:00:00Z')
        self.assertEqual(token, 'gateway-only-token')
        calls = self.api.request.call_args_list
        target = next(c.args[2] for c in calls if c.args[:2] == ('POST', '/targets'))
        self.assertEqual(target['options']['auth'], {'kind': 'Token', 'token': 'cluster-secret'})
        self.assertEqual(target['options']['impersonation'], 'WarpgateUsername')
        self.assertTrue(target['options']['tls']['verify'])
        self.assertEqual(self.api.user_token.call_args.args[2], '2030-01-01T00:00:00Z')
        self.assertEqual(calls[-1].args[2], {'expires_at': '2030-01-01T00:00:00Z'})

    def test_recording_disabled_blocks_side_effects(self):
        self.api.request.side_effect = lambda *args: {'recordings_enable': False}
        with self.assertRaises(AccessError):
            self.gateway.provision(self.name, self.target, self.credential, '2030-01-01T00:00:00Z')
        self.assertEqual(self.api.request.call_count, 1)

    def test_cleanup_drains_more_than_one_page_of_active_sessions(self):
        active = [str(index) for index in range(151)]

        def request(method, path, data=None):
            if method == 'GET' and path.startswith('/sessions?'):
                return {'items': [{'id': identifier} for identifier in active[:100]]}
            if method == 'POST' and path.endswith('/close'):
                active.remove(path.split('/')[2])
            return []

        self.api.request.side_effect = request
        self.gateway.cleanup(self.name)
        self.assertEqual(active, [])

    def test_cleanup_reports_sessions_that_do_not_close(self):
        self.api.request.side_effect = lambda method, path, *args: (
            {'items': [{'id': 'stuck'}]} if path.startswith('/sessions?') else [])
        with self.assertRaises(AccessError):
            self.gateway.cleanup(self.name)

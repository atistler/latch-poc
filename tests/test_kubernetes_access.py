from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from latch_api.access import AccessError
from latch_api.identity import Actor
from latch_api.kubernetes_credentials import ClusterCredential
from latch_api.kubernetes_access import KubernetesTarget, KubernetesTargetAccess


class Provider:
    value = ClusterCredential('cluster-secret', 2000)
    fail = False

    def credential(self, cluster, purpose):
        if self.fail:
            raise AccessError('Unavailable')
        return self.value


class Driver:
    def __init__(self):
        self.calls, self.fail = [], None

    def ensure(self, target, name, role):
        self.calls.append(('ensure', name, role))
        if self.fail == 'ensure':
            raise RuntimeError('upstream-secret')

    def cleanup(self, target, name):
        self.calls.append(('cleanup', name))
        if self.fail == 'cleanup':
            raise RuntimeError('upstream-secret')


class Gateway(Driver):
    def provision(self, name, target, credential, expires):
        self.calls.append(('provision', name, credential.token))
        if self.fail == 'provision':
            raise RuntimeError('upstream-secret')
        return 'gateway-secret-' + name

    def refresh(self, name, target, credential):
        self.calls.append(('refresh', name, credential.token))
        if self.fail == 'refresh':
            raise RuntimeError('upstream-secret')

    def cleanup(self, name):
        super().cleanup(None, name)


class KubernetesAccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'grants.sqlite'
        self.now = 1000
        self.provider, self.cluster, self.gateway = Provider(), Driver(), Gateway()
        self.target = KubernetesTarget(cluster_id='test', cluster_url='https://cluster:6443',
            namespace='customer', proxy_namespace='latch', proxy_service_account='proxy',
            certificate_authority_data='', access_roles={'readonly': {'kind': 'Role', 'name': 'reader'},
                                                        'operator': {'kind': 'Role', 'name': 'writer'}})
        self.actor = Actor('identity-id', 'Alice')
        self.access = self.create()

    def create(self, inventory=None):
        return KubernetesTargetAccess(self.path, {'kube': self.target} if inventory is None else inventory,
            {'role:Racker': {'kube': ['readonly', 'operator']}}, self.provider, self.cluster, self.gateway,
            {'server': 'https://gateway:8443', 'certificate_authority_data': ''}, clock=lambda: self.now)

    def issue(self, **kwargs):
        return self.access.issue(self.actor, 'kube', access_role='readonly', **kwargs)

    def test_owner_only_credentials_audit_mapping_and_restart(self):
        grant = self.issue(idempotency_key='retry')
        self.assertNotIn('secret', str(grant))
        credentials = self.access.credentials('identity-id', grant['grant_id'])
        self.assertEqual(credentials['namespace'], 'customer')
        self.assertTrue(credentials['token'].startswith('gateway-secret-'))
        with self.assertRaises(AccessError) as error:
            self.access.credentials('another-actor', grant['grant_id'])
        self.assertEqual(error.exception.status_code, 404)
        self.access = self.create()
        self.assertEqual(self.issue(idempotency_key='retry'), grant)
        self.assertEqual(self.access.credentials('identity-id', grant['grant_id']), credentials)
        with self.access._db() as db:
            row = db.execute('SELECT * FROM kubernetes_grants').fetchone()
            self.assertEqual(row['actor_id'], 'identity-id')
            self.assertEqual(row['gateway_name'], grant['gateway_username'])
            self.assertNotIn('secret', str(dict(row)))

    def test_overlapping_grants_revoke_independently_and_expire(self):
        one, two = self.issue(), self.issue(ttl_seconds=20)
        self.assertNotEqual(one['gateway_username'], two['gateway_username'])
        self.assertEqual(self.access.revoke('identity-id', one['grant_id'])['state'], 'revoked')
        self.assertEqual(self.access.get('identity-id', two['grant_id'])['state'], 'active')
        self.now += 21
        self.access.sweep()
        self.assertEqual(self.access.get('identity-id', two['grant_id'])['state'], 'revoked')
        with self.assertRaises(AccessError):
            self.access.credentials('identity-id', two['grant_id'])

    def test_role_and_request_policy_precedes_side_effects(self):
        for kwargs in ({'access_role': 'admin'}, {'public_key': 'unexpected'},
                       {'transport': 'ssh'}, {'ttl_seconds': 301}):
            with self.assertRaises(AccessError):
                self.access.issue(self.actor, 'kube', **dict({'access_role': 'readonly'}, **kwargs))
        self.assertEqual(self.cluster.calls, [])
        self.assertEqual(self.gateway.calls, [])
        grant = self.issue(idempotency_key='retry')
        with self.assertRaises(AccessError) as error:
            self.issue(ttl_seconds=10, idempotency_key='retry')
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.access.get('identity-id', grant['grant_id'])['state'], 'active')

    def test_partial_failure_cleanup_retries_with_snapshot_after_inventory_removal(self):
        self.gateway.fail = 'provision'
        self.cluster.fail = 'cleanup'
        with self.assertRaises(AccessError) as error:
            self.issue()
        self.assertNotIn('secret', str(error.exception))
        with self.access._db() as db:
            row = db.execute('SELECT * FROM kubernetes_grants').fetchone()
        self.assertEqual(row['state'], 'cleanup_pending')
        self.cluster.fail = self.gateway.fail = None
        self.access = self.create({})
        self.access.sweep()
        self.assertEqual(self.access.get('identity-id', row['id'])['state'], 'revoked')

    def test_refresh_changes_gateway_only_and_failure_closes_at_known_expiry(self):
        self.provider.value = ClusterCredential('first', 1050)
        grant = self.issue()
        initial_rbac_calls = list(self.cluster.calls)
        self.provider.value = ClusterCredential('second', 1100)
        self.access.sweep()
        self.assertEqual(self.cluster.calls, initial_rbac_calls)
        self.assertIn(('refresh', grant['gateway_username'], 'second'), self.gateway.calls)
        self.provider.fail = True
        self.now = 1099
        self.access.sweep()
        self.assertEqual(self.access.get('identity-id', grant['grant_id'])['state'], 'active')
        self.now = 1100
        self.access.sweep()
        self.assertEqual(self.access.get('identity-id', grant['grant_id'])['state'], 'revoked')

    def test_failed_refresh_does_not_extend_old_credential_deadline(self):
        self.provider.value = ClusterCredential('first', 1010)
        grant = self.issue()
        self.provider.value = ClusterCredential('second', 2000)
        self.gateway.fail = 'refresh'
        self.now = 1011
        self.access.sweep()
        self.assertEqual(self.access.get('identity-id', grant['grant_id'])['state'], 'revoked')

    def test_revoke_still_attempts_cluster_cleanup_when_gateway_unavailable(self):
        grant = self.issue()
        self.gateway.fail = 'cleanup'
        self.assertEqual(self.access.revoke('identity-id', grant['grant_id'])['state'], 'cleanup_pending')
        self.assertIn(('cleanup', grant['gateway_username']), self.cluster.calls)
        with self.assertRaises(AccessError):
            self.access.credentials('identity-id', grant['grant_id'])

    def test_inventory_rejects_untrusted_transport_or_role_names(self):
        for fields in ({'cluster_url': 'http://cluster'}, {'namespace': '../other'},
                       {'access_roles': {'readonly': {'kind': 'User', 'name': 'admin'}}}):
            with self.assertRaises(ValueError):
                replace(self.target, **fields)

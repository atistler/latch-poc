"""Temporary Linux accounts are trusted identity leases, never caller logins."""
from dataclasses import replace, asdict
import tempfile
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from latch_api.device_access import AccessError
from latch_api import identity
from latch_api.server_access import OpenStackLinuxTarget, ServerTargetAccess


class TemporaryGrants(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'db'
        self.key = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        self.target = OpenStackLinuxTarget(*[str(i)*8+'-'+str(i)*4+'-'+str(i)*4+'-'+str(i)*4+'-'+str(i)*12
                                          for i in range(1, 5)],
                                          '100.64.10.120', 22001, self.key, '192.168.20.15',
                                          '55555555-5555-5555-5555-555555555555')
        self.now = 1000
        self.network, self.gateway, self.accounts = Mock(), Mock(), Mock()
        self.access = self.coordinator()

    def coordinator(self):
        return ServerTargetAccess(self.path, {'web': self.target, 'alias': self.target},
                                  {'role:Racker': {'web': ['standard', 'admin'], 'alias': ['standard', 'admin']}},
                                  self.network, self.gateway,
                                  {'host': 'localhost', 'port': 9202, 'host_public_key': self.key},
                                  clock=lambda: self.now, accounts=self.accounts)

    def actor(self, name='Alice Smith', actor_id='immutable-alice'):
        return identity.Actor(actor_id, name)

    def issue(self, **kwargs):
        values = dict(actor=self.actor(), target_id='web', public_key=self.key, access_role='standard')
        values.update(kwargs)
        return self.access.issue(**values)

    def test_actor_name_role_and_intent_exist_before_side_effects(self):
        def ensure(target, lease):
            row = self.access._row(lease['grant_id'])
            self.assertEqual(row['state'], 'creating')
            self.assertEqual(lease['username'], 'alice-smith')
            self.assertEqual(lease['actor_id'], 'immutable-alice')
            self.assertEqual(lease['access_role'], 'standard')
        self.accounts.ensure.side_effect = ensure
        grant = self.issue()
        self.assertEqual(grant['access_role'], 'standard')
        self.assertEqual(self.gateway.provision.call_args.args[1].username, 'alice-smith')

    def test_conflicting_roles_and_colliding_actor_names_fail_before_changes(self):
        self.issue()
        self.accounts.reset_mock()
        for kwargs in ({'access_role': 'admin', 'target_id': 'alias'},
                       {'actor': self.actor(actor_id='different-actor')}):
            with self.assertRaises(AccessError) as caught:
                self.issue(**kwargs)
            self.assertEqual(caught.exception.status_code, 409)
        self.accounts.ensure.assert_not_called()

    def test_same_role_alias_and_identity_rename_preserve_account_mapping(self):
        first = self.issue()
        second = self.issue(target_id='alias', actor=self.actor('New Name'))
        self.assertEqual(self.gateway.provision.call_args.args[1].username, 'alice-smith')
        self.access.revoke('immutable-alice', first['grant_id'])
        self.network.remove.assert_not_called()
        self.access.revoke('immutable-alice', second['grant_id'])
        self.network.remove.assert_called_once()

    def test_account_cleanup_failure_retains_path_and_retries_from_snapshot(self):
        grant = self.issue()
        self.accounts.release.side_effect = RuntimeError('secret failure')
        self.assertEqual(self.access.revoke('immutable-alice', grant['grant_id'])['state'], 'cleanup_pending')
        self.network.remove.assert_not_called()
        self.accounts.release.side_effect = None
        self.coordinator().sweep()
        self.assertEqual(self.access.get('immutable-alice', grant['grant_id'])['state'], 'revoked')

    def test_name_and_role_required_and_target_only_policy_never_grants_admin(self):
        for kwargs in ({'actor': 'immutable-alice'}, {'access_role': None},
                       {'actor': self.actor('root')}, {'access_role': 'readonly'}):
            with self.assertRaises(AccessError):
                self.issue(**kwargs)
        self.access.permissions = {'role:Racker': ['web']}
        with self.assertRaises(AccessError) as caught:
            self.issue(access_role='admin')
        self.assertEqual(caught.exception.status_code, 403)
        self.accounts.ensure.assert_not_called()

    def test_role_sensitive_retry_and_pending_cleanup_conflict(self):
        grant = self.issue(idempotency_key='one')
        with self.assertRaises(AccessError) as caught:
            self.issue(access_role='admin', idempotency_key='one')
        self.assertEqual(caught.exception.status_code, 409)
        self.accounts.release.side_effect = RuntimeError()
        self.access.revoke('immutable-alice', grant['grant_id'])
        with self.assertRaises(AccessError):
            self.issue(access_role='admin')

    def test_legacy_native_account_snapshot_remains_cleanable_without_helper(self):
        grant = self.issue()
        snapshot = asdict(self.target)
        snapshot['username'] = 'ubuntu'
        snapshot.pop('account_mode')
        with self.access._db() as db:
            db.execute('UPDATE server_grants SET target_json=?,lease_json=NULL WHERE id=?',
                       (json.dumps(snapshot), grant['grant_id']))
        self.accounts.reset_mock()
        self.assertEqual(self.access.revoke('immutable-alice', grant['grant_id'])['state'], 'revoked')
        self.accounts.release.assert_not_called()
        self.assertEqual(self.network.remove.call_args.args[0], self.target.network_path())
        self.gateway.cleanup.assert_called_with(self.access._row(grant['grant_id'])['gateway_name'])

    def test_unmigrated_target_does_not_create_native_account_sessions(self):
        self.access.inventory['web'] = replace(self.target, account_mode='legacy', username='ubuntu')
        with self.assertRaises(AccessError):
            self.issue()
        self.network.ensure.assert_not_called()


if __name__ == '__main__':
    unittest.main()

"""Account lifecycle tests use an in-memory OS, never the host user database."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from latch_common.account_helper import AccountError, AccountHelper, normalize_username


class MemoryOS:
    def __init__(self):
        self.users = {}
        self.roles = {}
        self.deleted = []
        self.retained = []
        self.crash_after_create = False

    def lookup(self, username):
        return self.users.get(username)

    def uid_in_use(self, uid):
        return any(user['uid'] == uid for user in self.users.values())

    def check_new(self, username):
        pass

    def create(self, username, uid, marker):
        self.users[username] = {'uid': uid, 'marker': marker, 'groups': {username, 'latch-actors'}}
        if self.crash_after_create:
            self.crash_after_create = False
            raise RuntimeError('simulated process crash after useradd')

    def set_role(self, username, role):
        self.roles[username] = role

    def activate(self, username, uid):
        self.users[username]['home_ready'] = True

    def disable(self, username):
        self.users[username]['disabled'] = True

    def terminate(self, username, uid):
        self.users[username]['terminated'] = True

    def delete(self, username):
        self.assert_deletion_safe(username)
        self.deleted.append(username)
        del self.users[username]

    def assert_deletion_safe(self, username):
        assert self.users[username]['disabled'] and self.users[username]['terminated']

    def retain_home(self, username, uid):
        self.retained.append((username, uid))


class AccountLifecycle(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.os = MemoryOS()
        self.helper = AccountHelper(Path(self.directory.name) / 'ledger', self.os, clock=lambda: 1000)
        self.first = self.lease()

    def lease(self, **overrides):
        grant = str(uuid4())
        return {'operation': 'ensure', 'grant_id': grant, 'actor_id': 'actor-123',
                'username': 'alice', 'access_role': 'standard', 'expires': 1100,
                'gateway_name': 'latch-server-' + grant.replace('-', ''), **overrides}

    def release(self, lease):
        return self.helper.apply({**lease, 'operation': 'release'})

    def key_id(self, lease):
        return f"warpgate:{lease['gateway_name']}:{uuid4()}"

    def test_normalization_and_protected_names(self):
        self.assertEqual(normalize_username(' Alice Smith '), 'alice-smith')
        self.assertEqual(normalize_username('ALICE_1'), 'alice_1')
        for name in ('', '123abc', '_alice', 'root', 'Admin', 'ubuntu', 'latch', 'nobody', 'a' * 33):
            with self.subTest(name=name), self.assertRaises(AccountError):
                normalize_username(name)

    def test_same_role_leases_share_account_until_final_release(self):
        second = self.lease()
        self.helper.apply(self.first)
        uid = self.os.users['alice']['uid']
        self.helper.apply(second)
        self.helper.apply(self.first)
        self.release(self.first)
        self.assertIn('alice', self.os.users)
        self.assertFalse(self.helper.principal('alice', self.key_id(self.first)))
        self.assertEqual(self.helper.principal('alice', self.key_id(second)), 'alice')
        self.release(second)
        self.assertNotIn('alice', self.os.users)
        self.assertEqual(self.os.deleted, ['alice'])
        self.assertEqual(self.os.retained[-1], ('alice', uid))
        self.release(second)
        with self.assertRaises(AccountError):
            self.helper.apply(second)  # A released grant cannot be replayed.

    def test_conflicting_role_and_actor_collision_do_not_change_account(self):
        self.helper.apply(self.first)
        for other in (self.lease(access_role='admin'), self.lease(actor_id='actor-456')):
            with self.assertRaises(AccountError):
                self.helper.apply(other)
        self.assertEqual(self.os.roles['alice'], 'standard')

    def test_unmanaged_account_and_changed_uid_are_never_modified(self):
        self.os.users['alice'] = {'uid': 1000, 'marker': '', 'groups': {'sudo'}}
        with self.assertRaises(AccountError):
            self.helper.apply(self.first)
        self.assertFalse(self.os.deleted)
        del self.os.users['alice']
        self.helper.apply(self.first)
        self.os.users['alice']['uid'] += 1
        with self.assertRaises(AccountError):
            self.release(self.first)
        self.assertFalse(self.os.deleted)

    def test_restart_recovers_creation_intent_and_release_of_partial_creation(self):
        self.os.crash_after_create = True
        with self.assertRaises(RuntimeError):
            self.helper.apply(self.first)
        self.helper = AccountHelper(self.helper.directory, self.os, clock=lambda: 1000)
        self.assertFalse(self.helper.principal('alice', self.key_id(self.first)))
        self.helper.apply(self.first)
        self.assertEqual(self.helper.principal('alice', self.key_id(self.first)), 'alice')
        self.release(self.first)
        second = self.lease()
        self.os.crash_after_create = True
        with self.assertRaises(RuntimeError):
            self.helper.apply(second)
        self.release(second)
        self.assertNotIn('alice', self.os.users)

    def test_username_and_uid_reservations_survive_account_deletion(self):
        self.helper.apply(self.first)
        uid = self.os.users['alice']['uid']
        self.release(self.first)
        with self.assertRaises(AccountError):
            self.helper.apply(self.lease(actor_id='different-actor'))
        with self.assertRaises(AccountError):
            self.helper.apply(self.lease(username='renamed'))
        self.helper.apply(self.lease(actor_id='different-actor', username='bob'))
        self.assertNotEqual(self.os.users['bob']['uid'], uid)
        self.helper.apply(self.lease())
        self.assertEqual(self.os.users['alice']['uid'], uid)

    def test_principal_requires_exact_live_grant_and_owned_account(self):
        self.helper.apply(self.first)
        second = self.lease(expires=1200)
        self.helper.apply(second)
        self.helper.clock = lambda: 1100
        self.assertFalse(self.helper.principal('alice', self.key_id(self.first)))
        self.assertEqual(self.helper.principal('alice', self.key_id(second)), 'alice')
        for key in ('alice', f"warpgate:{second['gateway_name']}:invalid",
                    self.key_id(self.lease()), self.key_id(second) + '\n'):
            self.assertFalse(self.helper.principal('alice', key))
        self.assertFalse(self.helper.principal('root', self.key_id(second)))
        self.os.users['alice']['marker'] = 'unrelated'
        self.assertFalse(self.helper.principal('alice', self.key_id(second)))

    def test_lease_payload_is_exact_and_immutable(self):
        bad = [self.lease(username='root'), self.lease(username='Alice'),
               self.lease(access_role='readonly'), self.lease(expires=True),
               self.lease(expires=float('nan')), self.lease(expires=1000),
               self.lease(gateway_name='latch-bootstrap'), self.lease(arbitrary_path='/etc/passwd')]
        for lease in bad:
            with self.subTest(lease=lease), self.assertRaises(AccountError):
                self.helper.apply(lease)
        self.helper.apply(self.first)
        with self.assertRaises(AccountError):
            self.helper.apply({**self.first, 'expires': 1200})
        with self.assertRaises(AccountError):
            self.release({**self.first, 'actor_id': 'forged'})

    def test_ledger_is_private_and_durable_before_os_changes(self):
        self.os.crash_after_create = True
        with self.assertRaises(RuntimeError):
            self.helper.apply(self.first)
        path = self.helper.directory / 'ledger.json'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.helper.directory.stat().st_mode & 0o777, 0o700)
        ledger = json.loads(path.read_text())
        self.assertEqual(ledger['grants'][self.first['grant_id']]['state'], 'creating')

    def test_ownership_marker_fits_a_passwd_gecos_field(self):
        self.helper.apply(self.first)
        marker = self.os.users['alice']['marker']
        self.assertNotIn(':', marker)
        self.assertNotIn('\n', marker)

    def test_management_admission_is_distinct_and_uuid_scoped(self):
        key = f'warpgate:latch-bootstrap-{uuid4().hex}:{uuid4()}'
        self.assertEqual(self.helper.principal('latch', key), 'latch')
        self.assertFalse(self.helper.principal('alice', key))
        self.assertFalse(self.helper.principal('latch', self.key_id(self.first)))
        self.assertFalse(self.helper.principal('latch', 'warpgate:latch-bootstrap:not-a-session'))

    def test_partial_creation_completes_home_before_admission(self):
        self.os.crash_after_create = True
        with self.assertRaises(RuntimeError):
            self.helper.apply(self.first)
        self.helper.apply(self.first)
        self.assertTrue(self.os.users['alice'].get('home_ready'))

    def test_failed_deletion_denies_admission_and_retries(self):
        self.helper.apply(self.first)
        with patch.object(self.os, 'delete', side_effect=RuntimeError('busy')):
            with self.assertRaises(RuntimeError):
                self.release(self.first)
        self.assertFalse(self.helper.principal('alice', self.key_id(self.first)))
        with self.assertRaises(AccountError):
            self.helper.apply(self.lease())
        self.release(self.first)
        self.assertNotIn('alice', self.os.users)

    def test_response_reports_success_and_release_before_ensure_blocks_replay(self):
        self.assertTrue(self.helper.apply(self.first)['ok'])
        self.assertTrue(self.release(self.first)['ok'])
        second = self.lease()
        self.assertTrue(self.release(second)['ok'])
        with self.assertRaises(AccountError):
            self.helper.apply(second)


if __name__ == '__main__':
    unittest.main()

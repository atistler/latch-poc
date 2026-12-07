"""Network device target authorization, compensation and durable expiry."""
from concurrent.futures import ThreadPoolExecutor
import json
from dataclasses import asdict, replace
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from latch_api.device_access import AccessError, NetworkDeviceTarget, DeviceTargetAccess, LDAPLease, OpenBaoLDAP, WarpgateGateway


def key():
    return Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()


class Bao:
    def __init__(self):
        self.leases, self.revoked, self.fail_revoke = [], set(), False
        self.ttl = 300

    def issue(self, role):
        lease = LDAPLease('ldap/creds/lease-' + str(len(self.leases)),
                          'temporary-' + str(len(self.leases)), 'secret-password', self.ttl)
        self.leases.append(lease)
        return lease

    def revoke(self, lease_id):
        if self.fail_revoke:
            raise RuntimeError('secret-password in upstream exception')
        self.revoked.add(lease_id)


class Gateway:
    def __init__(self):
        self.grants, self.cleaned = {}, []
        self.fail_provision = self.fail_cleanup = False

    def provision(self, name, device, lease, public_key, expires_at):
        self.grants[name] = (device, lease, public_key, expires_at)
        if self.fail_provision:
            raise RuntimeError('secret-password in upstream exception')

    def cleanup(self, name):
        if self.fail_cleanup:
            raise RuntimeError('secret-password in upstream exception')
        self.cleaned.append(name)
        self.grants.pop(name, None)


class DeviceGrants(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / 'grants.db'
        self.now = 1000
        self.public = key()
        self.device = NetworkDeviceTarget('10.1.3.22', 22, key())
        self.bao, self.gateway = Bao(), Gateway()
        self.service = self.new_service()

    def new_service(self):
        return DeviceTargetAccess(self.db, {'freertr': self.device},
                            {'alice': {'freertr': ['readonly']}, 'bob': {'freertr': ['operator']}},
                            self.bao, self.gateway, clock=lambda: self.now)

    def issue(self, **kwargs):
        return self.service.issue('alice', 'freertr', 'readonly', self.public, **kwargs)

    def test_legacy_device_migration_preserves_owner_lease_expiry_and_gateway_namespace(self):
        grant_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
        self.db.unlink()
        with sqlite3.connect(self.db) as db:
            db.execute('''CREATE TABLE grants (
                id TEXT PRIMARY KEY, principal TEXT NOT NULL, device_id TEXT NOT NULL,
                role TEXT NOT NULL, expires REAL NOT NULL, state TEXT NOT NULL,
                lease_id TEXT, cleanup_attempts INTEGER NOT NULL DEFAULT 0)''')
            db.execute('INSERT INTO grants VALUES (?,?,?,?,?,?,?,?)',
                       (grant_id, 'alice', 'freertr', 'readonly', self.now + 10,
                        'active', 'old-ldap-lease', 3))
        self.service = self.new_service()
        grant = self.service.get('alice', grant_id)
        self.assertEqual((grant['target_id'], grant['access_role'], grant['target_type'],
                          grant['transport']), ('freertr', 'readonly', 'network_device', 'ssh'))
        with self.assertRaises(AccessError):
            self.service.get('bob', grant_id)
        with sqlite3.connect(self.db) as db:
            row = db.execute('SELECT actor_id,target_id,target_json,lease_id,cleanup_attempts FROM grants').fetchone()
            self.assertEqual((row[0], row[1], row[3], row[4]), ('alice', 'freertr', 'old-ldap-lease', 3))
            self.assertEqual(json.loads(row[2])['access_roles'], ['readonly', 'operator'])
        self.now += 11
        self.service = self.new_service()
        self.service.sweep()
        self.assertEqual(self.bao.revoked, {'old-ldap-lease'})
        self.assertEqual(self.gateway.cleaned, ['latch-device-' + grant_id.replace('-', '')])
        self.assertEqual(self.service.get('alice', grant_id)['state'], 'revoked')

    def test_target_metadata_and_independent_target_id(self):
        for fields in ({'target_type': 'linux'}, {'transport': 'rdp'}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                replace(self.device, **fields)
        service = DeviceTargetAccess(self.db, {'router-operator': self.device},
                                      {'alice': {'router-operator': ['operator']}}, self.bao,
                                      self.gateway, clock=lambda: self.now)
        grant = service.issue('alice', 'router-operator', 'operator', self.public)
        self.assertEqual(grant['target_id'], 'router-operator')
        with sqlite3.connect(self.db) as db:
            snapshot = json.loads(db.execute('SELECT target_json FROM grants WHERE id=?',
                                            (grant['grant_id'],)).fetchone()[0])
        self.assertEqual(snapshot, json.loads(json.dumps(asdict(self.device))))

    def test_failed_legacy_migration_rolls_back_schema_and_grant(self):
        self.db.unlink()
        with sqlite3.connect(self.db) as db:
            db.execute('''CREATE TABLE grants (
                id TEXT PRIMARY KEY, principal TEXT, device_id TEXT, role TEXT, target_json TEXT)''')
            db.execute('INSERT INTO grants VALUES (?,?,?,?,?)',
                       ('old-grant', 'alice', 'freertr', 'readonly', 'invalid-json'))
        with self.assertRaises(json.JSONDecodeError):
            self.new_service()
        with sqlite3.connect(self.db) as db:
            self.assertEqual([row[1] for row in db.execute('PRAGMA table_info(grants)')],
                             ['id', 'principal', 'device_id', 'role', 'target_json'])
            self.assertEqual(db.execute('SELECT principal,target_json FROM grants').fetchone(),
                             ('alice', 'invalid-json'))

    def test_account_schema_migrates_lease_owner_snapshot_and_gateway_across_restart(self):
        grant = self.issue()
        with sqlite3.connect(self.db) as db:
            snapshot = asdict(self.device)
            snapshot['account_type'] = snapshot.pop('target_type')
            snapshot['connection_protocol'] = snapshot.pop('transport')
            snapshot['roles'] = snapshot.pop('access_roles')
            db.execute('UPDATE grants SET target_json=?,gateway_name=?',
                       (json.dumps(snapshot), 'historical-device-gateway'))
            db.execute('ALTER TABLE grants RENAME COLUMN target_id TO account_id')
            db.execute('ALTER TABLE grants RENAME COLUMN target_json TO account_json')
        self.service = self.new_service()
        current = self.service.get('alice', grant['grant_id'])
        self.assertEqual(current['target_id'], 'freertr')
        self.assertEqual(current['gateway_ssh_username'], 'historical-device-gateway:historical-device-gateway')
        with self.assertRaises(AccessError):
            self.service.get('bob', grant['grant_id'])
        with sqlite3.connect(self.db) as db:
            row = db.execute('SELECT actor_id,target_id,target_json,lease_id FROM grants').fetchone()
            self.assertEqual((row[0], row[1], row[3]), ('alice', 'freertr', self.bao.leases[0].lease_id))
            self.assertEqual(json.loads(row[2]), json.loads(json.dumps(asdict(self.device))))
            self.assertNotIn('account_id', {row[1] for row in db.execute('PRAGMA table_info(grants)')})
        self.service.revoke('alice', grant['grant_id'])
        self.assertEqual(self.gateway.cleaned, ['historical-device-gateway'])
        self.assertEqual(self.bao.revoked, {self.bao.leases[0].lease_id})
        self.assertEqual(self.new_service().get('alice', grant['grant_id'])['state'], 'revoked')

    def test_conflicting_account_snapshot_migration_rolls_back(self):
        self.issue()
        with sqlite3.connect(self.db) as db:
            snapshot = asdict(self.device)
            snapshot['connection_protocol'] = 'rdp'
            db.execute('UPDATE grants SET target_json=?', (json.dumps(snapshot),))
            db.execute('ALTER TABLE grants RENAME COLUMN target_id TO account_id')
            db.execute('ALTER TABLE grants RENAME COLUMN target_json TO account_json')
        with self.assertRaisesRegex(ValueError, 'Conflicting target snapshot'):
            self.new_service()
        with sqlite3.connect(self.db) as db:
            columns = {row[1] for row in db.execute('PRAGMA table_info(grants)')}
            self.assertTrue({'account_id', 'account_json'} <= columns)
            self.assertFalse({'target_id', 'target_json'} & columns)
            self.assertEqual(json.loads(db.execute('SELECT account_json FROM grants').fetchone()[0]),
                             json.loads(json.dumps(snapshot)))

    def test_unauthorized_actor_target_or_access_role_never_issues_credentials(self):
        for actor_id, target_id, access_role in [('mallory', 'freertr', 'readonly'), ('alice', 'other', 'readonly'),
                                         ('alice', 'freertr', 'operator'), ('alice', 'freertr', 'admin')]:
            with self.subTest(actor_id=actor_id, target_id=target_id, access_role=access_role):
                with self.assertRaises(AccessError) as error:
                    self.service.issue(actor_id, target_id, access_role, self.public)
                self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(self.bao.leases, [])

    def test_explicit_admin_permission_and_device_role_are_both_required(self):
        inventory = {'freertr': NetworkDeviceTarget('10.1.3.22', 22, key(), access_roles=['readonly', 'operator', 'admin'])}
        permissions = {'alice': {'freertr': ['admin']}}
        service = DeviceTargetAccess(self.db, inventory, permissions, self.bao, self.gateway, clock=lambda: self.now)
        with patch.object(self.bao, 'issue', wraps=self.bao.issue) as issue:
            grant = service.issue('alice', 'freertr', 'admin', self.public)
        self.assertEqual(grant['access_role'], 'admin')
        issue.assert_called_once_with('admin')
        restricted = DeviceTargetAccess(self.db, {'freertr': self.device}, permissions, self.bao, self.gateway)
        with self.assertRaises(AccessError) as error:
            restricted.issue('alice', 'freertr', 'admin', self.public)
        self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(len(self.bao.leases), 1)

    def test_bad_key_or_unbounded_ttl_rejected_before_credentials(self):
        for invalid in ('not a key', self.public + '\n' + self.public, ''):
            with self.assertRaises(AccessError):
                self.service.issue('alice', 'freertr', 'readonly', invalid)
        for ttl in (0, 301, True, '300'):
            with self.assertRaises(AccessError):
                self.issue(ttl_seconds=ttl)
        self.assertEqual(self.bao.leases, [])

    def test_unique_concurrent_grants_and_no_persisted_password(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            grants = list(pool.map(lambda _: self.issue(), range(6)))
        self.assertEqual(len({grant['gateway_ssh_username'] for grant in grants}), 6)
        self.assertEqual(len({g[1].username for g in self.gateway.grants.values()}), 6)
        self.assertNotIn('secret-password', self.db.read_bytes().decode(errors='ignore'))
        self.assertNotIn('lease-', json.dumps(grants))
        self.assertNotIn('secret-password', repr(self.bao.leases))
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)

    def test_restarted_service_expires_and_revokes_grant(self):
        grant = self.issue(ttl_seconds=10)
        self.now += 11
        restarted = self.new_service()
        self.assertEqual(restarted.sweep(), 1)
        self.assertEqual(restarted.get('alice', grant['grant_id'])['state'], 'revoked')
        self.assertFalse(self.gateway.grants)
        self.assertEqual(self.bao.revoked, {self.bao.leases[0].lease_id})
        self.assertEqual(restarted.sweep(), 0)

    def test_owner_required_and_parallel_revoke_is_idempotent(self):
        grant = self.issue()
        with self.assertRaises(AccessError) as error:
            self.service.revoke('bob', grant['grant_id'])
        self.assertEqual(error.exception.status_code, 404)
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda _: self.service.revoke('alice', grant['grant_id']), range(5)))
        self.assertTrue(all(r['state'] == 'revoked' for r in results))
        self.assertEqual(len(self.gateway.cleaned), 1)

    def test_racker_policy_admits_users_but_keeps_grant_ownership_separate(self):
        self.service.permissions = {'role:Racker': {'freertr': frozenset(['readonly', 'operator'])}}
        first = self.service.issue('identity-alice', 'freertr', 'readonly', self.public)
        second = self.service.issue('identity-bob', 'freertr', 'operator', self.public)
        self.assertNotEqual(first['grant_id'], second['grant_id'])
        for operation in (self.service.get, self.service.revoke):
            with self.assertRaises(AccessError) as error:
                operation('identity-bob', first['grant_id'])
            self.assertEqual(error.exception.status_code, 404)
        self.assertEqual(self.service.get('identity-alice', first['grant_id'])['state'], 'active')
        self.assertEqual(self.service.revoke('identity-bob', second['grant_id'])['state'], 'revoked')
        count = len(self.bao.leases)
        for device, role in [('unknown', 'readonly'), ('freertr', 'admin')]:
            with self.assertRaises(AccessError) as error:
                self.service.issue('identity-alice', device, role, self.public)
            self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(len(self.bao.leases), count)

    def test_explicit_user_policy_overrides_racker_default(self):
        self.service.permissions = {
            'role:Racker': {'freertr': frozenset(['readonly', 'operator'])},
            'restricted-identity': {'freertr': frozenset(['readonly'])}}
        with self.assertRaises(AccessError) as error:
            self.service.issue('restricted-identity', 'freertr', 'operator', self.public)
        self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(self.bao.leases, [])
        self.assertEqual(self.service.issue('restricted-identity', 'freertr', 'readonly',
                                          self.public)['state'], 'active')

    def test_partial_creation_compensated_and_secret_errors_redacted(self):
        self.gateway.fail_provision = True
        with self.assertRaises(AccessError) as error:
            self.issue()
        self.assertNotIn('secret-password', str(error.exception))
        self.assertFalse(self.gateway.grants)
        self.assertEqual(len(self.bao.revoked), 1)

    def test_cleanup_outage_persisted_and_retried_after_restart(self):
        grant = self.issue()
        self.gateway.fail_cleanup = True
        self.bao.fail_revoke = True
        self.assertEqual(self.service.revoke('alice', grant['grant_id'])['state'], 'cleanup_pending')
        self.gateway.fail_cleanup = False
        self.bao.fail_revoke = False
        restarted = self.new_service()
        restarted.sweep()
        self.assertEqual(restarted.get('alice', grant['grant_id'])['state'], 'revoked')
        self.assertFalse(self.gateway.grants)

    def test_partial_creation_and_cleanup_failure_is_durable(self):
        self.gateway.fail_provision = self.gateway.fail_cleanup = True
        with self.assertRaises(AccessError):
            self.issue()
        self.assertEqual(len(self.bao.revoked), 1)  # LDAP revoked even if gateway is down.
        self.gateway.fail_cleanup = False
        self.new_service().sweep()
        self.assertFalse(self.gateway.grants)

    def test_slow_new_grant_does_not_block_expired_grant_cleanup(self):
        grant = self.issue(ttl_seconds=1)
        original = self.gateway.provision
        started, release = threading.Event(), threading.Event()
        def slow(*args):
            started.set()
            if not release.wait(5):
                raise RuntimeError('Test synchronization timeout')
            original(*args)
        self.gateway.provision = slow
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(self.issue)
            try:
                self.assertTrue(started.wait(2))
                self.now += 2
                sweep = pool.submit(self.service.sweep)
                self.assertEqual(sweep.result(timeout=2), 1)
                self.assertEqual(self.service.get('alice', grant['grant_id'])['state'], 'revoked')
                self.assertEqual(len(self.bao.revoked), 1)
            finally:
                release.set()
            new_grant = pending.result(timeout=2)
        self.assertEqual(new_grant['state'], 'active')
        self.assertEqual(len(self.gateway.grants), 1)

    def test_engine_cannot_exceed_five_minute_lease_limit(self):
        self.bao.ttl = 600
        with self.assertRaises(AccessError):
            self.issue()
        self.assertEqual(len(self.bao.revoked), 1)
        self.assertFalse(self.gateway.grants)

    def test_expiry_during_provisioning_is_compensated(self):
        original = self.gateway.provision
        def slow(*args):
            original(*args)
            self.now += 301
        self.gateway.provision = slow
        with self.assertRaises(AccessError):
            self.issue()
        self.assertFalse(self.gateway.grants)

    def test_explicit_account_and_direct_network_strategies_follow_durable_lifecycle(self):
        from latch_api.account_strategies import LDAPAccountManagement
        events = []
        service = None

        class Network:
            def ensure(inner, path):
                with sqlite3.connect(self.db) as db:
                    snapshot, state = db.execute('SELECT target_json,state FROM grants').fetchone()
                self.assertEqual(state, 'creating')
                self.assertEqual(json.loads(snapshot)['network_strategy'], 'direct')
                events.append(('network.ensure', path))

            def remove(inner, path):
                self.assertIn(service._row(grant['grant_id'])['state'], ('revoking', 'cleanup_pending'))
                events.append(('network.remove', path))

        network = Network()
        service = DeviceTargetAccess(self.db, {'freertr': self.device},
                    {'alice': {'freertr': ['readonly']}}, None, self.gateway,
                    clock=lambda: self.now, accounts=LDAPAccountManagement(self.bao), network=network)
        with patch.object(self.bao, 'issue', side_effect=lambda role: (events.append(('account.issue', role)), Bao.issue(self.bao, role))[1]), \
             patch.object(self.gateway, 'provision', side_effect=lambda *args: events.append(('gateway.provision', args[0]))), \
             patch.object(self.gateway, 'cleanup', side_effect=lambda name: events.append(('gateway.cleanup', name))), \
             patch.object(self.bao, 'revoke', side_effect=lambda lease_id: events.append(('account.revoke', lease_id))):
            grant = service.issue('alice', 'freertr', 'readonly', self.public)
            self.assertEqual(service.revoke('alice', grant['grant_id'])['state'], 'revoked')
        self.assertEqual([event[0] for event in events], ['network.ensure', 'account.issue',
                         'gateway.provision', 'gateway.cleanup', 'account.revoke', 'network.remove'])
        self.assertEqual(events[0][1], events[-1][1])

    def test_network_release_waits_for_gateway_and_account_cleanup_and_retries_snapshot(self):
        class Network:
            def __init__(inner):
                inner.ensured, inner.removed = [], []
            def ensure(inner, path):
                inner.ensured.append(path)
            def remove(inner, path):
                inner.removed.append(path)

        for failure in ('gateway', 'account'):
            with self.subTest(failure=failure):
                network = Network()
                db = self.db.with_name(failure + '.db')
                service = DeviceTargetAccess(db, {'freertr': self.device},
                            {'alice': {'freertr': ['readonly']}}, self.bao, self.gateway,
                            clock=lambda: self.now, network=network)
                grant = service.issue('alice', 'freertr', 'readonly', self.public)
                self.gateway.fail_cleanup = failure == 'gateway'
                self.bao.fail_revoke = failure == 'account'
                self.assertEqual(service.revoke('alice', grant['grant_id'])['state'], 'cleanup_pending')
                self.assertEqual(network.removed, [])
                self.assertEqual(service._row(grant['grant_id'])['lease_id'], self.bao.leases[-1].lease_id)
                self.gateway.fail_cleanup = self.bao.fail_revoke = False
                changed = replace(self.device, host='192.0.2.90', port=2222)
                restarted = DeviceTargetAccess(db, {'freertr': changed},
                            {'alice': {'freertr': ['readonly']}}, self.bao, self.gateway,
                            clock=lambda: self.now, network=network)
                restarted.sweep()
                self.assertEqual(restarted.get('alice', grant['grant_id'])['state'], 'revoked')
                self.assertEqual(network.removed, network.ensured)

    def test_partial_network_ensure_is_compensated_without_issuing_credentials(self):
        events = []

        class Network:
            def ensure(inner, path):
                events.append(('ensure', path))
                raise RuntimeError('sensitive upstream detail')
            def remove(inner, path):
                events.append(('remove', path))

        service = DeviceTargetAccess(self.db, {'freertr': self.device},
                    {'alice': {'freertr': ['readonly']}}, self.bao, self.gateway,
                    clock=lambda: self.now, network=Network())
        with self.assertRaises(AccessError) as error:
            service.issue('alice', 'freertr', 'readonly', self.public)
        self.assertNotIn('sensitive', str(error.exception))
        self.assertEqual(self.bao.leases, [])
        self.assertEqual(events, [('ensure', self.device.network_path()), ('remove', self.device.network_path())])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT state FROM grants').fetchone()[0], 'revoked')

    def test_network_release_failure_retains_cleanup_intent_until_retry(self):
        class Network:
            fail = True
            def ensure(inner, path):
                pass
            def remove(inner, path):
                if inner.fail:
                    raise RuntimeError('upstream detail')

        network = Network()
        service = DeviceTargetAccess(self.db, {'freertr': self.device},
                    {'alice': {'freertr': ['readonly']}}, self.bao, self.gateway,
                    clock=lambda: self.now, network=network)
        grant = service.issue('alice', 'freertr', 'readonly', self.public)
        self.assertEqual(service.revoke('alice', grant['grant_id'])['state'], 'cleanup_pending')
        self.assertEqual(self.bao.revoked, {self.bao.leases[-1].lease_id})
        self.assertIsNotNone(service._row(grant['grant_id'])['lease_id'])
        network.fail = False
        service.sweep()
        self.assertEqual(service.get('alice', grant['grant_id'])['state'], 'revoked')

    def test_unknown_network_strategy_is_rejected_before_side_effects_and_on_snapshot_migration(self):
        with self.assertRaises(ValueError):
            replace(self.device, network_strategy='unknown')
        grant = self.issue()
        with sqlite3.connect(self.db) as db:
            snapshot = json.loads(db.execute('SELECT target_json FROM grants').fetchone()[0])
            snapshot['network_strategy'] = 'unknown'
            db.execute('UPDATE grants SET target_json=?', (json.dumps(snapshot),))
        with self.assertRaises(ValueError):
            self.new_service()
        self.assertEqual(self.bao.revoked, set())

    def test_invalid_direct_path_is_rejected_when_trusted_inventory_is_constructed(self):
        for fields in ({'host': 'bad/path'}, {'port': True}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                replace(self.device, **fields)

    def test_historical_direct_grant_without_endpoint_still_closes_admission_and_ldap_lease(self):
        grant = self.issue()
        with sqlite3.connect(self.db) as db:
            db.execute('UPDATE grants SET target_json=?', ('{}',))
        restarted = DeviceTargetAccess(self.db, {}, {}, self.bao, self.gateway, clock=lambda: self.now)
        self.assertEqual(restarted.revoke('alice', grant['grant_id'])['state'], 'revoked')
        self.assertEqual(self.bao.revoked, {self.bao.leases[0].lease_id})
        self.assertFalse(self.gateway.grants)


class GatewayContract(unittest.TestCase):
    def test_password_auth_role_expiry_and_cleanup_exact_namespace(self):
        class API:
            def __init__(self):
                self.calls = []
                self.objects = {'/users': [], '/targets': [], '/roles': []}
            def request(self, method, path, data=None):
                self.calls.append((method, path, data))
                if method == 'GET':
                    if path == '/parameters':
                        return {'recordings_enable': True, 'ssh_host_key_verification': 'AutoReject'}
                    if path.startswith('/sessions?'):
                        return {'items': [{'id': 'session'}]}
                    return self.objects.get(path, [])
                if method == 'POST' and path in self.objects:
                    result = dict(data, id=path[1:] + '-id')
                    self.objects[path].append(result)
                    return result
        api = API()
        gateway = WarpgateGateway(api)
        name = 'latch-device-' + 'a' * 32
        gateway.provision(name, NetworkDeviceTarget('10.1.3.22', 22, key()),
                          LDAPLease('lease-id', 'ldap-user', 'temporary-password', 300), key(),
                          '2026-10-30T12:00:00Z')
        target = next(data for method, path, data in api.calls if method == 'POST' and path == '/targets')
        self.assertEqual(target['options']['auth'], {'kind': 'Password', 'password': 'temporary-password'})
        self.assertIn(('POST', '/users/users-id/roles/roles-id',
                       {'expires_at': '2026-10-30T12:00:00Z'}), api.calls)
        gateway.cleanup(name)
        paths = [(method, path) for method, path, data in api.calls]
        self.assertLess(paths.index(('POST', '/sessions/session/close')), paths.index(('DELETE', '/targets/targets-id')))
        self.assertIn(('DELETE', '/role/roles-id'), paths)
        with self.assertRaises(AccessError):
            gateway.cleanup('latch-vm')

    def test_host_key_conflict_fails_before_creating_user(self):
        class API:
            def request(self, method, path, data=None):
                if path == '/parameters':
                    return {'recordings_enable': True, 'ssh_host_key_verification': 'AutoReject'}
                if path == '/roles':
                    return []
                if path != '/ssh/known-hosts':
                    raise AssertionError('Unexpected mutation')
                return [{'host': '10.1.3.22', 'port': 22, 'key_type': 'ssh-ed25519', 'key_base64': 'wrong'}]
        with self.assertRaises(AccessError):
            WarpgateGateway(API()).provision('name', NetworkDeviceTarget('10.1.3.22', 22, key()),
                                             LDAPLease('lease', 'user', 'secret', 300), key(), 'expiry')

    def test_openbao_uses_isolated_role_endpoint_and_redacts_transport_failure(self):
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, limit):
                return json.dumps({'lease_id': 'lease', 'lease_duration': 300,
                                   'data': {'username': 'temporary', 'password': 'secret-password'}}).encode()
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory) / 'token'
            token.write_text('secret-token')
            token.chmod(0o600)
            bao = OpenBaoLDAP('http://ldap-openbao:8200', token)
            with patch('urllib.request.build_opener') as build:
                build.return_value.open.return_value = Response()
                lease = bao.issue('admin')
                request = build.return_value.open.call_args.args[0]
                self.assertEqual(request.full_url, 'http://ldap-openbao:8200/v1/ldap/creds/admin')
                self.assertEqual(request.get_header('X-vault-token'), 'secret-token')
                self.assertEqual(lease.username, 'temporary')
                build.return_value.open.side_effect = TimeoutError('secret-password')
                with self.assertRaises(AccessError) as error:
                    bao.issue('operator')
                self.assertNotIn('secret-password', str(error.exception))

    def test_gateway_requires_recording_strict_host_keys_and_no_default_roles(self):
        class API:
            def __init__(self, parameters, roles):
                self.parameters, self.roles = parameters, roles
            def request(self, method, path, data=None):
                if path == '/parameters':
                    return self.parameters
                if path == '/roles' and method == 'GET':
                    return self.roles
                raise AssertionError('No mutation allowed')
        for parameters, roles in [({'recordings_enable': False}, []),
                                  ({'recordings_enable': True, 'ssh_host_key_verification': 'AutoAccept'}, []),
                                  ({'recordings_enable': True, 'ssh_host_key_verification': 'AutoReject'},
                                   [{'is_default': True}])]:
            with self.assertRaises(AccessError):
                WarpgateGateway(API(parameters, roles)).provision('name', NetworkDeviceTarget('10.1.3.22', 22, key()),
                    LDAPLease('lease', 'user', 'secret', 300), key(), 'expiry')

    def test_token_file_world_permissions_rejected_before_http(self):
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory) / 'token'
            token.write_text('secret-token')
            token.chmod(0o644)
            with patch('urllib.request.build_opener') as request:
                with self.assertRaises(AccessError):
                    OpenBaoLDAP('http://openbao:8200', token).issue('readonly')
                request.assert_not_called()


if __name__ == '__main__':
    unittest.main()

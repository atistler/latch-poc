"""Windows grants: real durable state, protected secrets, and gateway boundaries."""
from dataclasses import asdict, replace
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from latch_api.device_access import AccessError
from latch_api.identity import Actor
from latch_api.windows_access import WindowsTarget, WindowsTargetAccess, WindowsGateway, read_protected_secret


class WindowsGrants(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / 'windows.sqlite'
        self.secret = self.root / 'upstream-password'
        self.secret.write_text('Upstream-Private-Password!7')
        self.secret.chmod(0o600)
        self.key = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        self.target = WindowsTarget(username='latch_access', transports={
            'ssh': {'host': 'win.example.test', 'port': 22, 'host_public_key': self.key},
            'rdp': {'host': 'win.example.test', 'port': 3389, 'verify_tls': True, 'nla': True}})
        self.gateway = Mock()
        self.accounts = Mock()
        self.connection = {'ssh': {'host': 'gateway.example.test', 'port': 2222, 'host_public_key': self.key},
                           'rdp': {'host': 'gateway.example.test', 'port': 3389}}
        self.permissions = {'role:Racker': {'win-server': ['ssh', 'rdp']}}
        self.now = 1000
        self.access = self.coordinator()

    def coordinator(self, inventory=None):
        return WindowsTargetAccess(self.path, {'win-server': self.target} if inventory is None else inventory,
                                   self.permissions, self.gateway, self.connection, clock=lambda: self.now, accounts=self.accounts)

    def issue(self, actor_id='alice', **kwargs):
        return self.access.issue(Actor(actor_id, actor_id), 'win-server', public_key=self.key, **kwargs)

    def test_ssh_actor_mapping_is_durable_and_leases_precede_side_effects(self):
        def ensure(target, lease):
            row = self.access._row(lease['grant_id'])
            self.assertEqual(row['state'], 'creating')
            self.assertEqual(json.loads(row['lease_json']), lease)
            self.assertEqual(lease['username'], 'alice-smith')
            self.assertNotIn('password', lease)
        self.accounts.ensure.side_effect = ensure
        actor = Actor('immutable-alice', 'Alice Smith')
        first = self.access.issue(actor, 'win-server', self.key)
        self.assertEqual(self.gateway.provision.call_args.args[1].username, 'alice-smith')
        self.access = self.coordinator()
        second = self.access.issue(Actor(actor.actor_id, 'Changed Name'), 'win-server', self.key)
        self.access.revoke(actor.actor_id, first['grant_id'])
        self.assertEqual(self.accounts.release.call_args.args[1]['username'], 'alice-smith')
        self.assertEqual(self.access.get(actor.actor_id, second['grant_id'])['state'], 'active')

    def test_ssh_requires_actor_and_helper_and_rejects_reserved_or_colliding_names(self):
        for actor in ('alice', Actor('a', 'Administrator'), Actor('a', 'latch_access'), Actor('a', 'lat_bad')):
            with self.subTest(actor=actor), self.assertRaises(AccessError):
                self.access.issue(actor, 'win-server', self.key)
        self.gateway.provision.assert_not_called()
        self.issue()
        with self.assertRaises(AccessError) as error:
            self.access.issue(Actor('other-id', 'Alice'), 'win-server', self.key)
        self.assertEqual(error.exception.status_code, 409)
        self.access.accounts = None
        with self.assertRaises(AccessError):
            self.issue('bob')

    def test_ssh_cleanup_retries_without_current_inventory_and_legacy_rows_do_not_delete_accounts(self):
        grant = self.issue()
        self.accounts.release.side_effect = RuntimeError('private')
        with self.assertLogs('uvicorn.error', level='WARNING'):
            self.assertEqual(self.access.revoke('alice', grant['grant_id'])['state'], 'cleanup_pending')
        self.access = self.coordinator(inventory={})
        self.accounts.release.side_effect = None
        self.assertEqual(self.access.sweep(), 1)
        self.assertEqual(self.accounts.release.call_args.args[1]['transport'], 'ssh')
        self.access = self.coordinator()
        old = self.issue()
        with self.access._db() as db:
            db.execute('UPDATE windows_grants SET lease_json=NULL WHERE id=?', (old['grant_id'],))
        self.accounts.release.reset_mock()
        self.access.revoke('alice', old['grant_id'])
        self.accounts.release.assert_not_called()

    def test_long_actor_names_are_bounded_and_endpoint_aliases_share_mapping(self):
        self.permissions['role:Racker']['alias']=['ssh']
        self.access=self.coordinator({'win-server':self.target, 'alias':self.target})
        actor=Actor('immutable-alice', 'Alice-' + 'LongName' * 10)
        self.access.issue(actor,'win-server',self.key)
        username=self.accounts.ensure.call_args.args[1]['username']
        self.assertLessEqual(len(username),20)
        self.assertTrue(username.startswith('alice-'))
        self.access.issue(Actor(actor.actor_id,'Renamed'),'alias',self.key)
        self.assertEqual(self.accounts.ensure.call_args.args[1]['username'],username)

    def test_http_registry_uses_authenticated_actor_name_for_ssh_account(self):
        from fastapi.testclient import TestClient
        from latch_api.grant_app import create_grant_app
        from latch_api.target_access import TargetAccess, WindowsTargetAdapter
        registry = TargetAccess([WindowsTargetAdapter(self.access)])
        client = TestClient(create_grant_app(registry, 'os',
            authenticator=lambda token: Actor('immutable-id', 'Alice Smith')))
        body = {'target_id': 'win-server', 'transport': 'ssh', 'public_key': self.key}
        response = client.post('/v1/grants', json=body, headers={'X-Auth-Token': 'private-token'})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.accounts.ensure.call_args.args[1]['actor_id'], 'immutable-id')
        self.assertEqual(self.accounts.ensure.call_args.args[1]['username'], 'alice-smith')
        self.assertEqual(self.gateway.provision.call_args.args[1].username, 'alice-smith')
        self.assertNotIn('private-token', self.path.read_bytes().decode(errors='ignore'))
        forged = client.post('/v1/grants', json=dict(body, username='administrator'),
                             headers={'X-Auth-Token': 'private-token'})
        self.assertEqual(forged.status_code, 422)

    def test_rdp_shares_actor_account_and_keeps_upstream_password_out_of_database(self):
        grants = [self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp') for _ in range(2)]
        leases = [call.args[1] for call in self.accounts.ensure.call_args_list]
        self.assertEqual(len(set(lease['username'] for lease in leases)), 1)
        self.assertEqual(leases[0]['password'], leases[1]['password'])
        for grant, lease, admission in zip(grants, leases, self.gateway.provision.call_args_list):
            self.assertEqual(lease['username'], 'alice')
            self.assertEqual(lease['transport'], 'rdp')
            self.assertEqual(lease['expires_at'], 1300)
            self.assertNotEqual(lease['password'], self.access.credentials('alice', grant['grant_id'])['password'])
            self.assertEqual(admission.kwargs['upstream_password'], lease['password'])
            self.assertEqual(admission.kwargs['upstream_username'], lease['username'])
            self.assertNotIn(lease['password'].encode(), self.path.read_bytes())
        self.access.revoke('alice', grants[0]['grant_id'])
        released = self.accounts.release.call_args.args[1]
        self.assertNotIn('password', released)
        self.assertEqual(released['grant_id'], grants[0]['grant_id'])
        self.assertEqual(self.access.get('alice', grants[1]['grant_id'])['state'], 'active')

    def test_rdp_requires_account_helper_and_cleanup_retries_from_snapshot(self):
        self.access.accounts = None
        with self.assertRaises(AccessError):
            self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp')
        self.gateway.provision.assert_not_called()
        self.access.accounts = self.accounts
        grant = self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp')
        self.accounts.release.side_effect = RuntimeError('secret-error')
        with self.assertLogs('uvicorn.error', level='WARNING'):
            self.assertEqual(self.access.revoke('alice', grant['grant_id'])['state'], 'cleanup_pending')
        self.access = self.coordinator(inventory={})
        self.accounts.release.side_effect = None
        self.access.sweep()
        self.assertEqual(self.access.get('alice', grant['grant_id'])['state'], 'revoked')
        self.assertEqual(self.accounts.release.call_count, 2)

    def test_rdp_username_mapping_and_password_survive_restart_and_ssh_peers_then_rotate(self):
        actor = Actor('immutable-alice', 'Alice Smith')
        ssh = self.access.issue(actor, 'win-server', self.key)
        first = self.access.issue(actor, 'win-server', transport='rdp')
        password = self.accounts.ensure.call_args.args[1]['password']
        path = self.access._actor_password_path(self.target, actor.actor_id)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.access.revoke(actor.actor_id, first['grant_id'])
        self.assertTrue(path.exists())
        self.access = self.coordinator()
        second = self.access.issue(Actor(actor.actor_id, 'Changed Name'), 'win-server', transport='rdp')
        lease = self.accounts.ensure.call_args.args[1]
        self.assertEqual((lease['username'], lease['password']), ('alice-smith', password))
        self.access.revoke(actor.actor_id, ssh['grant_id'])
        self.assertTrue(path.exists())
        self.access.revoke(actor.actor_id, second['grant_id'])
        self.assertFalse(path.exists())
        self.access.issue(actor, 'win-server', transport='rdp')
        self.assertNotEqual(self.accounts.ensure.call_args.args[1]['password'], password)

    def test_rdp_rejects_unvalidated_or_colliding_actor_names(self):
        for actor in ('alice', Actor('a', 'Administrator')):
            with self.subTest(actor=actor), self.assertRaises(AccessError):
                self.access.issue(actor, 'win-server', transport='rdp')
        self.access.issue(Actor('first', 'Alice'), 'win-server', transport='rdp')
        with self.assertRaises(AccessError):
            self.access.issue(Actor('second', 'ALICE'), 'win-server', self.key)

    def test_failed_gateway_cleanup_does_not_release_account(self):
        grant = self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp')
        self.gateway.cleanup.side_effect = RuntimeError('offline')
        with self.assertLogs('uvicorn.error', level='WARNING'):
            self.access.revoke('alice', grant['grant_id'])
        self.accounts.release.assert_not_called()

    def test_rdp_requires_pinned_ssh_management_endpoint(self):
        with self.assertRaises(ValueError):
            replace(self.target, transports={'rdp': self.target.transports['rdp']})

    def test_same_target_supports_independent_ssh_and_rdp_admissions(self):
        ssh = self.issue()
        rdp = self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp')
        self.assertEqual((ssh['target_type'], ssh['transport']), ('windows', 'ssh'))
        self.assertEqual((rdp['target_id'], rdp['transport']), ('win-server', 'rdp'))
        self.assertIn('gateway_ssh_username', ssh)
        self.assertNotIn('gateway_ssh_username', rdp)
        self.assertIn('gateway_username', rdp)
        self.assertNotIn('gateway_username', ssh)
        self.assertNotEqual(ssh['grant_id'], rdp['grant_id'])
        self.access.revoke('alice', ssh['grant_id'])
        self.assertEqual(self.access.get('alice', rdp['grant_id'])['state'], 'active')

    def test_credentials_are_owner_only_active_rdp_and_absent_from_status_and_snapshots(self):
        grant = self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp')
        credentials = self.access.credentials('alice', grant['grant_id'])
        self.assertEqual(credentials['gateway_username'], grant['gateway_username'])
        self.assertGreaterEqual(len(credentials['password']), 32)
        self.assertNotEqual(credentials['password'], self.secret.read_text())
        self.assertNotIn('password', grant)
        self.assertNotIn(credentials['password'], json.dumps(grant))
        with sqlite3.connect(self.path) as db:
            row = db.execute('SELECT target_json, credential_file FROM windows_grants').fetchone()
        self.assertNotIn(self.secret.read_text(), row[0])
        self.assertNotIn(credentials['password'], row[0])
        self.assertEqual(Path(row[1]).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(row[1]).parent.stat().st_mode & 0o777, 0o700)
        for operation in (self.access.get, self.access.revoke, self.access.credentials):
            with self.assertRaises(AccessError) as error:
                operation('bob', grant['grant_id'])
            self.assertEqual(error.exception.status_code, 404)
        self.access.revoke('alice', grant['grant_id'])
        self.assertFalse(Path(row[1]).exists())
        with self.assertRaises(AccessError) as error:
            self.access.credentials('alice', grant['grant_id'])
        self.assertEqual(error.exception.status_code, 409)
        ssh = self.issue()
        with self.assertRaises(AccessError) as error:
            self.access.credentials('alice', ssh['grant_id'])
        self.assertEqual(error.exception.status_code, 409)

    def test_transport_policy_and_key_requirements_precede_gateway_changes(self):
        self.access.permissions['alice'] = {'win-server': frozenset(['ssh'])}
        for kwargs, status in (({'transport': 'rdp'}, 403), ({'transport': 'http'}, 422),
                               ({'public_key': None}, 422), ({'public_key': 'bad'}, 422),
                               ({'ttl_seconds': True}, 422), ({'ttl_seconds': 301}, 422)):
            with self.subTest(kwargs=kwargs), self.assertRaises(AccessError) as error:
                self.access.issue('alice', 'win-server', **kwargs)
            self.assertEqual(error.exception.status_code, status)
        self.gateway.provision.assert_not_called()
        self.access.permissions['alice'] = {}
        with self.assertRaises(AccessError):
            self.issue()

    def test_retry_is_durable_transport_sensitive_and_reauthorizes(self):
        grant = self.issue(idempotency_key='retry')
        self.access = self.coordinator()
        self.assertEqual(grant, self.issue(idempotency_key='retry'))
        self.assertEqual(self.gateway.provision.call_count, 1)
        for change in ({'transport': 'rdp'}, {'ttl_seconds': 5}):
            with self.assertRaises(AccessError) as error:
                self.issue(idempotency_key='retry', **change)
            self.assertEqual(error.exception.status_code, 409)
        self.access.permissions['alice'] = {}
        with self.assertRaises(AccessError) as error:
            self.issue(idempotency_key='retry')
        self.assertEqual(error.exception.status_code, 403)

    def test_cleanup_failure_survives_restart_without_current_inventory_or_secret(self):
        grant = self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp')
        self.gateway.cleanup.side_effect = RuntimeError('PRIVATE-UPSTREAM-BODY')
        with self.assertLogs('uvicorn.error', level='WARNING') as logs:
            self.assertEqual(self.access.revoke('alice', grant['grant_id'])['state'], 'cleanup_pending')
        self.assertNotIn('PRIVATE-UPSTREAM-BODY', '\n'.join(logs.output))
        with self.assertRaises(AccessError):
            self.access.credentials('alice', grant['grant_id'])
        self.secret.unlink()
        self.access = self.coordinator(inventory={})
        self.gateway.cleanup.side_effect = None
        self.assertEqual(self.access.sweep(), 1)
        self.assertEqual(self.access.get('alice', grant['grant_id'])['state'], 'revoked')

    def test_expiry_during_provisioning_and_interrupted_creation_are_not_active(self):
        def slow(*args, **kwargs):
            self.now += 301
        self.gateway.provision.side_effect = slow
        with self.assertRaises(AccessError):
            self.issue()
        self.gateway.cleanup.assert_called_once()
        self.gateway.provision.side_effect = None
        grant = self.issue()
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE windows_grants SET state='creating' WHERE id=?", (grant['grant_id'],))
        self.access = self.coordinator()
        self.assertEqual(self.access.sweep(), 1)
        self.assertEqual(self.access.get('alice', grant['grant_id'])['state'], 'revoked')

    def test_expired_credentials_close_admission_before_refusing_delivery(self):
        grant = self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp', ttl_seconds=1)
        self.now += 1
        with self.assertRaises(AccessError):
            self.access.credentials('alice', grant['grant_id'])
        self.gateway.cleanup.assert_called_once()
        self.assertEqual(self.access.get('alice', grant['grant_id'])['state'], 'revoked')

    def test_credential_read_crossing_expiry_does_not_release_a_password(self):
        grant = self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp', ttl_seconds=1)
        def late_read(path):
            self.now += 2
            return 'private-viewer-password'
        with patch('latch_api.windows_access.read_protected_secret', side_effect=late_read):
            with self.assertRaises(AccessError):
                self.access.credentials('alice', grant['grant_id'])
        self.gateway.cleanup.assert_called_once()

    def test_gateway_failure_compensates_and_does_not_expose_its_private_error(self):
        self.gateway.provision.side_effect = RuntimeError('PRIVATE-TARGET-PASSWORD')
        with self.assertRaises(AccessError) as error:
            self.access.issue(Actor('alice', 'alice'), 'win-server', transport='rdp')
        self.assertNotIn('PRIVATE-TARGET-PASSWORD', str(error.exception))
        self.assertEqual(list(self.access.credential_directory.iterdir()), [])
        self.assertEqual(self.access.sweep(), 0)

    def test_legacy_target_only_policy_cannot_silently_authorize_all_windows_transports(self):
        self.permissions = {'role:Racker': ['win-server']}
        self.access = self.coordinator()
        with self.assertRaises(AccessError) as error:
            self.issue()
        self.assertEqual(error.exception.status_code, 403)

    def test_mixed_os_policy_filters_linux_roles_and_keeps_personal_override_denial(self):
        self.permissions = {'role:Racker': {'linux-server': ['standard', 'admin'], 'win-server': ['ssh', 'rdp']},
                            'restricted': {'linux-server': ['standard']}, 'legacy': ['linux-server']}
        self.access = self.coordinator()
        self.assertEqual(self.issue()['state'], 'active')
        for actor_id in ('restricted', 'legacy'):
            with self.assertRaises(AccessError) as error:
                self.issue(actor_id)
            self.assertEqual(error.exception.status_code, 403)
        self.access = self.coordinator(inventory={})
        self.assertEqual(self.access.sweep(), 0)

    def test_invalid_local_accounts_and_unverified_rdp_are_rejected(self):
        for username in ('Administrator', 'administrator', 'DOMAIN\\latch', 'latch@example.test', '.\\latch', 'Guest', ''):
            with self.subTest(username=username), self.assertRaises(ValueError):
                replace(self.target, username=username)
        for field in ('verify_tls', 'nla'):
            for value in (False, None, 'true'):
                transports = json.loads(json.dumps(self.target.transports))
                transports['rdp'][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    replace(self.target, transports=transports)
        with self.assertRaises(ValueError):
            replace(self.target, transports={'rdp': {'host': 'win.example.test:3389', 'port': 3389,
                                                    'verify_tls': True, 'nla': True}})
        with self.assertRaises(ValueError):
            replace(self.target, transports={'rdp': dict(self.target.transports['rdp'], domain='EXAMPLE')})

    def test_protected_secret_rejects_world_readable_symlink_and_nonregular_files(self):
        self.assertEqual(read_protected_secret(self.secret), 'Upstream-Private-Password!7')
        self.secret.chmod(0o644)
        with self.assertRaises(AccessError):
            read_protected_secret(self.secret)
        self.secret.chmod(0o600)
        link = self.root / 'secret-link'
        link.symlink_to(self.secret)
        with self.assertRaises(AccessError):
            read_protected_secret(link)
        with self.assertRaises(AccessError):
            read_protected_secret(self.root)

    def test_protected_secret_rejects_control_characters(self):
        for character in ('\x00', '\n', '\r', '\t', '\x7f'):
            self.secret.write_text('Private' + character + 'Password!7')
            with self.subTest(character=repr(character)), self.assertRaises(AccessError):
                read_protected_secret(self.secret)


class WindowsAcceptanceCleanup(unittest.TestCase):
    def test_incomplete_final_cleanup_fails_acceptance(self):
        from tests.live_windows_gateway import Harness
        harness = object.__new__(Harness)
        harness.args = SimpleNamespace(untrusted_rdp_target=None, wrong_password_target=None)
        harness.grants = [{'grant_id': 'test-grant'}]
        process = Mock()
        process.poll.return_value = None
        harness.processes, harness.checks, harness.pending = [process], [], []
        for operation in ('platform', 'ssh_overlap', 'ssh_lifetime', 'rdp_lifetime', 'negative_rdp', 'direct_denial'):
            setattr(harness, operation, Mock())
        harness.revoke = Mock(side_effect=RuntimeError('upstream-sensitive-response'))
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error), self.assertRaisesRegex(RuntimeError, 'cleanup remains incomplete'):
            harness.run()
        process.terminate.assert_called_once()
        self.assertIn('test-grant', error.getvalue())
        self.assertNotIn('upstream-sensitive-response', output.getvalue() + error.getvalue())


class WindowsGatewayTests(unittest.TestCase):
    setUp = WindowsGrants.setUp
    coordinator = WindowsGrants.coordinator

    def fake_api(self):
        api, calls = Mock(), []
        def request(method, path, data=None):
            calls.append((method, path, data))
            if path == '/secret-backends':
                return [{'id': 'bao', 'name': 'latch-openbao'}]
            if path.endswith('/health'):
                return {}
            if path == '/parameters':
                return {'recordings_enable': True, 'ssh_host_key_verification': 'AutoReject'}
            if method == 'GET' and (path in ('/roles', '/ssh/known-hosts') or path.endswith('/roles')):
                return []
            return {'id': 'id'}
        api.request.side_effect = request
        return api, calls

    def test_native_rdp_uses_verified_tls_nla_and_distinct_gateway_password(self):
        api, calls = self.fake_api()
        WindowsGateway(api).provision('latch-windows-' + 'a' * 32, self.target, 'rdp', None,
                                      '2030-01-01T00:00:00Z', gateway_password='Viewer-Password!9', upstream_username='latch_access', upstream_password='Temporary-Upstream-Private!7')
        options = next(data['options'] for method, path, data in calls if method == 'POST' and path == '/targets')
        self.assertEqual(options, {'kind': 'Rdp', 'host': 'win.example.test', 'port': 3389,
                                  'username': 'latch_access', 'domain': None, 'kdc_url': None,
                                  'verify_tls': True, 'tls_security': 'Tls12', 'compression': 'remotefx', 'interactive_logon': False,
                                  'auth': {'kind': 'Password', 'password': 'Temporary-Upstream-Private!7'}})
        viewer = next(data for method, path, data in calls if path.endswith('/credentials/passwords'))
        self.assertEqual(viewer, {'password': 'Viewer-Password!9'})
        self.assertFalse(any('/public-keys' in path for method, path, data in calls))
        self.assertIn(('POST', '/users/id/roles/id', {'expires_at': '2030-01-01T00:00:00Z'}), calls)

    def test_ssh_pins_target_and_uses_actor_public_key_without_viewer_password(self):
        api, calls = self.fake_api()
        WindowsGateway(api).provision('latch-windows-' + 'b' * 32, self.target, 'ssh', self.key,
                                      '2030-01-01T00:00:00Z')
        options = next(data['options'] for method, path, data in calls if path == '/targets')
        self.assertEqual(options['kind'], 'Ssh')
        self.assertEqual(options['username'], 'latch_access')
        self.assertEqual(options['auth'], {'kind': 'Certificate', 'backend': 'latch-openbao', 'mount': 'ssh-client-signer', 'role': 'latch-warpgate'})
        pin_index = next(i for i, (method, path, _) in enumerate(calls) if method == 'POST' and path == '/ssh/known-hosts')
        target_index = next(i for i, (method, path, _) in enumerate(calls) if path == '/targets')
        self.assertLess(pin_index, target_index)
        self.assertFalse(any('/passwords' in path for method, path, data in calls))

    def test_changed_ssh_pin_and_unprotected_secret_fail_before_admission_creation(self):
        api, calls = self.fake_api()
        original = api.request.side_effect
        def request(method, path, data=None):
            if path == '/ssh/known-hosts' and method == 'GET':
                return [{'host': 'win.example.test', 'port': 22, 'key_type': 'ssh-ed25519', 'key_base64': 'WRONG'}]
            return original(method, path, data)
        api.request.side_effect = request
        with self.assertRaises(AccessError):
            WindowsGateway(api).provision('latch-windows-' + 'f' * 32, self.target, 'ssh', self.key,
                                          '2030-01-01T00:00:00Z')
        self.assertFalse(any(method == 'POST' and path in ('/users', '/roles', '/targets') for method, path, data in calls))
        self.secret.chmod(0o644)
        with self.assertRaises(AccessError):
            WindowsGateway(api).provision('latch-windows-' + 'f' * 32, self.target, 'rdp', None,
                                          '2030-01-01T00:00:00Z', gateway_password='Viewer!Password7')

    def test_cleanup_attempts_every_session_even_if_one_close_fails(self):
        api, calls = Mock(), []
        def request(method, path, data=None):
            calls.append((method, path))
            if path.startswith('/sessions?'):
                return {'items': [{'id': 'failed'}, {'id': 'must-close'}]}
            if path == '/sessions/failed/close':
                raise RuntimeError('private HTTP 403')
            return []
        api.request.side_effect = request
        with self.assertRaises(AccessError):
            WindowsGateway(api).cleanup('latch-windows-' + 'e' * 32)
        self.assertIn(('POST', '/sessions/must-close/close'), calls)

    def test_cleanup_closes_admission_before_sessions_and_preserves_user_on_failed_close(self):
        name = 'latch-windows-' + 'c' * 32
        api, calls, failed = Mock(), [], [True]
        def request(method, path, data=None):
            calls.append((method, path, data))
            if path == '/targets':
                return [{'id': 'target', 'name': name, 'options': {'kind': 'Rdp', 'host': 'win.example.test', 'port': 3389}}]
            if path.startswith('/sessions?'):
                return {'items': [{'id': 'session'}]}
            if path == '/sessions/session/close' and failed[0]:
                raise RuntimeError('PRIVATE-PASSWORD HTTP 403')
            if path == '/users':
                return [{'id': 'user', 'username': name}]
            if path == '/roles':
                return [{'id': 'role', 'name': name}]
            if path.endswith('/roles'):
                return [{'id': 'binding'}]
            return None
        api.request.side_effect = request
        gateway = WindowsGateway(api)
        with self.assertRaises(AccessError):
            gateway.cleanup(name)
        self.assertNotIn(('DELETE', '/users/user', None), calls)
        admission = calls.index(('DELETE', '/targets/target/roles/binding', None))
        closing = calls.index(('POST', '/sessions/session/close', None))
        self.assertLess(admission, closing)
        failed[0] = False
        gateway.cleanup(name)
        self.assertIn(('DELETE', '/users/user', None), calls)

    def test_cleanup_rejects_unowned_names_and_preserves_shared_ssh_pin(self):
        api, calls = Mock(), []
        gateway = WindowsGateway(api)
        with self.assertRaises(AccessError):
            gateway.cleanup('latch-server-' + 'a' * 32)
        api.request.assert_not_called()
        name = 'latch-windows-' + 'd' * 32
        def request(method, path, data=None):
            calls.append((method, path))
            if path == '/targets':
                return [{'id': value, 'name': value, 'options': {'kind': 'Ssh', 'host': 'win.example.test', 'port': 22}}
                        for value in (name, 'operator-owned')]
            if path.startswith('/sessions?'):
                return {'items': []}
            return []
        api.request.side_effect = request
        gateway.cleanup(name)
        self.assertFalse(any(method == 'DELETE' and path.startswith('/targets/') for method, path in calls))


@unittest.skipUnless(shutil.which('pwsh'), 'PowerShell is required to execute bootstrap validation')
class WindowsBootstrapValidation(unittest.TestCase):
    def powershell(self, source, **environment):
        script = Path(__file__).resolve().parents[1] / 'scripts/windows/bootstrap.ps1'
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-Command',
                               '$ErrorActionPreference="Stop"; . $env:LATCH_WINDOWS_BOOTSTRAP; ' + source],
                              cwd=directory.name,
                              env={**os.environ, 'LATCH_WINDOWS_BOOTSTRAP': str(script), **environment},
                              capture_output=True, text=True, timeout=15)

    def test_firewall_port_filter_detects_ranges_and_transport(self):
        cases = [
            ('TCP', ['20-30'], True), ('6', ['3000-4000'], False),
            ('Any', ['1-65535'], True), ('256', ['22-22'], True),
            ('TCP', ['3389-3390'], False), ('TCP', ['3000-3389'], False),
            ('TCP', ['80, 20-30'], True), ('TCP', ['80', '3000-4000'], False),
            ('TCP', ['any'], True), ('TCP', ['22'], True), ('TCP', ['3389'], False),
            ('TCP', ['1-21', '23-3388', '3390-65535'], False),
            ('TCP', ['80', '443'], False), ('UDP', ['20-30', '3000-4000', 'Any'], False),
            ('17', ['22', '3389'], False),
        ]
        source = '''$result = foreach ($case in (ConvertFrom-Json $env:LATCH_FIREWALL_CASES)) {
            Test-LatchAccessPortFilter -PortFilter ([pscustomobject]@{ Protocol=$case[0]; LocalPort=$case[1] })
        }; ConvertTo-Json -Compress -InputObject @($result)'''
        result = self.powershell(source, LATCH_FIREWALL_CASES=json.dumps(cases))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [case[2] for case in cases])

    def test_firewall_audit_rejects_other_rules_with_intersecting_ranges(self):
        source = '''
        function Get-NetFirewallRule { param($Enabled, $Direction, $Action)
            [pscustomobject]@{Name=$env:LATCH_RULE_NAME; Filter=[pscustomobject]@{
                Protocol='TCP'; LocalPort=@($env:LATCH_LOCAL_PORT) }}
        }
        function Get-NetFirewallPortFilter {
            [CmdletBinding()] param([Parameter(ValueFromPipeline)]$InputObject)
            process { $InputObject.Filter }
        }
        Assert-LatchFirewallRules
        '''
        for name, port, allowed in (('Other-SSH', '20-30', False), ('Other-RDP', '3000-4000', True),
                                    ('Other-Web', '80-443', True), ('Latch-Windows-SSH', '22', True),
                                    ('Latch-Windows-RDP', '3389', True)):
            with self.subTest(name=name, port=port):
                result = self.powershell(source, LATCH_RULE_NAME=name, LATCH_LOCAL_PORT=port)
                self.assertEqual(result.returncode == 0, allowed, result.stderr)
                if not allowed:
                    self.assertIn('Review additional inbound rules', result.stderr)

    def validate(self, product_type, domain_role, architecture='64-bit'):
        script = Path(__file__).resolve().parents[1] / 'scripts/windows/bootstrap.ps1'
        source = ('$ErrorActionPreference="Stop"; . $env:LATCH_WINDOWS_BOOTSTRAP; Assert-LatchWindowsServer '
                  '-OperatingSystem ([pscustomobject]@{ProductType=' + str(product_type)
                  + ';OSArchitecture="' + architecture + '"}) '
                  '-ComputerSystem ([pscustomobject]@{DomainRole=' + str(domain_role) + '})')
        # Paths pass as arguments, never interpolated into PowerShell source.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-Command', source], cwd=directory.name,
                              env={**os.environ, 'LATCH_WINDOWS_BOOTSTRAP': str(script)},
                              capture_output=True, text=True, timeout=15)

    def test_domain_controllers_and_client_os_fail_before_bootstrap(self):
        for product_type, domain_role in ((2, 4), (2, 5), (3, 5), (1, 1)):
            with self.subTest(product_type=product_type, domain_role=domain_role):
                result = self.validate(product_type, domain_role)
                self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.validate(3, 2).returncode, 0)
        self.assertEqual(self.validate(3, 3).returncode, 0)
        self.assertNotEqual(self.validate(3, 2, '32-bit').returncode, 0)


if __name__ == '__main__':
    unittest.main()

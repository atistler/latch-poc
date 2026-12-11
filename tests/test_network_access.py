"""Network strategies validate trusted intent and keep direct access mutation-free."""
from dataclasses import asdict, replace
import json
import sqlite3
import unittest
from unittest.mock import Mock

from latch_api.identity import Actor
from latch_api.network_access import DirectNetwork, NetworkAccess, NetworkPath, NeutronDnat
from latch_api.server_access import LinuxTarget, OpenStackLinuxTarget
from tests import test_server_access as linux_fixtures
from tests import test_windows_network as windows_fixtures
from tests import test_server_openstack as openstack_fixtures


class NetworkStrategies(unittest.TestCase):
    def managed(self, **changes):
        fields = dict(strategy='neutron_dnat', host='100.64.10.120', port=22001,
                      internal_port=22, server_id='11111111-1111-1111-1111-111111111111',
                      project_id='22222222-2222-2222-2222-222222222222',
                      port_id='33333333-3333-3333-3333-333333333333',
                      floating_ip_id='44444444-4444-4444-4444-444444444444',
                      security_group_id='55555555-5555-5555-5555-555555555555',
                      internal_ip='192.168.20.15')
        return NetworkPath(**dict(fields, **changes))

    def test_direct_does_not_call_neutron_backend(self):
        backend = Mock()
        path = NetworkPath('direct', 'server.example.test', 22)
        access = NetworkAccess(backend)
        access.ensure(path)
        access.remove(path)
        backend.assert_not_called()
        self.assertEqual(backend.mock_calls, [])
        DirectNetwork().ensure(path)

    def test_neutron_delegates_validated_typed_path(self):
        backend = Mock()
        path = self.managed()
        access = NetworkAccess(backend)
        access.ensure(path)
        access.remove(path)
        backend.ensure.assert_called_once_with(path)
        backend.remove.assert_called_once_with(path)

    def test_unknown_or_incomplete_strategy_rejected_before_backend_call(self):
        for fields in ({'strategy': 'nsx'}, {'strategy': 'neutron_dnat'},
                       {'strategy': 'direct', 'project_id': '22222222-2222-2222-2222-222222222222'},
                       {'strategy': 'direct', 'port': True}, {'strategy': 'direct', 'host': 'bad host'},
                       {'strategy': 'direct', 'server_id': 123}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                NetworkPath(**dict(dict(strategy='direct', host='server.test', port=22), **fields))
        with self.assertRaises(ValueError):
            self.managed(host='server.test')
        with self.assertRaises(ValueError):
            self.managed(internal_ip='bad')
        with self.assertRaises(ValueError):
            DirectNetwork().ensure(self.managed())
        with self.assertRaises(ValueError):
            NeutronDnat(Mock()).ensure(NetworkPath('direct', 'server.test', 22))

    def test_unavailable_neutron_backend_does_not_silently_use_direct(self):
        with self.assertRaisesRegex(Exception, 'unavailable'):
            NetworkAccess().ensure(self.managed())

    def test_typed_paths_preserve_real_neutron_forwarding_and_security_ownership(self):
        fixture = openstack_fixtures.OpenStackContract('runTest')
        fixture.setUp()
        access = NetworkAccess(fixture.adapter)
        ssh = NetworkPath('neutron_dnat', **vars(fixture.server))
        rdp = replace(ssh, port=23389, internal_port=3389)
        access.ensure(ssh)
        access.ensure(rdp)
        self.assertEqual({(f['external_port'], f['internal_port']) for f in fixture.forwardings},
                         {(22001, 22), (23389, 3389)})
        access.remove(rdp)
        self.assertEqual([(f['external_port'], f['internal_port']) for f in fixture.forwardings], [(22001, 22)])
        # An operator's existing SSH security rule is never adopted or removed.
        access.remove(ssh)
        self.assertEqual(fixture.forwardings, [])
        self.assertEqual(len(fixture.rules), 1)
        self.assertEqual(fixture.rules[0]['description'], '')


class LinuxDirectNetwork(unittest.TestCase):
    setUp = linux_fixtures.ServerGrants.setUp
    coordinator = linux_fixtures.ServerGrants.coordinator
    issue = linux_fixtures.ServerGrants.issue

    def test_direct_linux_temporary_account_lifecycle_without_openstack(self):
        self.server = LinuxTarget(host='physical.example.test', port=22,
                                  host_public_key=self.key, network_strategy='direct')
        self.access = self.coordinator()
        grant = self.issue()
        self.assertEqual(grant['state'], 'active')
        self.accounts.ensure.assert_called_once()
        self.network.ensure.assert_not_called()
        # Cleanup must use the stored direct path after inventory removal/restart.
        self.access.inventory.clear()
        self.assertEqual(self.access.revoke('alice', grant['grant_id'])['state'], 'revoked')
        self.accounts.release.assert_called_once()
        self.network.remove.assert_not_called()
        self.assertIs(OpenStackLinuxTarget, LinuxTarget)

    def test_direct_identity_is_stable_and_configured_identity_is_preserved(self):
        first = LinuxTarget(host='physical.example.test', port=22, host_public_key=self.key,
                            network_strategy='direct')
        self.assertEqual(first.server_id, LinuxTarget(**asdict(first)).server_id)
        other_key = self.key + ' comment'
        self.assertEqual(first.server_id, replace(first, host_public_key=other_key).server_id)
        self.assertNotEqual(first.server_id, LinuxTarget(host=first.host, port=2222,
                           host_public_key=self.key, network_strategy='direct').server_id)
        self.assertEqual(replace(first, server_id=self.server.server_id).server_id, self.server.server_id)

    def test_direct_rejects_mixed_nova_intent_and_unknown_strategy(self):
        for changes in ({'network_strategy': 'direct'}, {'network_strategy': 'nsx'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.server, **changes)
        with self.assertRaises(ValueError):
            LinuxTarget(host='physical.test', port=22, host_public_key=self.key)
        self.assertEqual(self.network.mock_calls, [])

    def test_direct_account_cleanup_failure_retries_without_neutron_after_restart(self):
        self.server = LinuxTarget(host='physical.example.test', host_public_key=self.key,
                                  network_strategy='direct')
        self.access = self.coordinator()
        grant = self.issue()
        self.accounts.release.side_effect = RuntimeError('offline')
        with self.assertLogs('uvicorn.error', level='WARNING'):
            self.assertEqual(self.access.revoke('alice', grant['grant_id'])['state'], 'cleanup_pending')
        self.access = self.coordinator()
        self.access.inventory.clear()
        self.accounts.release.side_effect = None
        self.access.sweep()
        self.assertEqual(self.access.get('alice', grant['grant_id'])['state'], 'revoked')
        self.assertEqual(self.network.mock_calls, [])

    def test_legacy_neutron_snapshot_without_strategy_still_cleans_original_path(self):
        grant = self.issue()
        with sqlite3.connect(self.path) as db:
            snapshot = json.loads(db.execute('SELECT target_json FROM server_grants').fetchone()[0])
            snapshot.pop('network_strategy')
            db.execute('UPDATE server_grants SET target_json=?', (json.dumps(snapshot),))
        self.access = self.coordinator()
        self.access.inventory.clear()
        self.access.revoke('alice', grant['grant_id'])
        self.network.remove.assert_called_once_with(self.server.network_path())


class WindowsNetworkStrategies(unittest.TestCase):
    setUp = windows_fixtures.WindowsNetwork.setUp
    coordinator = windows_fixtures.WindowsNetwork.coordinator

    def test_explicit_strategy_selects_direct_or_neutron_and_rejects_mismatch(self):
        self.assertEqual(replace(self.target, network_strategy='neutron_dnat').network_path('rdp').strategy,
                         'neutron_dnat')
        for changes in ({'network_strategy': 'direct'}, {'network_strategy': 'nsx'},
                        {'network_strategy': ''},
                        {'network': None, 'network_strategy': 'neutron_dnat'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.target, **changes)
        target = replace(self.target, network=None, network_strategy='direct')
        self.assertEqual(target.network_path('ssh').strategy, 'direct')
        self.access = self.coordinator({'win-server': target})
        grant = self.access.issue(Actor('alice', 'Alice'), 'win-server', transport='rdp')
        self.access.revoke('alice', grant['grant_id'])
        self.assertEqual(self.network.mock_calls, [])


if __name__ == '__main__':
    unittest.main()

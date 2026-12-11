"""Windows grants share durable Nova/Neutron paths across SSH/RDP admissions."""
from dataclasses import replace
import unittest
from unittest.mock import Mock

from latch_api.device_access import AccessError
from latch_api.windows_access import WindowsTargetAccess
from latch_api.windows_accounts import WindowsRdpUnavailable
from latch_api.identity import Actor
from tests import test_windows_access as fixtures


class WindowsNetwork(unittest.TestCase):
    def setUp(self):
        fixtures.WindowsGrants.setUp(self)
        self.actor = Actor('alice', 'Alice')
        self.network = Mock()
        self.target = replace(self.target, network={
            'server_id': '11111111-1111-1111-1111-111111111111',
            'project_id': '22222222-2222-2222-2222-222222222222',
            'port_id': '33333333-3333-3333-3333-333333333333',
            'floating_ip_id': '44444444-4444-4444-4444-444444444444',
            'security_group_id': '55555555-5555-5555-5555-555555555555',
            'internal_ip': '192.168.20.16'}, transports={
                key: dict(endpoint, host='100.64.10.121', port=22002 if key == 'ssh' else 23389)
                for key, endpoint in self.target.transports.items()})
        self.access = self.coordinator()

    def coordinator(self, inventory=None):
        return WindowsTargetAccess(self.path, {'win-server': self.target} if inventory is None else inventory,
            self.permissions, self.gateway, self.connection, clock=lambda: self.now,
            accounts=self.accounts, network=getattr(self, 'network', None))

    def test_rdp_opens_management_then_desktop_and_cleanup_closes_network_last(self):
        order = Mock()
        order.attach_mock(self.network, 'network')
        order.attach_mock(self.accounts, 'accounts')
        order.attach_mock(self.gateway, 'gateway')
        grant = self.access.issue(self.actor, 'win-server', transport='rdp')
        paths = [call.args[0] for call in self.network.ensure.call_args_list]
        self.assertEqual([(p.port, p.internal_port) for p in paths], [(22002, 22), (23389, 3389)])
        names = [call[0] for call in order.mock_calls]
        self.assertEqual(names, ['network.ensure', 'accounts.check_rdp', 'network.ensure', 'accounts.ensure', 'gateway.provision'])
        order.reset_mock()
        self.access.revoke('alice', grant['grant_id'])
        self.assertEqual([call[0] for call in order.mock_calls],
                         ['gateway.cleanup', 'accounts.release', 'network.remove', 'network.remove'])
        self.assertEqual([call.args[0].internal_port for call in self.network.remove.call_args_list], [3389, 22])

    def test_unready_rdp_reports_reason_and_cleans_management_path_without_admission(self):
        self.accounts.check_rdp.side_effect = WindowsRdpUnavailable('RDP is not enabled on the target server', 409)
        with self.assertRaisesRegex(WindowsRdpUnavailable, '^RDP is not enabled on the target server$'):
            self.access.issue(self.actor, 'win-server', transport='rdp')
        self.assertEqual([call.args[0].internal_port for call in self.network.ensure.call_args_list], [22])
        self.gateway.provision.assert_not_called()
        self.accounts.ensure.assert_not_called()
        self.assertEqual(list(self.access.credential_directory.iterdir()), [])
        self.assertEqual([call.args[0].internal_port for call in self.network.remove.call_args_list], [3389, 22])
        with self.access._db() as db:
            self.assertEqual(db.execute('SELECT state FROM windows_grants').fetchone()['state'], 'revoked')
        self.accounts.check_rdp.reset_mock()
        self.access.issue(self.actor, 'win-server', public_key=self.key)
        self.accounts.check_rdp.assert_not_called()

    def test_unready_rdp_preserves_existing_ssh_peer_and_actor_password(self):
        ssh = self.access.issue(self.actor, 'win-server', public_key=self.key)
        password = self.access._actor_password(self.target, self.actor.actor_id)
        secret = self.access._actor_password_path(self.target, self.actor.actor_id)
        self.accounts.reset_mock()
        self.gateway.reset_mock()
        self.network.reset_mock()
        self.accounts.check_rdp.side_effect = WindowsRdpUnavailable('RDP is not configured correctly on the target server', 409)
        with self.assertRaisesRegex(WindowsRdpUnavailable, '^RDP is not configured correctly on the target server$'):
            self.access.issue(self.actor, 'win-server', transport='rdp')
        self.assertEqual(self.access.get(self.actor.actor_id, ssh['grant_id'])['state'], 'active')
        self.assertEqual(secret.read_text(), password)
        self.accounts.ensure.assert_not_called()
        self.gateway.provision.assert_not_called()
        self.assertEqual(self.accounts.release.call_count, 1)
        rejected = self.accounts.release.call_args.args[1]
        self.assertEqual(rejected['transport'], 'rdp')
        self.assertNotEqual(rejected['grant_id'], ssh['grant_id'])
        self.assertEqual([call.args[0].internal_port for call in self.network.remove.call_args_list], [3389])
        self.assertEqual([call.args[0].internal_port for call in self.network.ensure.call_args_list], [22])

    def test_shared_paths_remain_until_last_transport_lease_ends(self):
        ssh = self.access.issue(Actor('alice', 'Alice'), 'win-server', public_key=self.key)
        first, second = [self.access.issue(self.actor, 'win-server', transport='rdp') for _ in range(2)]
        self.access.revoke('alice', first['grant_id'])
        self.network.remove.assert_not_called()
        self.access.revoke('alice', second['grant_id'])
        self.assertEqual([c.args[0].internal_port for c in self.network.remove.call_args_list], [3389])
        self.access.revoke('alice', ssh['grant_id'])
        self.assertEqual([c.args[0].internal_port for c in self.network.remove.call_args_list], [3389, 22])

    def test_pending_account_cleanup_holds_network_and_retries_from_snapshot(self):
        grant = self.access.issue(self.actor, 'win-server', transport='rdp')
        self.accounts.release.side_effect = RuntimeError('offline')
        with self.assertLogs('uvicorn.error', level='WARNING'):
            self.access.revoke('alice', grant['grant_id'])
        self.network.remove.assert_not_called()
        self.access = self.coordinator(inventory={})
        self.accounts.release.side_effect = None
        self.access.sweep()
        self.assertEqual(self.access.get('alice', grant['grant_id'])['state'], 'revoked')
        self.assertEqual(self.network.remove.call_count, 2)

    def test_network_failures_are_durable_cleanup_and_block_new_admission(self):
        self.network.ensure.side_effect = RuntimeError('private-response')
        with self.assertRaises(AccessError):
            self.access.issue(self.actor, 'win-server', transport='rdp')
        self.gateway.provision.assert_not_called()
        self.accounts.ensure.assert_not_called()
        self.network.ensure.side_effect = None
        grant = self.access.issue(self.actor, 'win-server', transport='rdp')
        self.network.remove.side_effect = RuntimeError('private-response')
        with self.assertLogs('uvicorn.error', level='WARNING'):
            self.assertEqual(self.access.revoke('alice', grant['grant_id'])['state'], 'cleanup_pending')
        self.network.remove.side_effect = None
        self.assertEqual(self.access.sweep(), 1)

    def test_alias_conflicts_and_stale_network_coordinates_are_rejected(self):
        changed = replace(self.target, transports={key: dict(value, port=value['port']+1)
                                                   for key, value in self.target.transports.items()})
        with self.assertRaises(ValueError):
            self.coordinator({'win-server': self.target, 'alias': changed})
        self.access.issue(Actor('alice', 'Alice'), 'win-server', public_key=self.key)
        self.network.ensure.reset_mock()
        self.access = self.coordinator({'win-server': changed})
        with self.assertRaises(AccessError):
            self.access.issue(Actor('alice', 'Alice'), 'win-server', public_key=self.key)
        self.network.ensure.assert_not_called()

    def test_managed_network_requires_adapter(self):
        self.access.network = None
        with self.assertRaises(AccessError):
            self.access.issue(self.actor, 'win-server', transport='rdp')
        self.gateway.provision.assert_not_called()

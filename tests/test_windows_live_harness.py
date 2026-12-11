"""Offline regressions for the opt-in Windows acceptance assertions."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tests.live_windows_gateway import Harness, authenticated_username


class WindowsLiveHarness(unittest.TestCase):
    def test_username_comes_from_validated_identity_and_windows_normalization(self):
        token_client = SimpleNamespace(internal_token=Mock(return_value='private-token'))
        with patch.dict('sys.modules', {'identity_client': token_client}), \
             patch('latch_api.identity.RackspaceIdentity') as identity:
            identity.return_value.return_value = SimpleNamespace(actor_id='immutable', name='Alice Smith')
            self.assertEqual(authenticated_username(), 'alice-smith')
            identity.return_value.assert_called_once_with('private-token')
            identity.return_value.side_effect = RuntimeError('private-token upstream response')
            with self.assertRaisesRegex(RuntimeError, '^Could not validate the authenticated Windows acceptance actor$'):
                authenticated_username()

    def harness(self):
        harness = object.__new__(Harness)
        harness.args = SimpleNamespace(expected_platform='any', expected_architecture='any')
        harness.target = {'username': 'latch_access'}
        harness.expected_username = 'alice-smith'
        harness.checks = []
        harness.issue = Mock(side_effect=[{'grant_id': str(index)} for index in range(4)])
        harness.revoke = Mock()
        harness.ssh = Mock(return_value=['never-execute-network'])
        return harness

    def platform(self, username):
        import json
        return SimpleNamespace(returncode=0, stdout=json.dumps({
            'product_type': 3, 'domain_role': 3, 'architecture': '64-bit',
            'build_number': '20348', 'processor_architecture': 9,
            'administrator': False, 'username': username, 'nla': True, 'tls': True}))

    def test_platform_compares_authenticated_actor_username_and_rejects_standing_account(self):
        for username, accepted in (('Alice-Smith', True), ('latch_access', False), ('Administrator', False)):
            with self.subTest(username=username):
                harness = self.harness()
                with patch('tests.live_windows_gateway.subprocess.run', return_value=self.platform(username)):
                    if accepted:
                        with patch('builtins.print'):
                            harness.platform()
                        harness.revoke.assert_called_once()
                    else:
                        with self.assertRaises(RuntimeError):
                            harness.platform()

    def test_overlap_checks_peer_survival_and_new_sid_after_last_release(self):
        harness = self.harness()
        harness.account_identity = Mock(side_effect=['S-1-5-21-1-2-3-1000'] * 3 + ['S-1-5-21-1-2-3-1001'])
        harness.ssh_overlap()
        self.assertEqual(harness.revoke.call_count, 3)
        self.assertEqual(harness.account_identity.call_count, 4)
        self.assertTrue(harness.checks)

    def test_overlap_rejects_changed_peer_or_reused_sid(self):
        for sids in (['same', 'different'], ['same', 'same', 'different'], ['same'] * 4):
            with self.subTest(sids=sids):
                harness = self.harness()
                harness.account_identity = Mock(side_effect=sids)
                with self.assertRaises(RuntimeError):
                    harness.ssh_overlap()
                self.assertFalse(harness.checks)


if __name__ == '__main__':
    unittest.main()

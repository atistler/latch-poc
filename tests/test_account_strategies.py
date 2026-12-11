"""Account strategy boundaries delegate without exposing backend credentials."""
import unittest
from unittest.mock import Mock


class AccountStrategies(unittest.TestCase):
    def test_local_account_management_uses_helper_lease_operations(self):
        from latch_api.account_strategies import LocalAccountManagement
        backend = Mock()
        strategy = LocalAccountManagement(backend)
        target, lease = object(), {'grant_id': 'lease'}
        self.assertIs(strategy.ensure(target, lease), backend.ensure.return_value)
        self.assertIs(strategy.release(target, lease), backend.release.return_value)
        backend.ensure.assert_called_once_with(target, lease)
        backend.release.assert_called_once_with(target, lease)
        self.assertIs(strategy.check_rdp(target), backend.check_rdp.return_value)
        backend.check_rdp.assert_called_once_with(target)
        self.assertEqual(strategy.name, 'local')

    def test_ldap_account_management_preserves_lease_and_revokes_exact_id(self):
        from latch_api.account_strategies import LDAPAccountManagement
        backend = Mock()
        strategy = LDAPAccountManagement(backend)
        self.assertIs(strategy.issue('readonly'), backend.issue.return_value)
        self.assertIs(strategy.revoke('lease-id'), backend.revoke.return_value)
        backend.issue.assert_called_once_with('readonly')
        backend.revoke.assert_called_once_with('lease-id')
        self.assertEqual(strategy.name, 'ldap')

    def test_strategy_repr_never_evaluates_backend_repr(self):
        from latch_api.account_strategies import LDAPAccountManagement, LocalAccountManagement
        class Backend:
            def __repr__(self):
                raise AssertionError('backend representation may contain secrets')
        for strategy in (LDAPAccountManagement(Backend()), LocalAccountManagement(Backend())):
            self.assertNotIn('Backend', repr(strategy))


if __name__ == '__main__':
    unittest.main()

"""New target inventories default to temporary accounts without changing legacy intent."""
import sys
from pathlib import Path
import unittest

from latch_api.inventory import migrate_inventory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from server_integration import migrate_inventory as migrate_client_inventory


class InventoryAccountDefaults(unittest.TestCase):
    def test_new_linux_target_has_no_native_login_default(self):
        for migrate in (lambda value: migrate_inventory(value, 'linux'), migrate_client_inventory):
            with self.subTest(migrate=migrate):
                target = migrate({'targets': {'physical': {'network_strategy': 'direct'}}})['targets']['physical']
                self.assertEqual(target['username'], '')
                self.assertNotEqual(target.get('account_mode'), 'legacy')

    def test_legacy_collections_preserve_native_account_intent(self):
        for collection in ('vms', 'servers', 'accounts'):
            target = migrate_inventory({collection: {'legacy': {}}}, 'linux')['targets']['legacy']
            self.assertEqual((target['username'], target['account_mode']), ('ubuntu', 'legacy'))

    def test_explicit_canonical_legacy_login_is_preserved(self):
        target = migrate_inventory({'targets': {'legacy': {'username': 'ubuntu'}}}, 'linux')['targets']['legacy']
        self.assertEqual((target['username'], target['account_mode']), ('ubuntu', 'legacy'))


if __name__ == '__main__':
    unittest.main()

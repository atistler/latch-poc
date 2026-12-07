"""Nova vendor data carries platform SSH trust without tenant user data."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

from latch_common.cloud_init import cloud_config


class VendorData(unittest.TestCase):
    def test_cli_wraps_cloud_config_in_nova_vendor_data(self):
        with tempfile.TemporaryDirectory() as directory:
            ca = Path(directory) / 'ca.pub'
            ca.write_text('ssh-ed25519 test-ca\n')
            result = subprocess.check_output(
                ['python3', str(ROOT / 'guest/target-cloud-init.py'), str(ca)], text=True)
        vendor = json.loads(result)
        payload = vendor['cloud-init']
        self.assertTrue(payload.startswith('#cloud-config\n'))
        config = json.loads(payload.split('\n', 1)[1])
        files = {item['path']: item for item in config['write_files']}
        self.assertEqual(files['/etc/ssh/latch-user-ca.pub']['content'], 'ssh-ed25519 test-ca\n')
        self.assertIn('TrustedUserCAKeys', files['/etc/ssh/sshd_config.d/00-latch-certificates.conf']['content'])

    def test_provision_does_not_submit_user_data(self):
        provision = (ROOT / 'guest/provision.sh').read_text()
        self.assertNotIn('--user-data', provision)
        self.assertIn('vendor-data-configure.sh', provision)

    def test_platform_installs_locked_management_account_and_complete_helper(self):
        config = cloud_config('ssh-ed25519 test-ca')
        users = {user['name']: user for user in config['users'] if isinstance(user, dict)}
        self.assertEqual(set(users), {'latch'})
        self.assertTrue(users['latch']['lock_passwd'])
        self.assertNotIn('sudo', users['latch'])
        files = {item['path']: item for item in config['write_files']}
        helper = files['/usr/local/libexec/latch-accounts']
        self.assertEqual(helper['permissions'], '0755')
        self.assertEqual(helper['content'], (ROOT / 'latch_common/account_helper.py').read_text())
        compile(helper['content'], 'rendered-helper', 'exec')
        sudo = files['/etc/sudoers.d/latch-accounts']
        self.assertEqual(sudo['permissions'], '0440')
        self.assertIn('/usr/local/libexec/latch-accounts ""', sudo['content'])
        self.assertNotIn('NOPASSWD: ALL', sudo['content'])

    def test_ssh_admission_checks_grant_key_id_and_restricts_bootstrap(self):
        config = cloud_config('ssh-ed25519 test-ca')
        files = {item['path']: item for item in config['write_files']}
        policy = files['/etc/ssh/sshd_config.d/00-latch-certificates.conf']['content']
        self.assertIn('DenyUsers root admin ubuntu latch-other', policy)
        self.assertIn('AllowGroups latch-management latch-actors', policy)
        self.assertIn('AuthorizedPrincipalsCommand /usr/local/libexec/latch-accounts --principal %u %i', policy)
        self.assertIn('AuthorizedPrincipalsCommandUser root', policy)
        self.assertIn('Match User latch\n', policy)
        self.assertIn('ForceCommand sudo -n /usr/local/libexec/latch-accounts', policy)
        self.assertIn('DisableForwarding yes', policy)
        self.assertIn('PermitTTY no', policy)
        self.assertIn('PermitUserRC no', policy)

    def test_actor_and_bootstrap_signing_roles_are_separate(self):
        script = (ROOT / 'guest/bao-configure.sh').read_text()
        self.assertIn('ssh-client-signer/roles/latch-bootstrap', script)
        actor = script.split('ssh-client-signer/roles/latch-warpgate', 1)[1].split('\nEOF', 1)[0]
        bootstrap = script.split('ssh-client-signer/roles/latch-bootstrap', 1)[1].split('\nEOF', 1)[0]
        self.assertIn('"allowed_users": "*"', actor)
        self.assertIn('"allowed_users": "latch"', bootstrap)
        self.assertIn('path "ssh-client-signer/sign/latch-bootstrap"', script)


if __name__ == '__main__':
    unittest.main()

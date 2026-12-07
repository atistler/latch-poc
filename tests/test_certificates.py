"""Real OpenBao + OpenSSH integration checks; run via Dockerfile.certificates."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from certificates import BaoError, api, issue, login, user_key

ADDRESS = 'http://127.0.0.1:8200'


@unittest.skipUnless(os.environ.get('LATCH_CERTIFICATE_INTEGRATION') == '1',
                     'Run via tests/Dockerfile.certificates for real OpenBao and SSH services')
class CertificateIntegration(unittest.TestCase):
    def test_signing_and_ssh(self):
        with tempfile.TemporaryDirectory() as state:
            key, cert = issue(ADDRESS, state)
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            details = subprocess.check_output(['ssh-keygen', '-L', '-f', str(cert)], text=True)
            self.assertIn('ubuntu', details)
            token = login(ADDRESS)
            with self.assertRaises(BaoError) as denied:
                api(ADDRESS, 'ssh-client-signer/roles/escape', {'key_type': 'ca'}, token)
            self.assertEqual(denied.exception.status, 403)
            with self.assertRaises(BaoError) as denied:
                api(ADDRESS, 'sys/mounts/escape', {'type': 'kv'}, token)
            self.assertEqual(denied.exception.status, 403)
            for principal, ttl in [('root', '15m'), ('ubuntu', '1h')]:
                with self.subTest(principal=principal, ttl=ttl):
                    with self.assertRaises(BaoError) as denied:
                        issue(ADDRESS, state, principal=principal, ttl=ttl, name='invalid.pub')
                    self.assertEqual(denied.exception.status, 400)

            def ssh(certificate, user='ubuntu', command='whoami', payload=None):
                return subprocess.run([
                    'ssh', '-p', '2223', '-i', str(key), '-o', f'CertificateFile={certificate or "none"}',
                    '-o', 'IdentityAgent=none', '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
                    '-o', 'StrictHostKeyChecking=accept-new', '-o', f'UserKnownHostsFile={state}/hosts',
                    f'{user}@127.0.0.1', command], input=payload,
                    capture_output=True, text=True, timeout=15)

            # Diagnostic ubuntu certificates remain issuable, but cannot enter a
            # target that has explicitly migrated to temporary-account policy.
            self.assertNotEqual(ssh(cert).returncode, 0)
            for label, certificate, user in [('unsigned', None, 'ubuntu'), ('wrong-principal', cert, 'latch-other')]:
                with self.subTest(label=label):
                    rejected = ssh(certificate, user)
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn('Permission denied (publickey)', rejected.stderr)
            _, expired = issue(ADDRESS, state, ttl='1s', name='expired.pub')
            time.sleep(3)
            rejected = ssh(expired)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn('Permission denied (publickey)', rejected.stderr)
            root_token = json.loads(Path('/opt/latch/bao/init.json').read_text())['root_token']
            gateway_token = api(ADDRESS, 'auth/token/create', {
                'policies': ['latch-warpgate'], 'no_default_policy': True, 'ttl': '5m',
            }, root_token)['auth']['client_token']

            def signed(role, principal, gateway_name):
                data = api(ADDRESS, 'ssh-client-signer/sign/' + role, {
                    'public_key': key.with_suffix('.pub').read_text(), 'valid_principals': principal,
                    'key_id': f'warpgate:{gateway_name}:{uuid4()}', 'ttl': '5m',
                }, gateway_token)['data']
                path = Path(state) / (uuid4().hex + '-cert.pub')
                path.write_text(data['signed_key'])
                return path

            bootstrap = signed('latch-bootstrap', 'latch', 'latch-bootstrap-' + uuid4().hex)

            def lease(**overrides):
                grant = uuid4()
                return {'operation': 'ensure', 'grant_id': str(grant), 'actor_id': 'actor-alice',
                        'username': 'alice', 'access_role': 'standard', 'expires': time.time() + 120,
                        'gateway_name': 'latch-server-' + grant.hex, **overrides}

            def manage(operation):
                return ssh(bootstrap, 'latch', 'ignored-by-force-command', json.dumps(operation))

            def ensure(operation):
                result = manage(operation)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(json.loads(result.stdout)['ok'])

            def release(operation):
                ensure({**operation, 'operation': 'release'})

            first, second = lease(), lease()
            ensure(first)
            ensure(second)
            first_cert = signed('latch-warpgate', 'alice', first['gateway_name'])
            second_cert = signed('latch-warpgate', 'alice', second['gateway_name'])
            valid = ssh(first_cert, 'alice')
            self.assertEqual(valid.returncode, 0, valid.stderr)
            self.assertEqual(valid.stdout.strip(), 'alice')
            self.assertNotEqual(ssh(first_cert, 'alice', 'sudo -n true').returncode, 0)
            self.assertNotEqual(manage(lease(access_role='admin')).returncode, 0)
            self.assertNotEqual(ssh(bootstrap, 'latch', 'id', '').returncode, 0)
            for username in ('root', 'admin', 'ubuntu', 'latch'):
                native = signed('latch-warpgate', username, first['gateway_name'])
                self.assertNotEqual(ssh(native, username).returncode, 0)
            with self.assertRaises(BaoError):
                signed('latch-bootstrap', 'alice', first['gateway_name'])

            release(first)
            self.assertNotEqual(ssh(first_cert, 'alice').returncode, 0)
            self.assertEqual(ssh(second_cert, 'alice').returncode, 0)
            short = lease(expires=time.time() + 3)
            ensure(short)
            short_cert = signed('latch-warpgate', 'alice', short['gateway_name'])
            self.assertEqual(ssh(short_cert, 'alice').returncode, 0)
            time.sleep(3.2)
            self.assertNotEqual(ssh(short_cert, 'alice').returncode, 0)
            self.assertEqual(ssh(second_cert, 'alice').returncode, 0)
            release(short)
            background = ssh(second_cert, 'alice', 'nohup sleep 120 </dev/null >/dev/null 2>&1 & echo $!')
            self.assertEqual(background.returncode, 0, background.stderr)
            pid = int(background.stdout.strip())
            home = Path('/home/alice')
            retained = home / 'retained.txt'
            self.assertEqual(ssh(second_cert, 'alice', 'echo retained > retained.txt').returncode, 0)
            release(second)
            self.assertTrue(retained.exists())
            self.assertEqual(home.stat().st_uid, 0)
            self.assertEqual(home.stat().st_mode & 0o777, 0o700)
            self.assertNotEqual(subprocess.run(['id', 'alice'], capture_output=True).returncode, 0)
            if Path(f'/proc/{pid}/stat').exists():
                self.assertEqual(Path(f'/proc/{pid}/stat').read_text().split()[2], 'Z')
            admin = lease(access_role='admin')
            ensure(admin)
            admin_cert = signed('latch-warpgate', 'alice', admin['gateway_name'])
            self.assertEqual(ssh(admin_cert, 'alice', 'sudo -n id -un').stdout.strip(), 'root')
            self.assertEqual(ssh(admin_cert, 'alice', 'cat retained.txt').stdout.strip(), 'retained')
            release(admin)
            self.assertNotEqual(ssh(admin_cert, 'alice').returncode, 0)
            print('PASS: managed standard/admin accounts, forced bootstrap, stale/expired grants, '
                  'native-account denial, shared leases, process cleanup and retained homes')


if __name__ == '__main__':
    unittest.main(verbosity=2)

"""Real gateway -> Bao signing -> forced target helper acceptance."""
import json
import os
from pathlib import Path
import pwd
import socket
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
import urllib.request
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))


@unittest.skipUnless(os.environ.get('LATCH_GATEWAY_MANAGEMENT_INTEGRATION') == '1',
                     'run via tests/Dockerfile.gateway-management')
class GatewayManagement(unittest.TestCase):
    def test_real_management_and_actor_connections_use_distinct_signing_roles(self):
        from certificates import api as bao_api
        from latch_api.linux_accounts import GatewayAccountManager
        from latch_api.server_access import ServerGateway
        from latch_common.warpgate import Api
        import warpgate

        state = Path('/tmp/gateway-state')
        deadline = time.monotonic() + 30
        while True:
            try:
                admin = Api('https://localhost:8888', state)
                break
            except Exception:
                if time.monotonic() >= deadline:
                    self.fail('Gateway HTTPS administration did not become ready')
                time.sleep(.1)
        root_token = json.loads(Path('/opt/latch/bao/init.json').read_text())['root_token']
        with socket.create_connection(('127.0.0.1', 3389), timeout=3):
            pass
        with self.assertRaisesRegex(RuntimeError, 'HTTP 404'):
            admin.request('POST', '/web-desktop/sessions', {}, admin=False)
        request = urllib.request.Request('http://127.0.0.1:8200/v1/auth/approle/role/latch-warpgate/role-id',
                                         headers={'X-Vault-Token': root_token})
        with urllib.request.urlopen(request, timeout=5) as response:
            role_id = json.load(response)['data']['role_id']
        secret_id = bao_api('http://127.0.0.1:8200', 'auth/approle/role/latch-warpgate/secret-id',
                            {}, root_token)['data']['secret_id']
        target_key = Path('/etc/ssh/ssh_host_ed25519_key.pub').read_text().strip()
        warpgate.bootstrap(admin, state, role_id=role_id, secret_id=secret_id,
                           host='127.0.0.1', port=2223, host_public_key=target_key,
                           bao_address='http://127.0.0.1:8200', isolated=True)
        scanned = subprocess.check_output(['ssh-keyscan', '-T', '5', '-t', 'ed25519',
                                          '-p', '2222', '127.0.0.1'], stderr=subprocess.DEVNULL,
                                         text=True).splitlines()
        self.assertEqual(len(scanned), 1)
        gateway_key = ' '.join(scanned[0].split()[1:3])
        gateway = ServerGateway(admin)
        target = SimpleNamespace(server_id=str(uuid4()), host='127.0.0.1', port=2223,
                                 host_public_key=target_key, username='')
        with tempfile.TemporaryDirectory() as directory:
            manager = GatewayAccountManager(gateway, directory,
                       {'host': '127.0.0.1', 'port': 2222, 'host_public_key': gateway_key})
            leases = []
            actor_key = Path(directory) / 'actor-key'
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(actor_key)],
                           check=True)
            known_hosts = Path(directory) / 'actor-known-hosts'
            known_hosts.write_text('gateway ' + gateway_key + '\n')

            def actor_connection(lease, expected_username='gateway-actor'):
                marker = 'LATCH_GATEWAY_ACTOR_' + lease['grant_id'].replace('-', '')
                result = subprocess.run(['ssh', '-F', '/dev/null', '-T', '-i', str(actor_key),
                    '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'IdentityAgent=none',
                    '-o', 'StrictHostKeyChecking=yes', '-o', 'HostKeyAlias=gateway',
                    '-o', 'UserKnownHostsFile=' + str(known_hosts), '-p', '2222',
                    lease['gateway_name'] + ':' + lease['gateway_name'] + '@127.0.0.1',
                    'id -un; if sudo -n true 2>/dev/null; then exit 93; fi; printf "%s\\n" ' + marker],
                    capture_output=True, text=True, timeout=35)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), [expected_username, marker])
                deadline = time.monotonic() + 10
                while True:
                    try:
                        warpgate.verify_recording(admin, marker, username=lease['gateway_name'],
                                                  target_name=lease['gateway_name'])
                        break
                    except RuntimeError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(.1)

            try:
                for _ in range(3):
                    grant_id = uuid4()
                    lease = {'grant_id': str(grant_id), 'actor_id': 'gateway-acceptance-actor',
                             'username': 'gateway-actor', 'access_role': 'standard',
                             'expires': time.time() + 120,
                             'gateway_name': 'latch-server-' + grant_id.hex}
                    leases.append(lease)
                    manager.ensure(target, lease)
                    self.assertGreaterEqual(pwd.getpwnam('gateway-actor').pw_uid, 20000)
                    # Disabled target tombstones may retain endpoint pins, but
                    # management users/roles and their admission must be gone.
                    for endpoint, field in (('/users', 'username'), ('/roles', 'name')):
                        self.assertFalse(any(obj[field].startswith('latch-bootstrap-')
                                             for obj in admin.request('GET', endpoint)))
                    for item in admin.request('GET', '/targets'):
                        if item['name'].startswith('latch-bootstrap-'):
                            self.assertEqual(admin.request('GET', '/targets/' + item['id'] + '/roles'), [])
                    actor_target = SimpleNamespace(**{**vars(target), 'username': 'gateway-actor'})
                    gateway.provision(lease['gateway_name'], actor_target,
                                      actor_key.with_suffix('.pub').read_text(),
                                      '2099-01-01T00:00:00Z')
                    actor_connection(lease)
                # Windows uses the same real CA backend but its own target
                # namespace. This Linux SSH fixture validates gateway creation
                # and endpoint pin sharing, not Windows logon behavior.
                from latch_api.windows_access import WindowsGateway, WindowsTarget
                windows = WindowsGateway(admin)
                windows_target = WindowsTarget('gateway-actor', {'ssh': {
                    'host': target.host, 'port': target.port, 'host_public_key': target.host_public_key},
                    'rdp': {'host': 'rdp.example.test', 'port': 3389, 'verify_tls': True, 'nla': True}})
                win_name = 'latch-windows-' + uuid4().hex
                try:
                    windows.provision(win_name, windows_target, 'ssh', actor_key.with_suffix('.pub').read_text().strip(),
                                      '2099-01-01T00:00:00Z')
                    remote = next(item for item in admin.request('GET', '/targets') if item['name'] == win_name)
                    self.assertEqual(remote['options']['auth']['kind'], 'Certificate')
                finally:
                    windows.cleanup(win_name)
                actor_connection(leases[0])
                rdp_name = 'latch-windows-' + uuid4().hex
                try:
                    windows.provision(rdp_name, windows_target, 'rdp', None, '2099-01-01T00:00:00Z',
                        gateway_password='Viewer-Private-Password!7',
                        upstream_username='lat_' + rdp_name.removeprefix('latch-windows-')[:16],
                        upstream_password='Temporary-Windows-Private!7')
                    remote = next(item for item in admin.request('GET', '/targets') if item['name'] == rdp_name)
                    self.assertEqual(remote['options']['kind'], 'Rdp')
                    self.assertTrue(remote['options']['verify_tls'])
                finally:
                    windows.cleanup(rdp_name)
                gateway.cleanup(leases[0]['gateway_name'])
                manager.release(target, leases[0])
                self.assertGreaterEqual(pwd.getpwnam('gateway-actor').pw_uid, 20000)
                for surviving in leases[1:]:
                    actor_connection(surviving)
            finally:
                for lease in leases:
                    gateway.cleanup(lease['gateway_name'])
                    manager.release(target, lease)
            with self.assertRaises(KeyError):
                pwd.getpwnam('gateway-actor')
            # Exercise the composed registry and durable direct-target adapter
            # against those same real services, including restart without inventory.
            from latch_api.account_strategies import LocalAccountManagement
            from latch_api.identity import Actor
            from latch_api.server_access import LinuxTarget, ServerTargetAccess
            from latch_api.target_access import LinuxTargetAdapter, TargetAccess
            connection = {'host': '127.0.0.1', 'port': 2222, 'host_public_key': gateway_key}
            direct = LinuxTarget(host=target.host, port=target.port,
                                 host_public_key=target_key, network_strategy='direct')
            database = Path(directory) / 'registry.sqlite'
            accounts = LocalAccountManagement(manager)
            access = ServerTargetAccess(database, {'physical': direct},
                {'role:Racker': {'physical': ['standard']}}, None, gateway, connection, accounts=accounts)
            registry = TargetAccess([LinuxTargetAdapter(access)])
            actor = Actor('registry-acceptance-actor', 'registry-actor')
            grant = registry.issue(actor, 'physical', actor_key.with_suffix('.pub').read_text().strip(),
                                   120, 'registry-retry', access_role='standard')
            try:
                repeated = registry.issue(actor, 'physical', actor_key.with_suffix('.pub').read_text().strip(),
                                          120, 'registry-retry', access_role='standard')
                self.assertEqual(repeated['grant_id'], grant['grant_id'])
                actor_connection({'grant_id': grant['grant_id'],
                                  'gateway_name': access._name(grant['grant_id'])}, 'registry-actor')
            finally:
                restarted = ServerTargetAccess(database, {}, {}, None, gateway, connection, accounts=accounts)
                recovered = TargetAccess([LinuxTargetAdapter(restarted)])
                self.assertEqual(recovered.revoke(actor.actor_id, grant['grant_id'])['state'], 'revoked')
            with self.assertRaises(KeyError):
                pwd.getpwnam('registry-actor')
            print('PASS: pinned Warpgate signs restricted management and actor sessions; '
                  'three overlapping leases survive independent revocation; '
                  'forced helper deletes the final actor account; standard account has no sudo; '
                  'composed direct-target registry survives retry and inventory-free restart cleanup')


if __name__ == '__main__':
    unittest.main(verbosity=2)

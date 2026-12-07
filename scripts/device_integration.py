"""Shared LDAP/OpenBao foundation and API lifecycle for network-device access."""
import json
import os
from pathlib import Path
import secrets
import re
import subprocess
import tempfile

import lima_backend as lima
import identity_client

SECRET_FILES = ('ldap-admin-password', 'ldap-openbao-password', 'ldap-reader-password',
                'device-bao-token')


class APIRequestError(RuntimeError):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


def _write_inventory(path, configuration):
    descriptor, name = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    temporary = path.with_name(os.path.basename(name))
    try:
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(json.dumps(configuration, indent=2) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)

def compose(args, options):
    return lima.compose_command(['--profile', 'device', *args], options)



def migrate_state(state, directory):
    """Copy known files from the previous state layout without overwriting data."""
    previous = state / 'ise'
    if not previous.exists():
        return
    if previous.is_symlink() or not previous.is_dir():
        raise RuntimeError('Previous device state must be a regular directory')
    names = {name: name for name in (*SECRET_FILES, 'inventory.json', 'tacacs-secret')}
    names['ldap-reader-password'] = 'ldap-ise-password'
    for name, old_name in names.items():
        target, source = directory / name, previous / old_name
        if target.exists() or target.is_symlink() or not source.exists():
            continue
        if source.is_symlink() or not source.is_file() or source.stat().st_size > 65536:
            raise RuntimeError('Invalid previous device configuration file: ' + old_name)
        with open(target, 'xb', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
            stream.write(source.read_bytes())


def migrate_inventory(configuration):
    """Normalize previous target definitions without replacing policy or pins."""
    targets = {}
    for collection in ('targets', 'accounts', 'devices'):
        for target_id, definition in configuration.get(collection, {}).items():
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,79}', target_id):
                raise RuntimeError('Invalid target ID')
            target = dict(definition)
            for old, new in (('connection_protocol', 'transport'), ('account_type', 'target_type'),
                             ('roles', 'access_roles')):
                if old in target:
                    value = target.pop(old)
                    if old == 'account_type' and value == 'linux_local':
                        value = 'linux'
                    if new in target and target[new] != value:
                        raise RuntimeError('Conflicting ' + old + ' and ' + new + ' for target ' + target_id)
                    target[new] = value
            target.setdefault('target_type', 'network_device')
            target.setdefault('transport', 'ssh')
            if target['target_type'] != 'network_device' or target['transport'] != 'ssh':
                raise RuntimeError('Unsupported target type or transport for ' + target_id)
            if target_id in targets and targets[target_id] != target:
                raise RuntimeError('Conflicting old and new definitions for target ' + target_id)
            targets[target_id] = target
    return {**{key: value for key, value in configuration.items() if key not in ('accounts', 'devices')},
            'targets': targets,
            'permissions': identity_client.migrate_permissions(configuration.get('permissions', {}))}


def prepare(root, state, *, migrate=True):
    directory = state / 'device'
    directory.mkdir(mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    migrate_state(state, directory)
    for name in SECRET_FILES:
        path = directory / name
        if not path.exists():
            with open(path, 'x', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
                stream.write(secrets.token_urlsafe(40))
        # slapd's password-file reader hashes exact bytes; keep this contract
        # identical to the API clients, which strip surrounding whitespace.
        if path.read_bytes().endswith(b'\n'):
            path.write_bytes(path.read_bytes().rstrip(b'\r\n'))
        path.chmod(0o600)
    inventory = directory / 'inventory.json'
    if not inventory.exists():
        _write_inventory(inventory, json.loads((root / 'config/device/inventory.example.json').read_text()))
    configuration = json.loads(inventory.read_text())
    canonical = migrate_inventory(configuration)
    if migrate and canonical != configuration:
        _write_inventory(inventory, canonical)
    inventory.chmod(0o600)
    return directory


def sync(root, state):
    directory = prepare(root, state)
    remote = f'{lima.REMOTE}/.state/device'
    subprocess.run(lima.shell('sudo', 'mkdir', '-p', remote), check=True)
    subprocess.run(lima.shell('sudo', 'chmod', '700', remote), check=True)
    # Copy only known configuration files, never arbitrary state or disk images.
    for name in (*SECRET_FILES, 'inventory.json'):
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise RuntimeError('Invalid or oversized device configuration file: ' + name)
        target = f'{remote}/{path.name}'
        subprocess.run(lima.shell('sudo', 'tee', target), input=path.read_bytes(),
                       stdout=subprocess.DEVNULL, check=True)
        subprocess.run(lima.shell('sudo', 'chmod', '600', target), check=True)



def stop_previous_openbao():
    """Retire the exact old service before reusing its existing Raft volume."""
    name = 'latch-poc-ise-openbao-1'
    existing = subprocess.run(lima.shell('sudo', 'docker', 'ps', '-a',
        '--filter', f'name=^/{name}$',
        '--filter', 'label=com.docker.compose.project=latch-poc',
        '--filter', 'label=com.docker.compose.service=ise-openbao',
        '--format', '{{.ID}}'), capture_output=True, text=True, check=True)
    if existing.stdout.strip():
        # Do not remove orphans or volumes. A failed stop blocks the replacement.
        subprocess.run(lima.shell('sudo', 'docker', 'stop', name), check=True)


def up(root, state, options):
    sync(root, state)
    # Pin already established by latch-lab provision. Never fetch a gateway key
    # over an untrusted network to make the device access stack start successfully.
    pin = state / 'warpgate/tls.certificate.pem'
    if not pin.exists():
        raise RuntimeError('Configure the existing gateway first with latch-lab provision')
    subprocess.run(lima.shell('sudo', 'tee', f'{lima.REMOTE}/.state/warpgate/tls.certificate.pem'),
                   input=pin.read_bytes(), stdout=subprocess.DEVNULL, check=True)
    subprocess.run(compose(['build', 'openldap', 'ldap-openbao', 'device-api'], options), check=True, cwd=root)
    stop_previous_openbao()
    subprocess.run(compose(['up', '-d', '--no-deps', '--wait', '--wait-timeout', '300',
                           'openldap', 'ldap-openbao'], options), check=True, cwd=root)
    # Bind-mounted inventory changes do not change the Compose service hash.
    # Recreate only the device API service to reload operator policy and secrets.
    subprocess.run(compose(['up', '-d', '--no-deps', '--force-recreate', '--wait',
                           '--wait-timeout', '120', 'device-api'], options), check=True, cwd=root)


def request(options, method, path, payload=None):
    # The user's tok token crosses the trusted Lima channel through stdin.
    # Neither it nor a generated LDAP password travels through command arguments.
    script = '''import json,sys,urllib.request,urllib.error
p=json.load(sys.stdin)
headers={'Content-Type':'application/json'}
if p.get('token'): headers['X-Auth-Token']=p.pop('token')
r=urllib.request.Request('http://127.0.0.1:8310'+p['path'],method=p['method'],
 data=None if p['payload'] is None else json.dumps(p['payload']).encode(),
 headers=headers)
try:
 with urllib.request.urlopen(r,timeout=90) as response: print(response.read().decode())
except urllib.error.HTTPError as error:
 print('Network device target adapter HTTP '+str(error.code),file=sys.stderr);sys.exit(1)
'''
    token = None if path == '/health/live' else identity_client.internal_token()
    try:
        result = subprocess.run(compose(['exec', '-T', '--user', '10001:10001', 'device-api',
                                         'python', '-c', script], options),
                                input=json.dumps({'method': method, 'path': path, 'payload': payload,
                                                  'token': token}),
                                capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as error:
        status = re.search(r'Network device target adapter HTTP ([0-9]{3})', error.stderr or '')
        if status:
            raise APIRequestError('Network device target adapter request failed: HTTP ' + status.group(1), int(status.group(1))) from None
        raise RuntimeError('Could not contact the Network device target adapter; check latch-lab status') from None
    return json.loads(result.stdout)


def verify(root, options):
    subprocess.run(compose(['exec', '-T', 'ldap-openbao', 'python3',
                           '/usr/local/lib/latch/ldap-validate.py'], options), check=True, cwd=root)
    result = request(options, 'GET', '/health/live')
    if result != {'status': 'alive'}:
        raise RuntimeError('Network device target adapter liveness failed')
    print('PASS: LDAP dynamic credentials and authenticated network device target adapter are running')

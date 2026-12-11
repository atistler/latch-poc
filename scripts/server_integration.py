"""Deployment and laptop client for Latch-managed Linux target grants.

The OpenStack application credential remains inside Lima. User authentication
uses an internal Identity token obtained through the installed tok command.
SSH private keys remain on the laptop. HTTP requests cross the trusted Lima
control channel as stdin, never as shell commands or secret-bearing argv.
"""
import json
import os
from pathlib import Path
import secrets
import re
import subprocess
import tempfile
from uuid import UUID

import lima_backend as lima
import identity_client
import warpgate


class APIRequestError(RuntimeError):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


def compose(arguments, options):
    return lima.compose_command(['--profile', 'servers', *arguments], options)


def _write(path, data):
    descriptor, name = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    temporary = path.with_name(os.path.basename(name))
    try:
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def retire_legacy_api(options):
    """Stop only the renamed API service; retain its grant volume and credentials."""
    result = subprocess.run(lima.shell('sudo', 'env', '-u', 'DOCKER_HOST', '-u', 'DOCKER_CONTEXT', '-u', 'DOCKER_DEFAULT_PLATFORM', '-u', 'DOCKER_CONFIG', 'docker', 'ps', '-q',
                            '--filter', 'label=com.docker.compose.project=latch-poc',
                            '--filter', 'label=com.docker.compose.service=vm-api'),
                            capture_output=True, text=True, check=True)
    for container in result.stdout.split():
        if not re.fullmatch(r'[a-f0-9]{12,64}', container):
            raise RuntimeError('Unexpected legacy API container identifier')
        subprocess.run(lima.shell('sudo', 'env', '-u', 'DOCKER_HOST', '-u', 'DOCKER_CONTEXT', '-u', 'DOCKER_DEFAULT_PLATFORM', '-u', 'DOCKER_CONFIG', 'docker', 'stop', container), check=True)


def migrate_inventory(inventory):
    """Normalize previous target definitions without replacing policy or pins."""
    targets = {}
    for collection in ('targets', 'accounts', 'servers', 'vms'):
        for target_id, definition in inventory.get(collection, {}).items():
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,79}', target_id):
                raise RuntimeError('Invalid target ID')
            target = dict(definition)
            for old, new in (('connection_protocol', 'transport'), ('account_type', 'target_type'),
                             ('login', 'username')):
                if old in target:
                    value = target.pop(old)
                    if old == 'account_type' and value == 'linux_local':
                        value = 'linux'
                    if new in target and target[new] != value:
                        raise RuntimeError('Conflicting ' + old + ' and ' + new + ' for target ' + target_id)
                    target[new] = value
            target.setdefault('target_type', 'linux')
            if target['target_type'] == 'windows' and 'credential_file' in target:
                raise RuntimeError('Windows targets use CA-only SSH and on-demand RDP; remove credential_file')
            if target['target_type'] == 'linux':
                target.setdefault('transport', 'ssh')
                target.setdefault('username', '' if collection == 'targets' else 'ubuntu')
            if collection in ('servers', 'vms'):
                target.setdefault('server_id', target_id)
            if target['target_type'] == 'kubernetes':
                target.setdefault('transport', 'kubernetes')
            if (target['target_type'] not in ('linux', 'windows', 'kubernetes')
                    or target['target_type'] == 'linux' and target['transport'] != 'ssh'
                    or target['target_type'] == 'kubernetes' and target['transport'] != 'kubernetes'
                    or target['target_type'] == 'windows' and (
                        not isinstance(target.get('transports'), dict)
                        or not target['transports'] or set(target['transports']) - {'ssh', 'rdp'})):
                raise RuntimeError('Unsupported target type or transport for ' + target_id)
            if target_id in targets and targets[target_id] != target:
                raise RuntimeError('Conflicting old and new definitions for target ' + target_id)
            targets[target_id] = target
    return {**{key: value for key, value in inventory.items() if key not in ('accounts', 'servers', 'vms')},
            'targets': targets,
            'permissions': identity_client.migrate_permissions(inventory.get('permissions', {}))}


def up(root, state, options, server_host_public_key, gateway):
    options = lima.normalize_port_options(options)
    directory = Path(state) / 'vm'
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    # Build before migration so dependency-download failure does not interrupt
    # the previously working path.
    subprocess.run(compose(['build', 'server-api', 'latch-api'], options), cwd=root, check=True)
    active = gateway.request('GET', '/sessions?username=latch&active_only=true&limit=1')['items']
    if active:
        raise RuntimeError('Close the existing shared server session before provisioning API-managed access')
    script = ('source /home/stack/latch/guest/common.sh; os_auth; '
              'python3 /home/stack/latch/guest/server-api-prepare.py')
    result = subprocess.run(lima.shell('sudo', 'bash', '-c', script),
                            capture_output=True, text=True, check=True)
    server = json.loads(result.stdout)
    server['host_public_key'] = server_host_public_key
    server_id = server['server_id']
    result = subprocess.run(compose(['exec', '-T', 'warpgate', 'ssh-keyscan',
                                    '-T', '5', '-t', 'ed25519', '-p', '2222', '127.0.0.1'], options),
                            capture_output=True, text=True, check=True)
    keys = [line.split() for line in result.stdout.splitlines() if not line.startswith('#')]
    if len(keys) != 1 or len(keys[0]) < 3 or keys[0][1] != 'ssh-ed25519':
        raise RuntimeError('Trusted gateway host-key export failed')
    gateway_key = ' '.join(keys[0][1:3])
    known = Path(state) / 'warpgate_known_hosts'
    if known.exists():
        for line in known.read_text().splitlines():
            fields = line.split()
            if len(fields) >= 3 and fields[0] == 'latch-warpgate' and ' '.join(fields[1:3]) != gateway_key:
                raise RuntimeError('Gateway SSH host key changed; review its identity before replacing the pin')
    server.update(target_type='linux', transport='ssh', account_mode='temporary', username='')
    inventory = {'targets': {server_id: server}, 'permissions': {'role:Racker': {server_id: ['standard', 'admin']}},
                 'management_gateway': {'host': 'warpgate', 'port': 2222,
                                        'host_public_key': gateway_key},
                 'gateway': {'host': '127.0.0.1', 'port': int(options.get('LAB_GATEWAY_SSH_PORT', 9202)),
                             'rdp_host': 'localhost',
                             'rdp_port': int(options.get('LAB_GATEWAY_RDP_PORT', 9203)),
                             'host_public_key': gateway_key}}
    inventory_path = directory / 'inventory.json'
    # Refuse to overwrite operator-maintained authorization or key pins.
    if inventory_path.exists():
        existing = migrate_inventory(json.loads(inventory_path.read_text()))
        if (existing.get('gateway') != inventory['gateway']
                or server not in existing['targets'].values()):
            raise RuntimeError('Linux target inventory changed; review the resource IDs and host pins explicitly')
        inventory = existing
    _write(known, 'latch-warpgate ' + gateway_key + '\n')
    _write(inventory_path, json.dumps(inventory, indent=2) + '\n')
    remote = f'{lima.REMOTE}/.state/vm'
    subprocess.run(lima.shell('sudo', 'mkdir', '-p', remote), check=True)
    subprocess.run(lima.shell('sudo', 'chmod', '700', remote), check=True)
    for name in ('inventory.json',):
        subprocess.run(lima.shell('sudo', 'tee', f'{remote}/{name}'),
                       input=(directory / name).read_bytes(), stdout=subprocess.DEVNULL, check=True)
        subprocess.run(lima.shell('sudo', 'chmod', '600', f'{remote}/{name}'), check=True)
    subprocess.run(lima.shell('sudo', 'tee', f'{lima.REMOTE}/.state/warpgate/tls.certificate.pem'),
                   input=(Path(state) / 'warpgate/tls.certificate.pem').read_bytes(),
                   stdout=subprocess.DEVNULL, check=True)
    retire_legacy_api(options)
    subprocess.run(compose(['up', '-d', '--no-deps', '--force-recreate', '--wait',
                           '--wait-timeout', '120', 'server-api', 'latch-api'], options), cwd=root, check=True)
    # Admission goes away before the old shared network path is retired.
    for collection, key, name, endpoint in (
            ('/targets', 'name', 'latch-vm', '/targets/'),
            ('/targets', 'name', 'latch-linux-target', '/targets/'),
            ('/roles', 'name', 'latch-vm-access', '/role/')):
        for obj in gateway.request('GET', collection):
            if obj[key] == name:
                gateway.request('DELETE', endpoint + obj['id'])
    warpgate.close_sessions(gateway)
    for user in gateway.request('GET', '/users'):
        if user['username'] == 'latch':
            gateway.request('DELETE', '/users/' + user['id'])
    subprocess.run(lima.shell('sudo', 'bash', '-c', script + ' --retire-legacy'),
                   capture_output=True, text=True, check=True)
    print('Latch Linux target adapter ready: isolated grants, certificate-backed SSH and automatic expiry.')


def request(options, method, path, payload=None, *, idempotency_key=None):
    script = '''import json,sys,urllib.request,urllib.error
p=json.load(sys.stdin)
headers={'Content-Type':'application/json'}
if p.get('token'): headers['X-Auth-Token']=p.pop('token')
if p.get('idempotency_key'): headers['Idempotency-Key']=p['idempotency_key']
r=urllib.request.Request('http://127.0.0.1:8320'+p['path'],method=p['method'],
 data=None if p['payload'] is None else json.dumps(p['payload']).encode(),headers=headers)
try:
 with urllib.request.urlopen(r,timeout=120) as response: print(response.read().decode())
except urllib.error.HTTPError as error:
 if error.code == 409:
  try:
   detail=json.loads(error.read(8192)).get('detail')
   if detail in ('RDP is not enabled on the target server','RDP is not configured correctly on the target server'):
    print(json.dumps({'rdp_readiness':detail}))
  except (ValueError,AttributeError,TypeError): pass
 print('Linux target adapter HTTP '+str(error.code),file=sys.stderr);sys.exit(1)
'''
    try:
        token = None if path == '/health/live' else identity_client.internal_token()
        result = subprocess.run(compose(['exec', '-T', '--user', '10001:10001', 'server-api',
                                         'python', '-c', script], options),
                                input=json.dumps({'method': method, 'path': path, 'payload': payload,
                                                  'token': token,
                                                  'idempotency_key': idempotency_key}),
                                capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as error:
        status = re.search(r'Linux target adapter HTTP ([0-9]{3})', error.stderr or '')
        if status:
            if status.group(1) == '409':
                try:
                    detail = json.loads(error.stdout or '{}').get('rdp_readiness')
                    if detail in ('RDP is not enabled on the target server',
                                  'RDP is not configured correctly on the target server'):
                        raise APIRequestError(detail, 409) from None
                except (ValueError, AttributeError, TypeError):
                    pass
            raise APIRequestError('Linux target adapter request failed: HTTP ' + status.group(1), int(status.group(1))) from None
        raise RuntimeError('Could not contact the Linux target adapter; check latch-lab status') from None
    return json.loads(result.stdout)


def issue(state, options, target_id=None, ttl_seconds=300, transport='ssh', access_role=None):
    if target_id is not None and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,79}', target_id):
        raise ValueError('Invalid target ID')
    if transport not in ('ssh', 'rdp', 'kubernetes'):
        raise ValueError('Unsupported transport')
    path = Path(state) / 'vm/inventory.json'
    if path.exists():
        previous = json.loads(path.read_text())
        inventory = migrate_inventory(previous)
        if inventory != previous:
            _write(path, json.dumps(inventory, indent=2) + '\n')
        path.chmod(0o600)
    else:
        inventory = {'targets': {}}
    if target_id is None:
        if len(inventory['targets']) != 1:
            raise RuntimeError('Select a target explicitly with --target')
        target_id = next(iter(inventory['targets']))
    if target_id not in inventory['targets']:
        raise ValueError('Unknown target ID')
    target = inventory['targets'][target_id]
    supported = target.get('transports', {target.get('transport', 'ssh'): {}})
    if transport not in supported:
        raise ValueError('Target does not support the requested transport')
    payload = {'target_id': target_id, 'transport': transport, 'ttl_seconds': ttl_seconds}
    if target['target_type'] == 'linux':
        if access_role not in (None, 'standard', 'admin'):
            raise ValueError('Linux access role must be standard or admin')
        payload['access_role'] = access_role or 'standard'
    elif target['target_type'] == 'kubernetes':
        if access_role not in (None, 'readonly', 'operator', 'admin'):
            raise ValueError('Kubernetes access role must be readonly, operator or admin')
        payload['access_role'] = access_role or 'readonly'
    elif access_role is not None:
        raise ValueError('Windows grants do not accept Linux access roles')
    if transport == 'ssh':
        payload['public_key'] = (Path(state) / 'gateway_ed25519.pub').read_text().strip()
    return request(options, 'POST', '/v1/grants', payload, idempotency_key=secrets.token_urlsafe(24))


def current(state, options):
    path = Path(state) / 'vm/current-grant.json'
    if not path.exists():
        return None
    cached = json.loads(path.read_text())
    grant = request(options, 'GET', '/v1/grants/' + str(UUID(cached['grant_id'])))
    return grant if grant['state'] == 'active' else None


def remember(state, grant):
    _write(Path(state) / 'vm/current-grant.json', json.dumps({'grant_id': grant['grant_id']}))


def revoke(state, options, grant_id=None):
    if grant_id is None:
        grant = current(state, options)
        if grant is None:
            raise RuntimeError('No active default grant; use revoke --grant UUID for another grant')
        grant_id = grant['grant_id']
    return request(options, 'DELETE', '/v1/grants/' + str(UUID(grant_id)))


def ssh_command(state, options, grant, command=None, *, tty=False):
    if grant['state'] != 'active':
        raise RuntimeError('Linux target grant is not active')
    # Pin the ingress key supplied through the trusted API channel as well as
    # the independently-pinned target key verified inside Warpgate.
    public_key = grant['gateway_host_public_key']
    fields = public_key.split()
    if len(fields) < 2 or '\n' in public_key or fields[0] != 'ssh-ed25519':
        raise RuntimeError('Invalid gateway SSH pin in Linux target grant')
    state = Path(state)
    known = state / 'warpgate_known_hosts'
    expected = 'latch-warpgate ' + ' '.join(fields[:2]) + '\n'
    if known.exists() and known.read_text() != expected:
        raise RuntimeError('Gateway SSH host key conflicts with local pin')
    _write(known, expected)
    arguments = warpgate.ssh_command(state, options, tty=tty)
    arguments[arguments.index('-p') + 1] = str(grant['gateway_port'])
    arguments[arguments.index('StrictHostKeyChecking=accept-new')] = 'StrictHostKeyChecking=yes'
    arguments[-1] = grant['gateway_ssh_username'] + '@' + grant['gateway_host']
    if command is not None:
        arguments.append(command)
    return arguments

#!/usr/bin/env python3
"""Request and use time-bounded access to Latch targets."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time
import urllib.request
from uuid import UUID
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from certificates import BaoError, issue
import lima_backend as lima
import warpgate
import device_integration
import server_integration
import kubernetes_client
import network_integration
import rdp

PORT_DEFAULTS = {'LAB_SSH_PORT': '2222', **lima.PORTS}


def backend():
    value = settings().get('LAB_BACKEND', 'lima')
    if value not in ('lima', 'legacy'):
        raise ValueError('LAB_BACKEND must be lima or legacy')
    return value


def run(args, **kwargs):
    if args[:2] == ['docker', 'compose'] and backend() == 'lima':
        args = lima.compose_command(args[2:], settings())
    elif args[:2] == ['docker', 'compose']:
        args = [*args[:2], '-f', str(ROOT / 'compose.legacy.yaml'), *args[2:]]
        if 'env' not in kwargs:
            env = os.environ.copy()
            # A globally configured amd64 default would emulate the QEMU runner too.
            env.pop('DOCKER_DEFAULT_PLATFORM', None)
            # Apply CLI alias validation and environment-over-file precedence.
            env.update({key: value for key, value in settings().items() if key in PORT_DEFAULTS})
            kwargs['env'] = env
    kwargs.setdefault("check", True)
    return subprocess.run(args, cwd=ROOT, **kwargs)


def settings():
    result = {}
    path = ROOT / '.env'
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith('#'):
                key, value = line.split('=', 1)
                result[key.strip()] = value.strip()
    result = lima.normalize_port_options(result)
    environment = lima.normalize_port_options({key: value for key, value in os.environ.items()
        if key in PORT_DEFAULTS or key in lima.PORT_ALIASES})
    result.update(environment)
    for key, default in PORT_DEFAULTS.items():
        result.setdefault(key, default)
        if not result[key].isdigit() or not 1024 <= int(result[key]) <= 65535:
            raise ValueError(f'{key} must be a port from 1024 to 65535')
    if len({int(result[key]) for key in PORT_DEFAULTS}) != len(PORT_DEFAULTS):
        raise ValueError('Host SSH, Warpgate HTTPS, gateway SSH/RDP and OpenBao ports must be different')
    for key in ('LAB_BACKEND', 'LAB_ACCEL', 'LAB_MEMORY', 'LAB_CPUS', 'LAB_DISK'):
        if key in os.environ:
            result[key] = os.environ[key]
    return result


STATE = ROOT / '.state' / 'lima' if backend() == 'lima' else ROOT / '.state'


def management_ssh_args():
    if backend() == 'lima':
        return lima.shell('sudo', '-H', '-u', 'stack', 'bash', '-c')
    return ['ssh', '-i', str(STATE / 'host_ed25519'), '-p', settings()['LAB_SSH_PORT'],
            '-o', 'StrictHostKeyChecking=accept-new', '-o', f'UserKnownHostsFile={STATE / "known_hosts"}',
            '-o', 'ConnectTimeout=10', '-o', 'BatchMode=yes', 'stack@127.0.0.1']


def management_host(command, **kwargs):
    return run(management_ssh_args() + [command], **kwargs)


def prepare_legacy_guest():
    """Create the SSH identity and cloud-init seed consumed by the QEMU runner."""
    key = STATE / 'host_ed25519'
    if not key.exists():
        run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key)])
    public = key.with_suffix('.pub').read_text().strip()
    (STATE / 'user-data').write_text('''#cloud-config
hostname: latch-openstack
users:
  - name: stack
    groups: [sudo]
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    lock_passwd: true
    ssh_authorized_keys:
      - ''' + public + '''
ssh_pwauth: false
disable_root: true
growpart:
  mode: auto
  devices: ['/']
resize_rootfs: true
''')
    (STATE / 'meta-data').write_text('instance-id: latch-openstack-001\nlocal-hostname: latch-openstack\n')


def prepare():
    STATE.mkdir(mode=0o700, exist_ok=True)
    STATE.chmod(0o700)
    if backend() == 'legacy':
        prepare_legacy_guest()
    warpgate.prepare(STATE)
    known = STATE / 'vm_known_hosts'
    if backend() == 'legacy' and known.exists():
        (STATE / 'warpgate/vm_known_hosts').write_bytes(known.read_bytes())


def sync():
    if backend() == 'lima':
        lima.sync(ROOT, STATE, settings())
        return
    management_host('mkdir -p /home/stack/latch')
    producer = subprocess.Popen(['tar', '-cf', '-', 'guest', 'config', 'latch_common'], cwd=ROOT, stdout=subprocess.PIPE)
    try:
        run(management_ssh_args() + ['tar -xf - -C /home/stack/latch'], stdin=producer.stdout)
    finally:
        producer.stdout.close()
        if producer.wait() != 0:
            raise RuntimeError('Could not package guest sources')


def wait_ssh():
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        try:
            management_host('true', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                management_host('sudo cloud-init status --wait')
            except subprocess.CalledProcessError as error:
                if error.returncode != 2:
                    raise
                print('Cloud-init reported recoverable warnings; inspect cloud-init logs in the guest.')
            return
        except subprocess.CalledProcessError:
            time.sleep(10)
    raise RuntimeError('Linux guest did not become ready in 30 minutes; inspect latch-lab logs')


def bao_address():
    return f'http://127.0.0.1:{settings()["LAB_BAO_PORT"]}'


def gateway_api():
    return warpgate.Api(f'https://localhost:{settings()["LAB_GATEWAY_API_PORT"]}', STATE)


def require_managed_os_backend():
    if backend() != 'lima':
        raise RuntimeError('Direct native-account access is disabled. Migrate to the Lima backend '
                           'and explicitly configure temporary actor accounts before provisioning or connecting.')


def configure_gateway():
    """Configure a dedicated signer, pin TLS and the VM key, then authorize SSH."""
    require_managed_os_backend()
    result = gateway_exec('cat', '/data/tls.certificate.pem', capture_output=True)
    pin = STATE / 'warpgate/tls.certificate.pem'
    if pin.exists() and pin.read_bytes() != result.stdout:
        raise RuntimeError('Warpgate TLS certificate changed; review the gateway identity before replacing its pin')
    pin.write_bytes(result.stdout)
    # Read AppRole credentials inside OpenBao. Neither root token nor secret ID
    # is put on a command line or printed to the terminal.
    result = run(['docker', 'compose', 'exec', '-T', 'openbao', 'bash', '-c',
                  'export BAO_ADDR=http://127.0.0.1:8200; '
                  'export BAO_TOKEN=$(jq -er .root_token /opt/latch/bao/init.json); '
                  'bao read -format=json auth/approle/role/latch-warpgate/role-id; '
                  'bao write -format=json -f auth/approle/role/latch-warpgate/secret-id'],
                 capture_output=True, text=True)
    decoder = json.JSONDecoder()
    role, end = decoder.raw_decode(result.stdout.lstrip())
    secret = json.loads(result.stdout.lstrip()[end:].strip())
    host_key = None
    known = STATE / 'vm_known_hosts'
    if known.exists():
        for line in known.read_text().splitlines():
            fields = line.split()
            if len(fields) >= 3 and fields[0] == 'latch-poc-vm':
                host_key = ' '.join(fields[1:3])
                break
    if host_key is None:
        # Cloud-init prints public host keys on the OpenStack console. Obtain
        # the initial trust anchor through the host, rather than network TOFU.
        result = management_host('source /home/stack/latch/guest/common.sh; os_auth; '
                       'openstack console log show latch-linux-target', capture_output=True, text=True)
        import re
        match = re.search(r'ssh-ed25519 [A-Za-z0-9+/=]+', result.stdout)
        if not match:
            raise RuntimeError('VM public host key not ready on console; retry latch-lab provision after cloud-init')
        host_key = match.group()
        with known.open('a') as stream:
            stream.write(f'latch-poc-vm {host_key}\n')
        sync()
    warpgate.bootstrap(gateway_api(), STATE, role_id=role['data']['role_id'],
                      secret_id=secret['data']['secret_id'], host='100.64.10.120',
                      port=22001, host_public_key=host_key, isolated=backend() == 'lima')
    if backend() == 'lima':
        server_integration.up(ROOT, STATE, settings(), host_key, gateway_api())
    print('Warpgate configured with a pinned VM host key and OpenBao certificates.')


def gateway_exec(*args, **kwargs):
    return run(['docker', 'compose', 'exec', '-T', 'warpgate', *args], **kwargs)


def verify_gateway_network():
    result = gateway_exec('ip', 'route', 'get', '192.168.20.15', check=False,
                    capture_output=True, text=True)
    if result.returncode == 0 or 'Network is unreachable' not in result.stderr:
        raise RuntimeError('Gateway isolation check did not confirm an unreachable tenant route')
    print('PASS: gateway has no direct tenant route')
    if backend() == 'lima':
        route = gateway_exec('ip', '-j', 'route', 'get', '100.64.10.120', capture_output=True, text=True)
        path = json.loads(route.stdout)[0]
        if path.get('gateway') != '10.1.1.254' or path.get('prefsrc') != '10.1.1.2':
            raise RuntimeError('Floating-IP route must use ingress source 10.1.1.2 via 10.1.1.254')
        addresses = gateway_exec('ip', '-j', '-4', 'addr', 'show', capture_output=True, text=True)
        if any(info['local'].startswith('100.64.10.') for interface in json.loads(addresses.stdout)
               for info in interface.get('addr_info', [])):
            raise RuntimeError('Gateway still has a provider-network interface')
        print('PASS: gateway uses routed ingress source with no provider interface')
    deadline = time.monotonic() + 360
    while True:
        try:
            gateway_exec('nc', '-z', '-w', '2', '100.64.10.120', '22001',
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            break
        except subprocess.CalledProcessError:
            if time.monotonic() >= deadline:
                raise RuntimeError('Gateway cannot reach Neutron floating-IP forwarding endpoint')
            time.sleep(2)
    print('PASS: gateway reaches VM through Neutron port forwarding')
    # Probe from a provider peer on the gateway's ingress path: a temporary
    # container in Lima, or the runner in legacy. The host's br-ex is not equivalent.
    probe = (['run', '--rm', '--no-deps', 'provider-probe'] if backend() == 'lima'
             else ['exec', '-T', 'openstack', 'nc'])
    denied = run(['docker', 'compose', *probe,
                  '-z', '-s', '100.64.10.2', '-w', '5', '100.64.10.120', '22001'],
                 check=False, capture_output=True, text=True)
    if denied.returncode != 1:
        raise RuntimeError('Provider source outside gateway /32 was not denied: ' + denied.stderr)
    print('PASS: provider source outside gateway /32 denied')
    if backend() == 'lima':
        denied = run(['docker', 'compose', 'run', '--rm', '--no-deps', 'ingress-probe',
                      '-z', '-s', '10.1.1.3', '-w', '5', '100.64.10.120', '22001'],
                     check=False, capture_output=True, text=True)
        if denied.returncode != 1:
            raise RuntimeError('Ingress source outside gateway /32 was not denied: ' + denied.stderr)
        print('PASS: ingress peer outside gateway /32 denied')


def connect(interactive=True, remote_command=None, grant_id=None):
    require_managed_os_backend()
    if backend() == 'lima':
        if not grant_id:
            raise RuntimeError('connect requires --grant GRANT_UUID; issue a grant with latch grant --target TARGET_ID first')
        grant = grant_request(grant_id)
        if grant['transport'] == 'kubernetes':
            if remote_command is not None or not interactive:
                raise RuntimeError('Kubernetes access uses kubeconfig and kubectl')
            path = kubeconfig(grant_id, grant)
            print('Kubeconfig written to ' + str(path))
            print('Use kubectl --kubeconfig with this file for the approved namespace.')
            return path
        if grant['transport'] == 'rdp':
            if grant['target_type'] != 'windows' or grant['state'] != 'active':
                raise RuntimeError('Grant is not active for Windows RDP')
            if remote_command is not None or not interactive:
                raise RuntimeError('RDP does not accept SSH command/TTY options')
            credentials = server_integration.request(settings(), 'GET',
                '/v1/grants/' + str(UUID(grant_id)) + '/credentials')
            return rdp.connect(STATE, grant, credentials)
        if grant['target_type'] in ('linux', 'windows'):
            command = server_integration.ssh_command(
                STATE, settings(), grant, tty=interactive,
                command=None if interactive else (remote_command or 'hostname; echo "$SSH_CONNECTION"'))
        elif grant['target_type'] == 'network_device':
            if grant['state'] != 'active' or grant['transport'] != 'ssh':
                raise RuntimeError('Grant is not active for SSH')
            command = warpgate.ssh_command(STATE, settings(), tty=interactive,
                                           command=remote_command)
            destination = -2 if remote_command else -1
            command[destination] = grant['gateway_ssh_username'] + '@127.0.0.1'
        else:
            raise RuntimeError('Unsupported target type in grant')
    if interactive:
        run(command)
        return
    proof = run(command, capture_output=True, text=True, timeout=90)
    print(proof.stdout)
    source = '10.1.1.2' if backend() == 'lima' else '100.64.10.10'
    if not any(line.startswith(source + ' ') for line in proof.stdout.splitlines()):
        raise RuntimeError('Server did not observe gateway source IP in SSH connection')
    print('PASS: laptop -> Warpgate SSH target -> Neutron L3 forwarding -> OpenStack server')
    return proof.stdout


def certificate_probe(credentials, username='ubuntu'):
    """Check VM certificate policy from the gateway's authorized source IP."""
    key, certificate = credentials
    payload = {'key': Path(key).read_text(),
               'certificate': Path(certificate).read_text() if certificate else None,
               'username': username}
    script = r'''import json, os, pathlib, subprocess, sys, tempfile
p = json.load(sys.stdin)
with tempfile.TemporaryDirectory(prefix="latch-cert-") as directory:
    key = pathlib.Path(directory) / "key"
    key.write_text(p["key"]); key.chmod(0o600)
    cert = pathlib.Path(directory) / "cert.pub"
    if p["certificate"]: cert.write_text(p["certificate"])
    args = ["ssh", "-i", str(key), "-o", "CertificateFile=" + (str(cert) if p["certificate"] else "none"),
            "-o", "IdentityAgent=none", "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
            "-o", "PasswordAuthentication=no", "-o", "KbdInteractiveAuthentication=no",
            "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=/config/vm_known_hosts",
            "-o", "HostKeyAlias=latch-poc-vm", "-o", "ConnectTimeout=15",
            "-p", "22001", p["username"] + "@100.64.10.120", "true"]
    sys.exit(subprocess.run(args).returncode)
'''
    return gateway_exec('python3', '-c', script, input=json.dumps(payload),
                  capture_output=True, text=True, check=False, timeout=30)


def verify_certificates(grant_id=None):
    address = bao_address()
    credentials = issue(address, STATE)
    # The active actor grant is the positive SSH control for managed targets.
    deadline = time.monotonic() + 1800
    while True:
        try:
            connect(interactive=False, grant_id=grant_id)
            break
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if time.monotonic() >= deadline:
                raise RuntimeError('Certificate SSH did not become ready in 30 minutes; inspect target console/cloud-init')
            time.sleep(5)
            credentials = issue(address, STATE)
    for principal, ttl in [('root', '15m'), ('ubuntu', '1h')]:
        try:
            issue(address, STATE, ttl=ttl, principal=principal, name='rejected-cert.pub')
        except BaoError as error:
            if error.status != 400:
                raise
        else:
            raise RuntimeError('OpenBao allowed an unauthorized principal or excessive TTL')
    print('PASS: signing role rejects unauthorized principals and excessive TTL')
    key, cert = credentials
    expired = issue(address, STATE, ttl='1s', name='expired-cert.pub')
    time.sleep(3)
    for label, pair, username in [('native ubuntu certificate', credentials, 'ubuntu'),
                                  ('native root certificate', credentials, 'root'),
                                  ('native admin certificate', credentials, 'admin'),
                                  ('unsigned key', (key, None), 'ubuntu'),
                                  ('wrong principal', (key, cert), 'latch-other'),
                                  ('expired certificate', expired, 'ubuntu')]:
        try:
            result = certificate_probe(pair, username)
            if result.returncode == 0:
                raise RuntimeError(f'SSH unexpectedly accepted {label}')
            if 'Permission denied (publickey)' not in result.stderr:
                raise RuntimeError(f'{label}: failed without an explicit SSH authentication rejection')
            print(f'PASS: SSH rejects {label}')
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f'{label}: timed out instead of rejecting authentication') from error
    connect(interactive=False, grant_id=grant_id)
    marker = f'latch-recording-{time.time_ns()}'
    connect(interactive=False, remote_command=f'echo {marker}; echo "$SSH_CONNECTION"', grant_id=grant_id)
    for attempt in range(10):
        try:
            grant = grant_request(grant_id) if grant_id else None
            filters = dict(zip(('username', 'target_name'), grant['gateway_ssh_username'].split(':', 1))) if grant else {}
            recording = warpgate.verify_recording(gateway_api(), marker, **filters)
            print('PASS: replayable SSH recording contains session output: ' + recording['recording_id'])
            break
        except RuntimeError:
            if attempt == 9:
                raise
            time.sleep(2)


def target_adapter(target_id, transport='ssh'):
    """Resolve one unambiguous target across the preserved service inventories."""
    matches = []
    for target_type, directory, service in (('linux', 'vm', server_integration),
                                            ('network_device', 'device', device_integration)):
        path = STATE / directory / 'inventory.json'
        if not path.exists():
            continue
        original = json.loads(path.read_text())
        inventory = service.migrate_inventory(original)
        if target_id in inventory['targets']:
            matches.append((inventory['targets'][target_id]['target_type'], path, original, inventory))
    if len(matches) > 1:
        raise RuntimeError('Ambiguous target ID appears in both Linux and network-device inventories: ' + target_id)
    if not matches:
        raise RuntimeError('Unknown target ID: ' + target_id)
    target_type, path, original, inventory = matches[0]
    target = inventory['targets'][target_id]
    if transport not in target.get('transports', {target.get('transport', 'ssh'): {}}):
        raise RuntimeError('Target does not support the requested transport')
    if original != inventory:
        if target_type in ('linux', 'windows', 'kubernetes'):
            server_integration._write(path, json.dumps(inventory, indent=2) + '\n')
        else:
            device_integration._write_inventory(path, inventory)
    path.chmod(0o600)
    return target_type


def grant_routes(grant_id=None, target_type=None):
    """Read/update durable private routing while serializing concurrent CLI writes."""
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = STATE / '.grant-routes.lock'
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(descriptor, 'r+') as lock:
        os.fchmod(lock.fileno(), 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = STATE / 'grant-routes.json'
        routes = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(routes, dict):
            raise RuntimeError('Invalid grant route registry')
        for key, value in routes.items():
            if str(UUID(key)) != key or value not in ('linux', 'windows', 'network_device', 'kubernetes'):
                raise RuntimeError('Invalid grant route registry')
        if target_type is not None:
            grant_id = str(UUID(grant_id))
            if target_type not in ('linux', 'windows', 'network_device', 'kubernetes'):
                raise RuntimeError('Invalid grant target type')
            if grant_id in routes and routes[grant_id] != target_type:
                raise RuntimeError('Ambiguous grant UUID conflicts with the recorded service route')
            routes[grant_id] = target_type
            server_integration._write(path, json.dumps(routes, indent=2) + '\n')
        if path.exists():
            path.chmod(0o600)
        return routes


def grant_request(grant_id, method='GET'):
    """Route known grants; discover older grants only when both services answer."""
    grant_id = str(UUID(grant_id))
    services = {'linux': server_integration, 'windows': server_integration, 'kubernetes': server_integration,
                'network_device': device_integration}
    path = '/v1/grants/' + grant_id
    target_type = grant_routes().get(grant_id)
    if target_type is not None:
        return services[target_type].request(settings(), method, path)
    matches = []
    for candidate, service in (('linux', server_integration), ('network_device', device_integration)):
        try:
            result = service.request(settings(), 'GET', path)
        except RuntimeError as error:
            if getattr(error, 'status_code', None) != 404:
                raise RuntimeError('Cannot safely discover grant route: ' + str(error)) from error
        else:
            matches.append((result.get('target_type', candidate), result))
    if len(matches) > 1:
        raise RuntimeError('Ambiguous grant UUID exists in both access services')
    if not matches:
        raise server_integration.APIRequestError('Grant not found in either access service', 404)
    target_type, result = matches[0]
    grant_routes(grant_id, target_type)
    if method == 'GET':
        return result
    return services[target_type].request(settings(), method, path)


def kubeconfig(grant_id, grant=None):
    grant = grant if grant is not None else grant_request(grant_id)
    if grant['target_type'] != 'kubernetes' or grant['state'] != 'active':
        kubernetes_client.remove_credentials(STATE, grant_id)
        raise RuntimeError('Kubeconfig requires an active Kubernetes grant')
    credentials = server_integration.request(settings(), 'GET',
        '/v1/grants/' + str(UUID(grant_id)) + '/credentials')
    return kubernetes_client.write_kubeconfig(STATE, grant, credentials)


def main(argv=None):
    # Retired command names are recognized only to give an actionable error.
    # Their parser and dispatcher belong exclusively to lab_cli.
    moved_commands = (
        'up', 'install', 'provision', 'status', 'logs', 'host-shell', 'certificate',
        'verify', 'down', 'doctor', 'network-up', 'network-verify', 'network-down', 'windows-enable-rdp',
    )

    def access_command(value):
        if value in moved_commands:
            raise argparse.ArgumentTypeError(f'{value} manages the local lab; use latch-lab {value}')
        return value

    parser = argparse.ArgumentParser(prog='latch', description=__doc__, allow_abbrev=False)
    parser.add_argument('command', type=access_command,
                        choices=['grant', 'grant-status', 'revoke', 'connect', 'sessions', 'kubeconfig'],
                        help='Request access, inspect or revoke a grant, connect, or list sessions')
    parser.add_argument('--target', help='Operator-approved target inventory ID')
    parser.add_argument('--transport', choices=['ssh', 'rdp', 'kubernetes'], help='Connection transport (default: ssh)')
    parser.add_argument('--access-role', choices=['standard', 'readonly', 'operator', 'admin'],
                        help='Linux standard/admin (default: standard); device or Kubernetes readonly/operator/admin (default: readonly)')
    parser.add_argument('--ttl', type=int, default=300)
    parser.add_argument('--grant', help='Existing grant UUID')
    args = parser.parse_args(argv)
    command = args.command
    if command in ('grant', 'grant-status', 'revoke', 'connect', 'kubeconfig'):
        if command == 'grant':
            if not args.target:
                parser.error('grant requires --target TARGET_ID')
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,79}', args.target):
                parser.error('Invalid target ID')
            if args.grant is not None:
                parser.error('grant selects --target, not --grant')
            if not 1 <= args.ttl <= 300:
                parser.error('--ttl must be from 1 to 300 seconds')
        else:
            if not args.grant:
                parser.error(command + ' requires --grant GRANT_UUID')
            try:
                args.grant = str(UUID(args.grant))
            except ValueError:
                parser.error('--grant must be a UUID')
            if args.target is not None or args.transport is not None or args.access_role is not None:
                parser.error('--target, --transport and --access-role apply only to grant')
        if backend() != 'lima':
            require_managed_os_backend()
        if command == 'grant':
            transport = args.transport or 'ssh'
            target_type = target_adapter(args.target, transport)
            if target_type in ('linux', 'windows', 'kubernetes'):
                if target_type == 'linux' and args.access_role not in (None, 'standard', 'admin'):
                    parser.error('Linux --access-role must be standard or admin')
                if target_type == 'windows' and args.access_role is not None:
                    parser.error('Windows grants use temporary standard local accounts and do not accept --access-role')
                if target_type == 'kubernetes' and args.access_role == 'standard':
                    parser.error('Kubernetes --access-role must be readonly, operator or admin')
                role = ((args.access_role or 'standard') if target_type == 'linux' else
                        (args.access_role or 'readonly') if target_type == 'kubernetes' else None)
                result = server_integration.issue(STATE, settings(), args.target, args.ttl,
                                                  transport=transport, access_role=role)
            else:
                if args.access_role == 'standard':
                    parser.error('Network-device --access-role must be readonly, operator or admin')
                payload = {'target_id': args.target, 'transport': transport,
                           'access_role': args.access_role or 'readonly', 'ttl_seconds': args.ttl,
                           'public_key': (STATE / 'gateway_ed25519.pub').read_text().strip()}
                result = device_integration.request(settings(), 'POST', '/v1/grants', payload)
            grant_routes(result['grant_id'], target_type)
            if target_type in ('linux', 'windows', 'kubernetes'):
                server_integration.remember(STATE, result)
        elif command == 'kubeconfig':
            print(kubeconfig(args.grant))
            return
        elif command == 'connect':
            connect(grant_id=args.grant)
            return
        else:
            result = grant_request(args.grant, 'DELETE' if command == 'revoke' else 'GET')
            if result.get('state') == 'revoked':
                rdp.remove_credentials(STATE, args.grant)
            if result.get('state') != 'active':
                kubernetes_client.remove_credentials(STATE, args.grant)
        print(json.dumps(result, indent=2))
    elif command == 'sessions':
        path = '/sessions?limit=100' if backend() == 'lima' else '/sessions?username=latch&limit=100'
        print(json.dumps(gateway_api().request('GET', path), indent=2))


def cli(argv=None):
    """Report command errors for the installed CLI."""
    try:
        main(argv)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, RuntimeError, ValueError, OSError) as error:
        print(f'Error: {error}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    cli()

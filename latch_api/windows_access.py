"""Durable certificate SSH and on-demand native RDP grants.

Actor RDP upstream passwords and per-grant client passwords live in separate
owner-only files, never public grant rows. Both transports share actor accounts.
Gateway teardown precedes Windows session logoff and temporary-account deletion.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import threading
import time
from types import SimpleNamespace
import urllib.error
import urllib.parse
import uuid

from latch_api.access import AccessError, timestamp, validate_public_key, validate_target_id
from latch_api.gateway import GatewayControl
from latch_api.authentication import CertificateSSH, TemporaryPasswordRDP, ssh_options, rdp_options
from latch_api.identity import Actor
from latch_api.windows_accounts import WindowsRdpUnavailable


from latch_api.network_access import NetworkAccess, NetworkPath


logger = logging.getLogger('uvicorn.error')
_NAMESPACE = r'latch-windows-[0-9a-f]{32}'
_RESERVED = {'administrator', 'guest', 'defaultaccount', 'wdagutilityaccount', 'krbtgt', 'latch',
             'defaultuser0', 'system', 'localservice', 'networkservice', 'sshd', 'root'}


def _actor_username(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 255:
        raise AccessError('A validated actor name is required', 422)
    username = re.sub(r'[^a-z0-9_-]+', '-', name.lower(), flags=re.ASCII).strip('-')
    # Preserve recognizable names while respecting Windows' 20-character limit.
    if len(username) > 20:
        username = username[:11].rstrip('-_') + '-' + hashlib.sha256(username.encode()).hexdigest()[:8]
    if (not re.fullmatch(r'[a-z][a-z0-9_-]{0,19}', username) or username in _RESERVED
            or username.startswith(('lat_', 'latch'))):
        raise AccessError('Actor name cannot be used as a Windows local account', 422)
    return username


def _host(value):
    if not isinstance(value, str) or not value or len(value) > 253:
        raise ValueError('Invalid Windows transport hostname or IP address')
    try:
        ipaddress.ip_address(value)
    except ValueError:
        if not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                   for label in value.rstrip('.').split('.')):
            raise ValueError('Invalid Windows transport hostname or IP address') from None
    return value


def _endpoint(value):
    if not isinstance(value, dict):
        raise ValueError('Windows transport endpoint must be an object')
    _host(value.get('host'))
    if type(value.get('port')) is not int or not 1 <= value['port'] <= 65535:
        raise ValueError('Invalid Windows transport port')


def _failure(operation, error):
    # Never log upstream exception messages, response bodies, or target secrets.
    status = getattr(error, 'code', None)
    if not isinstance(status, int):
        match = re.search(r'HTTP ([0-9]{3})', str(error))
        status = int(match.group(1)) if match else 'unknown'
    logger.warning('Windows target cleanup failed: operation=%s exception=%s status=%s',
                   operation, type(error).__name__, status)


def read_protected_secret(path):
    """Read one UTF-8 password without following links or trusting loose modes."""
    descriptor = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        metadata = os.fstat(descriptor)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid()
                or metadata.st_mode & 0o077 or metadata.st_size > 16384):
            raise ValueError('Unprotected credential file')
        with os.fdopen(descriptor, 'r', encoding='utf-8') as stream:
            descriptor = None
            value = stream.read(16385).removesuffix('\n').removesuffix('\r')
        if not value or len(value) > 4096 or any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise ValueError('Invalid credential file')
        return value
    except (OSError, UnicodeError, ValueError, TypeError):
        raise AccessError('A protected owner-only credential file is required') from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


@dataclass(frozen=True)
class WindowsTarget:
    username: str
    transports: dict
    target_type: str = 'windows'
    network: dict | None = None
    network_strategy: str | None = None

    def __post_init__(self):
        if self.target_type != 'windows':
            raise ValueError('Windows targets require target_type windows')
        if (not isinstance(self.username, str)
                or not re.fullmatch(r'[a-z][a-z0-9_-]{0,19}', self.username)
                or self.username.lower() in _RESERVED):
            raise ValueError('An explicit dedicated Windows local account is required')
        if (not isinstance(self.transports, dict) or not self.transports
                or not set(self.transports) <= {'ssh', 'rdp'}):
            raise ValueError('Windows transports must select ssh and/or rdp')
        if 'ssh' not in self.transports:
            raise ValueError('Windows targets require pinned SSH for account management')
        for transport, endpoint in self.transports.items():
            _endpoint(endpoint)
            fields = {'host', 'port', 'host_public_key'} if transport == 'ssh' else {'host', 'port', 'verify_tls', 'nla'}
            if set(endpoint) != fields:
                raise ValueError('Unexpected or missing Windows transport configuration')
            if transport == 'ssh':
                validate_public_key(endpoint['host_public_key'])
            elif endpoint['verify_tls'] is not True or endpoint['nla'] is not True:
                raise ValueError('Windows RDP requires explicit verify_tls=true and nla=true')
        strategy = (self.network_strategy if self.network_strategy is not None
                    else ('neutron_dnat' if self.network is not None else 'direct'))
        if strategy not in ('direct', 'neutron_dnat'):
            raise ValueError('Unknown Windows network strategy')
        if (strategy == 'neutron_dnat') != (self.network is not None):
            raise ValueError('Windows network strategy conflicts with Nova/Neutron coordinates')
        # Detach from caller-owned dictionaries. Revalidate at issue time too.
        object.__setattr__(self, 'transports', json.loads(json.dumps(self.transports)))
        if self.network is not None:
            fields = {'server_id', 'project_id', 'port_id', 'floating_ip_id', 'internal_ip', 'security_group_id'}
            if not isinstance(self.network, dict) or set(self.network) != fields:
                raise ValueError('Windows OpenStack network coordinates are incomplete')
            coordinates = dict(self.network)
            for key in fields - {'internal_ip'}:
                coordinates[key] = str(uuid.UUID(coordinates[key]))
            coordinates['internal_ip'] = str(ipaddress.IPv4Address(coordinates['internal_ip']))
            hosts = {endpoint['host'] for endpoint in self.transports.values()}
            if len(hosts) != 1:
                raise ValueError('Windows forwarding endpoints must share their inventory floating IP')
            ipaddress.IPv4Address(next(iter(hosts)))
            if len({endpoint['port'] for endpoint in self.transports.values()}) != len(self.transports):
                raise ValueError('Windows transports require distinct external forwarding ports')
            object.__setattr__(self, 'network', coordinates)
        for transport in self.transports:
            self.network_path(transport)

    def network_path(self, transport):
        endpoint = self.transports[transport]
        strategy = (self.network_strategy if self.network_strategy is not None
                    else ('neutron_dnat' if self.network is not None else 'direct'))
        return NetworkPath(strategy, endpoint['host'], endpoint['port'],
                           internal_port=22 if transport == 'ssh' else 3389,
                           **(self.network or {}))



class WindowsTargetAccess:
    def __init__(self, database_path, inventory, permissions, gateway, connection, clock=time.time, *, accounts=None, network=None):
        self.inventory = dict(inventory)
        for target_id, target in self.inventory.items():
            validate_target_id(target_id)
            if not isinstance(target, WindowsTarget):
                raise ValueError('Windows inventory requires WindowsTarget values')
        self._validate_inventory_network_paths()
        self.network = network
        self.permissions = {}
        for actor_id, targets in permissions.items():
            # A mixed OS inventory carries Linux roles alongside Windows
            # transports. Legacy target-only policies cannot authorize Windows.
            # Keep each explicit actor entry even when empty, so it continues to
            # override rather than inherit the Racker default.
            self.permissions[actor_id] = {}
            if isinstance(targets, (list, tuple, set, frozenset)):
                continue
            if not isinstance(targets, dict):
                raise ValueError('Windows policy must explicitly authorize target transports')
            for target_id, transports in targets.items():
                if target_id not in self.inventory:
                    continue
                validate_target_id(target_id)
                if (not isinstance(transports, (list, tuple, set, frozenset))
                        or not set(transports) <= {'ssh', 'rdp'}):
                    raise ValueError('Invalid Windows transport policy')
                self.permissions[actor_id][target_id] = frozenset(transports)
        self.connection = json.loads(json.dumps(connection))
        for transport, endpoint in self.connection.items():
            if transport not in {'ssh', 'rdp'}:
                raise ValueError('Invalid gateway Windows transport')
            _endpoint(endpoint)
            if transport == 'ssh':
                validate_public_key(endpoint.get('host_public_key'))
        if any(not set(target.transports) <= set(self.connection) for target in self.inventory.values()):
            raise ValueError('A gateway endpoint is required for every Windows transport')
        self.gateway, self.clock, self.accounts = gateway, clock, accounts
        self.lock = threading.RLock()
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        self.credential_directory = self.path.parent / (self.path.name + '.credentials')
        self.credential_directory.mkdir(mode=0o700, exist_ok=True)
        metadata = self.credential_directory.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid():
            raise ValueError('Unsafe Windows grant credential directory')
        self.credential_directory.chmod(0o700)
        with self._db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS windows_grants (
                id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, target_id TEXT NOT NULL,
                target_json TEXT NOT NULL, transport TEXT NOT NULL, expires REAL NOT NULL,
                state TEXT NOT NULL, idempotency_key TEXT, payload_hash TEXT NOT NULL,
                gateway_name TEXT NOT NULL, credential_file TEXT,
                cleanup_attempts INTEGER NOT NULL DEFAULT 0,
                UNIQUE(actor_id,idempotency_key))''')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(windows_grants)')}
            if 'lease_json' not in columns:
                db.execute('ALTER TABLE windows_grants ADD COLUMN lease_json TEXT')
            db.execute('''CREATE TABLE IF NOT EXISTS windows_actor_accounts (
                target_key TEXT NOT NULL, actor_id TEXT NOT NULL, username TEXT NOT NULL,
                PRIMARY KEY(target_key,actor_id), UNIQUE(target_key,username))''')

    def _validate_inventory_network_paths(self):
        paths = {}
        for target in self.inventory.values():
            if target.network is None:
                continue
            identity = target.network['server_id']
            coordinates = self._network_coordinates(target)
            if identity in paths and paths[identity] != coordinates:
                raise ValueError('Windows target aliases have conflicting network coordinates')
            paths[identity] = coordinates

    @staticmethod
    def _network_coordinates(target):
        return tuple((transport, target.network_path(transport))
                     for transport in sorted(target.transports))

    def _validate_network_path(self, target):
        self._validate_inventory_network_paths()
        if target.network is None:
            return
        if self.network is None:
            raise AccessError('Windows OpenStack networking is unavailable', 409)
        # Persisted leases, including pending cleanup and removed inventory
        # aliases, own their coordinates until reconciliation is complete.
        with self._db() as db:
            rows = db.execute("SELECT target_json FROM windows_grants WHERE state<>'revoked'").fetchall()
        for row in rows:
            snapshot = json.loads(row['target_json'])
            if (snapshot.get('network') or {}).get('server_id') == target.network['server_id']:
                if self._network_coordinates(WindowsTarget(**snapshot)) != self._network_coordinates(target):
                    raise AccessError('An existing Windows grant owns different network coordinates', 409)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _name(grant_id):
        return 'latch-windows-' + grant_id.replace('-', '')

    @staticmethod
    def _lease(row):
        if row['lease_json']:
            return json.loads(row['lease_json'])
        return {'grant_id': row['id'], 'username': 'lat_' + uuid.UUID(row['id']).hex[:16],
                'expires_at': int(row['expires'])}

    @staticmethod
    def _account_target_key(target):
        endpoint = target.transports['ssh']
        return ('nova:' + target.network['server_id'] if target.network is not None else
                'ssh:' + json.dumps([endpoint['host'].lower(), endpoint['port']], separators=(',', ':')))

    def _actor_password_path(self, target, actor_id):
        identity = json.dumps([self._account_target_key(target), actor_id])
        return self.credential_directory / ('actor-' + hashlib.sha256(identity.encode()).hexdigest())

    def _actor_password(self, target, actor_id):
        # Keep the password stable while SSH or RDP peers retain the account.
        # Rotating it for a second RDP grant would break the first admission.
        path = self._actor_password_path(target, actor_id)
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            return read_protected_secret(path)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            password = 'aA1!' + secrets.token_urlsafe(32)
            stream.write(password)
            stream.flush()
            os.fsync(stream.fileno())
        return password

    def _row(self, grant_id):
        with self._db() as db:
            row = db.execute('SELECT * FROM windows_grants WHERE id=?', (grant_id,)).fetchone()
        if row is None:
            raise AccessError('Grant not found', 404)
        return row

    def _owned(self, actor_id, grant_id):
        row = self._row(grant_id)
        if row['actor_id'] != actor_id:
            raise AccessError('Grant not found', 404)
        return row

    def idempotency_target(self, actor_id, key):
        """Let the OS coordinator enforce actor-scoped keys across platforms."""
        with self._db() as db:
            row = db.execute('SELECT target_id FROM windows_grants WHERE actor_id=? AND idempotency_key=?',
                             (actor_id, key)).fetchone()
        return row['target_id'] if row is not None else None

    def _state(self, grant_id, state):
        with self._db() as db:
            db.execute('UPDATE windows_grants SET state=? WHERE id=?', (state, grant_id))

    def _public(self, row):
        endpoint = self.connection[row['transport']]
        result = {'grant_id': row['id'], 'target_id': row['target_id'], 'target_type': 'windows',
                  'transport': row['transport'], 'state': row['state'], 'expires_at': timestamp(row['expires']),
                  'gateway_host': endpoint['host'], 'gateway_port': endpoint['port']}
        selector = row['gateway_name'] + ':' + row['gateway_name']
        if row['transport'] == 'ssh':
            result.update(gateway_ssh_username=selector, gateway_host_public_key=endpoint['host_public_key'])
        else:
            result['gateway_username'] = selector
        return result

    def issue(self, actor, target_id, public_key=None, ttl_seconds=300, idempotency_key=None, transport='ssh'):
        actor_id = actor.actor_id if isinstance(actor, Actor) else actor
        if transport not in {'ssh', 'rdp'}:
            raise AccessError('Windows transport must be ssh or rdp', 422)
        policy = self.permissions.get(actor_id, self.permissions.get('role:Racker', {}))
        if (target_id not in self.inventory or transport not in policy.get(target_id, ())
                or transport not in self.inventory[target_id].transports):
            raise AccessError('Windows target transport access is not authorized', 403)
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 300:
            raise AccessError('TTL must be between 1 and 300 seconds', 422)
        if transport == 'ssh' or public_key is not None:
            public_key = validate_public_key(public_key)
        if idempotency_key is not None and (not isinstance(idempotency_key, str)
                or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', idempotency_key)):
            raise AccessError('Invalid idempotency key', 422)
        digest = hashlib.sha256(json.dumps([target_id, transport, public_key, ttl_seconds]).encode()).hexdigest()
        with self.lock:
            if idempotency_key is not None:
                with self._db() as db:
                    previous = db.execute('SELECT * FROM windows_grants WHERE actor_id=? AND idempotency_key=?',
                                          (actor_id, idempotency_key)).fetchone()
                if previous is not None:
                    if previous['payload_hash'] != digest:
                        raise AccessError('Idempotency key was used for a different request', 409)
                    return self.get(actor_id, previous['id'])
            target = WindowsTarget(**asdict(self.inventory[target_id]))
            self._validate_network_path(target)
            if self.accounts is None:
                raise AccessError('Windows account management is unavailable', 409)
            if not isinstance(actor, Actor):
                raise AccessError('A validated actor name is required for Windows access', 422)
            grant_id = str(uuid.uuid4())
            name = self._name(grant_id)
            expires = self.clock() + ttl_seconds
            credential_file = str(self.credential_directory / grant_id) if transport == 'rdp' else None
            lease = None
            with self._db() as db:
                if transport in {'ssh', 'rdp'}:
                    target_key = self._account_target_key(target)
                    mapping = db.execute('SELECT username FROM windows_actor_accounts WHERE target_key=? AND actor_id=?',
                                         (target_key, actor_id)).fetchone()
                    if mapping is not None:
                        username = mapping['username']
                    else:
                        username = _actor_username(actor.name)
                        try:
                            db.execute('INSERT INTO windows_actor_accounts VALUES(?,?,?)', (target_key, actor_id, username))
                        except sqlite3.IntegrityError:
                            raise AccessError('Actor name is reserved by another actor on this Windows target', 409) from None
                    lease = {'transport': transport, 'grant_id': grant_id, 'actor_id': actor_id,
                             'username': username, 'expires_at': int(expires)}
                db.execute('''INSERT INTO windows_grants
                    (id,actor_id,target_id,target_json,transport,expires,state,idempotency_key,payload_hash,gateway_name,credential_file,lease_json)
                    VALUES(?,?,?,?,?,?,'creating',?,?,?,?,?)''',
                           (grant_id, actor_id, target_id, json.dumps(asdict(target)), transport, expires,
                            idempotency_key, digest, name, credential_file, json.dumps(lease) if lease else None))
            try:
                NetworkAccess(self.network).ensure(target.network_path('ssh'))
                if transport == 'rdp':
                    self.accounts.check_rdp(target)
                    NetworkAccess(self.network).ensure(target.network_path('rdp'))
                password = None
                if credential_file:
                    password = 'aA1!' + secrets.token_urlsafe(32)
                    descriptor = os.open(credential_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
                        stream.write(password)
                        stream.flush()
                        os.fsync(stream.fileno())
                upstream = {}
                if transport == 'rdp':
                    lease = self._lease(self._row(grant_id))
                    upstream_password = self._actor_password(target, actor_id)
                    self.accounts.ensure(target, dict(lease, password=upstream_password))
                    upstream = {'upstream_username': lease['username'], 'upstream_password': upstream_password}
                else:
                    self.accounts.ensure(target, lease)
                admission_target = replace(target, username=lease['username'])
                self.gateway.provision(name, admission_target, transport, public_key, timestamp(expires),
                                       gateway_password=password, **upstream)
                if self.clock() >= expires:
                    raise AccessError('Grant expired during provisioning')
                self._state(grant_id, 'active')
            except Exception as error:
                self._cleanup(grant_id)
                if isinstance(error, WindowsRdpUnavailable):
                    raise
                raise AccessError('Windows target access provisioning failed; cleanup scheduled') from None
            return self._public(self._row(grant_id))

    def get(self, actor_id, grant_id):
        with self.lock:
            row = self._owned(actor_id, grant_id)
            if row['state'] == 'active' and row['expires'] <= self.clock():
                self._cleanup(grant_id)
                row = self._row(grant_id)
            return self._public(row)

    def credentials(self, actor_id, grant_id):
        with self.lock:
            # get performs ownership and expiry cleanup before any secret read.
            grant = self.get(actor_id, grant_id)
            if grant['transport'] != 'rdp' or grant['state'] != 'active':
                raise AccessError('RDP credentials require an active RDP grant', 409)
            row = self._owned(actor_id, grant_id)
            password = read_protected_secret(row['credential_file'])
            if row['expires'] <= self.clock():
                self._cleanup(grant_id)
                raise AccessError('RDP credentials require an active RDP grant', 409)
            return {'grant_id': grant_id, 'transport': 'rdp', 'expires_at': grant['expires_at'],
                    'gateway_username': grant['gateway_username'],
                    'password': password}

    def revoke(self, actor_id, grant_id):
        with self.lock:
            self._owned(actor_id, grant_id)
            self._cleanup(grant_id)
            return self._public(self._row(grant_id))

    def _cleanup(self, grant_id):
        row = self._row(grant_id)
        if row['state'] == 'revoked':
            return
        with self._db() as db:
            db.execute("UPDATE windows_grants SET state='revoking',cleanup_attempts=cleanup_attempts+1 WHERE id=?", (grant_id,))
        try:
            self.gateway.cleanup(row['gateway_name'])
            if row['credential_file']:
                Path(row['credential_file']).unlink(missing_ok=True)
            if row['transport'] == 'rdp' or row['lease_json']:
                if self.accounts is None:
                    raise AccessError('Windows account cleanup adapter unavailable')
                snapshot = json.loads(row['target_json'])
                # Old stored-password admissions did not create a temporary
                # account; deleting their configured account would be unsafe.
                if 'credential_file' not in snapshot:
                    self.accounts.release(WindowsTarget(**snapshot), self._lease(row))
                    if row['lease_json']:
                        self._release_actor_password(row, WindowsTarget(**snapshot))
            self._release_network(row)
        except Exception as error:
            _failure('grant_resources', error)
            self._state(grant_id, 'cleanup_pending')
            return
        self._state(grant_id, 'revoked')

    def _release_actor_password(self, row, target):
        with self._db() as db:
            peers = db.execute("SELECT target_json FROM windows_grants WHERE actor_id=? AND id<>? AND state<>'revoked' AND lease_json IS NOT NULL",
                               (row['actor_id'], row['id'])).fetchall()
        key = self._account_target_key(target)
        if not any(self._account_target_key(WindowsTarget(**json.loads(peer['target_json']))) == key for peer in peers):
            self._actor_password_path(target, row['actor_id']).unlink(missing_ok=True)

    def _release_network(self, row):
        snapshot = json.loads(row['target_json'])
        if snapshot.get('network') is None:
            return
        if self.network is None:
            raise AccessError('Windows network cleanup adapter unavailable')
        target = WindowsTarget(**snapshot)
        with self._db() as db:
            others = db.execute("SELECT target_json,transport FROM windows_grants WHERE id<>? AND state<>'revoked'",
                                (row['id'],)).fetchall()
        peers = [other for other in others if (json.loads(other['target_json']).get('network') or {}).get(
            'server_id') == target.network['server_id']]
        if row['transport'] == 'rdp' and not any(other['transport'] == 'rdp' for other in peers):
            NetworkAccess(self.network).remove(target.network_path('rdp'))
        if not peers:
            # Account teardown needs SSH; keep that path until cleanup finishes.
            NetworkAccess(self.network).remove(target.network_path('ssh'))

    def sweep(self):
        with self.lock:
            with self._db() as db:
                rows = db.execute("SELECT id FROM windows_grants WHERE state NOT IN ('active','revoked') OR (state='active' AND expires<=?)",
                                  (self.clock(),)).fetchall()
            for row in rows:
                self._cleanup(row['id'])
            return len(rows)


class WindowsGateway(GatewayControl):
    """CA-backed SSH and ephemeral-password RDP; TLS uses system roots."""
    def __init__(self, api, backend='latch-openbao', mount='ssh-client-signer', signing_role='latch-warpgate'):
        super().__init__(api)
        self.backend, self.mount, self.signing_role = backend, mount, signing_role
    def _delete_or_close(self, method, path):
        for attempt in range(5):
            try:
                return super()._delete_or_close(method, path)
            except (urllib.error.HTTPError, RuntimeError) as error:
                if (getattr(error, 'code', None) != 500 and not str(error).endswith('HTTP 500')) or attempt == 4:
                    raise
                time.sleep(0.1 * 2 ** attempt)

    def provision(self, name, target, transport, public_key, expires_at, gateway_password=None, *,
                  upstream_username=None, upstream_password=None):
        if not re.fullmatch(_NAMESPACE, name):
            raise AccessError('Invalid grant namespace')
        target = WindowsTarget(**asdict(target))
        if transport not in target.transports:
            raise AccessError('Windows transport is not configured', 422)
        endpoint = target.transports[transport]
        if transport == 'rdp':
            expected = target.username
            if (upstream_username != expected or not isinstance(upstream_password, str)
                    or len(upstream_password) < 24 or len(upstream_password) > 128
                    or not isinstance(gateway_password, str) or len(gateway_password) < 12
                    or upstream_password == gateway_password):
                raise AccessError('Distinct Windows actor and per-grant gateway credentials are required')
        if transport == 'ssh':
            public_key = validate_public_key(public_key)
        parameters = self.api.request('GET', '/parameters')
        if not parameters.get('recordings_enable'):
            raise AccessError('Warpgate must record sessions')
        if any(role.get('is_default') for role in self.api.request('GET', '/roles')):
            raise AccessError('Default Warpgate roles must be disabled')
        if transport == 'ssh':
            options = ssh_options(endpoint, target.username,
                                  CertificateSSH(self.backend, self.mount, self.signing_role), api=self.api)
            if parameters.get('ssh_host_key_verification') != 'AutoReject':
                raise AccessError('Warpgate must reject unknown SSH host keys')
            kind, key = endpoint['host_public_key'].split()[:2]
            pins = [pin for pin in self.api.request('GET', '/ssh/known-hosts')
                    if pin['host'] == endpoint['host'] and pin['port'] == endpoint['port']]
            if any(pin['key_type'] != kind or pin['key_base64'] != key for pin in pins):
                raise AccessError('Windows target SSH host key conflicts with the pinned key')
            if not pins:
                self.api.request('POST', '/ssh/known-hosts', {'host': endpoint['host'], 'port': endpoint['port'],
                                 'key_type': kind, 'key_base64': key})
        role = self.api.request('POST', '/roles', {'name': name, 'is_default': False})
        user = self.api.request('POST', '/users', {'username': name})
        if transport == 'ssh':
            self.api.request('POST', '/users/' + user['id'] + '/credentials/public-keys',
                             {'label': 'latch-windows-key', 'openssh_public_key': public_key})
        else:
            self.api.request('POST', '/users/' + user['id'] + '/credentials/passwords', {'password': gateway_password})
            options = rdp_options(endpoint, upstream_username, TemporaryPasswordRDP(upstream_password))
        remote_target = self.api.request('POST', '/targets', {
            'name': name, 'description': 'Temporary Latch Windows target grant', 'require_approval': False,
            'ticket_requests_disabled': True, 'ticket_require_approval': False, 'options': options})
        self.api.request('POST', '/targets/' + remote_target['id'] + '/roles/' + role['id'])
        self.api.request('POST', '/users/' + user['id'] + '/roles/' + role['id'], {'expires_at': expires_at})

    def cleanup(self, name):
        if not re.fullmatch(_NAMESPACE, name):
            raise AccessError('Invalid grant namespace')
        failed = False
        try:
            targets = self.api.request('GET', '/targets')
            for target in targets:
                if target['name'] != name:
                    continue
                path = '/targets/' + target['id']
                for role in self.api.request('GET', path + '/roles'):
                    self._delete_or_close('DELETE', path + '/roles/' + role['id'])
                options = target['options']
                if options['kind'] == 'Ssh':
                    peers = [other for other in targets if other['id'] != target['id']
                             and other.get('options', {}).get('kind') == 'Ssh'
                             and (other['options']['host'], other['options']['port']) == (options['host'], options['port'])]
                    # DELETE target removes the endpoint-wide SSH pin. Never delete
                    # foreign peers; retain disabled tombstones while peers need it.
                    if any(not re.fullmatch(r'latch-(?:windows|bootstrap|server|vm)-[0-9a-f]{32}', peer['name'])
                           or self.api.request('GET', '/targets/' + peer['id'] + '/roles') for peer in peers):
                        continue
                    for peer in peers:
                        self._delete_or_close('DELETE', '/targets/' + peer['id'])
                self._delete_or_close('DELETE', path)
        except Exception as error:
            _failure('target_admission', error)
            failed = True
        try:
            sessions, offset = [], 0
            while True:
                page = self.api.request('GET', '/sessions?' + urllib.parse.urlencode(
                    {'username': name, 'active_only': 'true', 'limit': 100, 'offset': offset}))
                sessions.extend(page['items'])
                if len(page['items']) < 100:
                    break
                offset += len(page['items'])
            for session in sessions:
                try:
                    self._delete_or_close('POST', '/sessions/' + session['id'] + '/close')
                except Exception as error:
                    _failure('session_close', error)
                    failed = True
        except Exception as error:
            _failure('active_sessions', error)
            failed = True
        if failed:
            raise AccessError('Warpgate Windows cleanup incomplete')
        for collection, key, endpoint in (('/users', 'username', '/users/'), ('/roles', 'name', '/role/')):
            try:
                for item in self.api.request('GET', collection):
                    if item[key] == name:
                        self._delete_or_close('DELETE', endpoint + item['id'])
            except Exception as error:
                _failure('user' if collection == '/users' else 'role', error)
                failed = True
        if failed:
            raise AccessError('Warpgate Windows cleanup incomplete')

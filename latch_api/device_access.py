"""Short-lived network device target SSH grants; the API supplies the actor.

The API adapter must authenticate before calling this module. Run one service
process per SQLite database and call sweep at startup and periodically. Passwords
are absent from this service's database but are held in Warpgate's persistent
database during each grant. Database journals/backups may retain revoked values.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import stat
import threading
import time
from types import MappingProxyType
import urllib.error
import urllib.parse
import urllib.request
import uuid



# Compatibility exports for callers of the original device module.
from latch_api.access import (AccessError, TARGET_ID_PATTERN, canonical_target_snapshot,
                              timestamp, validate_public_key, validate_target_id)
from latch_api.account_strategies import LDAPAccountManagement
from latch_api.network_access import DirectNetwork, NetworkPath
from latch_api.authentication import TacacsSSH, ssh_options
from latch_api.gateway import GatewayControl


@dataclass(frozen=True)
class NetworkDeviceTarget:
    host: str
    port: int
    host_public_key: str
    access_roles: tuple = ('readonly', 'operator')
    target_type: str = 'network_device'
    transport: str = 'ssh'
    network_strategy: str = 'direct'

    def __post_init__(self):
        if self.target_type != 'network_device' or self.transport != 'ssh':
            raise ValueError('Network device targets require network_device and ssh')
        if self.network_strategy != 'direct':
            raise ValueError('Network device targets require direct networking')
        if not self.host or any(c.isspace() for c in self.host) or not 1 <= self.port <= 65535:
            raise ValueError('Invalid operator device endpoint')
        validate_public_key(self.host_public_key)
        if not set(self.access_roles) <= {'readonly', 'operator', 'admin'}:
            raise ValueError('Unsupported device role')
        object.__setattr__(self, 'access_roles', tuple(self.access_roles))
        self.network_path()

    def network_path(self):
        return NetworkPath(self.network_strategy, self.host, self.port)


@dataclass(frozen=True)
class LDAPLease:
    lease_id: str = field(repr=False)
    username: str
    password: str = field(repr=False)
    ttl_seconds: int


class DeviceTargetAccess:
    """Durable grant coordinator. Dependencies must raise on incomplete operations."""
    def __init__(self, database_path, inventory, permissions, bao, gateway, clock=time.time,
                 *, accounts=None, network=None):
        for target_id in inventory:
            validate_target_id(target_id)
        self.inventory = MappingProxyType(dict(inventory))
        self.permissions = {p: {d: frozenset(r) for d, r in ds.items()} for p, ds in permissions.items()}
        self.bao, self.gateway, self.clock = bao, gateway, clock
        # Keep the original bao positional argument as an injection-compatible
        # alias, while all lifecycle calls go through the account strategy.
        self.accounts = accounts if accounts is not None else LDAPAccountManagement(bao)
        self.network = network if network is not None else DirectNetwork()
        self.lock = threading.Lock()
        self.grant_locks = {}
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Avoid creating a world-readable journal/database even under a permissive umask.
        descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.fchmod(descriptor, 0o600)
        os.close(descriptor)
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
                columns = {row['name'] for row in db.execute('PRAGMA table_info(grants)')}
                if 'principal' in columns:
                    db.execute('ALTER TABLE grants RENAME COLUMN principal TO actor_id')
                if 'device_id' in columns:
                    db.execute('ALTER TABLE grants RENAME COLUMN device_id TO target_id')
                if 'account_id' in columns:
                    db.execute('ALTER TABLE grants RENAME COLUMN account_id TO target_id')
                if 'role' in columns:
                    db.execute('ALTER TABLE grants RENAME COLUMN role TO access_role')
                if 'account_json' in columns:
                    db.execute('ALTER TABLE grants RENAME COLUMN account_json TO target_json')
                elif 'target_json' not in columns:
                    db.execute('ALTER TABLE grants ADD COLUMN target_json TEXT')
                if 'gateway_name' not in columns:
                    db.execute('ALTER TABLE grants ADD COLUMN gateway_name TEXT')
                for row in db.execute('SELECT id,target_id,target_json,gateway_name FROM grants').fetchall():
                    target = inventory.get(row['target_id'])
                    snapshot = json.loads(row['target_json']) if row['target_json'] else (
                        asdict(target) if target else {})
                    snapshot = canonical_target_snapshot(snapshot, 'network_device')
                    snapshot.setdefault('network_strategy', 'direct')
                    if snapshot['network_strategy'] != 'direct':
                        raise ValueError('Unsupported device snapshot network strategy')
                    db.execute('UPDATE grants SET target_json=?,gateway_name=? WHERE id=?',
                               (json.dumps(snapshot), row['gateway_name'] or self._name(row['id']), row['id']))
            db.execute('''CREATE TABLE IF NOT EXISTS grants (
                id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, target_id TEXT NOT NULL,
                access_role TEXT NOT NULL, target_json TEXT NOT NULL, gateway_name TEXT NOT NULL,
                expires REAL NOT NULL, state TEXT NOT NULL,
                lease_id TEXT, cleanup_attempts INTEGER NOT NULL DEFAULT 0)''')

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def _grant_lock(self, grant_id):
        # Only map access is global; network calls never hold the map lock.
        with self.lock:
            return self.grant_locks.setdefault(grant_id, threading.RLock())

    def _row(self, grant_id):
        with self._db() as db:
            row = db.execute('SELECT * FROM grants WHERE id=?', (grant_id,)).fetchone()
        if row is None:
            raise AccessError('Grant not found', 404)
        return row

    def _update(self, grant_id, **values):
        with self._db() as db:
            db.execute('UPDATE grants SET ' + ','.join(k + '=?' for k in values) + ' WHERE id=?',
                       (*values.values(), grant_id))

    @staticmethod
    def _name(grant_id):
        return 'latch-device-' + grant_id.replace('-', '')

    def _public(self, row):
        name = row['gateway_name']
        return {'grant_id': row['id'], 'target_id': row['target_id'], 'access_role': row['access_role'],
                'target_type': 'network_device', 'transport': 'ssh',
                'state': row['state'], 'expires_at': timestamp(row['expires']),
                'gateway_ssh_username': name + ':' + name}

    def issue(self, actor_id, target_id, access_role, public_key, ttl_seconds=300):
        grant_id = str(uuid.uuid4())
        with self._grant_lock(grant_id):
            # The API validates Racker membership; personal policy can narrow
            # role defaults without collapsing distinct actors' grant ownership.
            if access_role not in self.permissions.get(actor_id, self.permissions.get('role:Racker', {})).get(target_id, ()):
                raise AccessError('Network device target access is not authorized', 403)
            device = self.inventory.get(target_id)
            if device is None or access_role not in device.access_roles:
                raise AccessError('Network device target access is not authorized', 403)
            if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 300:
                raise AccessError('TTL must be between 1 and 300 seconds', 422)
            public_key = validate_public_key(public_key)
            expires = self.clock() + ttl_seconds
            with self._db() as db:
                db.execute('''INSERT INTO grants
                    (id,actor_id,target_id,access_role,target_json,gateway_name,expires,state)
                    VALUES(?,?,?,?,?,?,?,?)''',
                           (grant_id, actor_id, target_id, access_role, json.dumps(asdict(device)),
                            self._name(grant_id), expires, 'creating'))
            lease = None
            try:
                self.network.ensure(device.network_path())
                lease = self.accounts.issue(access_role)
                # Persist before provisioning anything downstream so retries can revoke.
                self._update(grant_id, lease_id=lease.lease_id)
                if not lease.lease_id or not lease.username or not lease.password or not 1 <= lease.ttl_seconds <= 300:
                    raise AccessError('Invalid LDAP lease')
                expires = min(expires, self.clock() + lease.ttl_seconds)
                self._update(grant_id, expires=expires)
                self.gateway.provision(self._name(grant_id), device, lease, public_key, timestamp(expires))
                if self.clock() >= expires:
                    raise AccessError('Grant expired during provisioning')
                self._update(grant_id, state='active')
                return self._public(self._row(grant_id))
            except Exception:
                # Never propagate upstream exceptions: they may embed passwords or tokens.
                if lease:
                    # Also handle a failed metadata write immediately after lease issuance.
                    try:
                        self._update(grant_id, lease_id=lease.lease_id)
                    except Exception:
                        try:
                            self.accounts.revoke(lease.lease_id)
                        except Exception:
                            pass
                self._cleanup(grant_id)
                raise AccessError('Network device target access provisioning failed; cleanup scheduled') from None

    def get(self, actor_id, grant_id):
        with self._grant_lock(grant_id):
            row = self._owned(actor_id, grant_id)
            if row['state'] == 'active' and row['expires'] <= self.clock():
                self._cleanup(grant_id)
                row = self._row(grant_id)
            return self._public(row)

    def _owned(self, actor_id, grant_id):
        row = self._row(grant_id)
        if row['actor_id'] != actor_id:
            raise AccessError('Grant not found', 404)
        return row

    def revoke(self, actor_id, grant_id):
        with self._grant_lock(grant_id):
            self._owned(actor_id, grant_id)
            self._cleanup(grant_id)
            return self._public(self._row(grant_id))

    def _cleanup(self, grant_id):
        row = self._row(grant_id)
        if row['state'] == 'revoked':
            return
        self._update(grant_id, state='revoking', cleanup_attempts=row['cleanup_attempts'] + 1)
        failed = False
        try:
            self.gateway.cleanup(row['gateway_name'])
        except Exception:
            failed = True
        if row['lease_id']:
            try:
                self.accounts.revoke(row['lease_id'])
            except Exception:
                failed = True
        if not failed:
            try:
                snapshot = json.loads(row['target_json'])
                if snapshot.get('network_strategy', 'direct') != 'direct':
                    raise ValueError('Unsupported device snapshot network strategy')
                # Pre-snapshot grants can lack an endpoint after inventory
                # removal. Their direct networking never owned resources.
                if 'host' in snapshot:
                    self.network.remove(NetworkDeviceTarget(**snapshot).network_path())
            except Exception:
                failed = True
        self._update(grant_id, state='cleanup_pending' if failed else 'revoked',
                     **({} if failed else {'lease_id': None}))

    def sweep(self):
        with self._db() as db:
            rows = db.execute("SELECT id FROM grants WHERE state NOT IN ('active','revoked') OR (state='active' AND expires<=?)",
                              (self.clock(),)).fetchall()
        cleaned = 0
        for row in rows:
            lock = self._grant_lock(row['id'])
            # An in-flight creation owns its lock; it compensates itself if it
            # expires. A restarted process has no in-flight owners, so its
            # orphaned creating records can be recovered immediately.
            if not lock.acquire(blocking=False):
                continue
            try:
                current = self._row(row['id'])
                # Creation may have completed after the query snapshot.
                if current['state'] == 'revoked' or (current['state'] == 'active' and current['expires'] > self.clock()):
                    continue
                self._cleanup(row['id'])
                cleaned += 1
            finally:
                lock.release()
        return cleaned


class OpenBaoLDAP:
    """Authenticated LDAP-engine client. Token files must be owner-only regular files."""
    def __init__(self, address, token_file, mount='ldap', ca_file=None, timeout=10):
        self.address = address.rstrip('/')
        if urllib.parse.urlsplit(address).scheme not in ('http', 'https'):
            raise ValueError('OpenBao must use HTTP or HTTPS')
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', mount):
            raise ValueError('Invalid LDAP mount')
        self.token_file, self.mount, self.timeout = Path(token_file), mount, timeout
        self.context = ssl.create_default_context(cafile=ca_file)

    def _request(self, method, path, payload=None):
        mode = self.token_file.stat()
        if not stat.S_ISREG(mode.st_mode) or stat.S_IMODE(mode.st_mode) & 0o077:
            raise AccessError('OpenBao token file must have owner-only permissions')
        token = self.token_file.read_text().strip()
        if not token or '\n' in token or '\r' in token:
            raise AccessError('Invalid OpenBao token file')
        request = urllib.request.Request(self.address + '/v1/' + path,
                  data=None if payload is None else json.dumps(payload).encode(), method=method,
                  headers={'X-Vault-Token': token, 'Content-Type': 'application/json'})
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                raise AccessError('OpenBao redirects are not allowed')
        opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=self.context))
        try:
            with opener.open(request, timeout=self.timeout) as response:
                data = response.read(1024 * 1024)
                return json.loads(data) if data else {}
        except Exception:
            raise AccessError('OpenBao LDAP request failed') from None

    def issue(self, role):
        if role not in ('readonly', 'operator', 'admin'):
            raise AccessError('Unsupported LDAP role', 422)
        result = self._request('GET', self.mount + '/creds/' + role)
        try:
            return LDAPLease(result['lease_id'], result['data']['username'], result['data']['password'],
                             int(result['lease_duration']))
        except (KeyError, ValueError, TypeError):
            raise AccessError('Invalid OpenBao LDAP response') from None

    def revoke(self, lease_id):
        self._request('PUT', 'sys/leases/revoke', {'lease_id': lease_id})


class WarpgateGateway(GatewayControl):
    """Adapter for latch_common.warpgate.Api (pinned TLS, admin cookie authentication).

    Uses unique deterministic names so cleanup recovers objects whose creation
    succeeded remotely but whose response was lost. Only this reserved namespace
    is eligible for cleanup. API client request calls must have a bounded timeout.
    """
    def provision(self, name, device, lease, public_key, expires_at):
        parameters = self.api.request('GET', '/parameters')
        if not parameters.get('recordings_enable') or parameters.get('ssh_host_key_verification') != 'AutoReject':
            raise AccessError('Warpgate must enable recordings and strict host key verification')
        if any(role.get('is_default') for role in self.api.request('GET', '/roles')):
            raise AccessError('Default Warpgate roles must be disabled for isolated device grants')
        kind, key = device.host_public_key.split()[:2]
        known = self.api.request('GET', '/ssh/known-hosts')
        matching = [k for k in known if k['host'] == device.host and k['port'] == device.port]
        if any(k['key_type'] != kind or k['key_base64'] != key for k in matching):
            raise AccessError('Network device target host key conflicts with the target key pinned in Warpgate')
        if not matching:
            self.api.request('POST', '/ssh/known-hosts', {'host': device.host, 'port': device.port,
                             'key_type': kind, 'key_base64': key})
        role = self.api.request('POST', '/roles', {'name': name, 'is_default': False})
        user = self.api.request('POST', '/users', {'username': name})
        self.api.request('POST', '/users/' + user['id'] + '/credentials/public-keys',
                         {'label': 'latch-device-key', 'openssh_public_key': public_key})
        target = self.api.request('POST', '/targets', {
            'name': name, 'description': 'Temporary Latch device grant', 'require_approval': False,
            'ticket_requests_disabled': True, 'ticket_require_approval': False,
            'options': ssh_options({'host': device.host, 'port': device.port}, lease.username,
                                   TacacsSSH(lease.password))})
        self.api.request('POST', '/targets/' + target['id'] + '/roles/' + role['id'])
        self.api.request('POST', '/users/' + user['id'] + '/roles/' + role['id'], {'expires_at': expires_at})

    def cleanup(self, name):
        if not re.fullmatch(r'latch-device-[0-9a-f]{32}', name):
            raise AccessError('Invalid grant namespace')
        failed = False
        # Snapshot all pages before closing: closing sessions changes the active list.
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
                self._delete_or_close('POST', '/sessions/' + session['id'] + '/close')
        except Exception:
            failed = True
        # Deleting a target/user also closes any session admitted during the snapshot.
        for collection, key, endpoint in (('/targets', 'name', '/targets/'),
                                           ('/users', 'username', '/users/'),
                                           ('/roles', 'name', '/role/')):
            try:
                for obj in self.api.request('GET', collection):
                    if obj[key] == name:
                        self._delete_or_close('DELETE', endpoint + obj['id'])
            except Exception:
                failed = True
        if failed:
            raise AccessError('Warpgate cleanup incomplete')

"""Durable Linux target grants: isolated gateway admission and shared Neutron leases.

Run one process per database. The process-wide lock deliberately serializes
external changes so the last grant cannot remove a concurrent grant's network
path. Resource intent and trusted inventory snapshots survive process restarts.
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
import sqlite3
import threading
import time
import urllib.parse
import urllib.error
import uuid

from latch_api.access import (AccessError, timestamp, canonical_target_snapshot,
                              validate_target_id, validate_public_key)
from latch_api.gateway import GatewayControl
from latch_api.authentication import CertificateSSH, ssh_options
from latch_api.identity import Actor
from latch_api.network_access import NetworkAccess, NetworkPath

logger = logging.getLogger('uvicorn.error')

def _network_coordinates(snapshot):
    # Old snapshots have no strategy and retain their original Neutron intent.
    fields = {key: value for key, value in snapshot.items() if key in LinuxTarget.__dataclass_fields__}
    if 'account_mode' not in fields and fields.get('username', 'ubuntu') == 'ubuntu':
        fields['account_mode'] = 'legacy'
        fields.setdefault('username', 'ubuntu')
    return LinuxTarget(**fields).network_path()


def _cleanup_failure(operation, error):
    # Upstream exceptions can contain response bodies or credential material.
    # Expose only a fixed operation label, exception class and HTTP status.
    status = getattr(error, 'code', None)
    if not isinstance(status, int):
        match = re.search(r'HTTP ([0-9]{3})', str(error))
        status = int(match.group(1)) if match else None
    logger.warning('Linux target cleanup failed: operation=%s exception=%s status=%s',
                   operation, type(error).__name__, status if status is not None else 'unknown')


@dataclass(frozen=True)
class LinuxTarget:
    # Keep the historical positional field order and flat Neutron snapshots.
    server_id: str | None = None
    project_id: str | None = None
    port_id: str | None = None
    floating_ip_id: str | None = None
    host: str = ''
    port: int = 22
    host_public_key: str = ''
    internal_ip: str | None = None
    security_group_id: str | None = None
    username: str = ''
    target_type: str = 'linux'
    transport: str = 'ssh'
    account_mode: str = 'temporary'
    network_strategy: str = 'neutron_dnat'

    def __post_init__(self):
        if self.target_type != 'linux' or self.transport != 'ssh':
            raise ValueError('Linux targets require linux and ssh')
        self.network_path()
        if self.network_strategy == 'direct' and self.server_id is None:
            identity = uuid.uuid5(uuid.NAMESPACE_URL, 'latch:linux:' + self.host + ':' + str(self.port))
            object.__setattr__(self, 'server_id', str(identity))
        self.network_path()
        if self.account_mode not in ('temporary', 'legacy'):
            raise ValueError('Invalid Linux account mode')
        if self.account_mode == 'temporary' and self.username:
            from latch_common.account_helper import normalize_username
            if normalize_username(self.username) != self.username:
                raise ValueError('Invalid managed username')
        if self.account_mode == 'legacy' and self.username != 'ubuntu':
            raise ValueError('Legacy Linux targets require ubuntu')
        validate_public_key(self.host_public_key)

    def network_path(self):
        return NetworkPath(self.network_strategy, self.host, self.port, server_id=self.server_id,
                           project_id=self.project_id, port_id=self.port_id,
                           floating_ip_id=self.floating_ip_id, internal_ip=self.internal_ip,
                           security_group_id=self.security_group_id)


# Source and persisted-snapshot compatibility for existing OpenStack deployments.
OpenStackLinuxTarget = LinuxTarget


class ServerTargetAccess:
    def __init__(self, database_path, inventory, permissions, network, gateway,
                 connection, clock=time.time, accounts=None):
        self.inventory = dict(inventory)
        for target_id in inventory:
            validate_target_id(target_id)
        self._validate_inventory_network_paths()
        self.permissions = dict(permissions)
        self.accounts = accounts
        self.network, self.gateway, self.clock = network, gateway, clock
        self.connection = dict(connection)
        validate_public_key(self.connection['host_public_key'])
        if not self.connection.get('host') or not 1 <= int(self.connection['port']) <= 65535:
            raise ValueError('Invalid gateway SSH endpoint')
        self.lock = threading.RLock()
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.fchmod(descriptor, 0o600)
        os.close(descriptor)
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            # Preserve durable leases and their existing gateway resource names
            # across the VM-to-server terminology change.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vm_grants'").fetchone():
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='server_grants'").fetchone():
                    raise ValueError('Conflicting legacy grant tables')
                db.execute('ALTER TABLE vm_grants RENAME TO server_grants')
                db.execute('ALTER TABLE server_grants RENAME COLUMN instance_id TO server_id')
                db.execute('ALTER TABLE server_grants RENAME COLUMN vm_json TO server_json')
                columns = {row['name'] for row in db.execute('PRAGMA table_info(server_grants)')}
                if 'gateway_name' not in columns:
                    db.execute('ALTER TABLE server_grants ADD COLUMN gateway_name TEXT')
                for row in db.execute('SELECT id,server_json,gateway_name FROM server_grants').fetchall():
                    snapshot = json.loads(row['server_json'])
                    resource_id = snapshot.pop('instance_id')
                    if 'server_id' in snapshot and snapshot['server_id'] != resource_id:
                        raise ValueError('Conflicting instance_id and server_id in target snapshot')
                    snapshot['server_id'] = resource_id
                    db.execute('UPDATE server_grants SET server_json=?,gateway_name=? WHERE id=?',
                               (json.dumps(snapshot), row['gateway_name'] or
                                'latch-vm-' + row['id'].replace('-', ''), row['id']))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='server_grants'").fetchone():
                columns = {row['name'] for row in db.execute('PRAGMA table_info(server_grants)')}
                if 'principal' in columns:
                    db.execute('ALTER TABLE server_grants RENAME COLUMN principal TO actor_id')
                if 'account_id' in columns:
                    db.execute('ALTER TABLE server_grants RENAME COLUMN account_id TO target_id')
                elif 'target_id' not in columns:
                    db.execute('ALTER TABLE server_grants ADD COLUMN target_id TEXT')
                    db.execute('UPDATE server_grants SET target_id=server_id')
                if 'server_json' in columns:
                    db.execute('ALTER TABLE server_grants RENAME COLUMN server_json TO target_json')
                if 'account_json' in columns:
                    db.execute('ALTER TABLE server_grants RENAME COLUMN account_json TO target_json')
                if 'gateway_name' not in columns:
                    db.execute('ALTER TABLE server_grants ADD COLUMN gateway_name TEXT')
                for row in db.execute('SELECT id,target_json,gateway_name FROM server_grants').fetchall():
                    snapshot = json.loads(row['target_json'])
                    snapshot = canonical_target_snapshot(snapshot, 'linux')
                    db.execute('UPDATE server_grants SET target_json=?,gateway_name=? WHERE id=?',
                               (json.dumps(snapshot), row['gateway_name'] or self._name(row['id']), row['id']))
            db.execute('''CREATE TABLE IF NOT EXISTS server_grants (
                id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, target_id TEXT NOT NULL,
                server_id TEXT NOT NULL, target_json TEXT NOT NULL, expires REAL NOT NULL, state TEXT NOT NULL,
                idempotency_key TEXT, payload_hash TEXT NOT NULL,
                gateway_name TEXT NOT NULL,
                cleanup_attempts INTEGER NOT NULL DEFAULT 0,
                UNIQUE(actor_id, idempotency_key))''')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(server_grants)')}
            if 'lease_json' not in columns:
                db.execute('ALTER TABLE server_grants ADD COLUMN lease_json TEXT')
            db.execute('''CREATE TABLE IF NOT EXISTS actor_accounts (
                server_id TEXT NOT NULL, actor_id TEXT NOT NULL, username TEXT NOT NULL,
                PRIMARY KEY(server_id,actor_id), UNIQUE(server_id,username))''')

    def _validate_inventory_network_paths(self):
        paths = {}
        for target in self.inventory.values():
            coordinates = _network_coordinates(asdict(target))
            if paths.setdefault(target.server_id, coordinates) != coordinates:
                raise ValueError('Targets sharing a server must use the same network coordinates')

    def _validate_grant_network_path(self, target):
        # A server has one shared network lease. Compare only network intent;
        # Login credentials and target host-key metadata remain independent.
        try:
            self._validate_inventory_network_paths()
        except ValueError as error:
            raise AccessError(str(error), 409) from None
        coordinates = _network_coordinates(asdict(target))
        with self._db() as db:
            rows = db.execute("SELECT target_json FROM server_grants WHERE server_id=? AND state<>'revoked'",
                              (target.server_id,)).fetchall()
        if any(_network_coordinates(json.loads(row['target_json'])) != coordinates for row in rows):
            raise AccessError('An existing grant uses different network coordinates for this server', 409)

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
        return 'latch-server-' + grant_id.replace('-', '')

    def _row(self, grant_id):
        with self._db() as db:
            row = db.execute('SELECT * FROM server_grants WHERE id=?', (grant_id,)).fetchone()
        if row is None:
            raise AccessError('Grant not found', 404)
        return row

    def _state(self, grant_id, state):
        with self._db() as db:
            db.execute('UPDATE server_grants SET state=? WHERE id=?', (state, grant_id))

    def _owned(self, actor_id, grant_id):
        row = self._row(grant_id)
        if row['actor_id'] != actor_id:
            raise AccessError('Grant not found', 404)
        return row

    def idempotency_target(self, actor_id, key):
        """Let the OS coordinator enforce actor-scoped keys across platforms."""
        with self._db() as db:
            row = db.execute('SELECT target_id FROM server_grants WHERE actor_id=? AND idempotency_key=?',
                             (actor_id, key)).fetchone()
        return row['target_id'] if row is not None else None

    def _public(self, row):
        name = row['gateway_name']
        result = {'grant_id': row['id'], 'target_id': row['target_id'],
                'target_type': 'linux', 'transport': 'ssh',
                'state': row['state'], 'expires_at': timestamp(row['expires']),
                'gateway_host': self.connection['host'], 'gateway_port': int(self.connection['port']),
                'gateway_host_public_key': self.connection['host_public_key'],
                'gateway_ssh_username': name + ':' + name}
        if row['lease_json']:
            result['access_role'] = json.loads(row['lease_json'])['access_role']
        return result

    def issue(self, actor, target_id, public_key, ttl_seconds=300, idempotency_key=None, access_role=None, transport='ssh'):
        # Authorization is evaluated even for idempotent retries after policy changes.
        # The API has already validated the actor's Racker role. A personal
        # policy overrides the role default; ownership remains the actual ID.
        if not isinstance(actor, Actor):
            raise AccessError('A validated actor name is required', 422)
        if transport != 'ssh':
            raise AccessError('Linux targets require SSH', 422)
        actor_id = actor.actor_id
        policy = self.permissions.get(actor_id, self.permissions.get('role:Racker', {}))
        allowed = policy.get(target_id, ()) if isinstance(policy, dict) else (('standard',) if target_id in policy else ())
        if target_id not in self.inventory or access_role not in allowed:
            raise AccessError('Linux target access is not authorized', 403)
        if access_role not in ('standard', 'admin'):
            raise AccessError('Linux access role must be standard or admin', 422)
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 300:
            raise AccessError('TTL must be between 1 and 300 seconds', 422)
        public_key = validate_public_key(public_key)
        if idempotency_key is not None and not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', idempotency_key):
            raise AccessError('Invalid idempotency key', 422)
        digest = hashlib.sha256(json.dumps([target_id, public_key, ttl_seconds, 'ssh', access_role]).encode()).hexdigest()
        with self.lock:
            server = self.inventory[target_id]
            if idempotency_key is not None:
                with self._db() as db:
                    previous = db.execute('SELECT * FROM server_grants WHERE actor_id=? AND idempotency_key=?',
                                          (actor_id, idempotency_key)).fetchone()
                if previous is not None:
                    legacy_digest = hashlib.sha256(json.dumps([target_id, public_key, ttl_seconds]).encode()).hexdigest()
                    if previous['payload_hash'] != digest and not (previous['lease_json'] is None and previous['payload_hash'] == legacy_digest and access_role == 'standard'):
                        raise AccessError('Idempotency key was used for a different request', 409)
                    return self.get(actor_id, previous['id'])
            if self.accounts is None or server.account_mode != 'temporary':
                raise AccessError('Linux target requires temporary-account cutover', 409)
            self._validate_grant_network_path(server)
            grant_id = str(uuid.uuid4())
            expires = self.clock() + ttl_seconds
            with self._db() as db:
                mapping = db.execute('SELECT username FROM actor_accounts WHERE server_id=? AND actor_id=?',
                                     (server.server_id, actor_id)).fetchone()
                if mapping:
                    username = mapping['username']
                else:
                    from latch_common.account_helper import normalize_username
                    try:
                        username = normalize_username(actor.name)
                    except ValueError:
                        raise AccessError('Actor name cannot be used as a local OS account', 422) from None
                    try:
                        db.execute('INSERT INTO actor_accounts VALUES(?,?,?)', (server.server_id, actor_id, username))
                    except sqlite3.IntegrityError:
                        raise AccessError('Actor name is reserved by another actor on this target', 409) from None
                others = db.execute("SELECT lease_json FROM server_grants WHERE server_id=? AND actor_id=? AND state<>'revoked'",
                                    (server.server_id, actor_id)).fetchall()
                if any(not row['lease_json'] or json.loads(row['lease_json'])['access_role'] != access_role for row in others):
                    raise AccessError('A conflicting account privilege lease is still in effect', 409)
                lease = dict(grant_id=grant_id, actor_id=actor_id, username=username,
                             access_role=access_role, expires=expires, gateway_name=self._name(grant_id))
                db.execute('''INSERT INTO server_grants
                    (id,actor_id,target_id,server_id,target_json,expires,state,idempotency_key,payload_hash,gateway_name,lease_json)
                    VALUES(?,?,?,?,?,?,'creating',?,?,?,?)''',
                           (grant_id, actor_id, target_id, server.server_id, json.dumps(asdict(server)), expires,
                            idempotency_key, digest, self._name(grant_id), json.dumps(lease)))
            try:
                NetworkAccess(self.network).ensure(server.network_path())
                self.accounts.ensure(server, lease)
                self.gateway.provision(self._name(grant_id), replace(server, username=username), public_key, timestamp(expires))
                if self.clock() >= expires:
                    raise AccessError('Grant expired during provisioning')
                self._state(grant_id, 'active')
            except Exception:
                self._cleanup(grant_id)
                raise AccessError('Linux target access provisioning failed; cleanup scheduled') from None
            return self._public(self._row(grant_id))

    def get(self, actor_id, grant_id):
        with self.lock:
            row = self._owned(actor_id, grant_id)
            if row['state'] == 'active' and row['expires'] <= self.clock():
                self._cleanup(grant_id)
                row = self._row(grant_id)
            return self._public(row)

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
            db.execute("UPDATE server_grants SET state='revoking',cleanup_attempts=cleanup_attempts+1 WHERE id=?",
                       (grant_id,))
        try:
            # Do not release the network lease until this grant's admission and
            # existing sessions are confirmed closed.
            self.gateway.cleanup(row['gateway_name'])
            snapshot = json.loads(row['target_json'])
            if row['lease_json']:
                if self.accounts is None:
                    raise AccessError('Account cleanup adapter unavailable')
                self.accounts.release(OpenStackLinuxTarget(**snapshot), json.loads(row['lease_json']))
            with self._db() as db:
                others = db.execute("SELECT 1 FROM server_grants WHERE server_id=? AND id<>? AND state<>'revoked' LIMIT 1",
                                    (row['server_id'], grant_id)).fetchone()
            if others is None:
                # Old snapshots predate managed accounts and retain ubuntu only
                # for network cleanup, never for new admission.
                if 'account_mode' not in snapshot and snapshot.get('username', 'ubuntu') == 'ubuntu':
                    snapshot['account_mode'] = 'legacy'
                NetworkAccess(self.network).remove(LinuxTarget(**snapshot).network_path())
        except Exception as error:
            _cleanup_failure('grant_resources', error)
            self._state(grant_id, 'cleanup_pending')
            return
        self._state(grant_id, 'revoked')

    def sweep(self):
        with self.lock:
            with self._db() as db:
                rows = db.execute("SELECT id FROM server_grants WHERE state NOT IN ('active','revoked') OR (state='active' AND expires<=?)",
                                  (self.clock(),)).fetchall()
            for row in rows:
                self._cleanup(row['id'])
            return len(rows)


class ServerGateway(GatewayControl):
    """Certificate-backed SSH targets; signing credentials remain in Warpgate."""
    def __init__(self, api, backend='latch-openbao', mount='ssh-client-signer', signing_role='latch-warpgate'):
        super().__init__(api)
        self.backend, self.mount, self.signing_role = backend, mount, signing_role

    def _delete_or_close(self, method, path):
        # Warpgate's SQLite writes can briefly conflict with active recordings.
        # These operations are idempotent, including an already-removed 404;
        # retry only HTTP 500, never creation of users, roles or credentials.
        for attempt in range(5):
            try:
                return super()._delete_or_close(method, path)
            except (urllib.error.HTTPError, RuntimeError) as error:
                server_error = getattr(error, 'code', None) == 500 or str(error).endswith('HTTP 500')
                if not server_error or attempt == 4:
                    raise
                time.sleep(0.1 * 2 ** attempt)

    def provision(self, name, server, public_key, expires_at):
        return self._provision(name, server, public_key, expires_at)

    def provision_management(self, name, server, public_key):
        return self._provision(name, server, public_key, timestamp(time.time() + 90), management=True)

    def _provision(self, name, server, public_key, expires_at, *, management=False):
        pattern = r'latch-bootstrap-[0-9a-f]{32}' if management else r'latch-server-[0-9a-f]{32}'
        if not re.fullmatch(pattern, name):
            raise AccessError('Invalid grant namespace')
        parameters = self.api.request('GET', '/parameters')
        if not parameters.get('recordings_enable') or parameters.get('ssh_host_key_verification') != 'AutoReject':
            raise AccessError('Warpgate must record sessions and reject unknown host keys')
        if any(role.get('is_default') for role in self.api.request('GET', '/roles')):
            raise AccessError('Default Warpgate roles must be disabled')
        authentication = CertificateSSH(self.backend, self.mount, 'latch-bootstrap' if management else self.signing_role)
        options = ssh_options({'host': server.host, 'port': server.port}, server.username, authentication, api=self.api)
        kind, key = server.host_public_key.split()[:2]
        pins = [pin for pin in self.api.request('GET', '/ssh/known-hosts')
                if pin['host'] == server.host and pin['port'] == server.port]
        if any(pin['key_type'] != kind or pin['key_base64'] != key for pin in pins):
            raise AccessError('Linux target host key conflicts with the target key pinned in Warpgate')
        if not pins:
            self.api.request('POST', '/ssh/known-hosts', {'host': server.host, 'port': server.port,
                             'key_type': kind, 'key_base64': key})
        retired = None
        if management:
            matches = [item for item in self.api.request('GET', '/targets') if item['name'] == name]
            if len(matches) > 1:
                raise AccessError('Ambiguous management target namespace')
            if matches:
                retired = matches[0]
                options = retired.get('options', {})
                if (options.get('kind'), options.get('host'), options.get('port'), options.get('username')) != (
                        'Ssh', server.host, server.port, 'latch') or self.api.request(
                            'GET', '/targets/' + retired['id'] + '/roles'):
                    raise AccessError('Management target is not an owned disabled admission')
        role = self.api.request('POST', '/roles', {'name': name, 'is_default': False})
        user = self.api.request('POST', '/users', {'username': name})
        self.api.request('POST', '/users/' + user['id'] + '/credentials/public-keys',
                         {'label': 'latch-server-key', 'openssh_public_key': public_key})
        target_payload = {
            'name': name, 'description': 'Temporary Latch Linux target grant', 'require_approval': False,
            'ticket_requests_disabled': True, 'ticket_require_approval': False,
            'options': options}
        if retired is None:
            target = self.api.request('POST', '/targets', target_payload)
        else:
            # Cleanup retains disabled peers to protect Warpgate's endpoint-wide
            # host pin. Reuse only our verified service tombstone on the next
            # operation, rather than colliding with its unique target name.
            self.api.request('PUT', '/targets/' + retired['id'], target_payload)
            target = retired
        self.api.request('POST', '/targets/' + target['id'] + '/roles/' + role['id'])
        self.api.request('POST', '/users/' + user['id'] + '/roles/' + role['id'], {'expires_at': expires_at})

    def cleanup(self, name):
        if not re.fullmatch(r'latch-(?:server|vm|bootstrap|windows)-[0-9a-f]{32}', name):
            raise AccessError('Invalid grant namespace')
        failed = False
        # Close admission before enumerating sessions. Otherwise a login could
        # begin between the session snapshot and deletion of its target. Keep
        # the user until after enumeration so the username filter still works.
        try:
            targets = self.api.request('GET', '/targets')
            for target in targets:
                if target['name'] != name:
                    continue
                path = '/targets/' + target['id']
                for role in self.api.request('GET', path + '/roles'):
                    self._delete_or_close('DELETE', path + '/roles/' + role['id'])
                options = target['options']
                endpoint = (options['host'], options['port'])
                peers = [other for other in targets if other['id'] != target['id']
                         and other.get('options', {}).get('kind') == 'Ssh'
                         and (other['options']['host'], other['options']['port']) == endpoint]
                # Warpgate DELETE target also removes the endpoint-wide host
                # pin. Keep disabled targets until no peer has admission, then
                # collect those tombstones together with the final target.
                if any(not re.fullmatch(r'latch-(?:server|vm|bootstrap|windows)-[0-9a-f]{32}', peer['name'])
                       or self.api.request('GET', '/targets/' + peer['id'] + '/roles') for peer in peers):
                    continue
                for retired in [target, *peers]:
                    if re.fullmatch(r'latch-(?:server|vm|bootstrap|windows)-[0-9a-f]{32}', retired['name']):
                        self._delete_or_close('DELETE', '/targets/' + retired['id'])
        except Exception as error:
            _cleanup_failure('target_admission', error)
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
                    _cleanup_failure('active_session', error)
                    failed = True
        except Exception as error:
            _cleanup_failure('active_sessions', error)
            failed = True
        if failed:
            # A retry must still be able to resolve the grant's username when
            # enumerating active sessions. Deleting its user now can hide an
            # unclosed session from that filter on a later reconciliation.
            raise AccessError('Warpgate cleanup incomplete')
        for collection, key, endpoint in (('/users', 'username', '/users/'),
                                          ('/roles', 'name', '/role/')):
            try:
                for obj in self.api.request('GET', collection):
                    if obj[key] == name:
                        self._delete_or_close('DELETE', endpoint + obj['id'])
            except Exception as error:
                _cleanup_failure('user' if collection == '/users' else 'role', error)
                failed = True
        if failed:
            raise AccessError('Warpgate cleanup incomplete')

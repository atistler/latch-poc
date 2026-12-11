"""Durable Kubernetes grants, independent from renewable upstream credentials."""
import base64
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import stat
import threading
import time
from urllib.parse import urlsplit
import uuid

from latch_api.access import AccessError, timestamp, validate_target_id
from latch_api.identity import Actor
from latch_api.kubernetes_credentials import protected_json


def https_endpoint(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or parsed.path not in ('', '/')
                or parsed.port == 0):
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise ValueError('A trusted HTTPS endpoint without credentials or path is required') from None
    return value.rstrip('/')


def validate_ca(value):
    if value:
        try:
            ssl.create_default_context(cadata=base64.b64decode(value, validate=True).decode('ascii'))
        except (ValueError, UnicodeError, ssl.SSLError):
            raise ValueError('Invalid Kubernetes certificate authority data') from None


@dataclass(frozen=True)
class KubernetesTarget:
    cluster_id: str
    cluster_url: str
    namespace: str
    proxy_namespace: str
    proxy_service_account: str
    certificate_authority_data: str
    access_roles: dict
    target_type: str = 'kubernetes'
    transport: str = 'kubernetes'

    def __post_init__(self):
        validate_target_id(self.cluster_id)
        https_endpoint(self.cluster_url)
        validate_ca(self.certificate_authority_data)
        if self.target_type != 'kubernetes' or self.transport != 'kubernetes':
            raise ValueError('Unsupported Kubernetes target metadata')
        for value in (self.namespace, self.proxy_namespace, self.proxy_service_account):
            if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', value):
                raise ValueError('Invalid Kubernetes namespace or service account')
        if not isinstance(self.access_roles, dict) or not self.access_roles:
            raise ValueError('Kubernetes targets require approved role mappings')
        for role, reference in self.access_roles.items():
            if (role not in ('readonly', 'operator', 'admin') or not isinstance(reference, dict)
                    or set(reference) != {'kind', 'name'} or reference['kind'] not in ('Role', 'ClusterRole')
                    or not isinstance(reference['name'], str)
                    or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,253}', reference['name'])
                    or reference['name'] in ('.', '..')):
                raise ValueError('Invalid approved Kubernetes role mapping')


class KubernetesTargetAccess:
    """Single-process coordinator; persist intent before every external side effect."""
    def __init__(self, database_path, inventory, permissions, provider, cluster, gateway,
                 connection, clock=time.time):
        self.inventory = {key: KubernetesTarget(**asdict(value)) for key, value in inventory.items()}
        for key in self.inventory:
            validate_target_id(key)
        self.permissions = json.loads(json.dumps(permissions))
        for targets in self.permissions.values():
            if not isinstance(targets, dict):
                raise ValueError('Kubernetes policy must explicitly authorize target roles')
            for key, roles in targets.items():
                if key in self.inventory and (not isinstance(roles, list)
                        or not set(roles) <= set(self.inventory[key].access_roles)):
                    raise ValueError('Invalid Kubernetes role policy')
        self.connection = dict(connection)
        if set(self.connection) != {'server', 'certificate_authority_data'}:
            raise ValueError('Kubernetes gateway URL and CA data are required')
        self.connection['server'] = https_endpoint(self.connection['server'])
        validate_ca(self.connection['certificate_authority_data'])
        self.provider, self.cluster, self.gateway, self.clock = provider, cluster, gateway, clock
        self.lock = threading.RLock()
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.fchmod(descriptor, 0o600)
        os.close(descriptor)
        self.secrets = self.path.with_name(self.path.name + '.credentials')
        self.secrets.mkdir(mode=0o700, exist_ok=True)
        metadata = self.secrets.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid():
            raise ValueError('Unsafe Kubernetes credential directory')
        self.secrets.chmod(0o700)
        with self._db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS kubernetes_grants (
                id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, target_id TEXT NOT NULL,
                target_json TEXT NOT NULL, connection_json TEXT NOT NULL,
                access_role TEXT NOT NULL, expires REAL NOT NULL, state TEXT NOT NULL,
                gateway_name TEXT NOT NULL UNIQUE, idempotency_key TEXT, payload_hash TEXT NOT NULL,
                upstream_expires REAL NOT NULL, upstream_hash TEXT NOT NULL,
                UNIQUE(actor_id,idempotency_key))''')
            db.execute('''CREATE TABLE IF NOT EXISTS kubernetes_events (
                grant_id TEXT NOT NULL, occurred REAL NOT NULL, event TEXT NOT NULL)''')

    @contextmanager
    def _db(self):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            yield db

    def _row(self, grant_id, actor_id=None):
        with self._db() as db:
            row = db.execute('SELECT * FROM kubernetes_grants WHERE id=?', (grant_id,)).fetchone()
        if row is None or (actor_id is not None and row['actor_id'] != actor_id):
            raise AccessError('Grant not found', 404)
        return row

    def _event(self, grant_id, event, *, state=None):
        with self._db() as db:
            if state is not None:
                db.execute('UPDATE kubernetes_grants SET state=? WHERE id=?', (state, grant_id))
            db.execute('INSERT INTO kubernetes_events VALUES(?,?,?)', (grant_id, self.clock(), event))

    def idempotency_target(self, actor_id, key):
        with self._db() as db:
            row = db.execute('SELECT target_id FROM kubernetes_grants WHERE actor_id=? AND idempotency_key=?',
                             (actor_id, key)).fetchone()
        return row['target_id'] if row else None

    def _public(self, row):
        return {'grant_id': row['id'], 'target_id': row['target_id'], 'target_type': 'kubernetes',
                'transport': 'kubernetes', 'state': row['state'], 'expires_at': timestamp(row['expires']),
                'gateway_username': row['gateway_name'], 'access_role': row['access_role'],
                'namespace': json.loads(row['target_json'])['namespace']}

    def issue(self, actor, target_id, public_key=None, ttl_seconds=300, idempotency_key=None,
              *, access_role=None, transport='kubernetes'):
        actor_id = actor.actor_id if isinstance(actor, Actor) else actor
        if transport != 'kubernetes' or public_key is not None or access_role not in ('readonly', 'operator', 'admin'):
            raise AccessError('Kubernetes requires a role and accepts no SSH key', 422)
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 300:
            raise AccessError('TTL must be between 1 and 300 seconds', 422)
        if idempotency_key is not None and not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', idempotency_key):
            raise AccessError('Invalid idempotency key', 422)
        policy = self.permissions.get(actor_id, self.permissions.get('role:Racker', {}))
        if (target_id not in self.inventory or access_role not in policy.get(target_id, ())
                or access_role not in self.inventory[target_id].access_roles):
            raise AccessError('Kubernetes target role access is not authorized', 403)
        digest = hashlib.sha256(json.dumps([target_id, transport, access_role, ttl_seconds]).encode()).hexdigest()
        with self.lock:
            if idempotency_key is not None:
                with self._db() as db:
                    old = db.execute('SELECT * FROM kubernetes_grants WHERE actor_id=? AND idempotency_key=?',
                                     (actor_id, idempotency_key)).fetchone()
                if old:
                    if old['payload_hash'] != digest:
                        raise AccessError('Idempotency key was used for a different request', 409)
                    return self.get(actor_id, old['id'])
            target = KubernetesTarget(**asdict(self.inventory[target_id]))
            credential = self.provider.credential(target.cluster_id, 'proxy')
            if credential.expires_at <= self.clock():
                raise AccessError('Kubernetes cluster credential expired')
            grant_id = str(uuid.uuid4())
            name, expires = 'latch-kubernetes-' + uuid.UUID(grant_id).hex, self.clock() + ttl_seconds
            with self._db() as db:
                db.execute('INSERT INTO kubernetes_grants VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (grant_id, actor_id, target_id, json.dumps(asdict(target)), json.dumps(self.connection),
                     access_role, expires, 'creating', name, idempotency_key, digest,
                     credential.expires_at, hashlib.sha256(credential.token.encode()).hexdigest()))
            self._event(grant_id, 'requested')
            try:
                self.cluster.ensure(target, name, access_role)
                token = self.gateway.provision(name, target, credential, timestamp(expires))
                descriptor = os.open(self.secrets / grant_id, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(descriptor, 'w') as stream:
                    json.dump({'token': token}, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                if self.clock() >= min(expires, credential.expires_at):
                    raise AccessError('Grant expired during provisioning')
                self._event(grant_id, 'issued', state='active')
            except Exception:
                self._cleanup(grant_id)
                raise AccessError('Kubernetes target provisioning failed; cleanup scheduled') from None
            return self._public(self._row(grant_id))

    def _refresh(self, row):
        try:
            target = KubernetesTarget(**json.loads(row['target_json']))
            credential = self.provider.credential(target.cluster_id, 'proxy')
            if credential.expires_at <= self.clock():
                raise AccessError('Expired upstream credential')
            digest = hashlib.sha256(credential.token.encode()).hexdigest()
            if digest != row['upstream_hash']:
                self.gateway.refresh(row['gateway_name'], target, credential)
                self._event(row['id'], 'upstream_refreshed')
            if digest != row['upstream_hash'] or credential.expires_at != row['upstream_expires']:
                with self._db() as db:
                    db.execute('UPDATE kubernetes_grants SET upstream_hash=?,upstream_expires=? WHERE id=?',
                               (digest, credential.expires_at, row['id']))
        except Exception:
            # A temporary provider outage may use the last installed, unexpired
            # credential. Never extend its known deadline after a failed update.
            if row['upstream_expires'] <= self.clock():
                self._cleanup(row['id'])

    def get(self, actor_id, grant_id):
        with self.lock:
            row = self._row(grant_id, actor_id)
            if row['state'] == 'active':
                if row['expires'] <= self.clock():
                    self._cleanup(grant_id)
                elif row['upstream_expires'] <= self.clock():
                    self._refresh(row)
            return self._public(self._row(grant_id))

    def credentials(self, actor_id, grant_id):
        with self.lock:
            grant = self.get(actor_id, grant_id)
            if grant['state'] != 'active':
                raise AccessError('Kubernetes credentials require an active grant', 409)
            row = self._row(grant_id, actor_id)
            token = protected_json(self.secrets / grant_id)['token']
            if self.clock() >= min(row['expires'], row['upstream_expires']):
                self._cleanup(grant_id)
                raise AccessError('Kubernetes credentials require an active grant', 409)
            endpoint = json.loads(row['connection_json'])
            self._event(grant_id, 'credentials_retrieved')
            return {'grant_id': grant_id, 'transport': 'kubernetes', 'expires_at': grant['expires_at'],
                    'gateway_username': row['gateway_name'], 'namespace': grant['namespace'],
                    'server': endpoint['server'] + '/' + row['gateway_name'],
                    'certificate_authority_data': endpoint['certificate_authority_data'], 'token': token}

    def revoke(self, actor_id, grant_id):
        with self.lock:
            self._row(grant_id, actor_id)
            self._cleanup(grant_id)
            return self._public(self._row(grant_id))

    def _cleanup(self, grant_id):
        row = self._row(grant_id)
        if row['state'] == 'revoked':
            return
        self._event(grant_id, 'cleanup_attempt', state='revoking')
        failed = False
        for operation in (lambda: self.gateway.cleanup(row['gateway_name']),
                          lambda: self.cluster.cleanup(KubernetesTarget(**json.loads(row['target_json'])), row['gateway_name']),
                          lambda: (self.secrets / grant_id).unlink(missing_ok=True)):
            try:
                operation()
            except Exception:
                failed = True
        self._event(grant_id, 'cleanup_pending' if failed else 'revoked',
                    state='cleanup_pending' if failed else 'revoked')

    def sweep(self):
        with self.lock:
            with self._db() as db:
                rows = db.execute("SELECT * FROM kubernetes_grants WHERE state<>'revoked'").fetchall()
            for row in rows:
                if row['state'] != 'active' or row['expires'] <= self.clock():
                    self._cleanup(row['id'])
                else:
                    self._refresh(row)
            return len(rows)

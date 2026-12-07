#!/usr/bin/python3
"""Root-owned target account helper; stdin is data, never a shell command.

The ledger deliberately retains username/UID reservations and released grants.
No home or other actor files are recursively deleted. This file is also rendered
verbatim into cloud-init and therefore uses only the Python standard library.
"""
from contextlib import contextmanager
import fcntl
import grp
import hashlib
import json
import math
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4


MAX_INPUT = 8192
UID_MIN, UID_MAX = 60001, 64999  # Outside Ubuntu's normal human UID allocation.
USERNAME = re.compile(r'[a-z][a-z0-9_-]{0,31}', re.ASCII)
PROTECTED = frozenset(('root', 'admin', 'administrator', 'ubuntu', 'latch', 'latch-other',
                       'latch-actors', 'latch-management',
                       'nobody', 'daemon', 'bin', 'sys', 'sync', 'games', 'man', 'lp',
                       'mail', 'news', 'uucp', 'proxy', 'www-data', 'backup', 'list',
                       'irc', 'gnats', 'systemd-network', 'systemd-resolve', 'sshd'))
FIELDS = frozenset(('operation', 'grant_id', 'actor_id', 'username', 'access_role',
                    'expires', 'gateway_name'))


class AccountError(ValueError):
    """An unsafe request or ownership mismatch; no unrelated account is changed."""


def normalize_username(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 255:
        raise AccountError('A validated actor name is required')
    username = re.sub(r'[^a-z0-9_-]+', '-', name.lower(), flags=re.ASCII).strip('-')
    if not USERNAME.fullmatch(username) or username in PROTECTED:
        raise AccountError('Actor name cannot be used as a managed username')
    return username


def _uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def validate_lease(lease):
    if not isinstance(lease, dict) or set(lease) != FIELDS:
        raise AccountError('Invalid account operation fields')
    if lease['operation'] not in ('ensure', 'release') or not _uuid(lease['grant_id']):
        raise AccountError('Invalid account operation')
    username, actor = lease['username'], lease['actor_id']
    if not isinstance(username, str) or normalize_username(username) != username:
        raise AccountError('Invalid managed username')
    if (not isinstance(actor, str) or not 1 <= len(actor) <= 255
            or any(ord(c) < 33 or ord(c) > 126 for c in actor)):
        raise AccountError('Invalid actor ID')
    if lease['access_role'] not in ('standard', 'admin'):
        raise AccountError('Invalid Linux access role')
    expires = lease['expires']
    if (type(expires) not in (int, float) or not math.isfinite(expires) or expires <= 0):
        raise AccountError('Invalid lease expiry')
    if lease['gateway_name'] != 'latch-server-' + UUID(lease['grant_id']).hex:
        raise AccountError('Invalid grant gateway identity')


def _atomic_write(path, content, mode=0o600):
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class AccountHelper:
    def __init__(self, directory=Path('/var/lib/latch-accounts'), backend=None, *, clock=time.time):
        self.directory = Path(directory)
        self.backend = backend if backend is not None else LinuxAccounts()
        self.clock = clock

    @contextmanager
    def _locked(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise AccountError('Unsafe account ledger directory')
        fd = os.open(self.directory / 'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise AccountError('Unsafe account ledger lock')
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _load(self):
        path = self.directory / 'ledger.json'
        if not path.exists():
            return {'version': 1, 'accounts': {}, 'grants': {}}
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise AccountError('Unsafe account ledger file')
        try:
            ledger = json.loads(path.read_text())
            if (ledger['version'] != 1 or not isinstance(ledger['accounts'], dict)
                    or not isinstance(ledger['grants'], dict)):
                raise ValueError()
            for username, account in ledger['accounts'].items():
                if (normalize_username(username) != username or account['username'] != username
                        or type(account['uid']) is not int or not UID_MIN <= account['uid'] <= UID_MAX
                        or not re.fullmatch(r'latch-managed-[0-9a-f]{64}-[0-9a-f]{32}', account['marker'])
                        or account['state'] not in ('creating', 'active', 'deleting', 'deleted')):
                    raise ValueError()
            for grant_id, grant in ledger['grants'].items():
                validate_lease(grant['lease'])
                if grant_id != grant['lease']['grant_id'] or grant['state'] not in (
                        'creating', 'active', 'releasing', 'released'):
                    raise ValueError()
        except (ValueError, KeyError, TypeError):
            raise AccountError('Invalid account ledger') from None
        return ledger

    def _save(self, ledger):
        _atomic_write(self.directory / 'ledger.json', json.dumps(ledger, sort_keys=True) + '\n')

    def _owned(self, account):
        actual = self.backend.lookup(account['username'])
        if actual is not None and (actual['uid'] != account['uid']
                                   or actual['marker'] != account['marker']):
            raise AccountError('Managed account ownership mismatch')
        return actual

    def apply(self, lease):
        validate_lease(lease)
        lease = dict(lease)
        with self._locked():
            ledger = self._load()
            grant = ledger['grants'].get(lease['grant_id'])
            if grant is not None:
                expected = dict(grant['lease'], operation=lease['operation'])
                if lease != expected:
                    raise AccountError('Grant lease is immutable')
            if lease['operation'] == 'release':
                return self._release(ledger, lease, grant)
            now = self.clock()
            if not now < lease['expires'] <= now + 300:
                raise AccountError('Lease must expire within five minutes')
            if grant is not None and grant['state'] not in ('creating', 'active'):
                raise AccountError('Released grants cannot be recreated')
            account = ledger['accounts'].get(lease['username'])
            if any(a['actor_id'] == lease['actor_id'] and a['username'] != lease['username']
                   for a in ledger['accounts'].values()):
                raise AccountError('Actor already has a reserved username')
            if account is not None and account['actor_id'] != lease['actor_id']:
                raise AccountError('Username is reserved for another actor')
            peers = [g for g in ledger['grants'].values()
                     if g['lease']['username'] == lease['username'] and g['state'] != 'released']
            if any(g['lease']['access_role'] != lease['access_role'] for g in peers):
                raise AccountError('Account has a conflicting privilege lease')
            if account is not None and account['state'] == 'deleting':
                raise AccountError('Account cleanup must finish before another grant')
            if account is None:
                if self.backend.lookup(lease['username']) is not None:
                    raise AccountError('Username belongs to an unmanaged account')
                self.backend.check_new(lease['username'])
                reserved = {a['uid'] for a in ledger['accounts'].values()}
                uid = next((uid for uid in range(UID_MIN, UID_MAX + 1)
                            if uid not in reserved and not self.backend.uid_in_use(uid)), None)
                if uid is None:
                    raise AccountError('Managed UID range exhausted')
                account = {'username': lease['username'], 'actor_id': lease['actor_id'], 'uid': uid,
                           'marker': 'latch-managed-' + hashlib.sha256(lease['actor_id'].encode()).hexdigest()
                                     + '-' + uuid4().hex, 'state': 'creating'}
                ledger['accounts'][lease['username']] = account
            actual = self._owned(account)
            if actual is not None and set(actual['groups']) - {lease['username'], 'latch-actors'}:
                raise AccountError('Managed account has unexpected supplementary groups')
            if grant is None:
                grant = {'lease': dict(lease), 'state': 'creating'}
                ledger['grants'][lease['grant_id']] = grant
            if actual is None:
                if self.backend.uid_in_use(account['uid']):
                    raise AccountError('Reserved UID belongs to another account')
                account['state'] = 'creating'
            self._save(ledger)  # Ownership and grant intent precede useradd/sudo.
            if actual is None:
                self.backend.create(account['username'], account['uid'], account['marker'])
            self.backend.activate(account['username'], account['uid'])
            self.backend.set_role(account['username'], lease['access_role'])
            account['state'], grant['state'] = 'active', 'active'
            self._save(ledger)
            return {'ok': True, 'state': 'active', 'username': account['username'], 'uid': account['uid']}

    def _release(self, ledger, lease, grant):
        if grant is None:
            # Release-before-ensure is safe and prevents a delayed ensure replay.
            ledger['grants'][lease['grant_id']] = {'lease': dict(lease), 'state': 'released'}
            self._save(ledger)
            return {'ok': True, 'state': 'released'}
        if grant['state'] == 'released':
            return {'ok': True, 'state': 'released'}
        account = ledger['accounts'].get(lease['username'])
        if account is None or account['actor_id'] != lease['actor_id']:
            raise AccountError('Account lease ownership mismatch')
        actual = self._owned(account)
        grant['state'] = 'releasing'
        self._save(ledger)  # Admission is denied even if any cleanup command fails.
        peers = [g for g in ledger['grants'].values() if g is not grant
                 and g['lease']['username'] == lease['username'] and g['state'] != 'released']
        if not peers:
            account['state'] = 'deleting'
            self._save(ledger)
            if actual is not None:
                self.backend.disable(account['username'])
                self.backend.terminate(account['username'], account['uid'])
            self.backend.set_role(account['username'], 'standard')
            self.backend.retain_home(account['username'], account['uid'])
            if actual is not None:
                self.backend.delete(account['username'])
            account['state'] = 'deleted'
        grant['state'] = 'released'
        self._save(ledger)
        return {'ok': True, 'state': 'released'}

    def principal(self, username, key_id):
        if not isinstance(key_id, str) or len(key_id) > 256:
            return None
        match = re.fullmatch(r'warpgate:(latch-(?:server|bootstrap)-[0-9a-f]{32}):([0-9a-f-]{36})', key_id)
        if match is None or not _uuid(match[2]):
            return None
        if username == 'latch':
            return 'latch' if match[1].startswith('latch-bootstrap-') else None
        try:
            if normalize_username(username) != username or not match[1].startswith('latch-server-'):
                return None
            with self._locked():
                ledger = self._load()
                grant_id = str(UUID(match[1].removeprefix('latch-server-')))
                grant = ledger['grants'].get(grant_id)
                account = ledger['accounts'].get(username)
                if (grant is None or account is None or grant['state'] != 'active'
                        or account['state'] != 'active' or grant['lease']['username'] != username
                        or grant['lease']['actor_id'] != account['actor_id']
                        or grant['lease']['gateway_name'] != match[1]
                        or grant['lease']['expires'] <= self.clock() or self._owned(account) is None):
                    return None
                return username
        except AccountError:
            return None


class LinuxAccounts:
    """Small fixed-command backend. All caller-derived identifiers are validated."""
    sudo_header = '# Managed by latch-accounts; do not edit.\n'

    def _run(self, *arguments, allowed=(0,)):
        result = subprocess.run(arguments, stdin=subprocess.DEVNULL, capture_output=True,
                                env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'}, timeout=30)
        if result.returncode not in allowed:
            raise AccountError('OS account operation failed')

    def lookup(self, username):
        try:
            user = pwd.getpwnam(username)
        except KeyError:
            return None
        groups = {grp.getgrgid(gid).gr_name for gid in os.getgrouplist(username, user.pw_gid)}
        return {'uid': user.pw_uid, 'marker': user.pw_gecos, 'groups': groups}

    def uid_in_use(self, uid):
        try:
            pwd.getpwuid(uid)
            return True
        except KeyError:
            return False

    def check_new(self, username):
        if os.path.lexists('/home/' + username):
            raise AccountError('Unmanaged home directory already exists')

    def create(self, username, uid, marker):
        home = Path('/home') / username
        if os.path.lexists(home):
            info = home.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid):
                raise AccountError('Retained home ownership mismatch')
        else:
            home.mkdir(mode=0o700)
        self._run('/usr/sbin/useradd', '--no-create-home', '--uid', str(uid), '--user-group',
                  '--groups', 'latch-actors', '--home-dir', str(home), '--shell', '/bin/bash',
                  '--comment', marker, '--password', '!', username)

    def activate(self, username, uid):
        home = Path('/home') / username
        info = home.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid):
            raise AccountError('Managed home ownership mismatch')
        user = pwd.getpwnam(username)
        os.chown(home, uid, user.pw_gid)
        home.chmod(0o700)

    def set_role(self, username, role):
        path = Path('/etc/sudoers.d') / ('latch-account-' + username)
        if os.path.lexists(path):
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                    or not path.read_text().startswith(self.sudo_header)):
                raise AccountError('Unmanaged sudo policy collision')
        if role == 'admin':
            _atomic_write(path, self.sudo_header + f'{username} ALL=(ALL:ALL) NOPASSWD: ALL\n', 0o440)
        elif path.exists():
            path.unlink()

    def disable(self, username):
        self._run('/usr/sbin/usermod', '--lock', '--shell', '/usr/sbin/nologin', username)

    def terminate(self, username, uid):
        # Kill all remaining UID processes, including detached jobs. Root-level
        # persistence created by administrators is outside this account boundary.
        self._run('/usr/bin/pkill', '-KILL', '-u', str(uid), allowed=(0, 1))

    def retain_home(self, username, uid):
        home = Path('/home') / username
        if not os.path.lexists(home):
            return
        info = home.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid):
            raise AccountError('Retained home ownership mismatch')
        os.chown(home, 0, 0)
        home.chmod(0o700)

    def delete(self, username):
        self._run('/usr/sbin/userdel', username)  # Deliberately no --remove.


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if os.geteuid() != 0:
        print('Account helper requires root', file=sys.stderr)
        return 1
    helper = AccountHelper()
    try:
        if len(argv) == 3 and argv[0] == '--principal':
            principal = helper.principal(argv[1], argv[2])
            if principal:
                print(principal)
            return 0
        if argv:
            raise AccountError('Invalid helper arguments')
        payload = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(payload) > MAX_INPUT:
            raise AccountError('Account request exceeds size limit')
        lease = json.loads(payload, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        print(json.dumps(helper.apply(lease)))
        return 0
    except Exception:
        # Do not print credentials, raw request data, subprocess output or traces.
        print('Account operation rejected or incomplete', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

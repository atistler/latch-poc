"""Prepare native RDP connections without placing passwords in argv or .rdp files.

FreeRDP receives the gateway password on a private stdin pipe. Other clients
prompt for it; Latch never prints it or copies it into a shared clipboard.
"""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
from uuid import UUID


def _write(path, content):
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def client_command(connection, host, port, username):
    """Find a supported client; retain its normal certificate verification."""
    if platform.system() == 'Darwin':
        for name in ('Windows App', 'Microsoft Remote Desktop'):
            if any((directory / (name + '.app')).is_dir()
                   for directory in (Path('/Applications'), Path.home() / 'Applications')):
                return ['open', '-a', name, str(connection)]
    if platform.system() == 'Windows' and shutil.which('mstsc'):
        return ['mstsc', str(connection)]
    for name in ('xfreerdp3', 'xfreerdp', 'sdl-freerdp'):
        executable = shutil.which(name)
        if executable:
            # The pinned gateway accepts viewer TLS and authenticates credentials
            # itself; its separate connection to Windows requires NLA.
            return [executable, '/v:' + host + ':' + str(port), '/u:' + username,
                    '/sec:tls', '/from-stdin:force']
    return None


def remove_credentials(state, grant_id):
    """Forget the local gateway secret after confirmed revocation."""
    directory = Path(state) / 'rdp'
    if directory.is_symlink():
        raise RuntimeError('RDP credential directory must not be a symlink')
    (directory / (str(UUID(grant_id)) + '.credentials.json')).unlink(missing_ok=True)


def connect(state, grant, credentials):
    if grant.get('state') != 'active' or grant.get('transport') != 'rdp' or grant.get('target_type') != 'windows':
        raise RuntimeError('Grant is not active for Windows RDP')
    grant_id = str(UUID(grant['grant_id']))
    host, port = grant['gateway_host'], grant['gateway_port']
    username = grant['gateway_username']
    if not isinstance(host, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:_-]{0,252}', host):
        raise ValueError('Invalid RDP gateway host')
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('Invalid RDP gateway port')
    if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,255}', username):
        raise ValueError('Invalid RDP gateway username')
    credential_username = credentials.get('gateway_username', credentials.get('username'))
    password = credentials.get('password')
    if credential_username != username or not isinstance(password, str) or not 1 <= len(password) <= 4096:
        raise ValueError('Invalid gateway credentials for this grant')
    directory = Path(state) / 'rdp'
    if directory.is_symlink():
        raise RuntimeError('RDP credential directory must not be a symlink')
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory.chmod(0o700)
    connection = directory / (grant_id + '.rdp')
    secret_file = directory / (grant_id + '.credentials.json')
    address = '[' + host + ']' if ':' in host else host
    _write(connection, '\n'.join((
        'full address:s:' + address + ':' + str(port), 'username:s:' + username,
        'prompt for credentials:i:1', 'authentication level:i:2',
        'enablecredsspsupport:i:0', 'redirectclipboard:i:0',
        'redirectprinters:i:0', 'drivestoredirect:s:', '')))
    _write(secret_file, json.dumps(credentials) + '\n')
    print('RDP connection: ' + str(connection))
    print('Gateway credentials (private; enter the password when prompted): ' + str(secret_file))
    print('Trust the lab gateway issuing CA in your native client; verify its identity before connecting.')
    command = client_command(connection, address, port, username)
    if command:
        if '/from-stdin:force' in command:
            # TLS-only viewer authentication does not trigger FreeRDP's NLA
            # password prompt. Force the stdin read without exposing argv/env.
            subprocess.run(command, check=True, input=password + '\n', text=True)
        else:
            subprocess.run(command, check=True)
    else:
        print('No supported native RDP client found. Open the prepared connection in a native RDP client; the grant remains valid.')
    return {'connection': connection, 'credentials': secret_file, 'launched': command is not None}

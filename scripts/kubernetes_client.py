"""Private kubeconfig delivery for an owner-authorized Kubernetes grant."""
import base64
import json
import os
from pathlib import Path
import ssl
import stat
import tempfile
from urllib.parse import urlsplit
from uuid import UUID


def write_kubeconfig(state, grant, credentials):
    try:
        grant_id = str(UUID(grant['grant_id']))
        name = 'latch-kubernetes-' + UUID(grant_id).hex
        if (grant['state'] != 'active' or grant['target_type'] != 'kubernetes'
                or grant['transport'] != 'kubernetes' or grant['gateway_username'] != name
                or any(credentials[key] != grant[key] for key in
                       ('grant_id', 'transport', 'expires_at', 'gateway_username', 'namespace'))):
            raise ValueError()
        endpoint = urlsplit(credentials['server'])
        if (endpoint.scheme != 'https' or not endpoint.hostname or endpoint.username or endpoint.password
                or endpoint.query or endpoint.fragment or endpoint.path != '/' + name or endpoint.port == 0):
            raise ValueError()
        token = credentials['token']
        if (not isinstance(token, str) or not 1 <= len(token) <= 16384
                or any(ord(c) < 33 or ord(c) > 126 for c in token)):
            raise ValueError()
        ca = credentials['certificate_authority_data']
        if ca:
            ssl.create_default_context(cadata=base64.b64decode(ca, validate=True).decode('ascii'))
    except (KeyError, ValueError, TypeError, AttributeError, ssl.SSLError, UnicodeError):
        raise RuntimeError('Invalid or inactive Kubernetes gateway credentials') from None
    directory = Path(state) / 'kubeconfigs'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = directory.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid():
        raise RuntimeError('Unsafe kubeconfig directory')
    directory.chmod(0o700)
    cluster = {'server': credentials['server']}
    if ca:
        cluster['certificate-authority-data'] = ca
    config = {'apiVersion': 'v1', 'kind': 'Config',
        'clusters': [{'name': name, 'cluster': cluster}],
        'users': [{'name': name, 'user': {'token': token}}],
        'contexts': [{'name': name, 'context': {'cluster': name, 'user': name, 'namespace': grant['namespace']}}],
        'current-context': name}
    descriptor, temporary = tempfile.mkstemp(prefix='.' + grant_id + '-', dir=directory)
    path = directory / (grant_id + '.json')
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(config, stream, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return path


def remove_credentials(state, grant_id):
    (Path(state) / 'kubeconfigs' / (str(UUID(grant_id)) + '.json')).unlink(missing_ok=True)

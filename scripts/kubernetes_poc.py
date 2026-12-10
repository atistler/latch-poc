#!/usr/bin/env python3
"""Isolated, real-cluster Warpgate acceptance spike; no production grant API changes."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from latch_common.warpgate import Api

STATE = ROOT / '.state/kubernetes-poc'
COMPOSE = ['docker', 'compose', '-f', str(ROOT / 'compose.kubernetes-poc.yaml')]
ADMIN_URL = 'https://localhost:9240'
KUBE_URL = 'https://localhost:9241'


def compose(*args, data=None, expected=(0,)):
    result = subprocess.run(COMPOSE + list(args), input=data, text=True,
                            capture_output=True, cwd=ROOT, timeout=180)
    if result.returncode not in expected:
        # Some kubectl commands return credentials. Never include stdout here.
        raise RuntimeError(f'Compose {args[0]} failed: {result.stderr[-1200:]}')
    return result.stdout


def kubectl(*args, data=None, expected=(0,)):
    return compose('exec', '-T', 'cluster', 'kubectl', *args, data=data, expected=expected)


def apply(*objects):
    kubectl('apply', '-f', '-', data=json.dumps({
        'apiVersion': 'v1', 'kind': 'List', 'items': list(objects)}))


def resource(kind, name, namespace=None, **fields):
    api = 'rbac.authorization.k8s.io/v1' if kind in (
        'Role', 'RoleBinding', 'ClusterRole', 'ClusterRoleBinding') else 'v1'
    metadata = {'name': name}
    if namespace:
        metadata['namespace'] = namespace
    return dict(apiVersion=api, kind=kind, metadata=metadata, **fields)


def private_write(path, content):
    path.write_text(content)
    path.chmod(0o600)


def wait_for(check, description, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except (RuntimeError, OSError, urllib.error.URLError):
            pass
        time.sleep(.2)
    raise RuntimeError(f'Timed out: {description}')


def opener(context, cookies=False):
    handlers = [urllib.request.ProxyHandler({}),
                urllib.request.HTTPSHandler(context=context)]
    if cookies:
        handlers.append(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    return urllib.request.build_opener(*handlers)


def http_request(client, method, url, body=None, headers=None):
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json',
               **(headers or {})}
    request = urllib.request.Request(url, method=method, headers=headers,
        data=None if body is None else json.dumps(body).encode())
    try:
        with client.open(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def require(condition, description):
    if not condition:
        raise RuntimeError(description)


class Poc:
    def __init__(self, kubectl_binary='kubectl'):
        self.kubectl_binary = kubectl_binary
        self.run_id = uuid4().hex[:10]
        self.namespace = 'latch-poc-' + self.run_id
        self.foreign = 'latch-private-' + self.run_id
        self.target_name = 'kubernetes-' + self.run_id
        self.proxy = 'proxy-' + self.run_id
        self.users = []
        self.roles = []
        self.watches = []
        self.target = None
        self.evidence = {'run_id': self.run_id, 'checks': {}, 'grants': []}

    def check(self, name, condition):
        require(condition, f'FAILED: {name}')
        self.evidence['checks'][name] = True
        print('PASS ' + name, flush=True)

    def boot(self, build):
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        STATE.chmod(0o700)
        for name in ('audit', 'warpgate'):
            (STATE / name).mkdir(exist_ok=True, mode=0o700)
        password = STATE / 'warpgate/admin-password'
        if not password.exists():
            private_write(password, secrets.token_urlsafe(32) + '\n')
        print('Starting isolated API-only Kubernetes cluster', flush=True)
        compose('up', '-d', 'cluster')
        wait_for(lambda: kubectl('get', '--raw=/readyz').strip() == 'ok',
                 'Kubernetes readiness', timeout=120)
        private_write(STATE / 'cluster-ca.crt', compose('exec', '-T', 'cluster',
            'cat', '/var/lib/rancher/k3s/server/tls/server-ca.crt'))
        print('Starting Warpgate 0.31.1', flush=True)
        compose('up', '-d', *(['--build'] if build else []), 'gateway')
        self.admin = wait_for(lambda: Api(ADMIN_URL, STATE), 'gateway readiness', 60)
        self.context = ssl.create_default_context(
            cafile=str(STATE / 'warpgate/tls.certificate.pem'))
        self.client = opener(self.context)
        self.evidence['warpgate_version'] = compose('exec', '-T', 'gateway',
                                                   'warpgate', 'version').strip()
        self.evidence['kubernetes_version'] = json.loads(kubectl('version', '-o', 'json'))['serverVersion']['gitVersion']
        self.check('Warpgate 0.31.1 running', '0.31.1' in self.evidence['warpgate_version'])
        client = subprocess.run([self.kubectl_binary, 'version', '--client', '-o', 'json'],
                                capture_output=True, text=True, check=True, timeout=20)
        client_version = json.loads(client.stdout)['clientVersion']
        self.evidence['kubectl_version'] = client_version['gitVersion']
        server_minor = int(self.evidence['kubernetes_version'].split('.')[1])
        self.check('supported kubectl version skew', client_version['major'] == '1' and
                   abs(int(client_version['minor'].rstrip('+')) - server_minor) <= 1)

    def setup(self):
        apply(resource('Namespace', self.namespace), resource('Namespace', self.foreign),
              resource('ServiceAccount', self.proxy, self.namespace),
              resource('ConfigMap', 'fixture', self.namespace, data={'value': self.run_id}),
              resource('ConfigMap', 'private', self.foreign, data={'value': 'out-of-scope'}))
        for role, verbs in [('reader', ['get', 'list', 'watch']),
                            ('writer', ['get', 'list', 'watch', 'create', 'update', 'patch', 'delete'])]:
            apply(resource('Role', role, self.namespace, rules=[{
                'apiGroups': [''], 'resources': ['configmaps'], 'verbs': verbs}]))
        for actor, role in [('alice', 'reader'), ('bob', 'writer'), ('carol', 'reader')]:
            username = f'latch-{actor}-{self.run_id}'
            user = self.admin.request('POST', '/users', {'username': username})
            self.users.append(dict(user, actor=actor, kube_role=role))
        # The upstream service account can only impersonate these exact users.
        # It has no ConfigMap permissions, group impersonation, or RBAC write access.
        apply(resource('ClusterRole', self.proxy, rules=[{'apiGroups': [''],
            'resources': ['users'], 'verbs': ['impersonate'],
            'resourceNames': [u['username'] for u in self.users]}]),
            resource('ClusterRoleBinding', self.proxy,
                roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'ClusterRole', 'name': self.proxy},
                subjects=[{'kind': 'ServiceAccount', 'name': self.proxy, 'namespace': self.namespace}]))
        token = kubectl('create', 'token', self.proxy, '-n', self.namespace, '--duration=1h').strip()
        self.proxy_token = token
        self.target = self.admin.request('POST', '/targets', {
            'name': self.target_name, 'description': 'Isolated Kubernetes acceptance spike',
            'options': {'kind': 'Kubernetes', 'cluster_url': 'https://cluster:6443',
                        'tls': {'mode': 'Required', 'verify': True},
                        'auth': {'kind': 'Token', 'token': token},
                        'impersonation': 'WarpgateUsername'},
            'ticket_requests_disabled': True, 'ticket_require_approval': False,
            'require_approval': False})
        for user in self.users:
            password = secrets.token_urlsafe(32)
            self.admin.request('POST', f"/users/{user['id']}/credentials/passwords", {'password': password})
            browser = opener(self.context, cookies=True)
            status, _ = http_request(browser, 'POST', ADMIN_URL + '/@warpgate/api/auth/login',
                             {'username': user['username'], 'password': password})
            require(status == 201, f"Login failed for {user['actor']}: HTTP {status}")
            status, raw = http_request(browser, 'POST', ADMIN_URL + '/@warpgate/api/profile/api-tokens',
                {'label': 'kubernetes-poc', 'expiry': (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()})
            require(status == 201, f'Token issuance failed: HTTP {status}')
            user['token'] = json.loads(raw)['secret']
            # Token goes in a private kubeconfig, never on the process command line.
            config = {'apiVersion': 'v1', 'kind': 'Config',
                'clusters': [{'name': 'poc', 'cluster': {'server': KUBE_URL + '/' + self.target_name,
                    'certificate-authority-data': base64.b64encode((STATE / 'warpgate/tls.certificate.pem').read_bytes()).decode()}}],
                'users': [{'name': user['username'], 'user': {'token': user['token']}}],
                'contexts': [{'name': 'poc', 'context': {'cluster': 'poc', 'user': user['username'], 'namespace': self.namespace}}],
                'current-context': 'poc'}
            user['kubeconfig'] = STATE / f"{user['actor']}.kubeconfig"
            private_write(user['kubeconfig'], json.dumps(config))
        self.alice, self.bob, self.carol = self.users

    def grant(self, user, seconds=180):
        grant_id = str(uuid4())
        role = self.admin.request('POST', '/roles', {'name': 'grant-' + grant_id})
        self.roles.append(role)
        user['role_id'] = role['id']
        user['expires_at'] = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()
        apply(resource('RoleBinding', user['username'], self.namespace,
            roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': user['kube_role']},
            subjects=[{'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'User', 'name': user['username']}]))
        self.admin.request('POST', f"/targets/{self.target['id']}/roles/{role['id']}")
        self.admin.request('POST', f"/users/{user['id']}/roles/{role['id']}", {'expires_at': user['expires_at']})
        self.evidence['grants'].append({'grant_id': grant_id, 'actor': user['actor'],
            'gateway_username': user['username'], 'role_id': role['id'],
            'namespace': self.namespace, 'kubernetes_role': user['kube_role'], 'expires_at': user['expires_at']})

    def request(self, user, method='GET', path=None, body=None, headers=None):
        status, raw = http_request(self.client, method, KUBE_URL + '/' + self.target_name +
            (path or f'/api/v1/namespaces/{self.namespace}/configmaps'), body,
            {'Authorization': 'Bearer ' + user['token'], **(headers or {})})
        return status, raw

    def marker(self, name):
        status, _ = self.request(self.bob, 'POST', body=resource('ConfigMap', name, self.namespace, data={'marker': name}))
        require(status == 201, f'Writer marker create failed: HTTP {status}')

    def watch(self, user):
        log = STATE / (user['actor'] + '-watch.log')
        private_write(log, '')
        with log.open('w') as output:
            proc = subprocess.Popen([self.kubectl_binary, '--kubeconfig', str(user['kubeconfig']),
                'get', 'configmaps', '--watch-only', '--output-watch-events', '-o', 'json',
                '--request-timeout=0'], stdout=output, stderr=subprocess.STDOUT)
        self.watches.append(proc)
        marker = 'watch-ready-' + user['actor'] + '-' + uuid4().hex[:6]
        # Once the stream is live, an event proves it carries cluster data.
        wait_for(lambda: self.active_sessions(user), 'watch session admission')
        time.sleep(.5)
        self.marker(marker)
        wait_for(lambda: marker in log.read_text(), 'watch event delivery')
        return proc, log

    def active_sessions(self, user):
        query = urllib.parse.urlencode({'username': user['username'], 'active_only': 'true', 'limit': 100})
        return self.admin.request('GET', '/sessions?' + query)['items']

    def close(self, user):
        sessions = self.active_sessions(user)
        for session in sessions:
            self.admin.request('POST', f"/sessions/{session['id']}/close")
        return [s['id'] for s in sessions]

    def revoke(self, user):
        # Admission barrier first, then active sessions, then cluster entitlement.
        # A failed step raises; there is no optimistic "revoked" success.
        self.admin.request('DELETE', f"/users/{user['id']}/roles/{user['role_id']}")
        ids = self.close(user)
        kubectl('delete', 'rolebinding', user['username'], '-n', self.namespace, '--ignore-not-found')
        return ids

    def verify(self):
        self.check('valid credential without grant denied', self.request(self.alice)[0] == 403)
        self.grant(self.alice)
        self.grant(self.bob)
        self.check('reader list allowed', self.request(self.alice)[0] == 200)
        self.check('writer create allowed', self.request(self.bob, 'POST', body=resource(
            'ConfigMap', 'writer-proof', self.namespace, data={'marker': self.run_id}))[0] == 201)
        denied_body = resource('ConfigMap', 'reader-denied', self.namespace)
        self.check('reader create denied', self.request(self.alice, 'POST', body=denied_body)[0] == 403)
        self.check('other namespace denied', all(self.request(u, path=
            f'/api/v1/namespaces/{self.foreign}/configmaps')[0] == 403 for u in (self.alice, self.bob)))
        self.check('impersonation and remote-user spoof denied', self.request(self.alice, 'POST', body=denied_body,
            headers={'Impersonate-User': self.bob['username'], 'Impersonate-Group': 'system:masters',
                     'X-Remote-User': 'system:admin', 'X-Remote-Group': 'system:masters'})[0] == 403)
        # Native kubectl, not just hand-crafted HTTP requests.
        result = subprocess.run([self.kubectl_binary, '--kubeconfig', str(self.alice['kubeconfig']),
            'get', 'configmap', 'fixture', '-o', 'json'], capture_output=True, text=True, timeout=20)
        self.check('native kubectl through gateway', result.returncode == 0 and self.run_id in result.stdout)
        proxy_subject = f'system:serviceaccount:{self.namespace}:{self.proxy}'
        # Admin impersonation evaluates the proxy subject's own authorization.
        self.check('proxy has no direct data permission', kubectl('auth', 'can-i', 'list', 'configmaps',
            '-n', self.namespace, '--as=' + proxy_subject, expected=(0, 1)).strip() == 'no')
        proc, _ = self.watch(self.alice)
        # Session termination alone is not grant revocation: the same valid
        # credential can establish a new session while its role remains active.
        self.close(self.alice)
        wait_for(lambda: proc.poll() is not None, 'explicit session close', 8)
        self.check('session API ends active watch', proc.poll() is not None)
        self.check('session close alone permits reconnect', self.request(self.alice)[0] == 200)
        proc, _ = self.watch(self.alice)
        started = time.monotonic()
        self.admin.request('DELETE', f"/users/{self.alice['id']}/roles/{self.alice['role_id']}")
        self.check('role removal denies cached credential', self.request(self.alice)[0] == 403)
        wait_for(lambda: proc.poll() is not None, 'native role revocation terminates watch', 8)
        self.evidence['native_role_revoke_watch_close_seconds'] = round(time.monotonic() - started, 3)
        self.check('role removal natively ends active watch', proc.poll() is not None)
        # Defense in depth for a future coordinator: sweep remaining user
        # sessions and remove the Kubernetes entitlement after gateway denial.
        ids = self.close(self.alice)
        kubectl('delete', 'rolebinding', self.alice['username'], '-n', self.namespace)
        self.evidence['revoke_cleanup_session_ids'] = ids
        self.check('revoked credential cannot reconnect', self.request(self.alice)[0] == 403)
        self.check('other user survives revocation', self.request(self.bob)[0] == 200)
        # Short-lived assignment; token remains valid for an hour.
        self.grant(self.carol, seconds=10)
        proc, _ = self.watch(self.carol)
        wait_for(lambda: self.request(self.carol)[0] == 403, 'assignment expiry', 20)
        self.check('assignment expiry denies cached credential', self.request(self.carol)[0] == 403)
        wait_for(lambda: proc.poll() is not None, 'native assignment expiry terminates watch', 8)
        expiry = datetime.fromisoformat(self.carol['expires_at'])
        self.evidence['native_expiry_watch_close_seconds_after_deadline'] = round(
            (datetime.now(timezone.utc) - expiry).total_seconds(), 3)
        self.check('assignment expiry natively ends active watch', proc.poll() is not None)
        self.evidence['expiry_closed_session_ids'] = self.revoke(self.carol)
        self.check('other user survives expiry cleanup', self.request(self.bob)[0] == 200)
        self.close(self.bob)
        self.verify_audit()

    def verify_audit(self):
        records = []
        references = []
        for user in self.users:
            sessions = self.admin.request('GET', '/sessions?' + urllib.parse.urlencode(
                {'username': user['username'], 'limit': 100}))['items']
            for session in sessions:
                for recording in self.admin.request('GET', f"/sessions/{session['id']}/recordings"):
                    if recording['kind'] != 'Kubernetes':
                        continue
                    raw = self.admin.request('GET', f"/recordings/{recording['id']}/data", raw=True)
                    entries = [json.loads(line) for line in raw.splitlines() if line]
                    records.extend((user['username'], e) for e in entries)
                    references.append({'username': user['username'], 'session_id': session['id'],
                        'recording_id': recording['id'], 'entries': len(entries)})
                    self.check('recording contains no bearer credential ' + user['actor'],
                        all(u['token'].encode() not in raw for u in self.users) and self.proxy_token.encode() not in raw)
        self.check('gateway records reader RBAC denial', any(u == self.alice['username'] and
            e['request_method'] == 'POST' and e['response_status'] == 403 for u, e in records))
        self.check('gateway records writer success and body', any(u == self.bob['username'] and
            e['response_status'] == 201 and self.run_id.encode() in base64.b64decode(e['request_body']) for u, e in records))
        self.evidence['recordings'] = references
        # Audit log is buffered asynchronously by the API server.
        def events():
            lines = compose('exec', '-T', 'cluster', 'cat', '/audit/events.ndjson').splitlines()
            parsed = []
            for index, line in enumerate(lines):
                try:
                    parsed.append(json.loads(line))
                except json.JSONDecodeError:
                    # A concurrent append may leave only the last line partial.
                    if index != len(lines) - 1:
                        raise
            return parsed
        proxy_subject = f'system:serviceaccount:{self.namespace}:{self.proxy}'
        def attributed():
            return [e for e in events() if e.get('user', {}).get('username') == proxy_subject and
                    e.get('impersonatedUser', {}).get('username') in [u['username'] for u in self.users]]
        def complete_audit():
            observed = attributed()
            return observed if all(any(
                e['impersonatedUser']['username'] == user['username'] and
                e.get('responseStatus', {}).get('code') == status
                for e in observed) for user, status in ((self.alice, 403), (self.bob, 201))) else None
        evidence = wait_for(complete_audit, 'cluster impersonation audit', 20)
        for user in (self.alice, self.bob):
            self.check('cluster audit attributes ' + user['actor'], any(
                e['impersonatedUser']['username'] == user['username'] and
                e.get('responseStatus', {}).get('code') == (403 if user is self.alice else 201)
                for e in evidence))
        # Preserve a redacted, run-specific export alongside gateway recording IDs.
        self.evidence['cluster_audit'] = [{key: e.get(key) for key in (
            'auditID', 'stage', 'verb', 'requestURI', 'user', 'impersonatedUser', 'responseStatus')}
            for e in evidence]

    def cleanup(self):
        errors = []
        for proc in self.watches:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
        if not hasattr(self, 'admin'):
            return errors
        def attempt(action):
            try:
                action()
            except Exception as error:
                errors.append(str(error))
        for user in self.users:
            attempt(lambda u=user: self.close(u))
            attempt(lambda u=user: self.admin.request('DELETE', '/users/' + u['id']))
        if self.target:
            attempt(lambda: self.admin.request('DELETE', '/targets/' + self.target['id']))
        for role in self.roles:
            attempt(lambda r=role: self.admin.request('DELETE', '/role/' + r['id']))
        attempt(lambda: kubectl('delete', 'clusterrolebinding,clusterrole', self.proxy, '--ignore-not-found'))
        attempt(lambda: kubectl('delete', 'namespace', self.namespace, self.foreign,
                                '--ignore-not-found', '--wait=false'))
        return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-build', action='store_true', help='reuse the already-built gateway image')
    parser.add_argument('--kubectl', default='kubectl', help='path to a compatible native kubectl executable')
    parser.add_argument('--down', action='store_true', help='remove only this POC project and its named volumes')
    args = parser.parse_args()
    os.umask(0o077)
    if args.down:
        compose('down', '--volumes', '--remove-orphans')
        print('Removed isolated POC containers and volumes; local evidence retained.')
        return
    require(shutil.which(args.kubectl) is not None, 'Install kubectl or supply its path with --kubectl')
    poc = Poc(args.kubectl)
    error = None
    validated = False
    try:
        poc.boot(build=not args.no_build)
        poc.setup()
        poc.verify()
        validated = True
    except Exception as exc:
        error = exc
        poc.evidence['error'] = str(exc)
    finally:
        cleanup_errors = poc.cleanup()
        poc.evidence['cleanup_errors'] = cleanup_errors
        poc.evidence['passed'] = validated and not cleanup_errors
        poc.evidence['completed_at'] = datetime.now(timezone.utc).isoformat()
        if STATE.exists():
            private_write(STATE / 'results.json', json.dumps(poc.evidence, indent=2) + '\n')
    if error:
        raise SystemExit(str(error))
    require(not cleanup_errors, 'Cleanup incomplete; see private results.json')
    print(f'PASS Kubernetes POC; evidence: {STATE / "results.json"}')


if __name__ == '__main__':
    main()

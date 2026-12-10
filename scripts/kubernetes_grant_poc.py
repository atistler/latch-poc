#!/usr/bin/env python3
"""Isolated API/CLI acceptance against the pinned real cluster and Warpgate."""
import argparse
import base64
import contextlib
import io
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
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))


def inside():
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    import cli
    import kubernetes_client
    import server_integration
    from latch_api.access import AccessError
    from latch_api.grant_app import create_grant_app
    from latch_api.identity import Actor
    from latch_api.server_app import configured_kubernetes
    from latch_api.target_access import KubernetesTargetAdapter, TargetAccess
    from latch_common.warpgate import Api

    directory = Path('/evidence')
    configuration = json.loads((directory / 'inventory.json').read_text())
    api = Api('https://warpgate.local:8888', directory, control_plane_host='localhost')
    access = configured_kubernetes(configuration, api, directory, directory)
    target = access.inventory['kube']
    context = ssl.create_default_context(cadata=base64.b64decode(
        access.connection['certificate_authority_data']).decode())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
    checks, grants, watches = {}, [], []

    def check(name, condition):
        if not condition:
            raise RuntimeError('FAILED: ' + name)
        checks[name] = True
        print('PASS ' + name, flush=True)

    def wait(checker, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = checker()
            if result:
                return result
            time.sleep(.2)
        raise RuntimeError('Timed out waiting for acceptance condition')

    def kube(credentials, method='GET', path=None, body=None):
        request = urllib.request.Request(credentials['server'] + (path or '/api/v1/namespaces/' + target.namespace + '/configmaps'),
            method=method, data=None if body is None else json.dumps(body).encode(),
            headers={'Authorization': 'Bearer ' + credentials['token'], 'Content-Type': 'application/json'})
        try:
            with opener.open(request, timeout=10) as response:
                return response.status
        except urllib.error.HTTPError as error:
            code = error.code
            error.close()
            return code

    client = TestClient(create_grant_app(TargetAccess([KubernetesTargetAdapter(access)]), 'os',
        authenticator=lambda token: Actor(token, token)))
    client.__enter__()

    def request(options, method, path, payload=None, *, idempotency_key=None):
        headers = {'X-Auth-Token': 'actor-alice'}
        if idempotency_key:
            headers['Idempotency-Key'] = idempotency_key
        response = client.request(method, path, json=payload, headers=headers)
        if response.status_code >= 400:
            raise server_integration.APIRequestError('Acceptance HTTP ' + str(response.status_code), response.status_code)
        return response.json()

    def issue(role='readonly', ttl=300, key=None):
        body = {'target_id': 'kube', 'transport': 'kubernetes', 'access_role': role, 'ttl_seconds': ttl}
        grant = request({}, 'POST', '/v1/grants', body, idempotency_key=key)
        grants.append(grant)
        return grant

    def credentials(grant):
        return request({}, 'GET', '/v1/grants/' + grant['grant_id'] + '/credentials')

    def marker(name):
        return {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': name, 'namespace': target.namespace},
                'data': {'marker': name}}

    try:
        state = directory / 'client'
        (state / 'vm').mkdir(parents=True, exist_ok=True)
        (state / 'vm/inventory.json').write_text(json.dumps(configuration))
        with patch.object(cli, 'STATE', state), patch.object(cli, 'backend', return_value='lima'), \
             patch.object(server_integration, 'request', side_effect=request):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cli.main(['grant', '--target', 'kube', '--transport', 'kubernetes', '--access-role', 'readonly'])
            reader = json.loads(output.getvalue())
            grants.append(reader)
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cli.main(['kubeconfig', '--grant', reader['grant_id']])
            kubeconfig = Path(output.getvalue().strip())
            check('CLI writes owner-only kubeconfig without printing token', kubeconfig.stat().st_mode & 0o777 == 0o600)
        read = credentials(reader)
        check('cluster token is never the client credential', read['token'] != access.provider.credential(target.cluster_id, 'proxy').token)
        check('reader can list configmaps', kube(read) == 200)
        check('reader write denied', kube(read, 'POST', body=marker('reader-denied')) == 403)
        check('other namespace denied', kube(read, path='/api/v1/namespaces/kube-system/configmaps') == 403)
        check('other actor cannot retrieve credentials', client.get('/v1/grants/' + reader['grant_id'] + '/credentials',
              headers={'X-Auth-Token': 'actor-bob'}).status_code == 404)
        native = subprocess.run([str(directory / 'kubectl'), '--kubeconfig', str(kubeconfig),
            'get', 'configmaps', '-o', 'json'], capture_output=True, timeout=20)
        check('native kubectl uses CLI-generated kubeconfig', native.returncode == 0)
        writer_key = 'durable-writer-' + target.namespace
        writer = issue('operator', key=writer_key)
        write = credentials(writer)
        check('same actor receives isolated per-grant identities', reader['gateway_username'] != writer['gateway_username'])
        check('operator write allowed', kube(write, 'POST', body=marker('writer-proof')) == 201)

        log_path = directory / 'watch.log'
        with log_path.open('wb') as log:
            process = subprocess.Popen([str(directory / 'kubectl'), '--kubeconfig', str(kubeconfig),
                'get', 'configmaps', '--watch-only', '-o', 'json', '--request-timeout=0'], stdout=log, stderr=log)
        watches.append(process)
        wait(lambda: api.request('GET', '/sessions?username=' + reader['gateway_username'] + '&active_only=true&limit=100')['items'])
        time.sleep(.5)
        kube(write, 'POST', body=marker('watch-ready'))
        wait(lambda: 'watch-ready' in log_path.read_text())
        revoked = request({}, 'DELETE', '/v1/grants/' + reader['grant_id'])
        check('revoke completes gateway and RBAC cleanup', revoked['state'] == 'revoked')
        wait(lambda: process.poll() is not None)
        check('revoke closes an established watch', process.poll() is not None)
        check('cached kubeconfig cannot reconnect', kube(read) in (401, 403, 404))
        check('same actor overlapping grant survives revoke', kube(write) == 200)

        # Replace the proxy SA so the old token becomes invalid, then publish a
        # new real TokenRequest response through the protected test provider.
        cluster = access.cluster
        old_proxy = access.provider.credential(target.cluster_id, 'proxy').token
        sa_path = '/api/v1/namespaces/' + target.proxy_namespace + '/serviceaccounts'
        cluster._request(target, 'DELETE', sa_path + '/' + target.proxy_service_account, {})
        cluster._request(target, 'POST', sa_path, {'apiVersion': 'v1', 'kind': 'ServiceAccount',
            'metadata': {'name': target.proxy_service_account}})
        renewed = cluster._request(target, 'POST', sa_path + '/' + target.proxy_service_account + '/token',
            {'apiVersion': 'authentication.k8s.io/v1', 'kind': 'TokenRequest', 'spec': {'audiences': [], 'expirationSeconds': 3600}})['status']
        wait(lambda: not cluster._request(target, 'POST', '/apis/authentication.k8s.io/v1/tokenreviews',
            {'apiVersion': 'authentication.k8s.io/v1', 'kind': 'TokenReview',
             'spec': {'token': old_proxy}})['status'].get('authenticated', False), timeout=25)
        check('cluster rejects the replaced proxy token', True)
        from latch_api.kubernetes_credentials import protected_json
        fixture = protected_json(directory / 'credentials.json')
        fixture['clusters'][target.cluster_id]['proxy'] = {'token': renewed['token'], 'expires_at': renewed['expirationTimestamp']}
        temporary = directory / 'credentials.next'
        temporary.write_text(json.dumps(fixture))
        temporary.chmod(0o600)
        temporary.replace(directory / 'credentials.json')
        access.sweep()
        check('refreshed upstream token preserves existing grant and client token', kube(write) == 200)
        with access._db() as db:
            check('rotation recorded without credential values', db.execute(
                "SELECT count(*) FROM kubernetes_events WHERE grant_id=? AND event='upstream_refreshed'", (writer['grant_id'],)).fetchone()[0] >= 1)
        restarted = configured_kubernetes(configuration, api, directory, directory)
        check('restart preserves actor-scoped idempotency', restarted.issue(Actor('actor-alice', 'Alice'), 'kube',
              access_role='operator', idempotency_key=writer_key)['grant_id'] == writer['grant_id'])
        check('restart preserves owner-only gateway credential', restarted.credentials('actor-alice', writer['grant_id'])['token'] == write['token'])

        expiring = issue(ttl=10)
        expired_credentials = credentials(expiring)
        check('short grant initially admitted', kube(expired_credentials) == 200)
        wait(lambda: kube(expired_credentials) in (401, 403, 404), timeout=25)
        access.sweep()
        check('expiry reconciles Kubernetes grant', request({}, 'GET', '/v1/grants/' + expiring['grant_id'])['state'] == 'revoked')

        records = []
        for grant in (reader, writer):
            sessions = api.request('GET', '/sessions?username=' + grant['gateway_username'] + '&limit=100')['items']
            for session in sessions:
                for recording in api.request('GET', '/sessions/' + session['id'] + '/recordings'):
                    if recording['kind'] == 'Kubernetes':
                        raw = api.request('GET', '/recordings/' + recording['id'] + '/data', raw=True)
                        records.extend((grant['grant_id'], json.loads(line)) for line in raw.splitlines() if line)
        check('audit recording attributes reader RBAC denial to grant', any(
            grant_id == reader['grant_id'] and entry['request_method'] == 'POST' and entry['response_status'] == 403
            for grant_id, entry in records))
        check('audit recording attributes operator mutation to grant', any(
            grant_id == writer['grant_id'] and entry['response_status'] == 201 for grant_id, entry in records))
        with patch.object(access.cluster, 'cleanup', side_effect=AccessError('Injected outage')):
            pending = request({}, 'DELETE', '/v1/grants/' + writer['grant_id'])
        check('dependency failure remains cleanup_pending', pending['state'] == 'cleanup_pending')
        restarted.sweep()
        check('restart retries pending cleanup from durable snapshot', restarted.get('actor-alice', writer['grant_id'])['state'] == 'revoked')
        check('revoked writer cannot reconnect', kube(write) in (401, 403, 404))
        (directory / 'results.json').write_text(json.dumps({'checks': checks,
            'grants': grants, 'recording_entries': len(records)}, indent=2))
    finally:
        for process in watches:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
        for grant in grants:
            access.revoke('actor-alice', grant['grant_id'])
        client.__exit__(None, None, None)


def host(build, streaming=False, tty=False):
    from kubernetes_poc import STATE, compose, kubectl, apply, resource, private_write, wait_for
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ('warpgate', 'audit', 'grants', 'grants/warpgate'):
        (STATE / name).mkdir(parents=True, exist_ok=True, mode=0o700)
    filename = 'tty-results.json' if tty else 'streaming-results.json' if streaming else 'results.json'
    (STATE / 'grants' / filename).unlink(missing_ok=True)
    password = STATE / 'warpgate/admin-password'
    if not password.exists():
        private_write(password, secrets.token_urlsafe(32))
    compose('up', '-d', 'cluster')
    wait_for(lambda: kubectl('get', '--raw=/readyz').strip() == 'ok', 'cluster readiness', 120)
    private_write(STATE / 'cluster-ca.crt', compose('exec', '-T', 'cluster',
        'cat', '/var/lib/rancher/k3s/server/tls/server-ca.crt'))
    compose('up', '-d', *(['--build'] if build else []), 'gateway')
    from latch_common.warpgate import Api
    wait_for(lambda: Api('https://localhost:9240', STATE), 'gateway readiness', 120)
    namespace = 'latch-api-' + uuid4().hex[:10]
    controller_role = namespace + '-controller'
    directory = STATE / 'grants'
    try:
        apply(resource('Namespace', namespace), resource('ServiceAccount', 'proxy', namespace),
              resource('ServiceAccount', 'controller', namespace),
              resource('ClusterRoleBinding', controller_role,
                  roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'ClusterRole', 'name': 'cluster-admin'},
                  subjects=[{'kind': 'ServiceAccount', 'name': 'controller', 'namespace': namespace}]))
        for role, verbs in [('reader', ['get', 'list', 'watch']),
                            ('writer', ['get', 'list', 'watch', 'create', 'update', 'patch', 'delete'])]:
            rules = [{'apiGroups': [''], 'resources': ['configmaps'], 'verbs': verbs}]
            if streaming:
                rules.append({'apiGroups': [''], 'resources': ['pods'], 'verbs': ['get', 'list', 'watch']})
                if role == 'writer':
                    rules.append({'apiGroups': [''], 'resources': ['pods/exec', 'pods/attach', 'pods/portforward'],
                                  'verbs': ['get', 'create']})
            apply(resource('Role', role, namespace, rules=rules))
        credentials = {}
        for purpose, account in (('proxy', 'proxy'), ('controller', 'controller')):
            result = json.loads(kubectl('create', '--raw', '/api/v1/namespaces/' + namespace +
                '/serviceaccounts/' + account + '/token', '-f', '-', data=json.dumps({
                    'apiVersion': 'authentication.k8s.io/v1', 'kind': 'TokenRequest',
                    'spec': {'audiences': [], 'expirationSeconds': 3600}})))['status']
            credentials[purpose] = {'token': result['token'], 'expires_at': result['expirationTimestamp']}
        private_write(directory / 'credentials.json', json.dumps({'clusters': {'fixture': credentials}}))
        ca = base64.b64encode((STATE / 'cluster-ca.crt').read_bytes()).decode()
        private_write(directory / 'inventory.json', json.dumps({'targets': {'kube': {
            'target_type': 'kubernetes', 'transport': 'kubernetes', 'cluster_id': 'fixture',
            'cluster_url': 'https://cluster:6443', 'namespace': namespace, 'proxy_namespace': namespace,
            'proxy_service_account': 'proxy', 'certificate_authority_data': ca,
            'access_roles': {'readonly': {'kind': 'Role', 'name': 'reader'}, 'operator': {'kind': 'Role', 'name': 'writer'}}}},
            'permissions': {'role:Racker': {'kube': ['readonly', 'operator']}}}))
        private_write(directory / 'kubernetes.json', json.dumps({'test_credentials_enabled': True,
            'provider': {'kind': 'test-file', 'path': '/evidence/credentials.json'},
            'gateway': {'server': 'https://warpgate.local:8443', 'certificate_authority_data':
                        base64.b64encode((STATE / 'warpgate/tls.certificate.pem').read_bytes()).decode()}}))
        for name in ('admin-password', 'tls.certificate.pem'):
            private_write(directory / 'warpgate' / name, (STATE / 'warpgate' / name).read_text())
        compose('cp', 'cluster:/bin/k3s', str(directory / 'kubectl'))
        (directory / 'kubectl').chmod(0o700)
        if build:
            compose('build', 'acceptance')
        if streaming:
            from kubernetes_streaming_poc import prepare_worker
            prepare_worker(namespace, tty=tty)
        if streaming:
            from kubernetes_poc import COMPOSE
            script = 'kubernetes_tty_poc.py' if tty else 'kubernetes_streaming_poc.py'
            subprocess.run([*COMPOSE, 'run', '--rm', '--no-deps', '--entrypoint', 'python',
                'acceptance', '/workspace/scripts/' + script, '--inside'], check=True, timeout=240)
            from kubernetes_streaming_poc import verify_cluster_audit
            verify_cluster_audit(namespace, filename)
        else:
            print(compose('run', '--rm', '--no-deps', 'acceptance'), end='')
    finally:
        kubectl('delete', 'clusterrolebinding', controller_role, '--ignore-not-found')
        kubectl('delete', 'namespace', namespace, '--ignore-not-found',
                *(['--wait=true', '--timeout=60s'] if streaming else ['--wait=false']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inside', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--no-build', action='store_true')
    parser.add_argument('--streaming', action='store_true', help='Validate exec, attach and port-forward against a workload node')
    parser.add_argument('--tty', action='store_true', help='Validate interactive TTY exec and attach against a workload node')
    options = parser.parse_args()
    inside() if options.inside else host(not options.no_build, options.streaming or options.tty, options.tty)

#!/usr/bin/env python3
"""Real kubectl streaming acceptance; never stores bearer tokens in evidence."""
import argparse
import base64
from datetime import datetime
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]

WORKLOAD = '''import http.server, threading, sys, time
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(self.path.encode()); self.wfile.flush()
        if self.path.startswith('/hold-'):
            try:
                while True:
                    time.sleep(.1); self.wfile.write(b'.'); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError): pass
    def log_message(self, *args): pass
threading.Thread(target=http.server.ThreadingHTTPServer(('0.0.0.0', 18080), Handler).serve_forever, daemon=True).start()
print('workload-ready', flush=True)
for line in sys.stdin:
    print('attach:' + line.strip(), flush=True)
'''


def prepare_worker(namespace, tty=False):
    from kubernetes_poc import compose, kubectl, apply, resource, wait_for, COMPOSE
    # Reuse the already built Python image, including a tiny local sandbox
    # image, so containerd needs no registry connectivity.
    subprocess.run(['docker', 'build', '-t', 'latch-kubernetes-poc-pause:latest', '-'],
        input=b'FROM latch-kubernetes-poc-acceptance:latest\nCMD ["python", "-c", "import signal; signal.pause()"]\n',
        check=True, stdout=subprocess.DEVNULL)
    compose('--profile', 'streaming', 'up', '-d', 'worker')
    ctr = ['ctr', '--address', '/run/k3s/containerd/containerd.sock']
    wait_for(lambda: compose('exec', '-T', 'worker', *ctr, 'version'), 'worker containerd', 120)
    export = subprocess.Popen(['docker', 'save', 'latch-kubernetes-poc-acceptance:latest',
                               'latch-kubernetes-poc-pause:latest'], stdout=subprocess.PIPE)
    try:
        subprocess.run([*COMPOSE, 'exec', '-T', 'worker', *ctr, '-n', 'k8s.io', 'images', 'import', '-'],
                       stdin=export.stdout, check=True, stdout=subprocess.DEVNULL, timeout=120)
    finally:
        export.stdout.close()
        export.wait(timeout=10)
    apply(resource('Pod', 'streaming', namespace, spec={
        'nodeName': 'streaming-worker', 'hostNetwork': True, 'automountServiceAccountToken': False,
        'terminationGracePeriodSeconds': 1,
        'tolerations': [{'operator': 'Exists'}],
        'containers': [{'name': 'streaming', 'image': 'latch-kubernetes-poc-acceptance:latest',
            'imagePullPolicy': 'Never', 'command': ['/bin/sh', '-i'] if tty else ['python', '-u', '-c', WORKLOAD],
            'stdin': True, 'tty': tty, 'ports': [{'containerPort': 18080}]}]}))
    kubectl('wait', '--for=condition=Ready', 'pod/streaming', '-n', namespace, '--timeout=120s')
    print('PASS isolated workload ready', flush=True)


def verify_cluster_audit(namespace, filename='streaming-results.json'):
    from kubernetes_poc import STATE, private_write, compose, kubectl
    path = STATE / 'grants' / filename
    results = json.loads(path.read_text())
    names = {grant['username'] for grant in results['grants']}
    events = []
    for log in (STATE / 'audit').glob('*.ndjson'):
        with log.open() as source:
            for line in source:
                entry = json.loads(line)
                if (entry.get('objectRef', {}).get('namespace') == namespace
                        and entry.get('impersonatedUser', {}).get('username') in names):
                    events.append({key: entry.get(key) for key in ('auditID', 'stage', 'verb', 'objectRef',
                        'responseStatus', 'user', 'impersonatedUser', 'requestURI')})
    for stream in results['streams']:
        subresource = 'portforward' if stream['operation'] == 'port-forward' else stream['operation']
        matching = [entry for entry in events if
            entry['impersonatedUser']['username'] == stream['username']
            and entry['user']['username'] == 'system:serviceaccount:' + namespace + ':proxy'
            and entry['verb'] == 'get'
            and entry['objectRef'].get('name') == 'streaming'
            and entry['objectRef'].get('subresource') == subresource
            and (entry['responseStatus'] or {}).get('code') == 101
            and (not results.get('tty') or
                 parse_qs(urlsplit(entry['requestURI']).query).get('tty') == ['true'])]
        label = stream['operation'] + '-' + stream['reason'] + ': independent cluster audit attributes proxy and grant'
        results['checks'][label] = bool(matching)
        stream['cluster_audit'] = matching
        if not matching:
            raise RuntimeError(label)
        print('PASS ' + label, flush=True)
    for operation, denial in results['rbac_denials'].items():
        label = operation + ': independent cluster RBAC denial audit'
        matched = [entry for entry in events if entry['impersonatedUser']['username'] == denial['username']
            and entry['user']['username'] == 'system:serviceaccount:' + namespace + ':proxy'
            and entry['objectRef'].get('subresource') == operation
            and (entry['responseStatus'] or {}).get('code') == 403]
        results['checks'][label] = bool(matched)
        results['rbac_denials'][operation]['cluster_audit'] = matched
        if not matched:
            raise RuntimeError(label)
        print('PASS ' + label, flush=True)
    versions = json.loads(kubectl('version', '-o', 'json'))
    results['versions'] = {'warpgate': compose('exec', '-T', 'gateway', 'warpgate', 'version').strip(),
        'kubernetes': versions['serverVersion']['gitVersion'],
        'kubectl': versions['clientVersion']['gitVersion']}
    results['namespace'] = namespace
    results['validated_at'] = datetime.now().astimezone().isoformat()
    private_write(path, json.dumps(results, indent=2))
    print('PASS ' + str(len(results['checks'])) + (' TTY' if results.get('tty') else ' streaming')
          + ' acceptance checks', flush=True)


def inside():
    from fastapi.testclient import TestClient
    import kubernetes_client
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
    checks, grants, processes, evidence, sockets, denials = {}, [], [], [], [], {}
    results = directory / 'streaming-results.json'
    results.unlink(missing_ok=True)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(('warpgate.local', 8443))
        source = route.getsockname()[0]
    # This container/source belongs exclusively to this isolated fixture.
    # Previous negative probes may have left failure history after an abort.
    api.request('DELETE', '/login-protection/blocked-ips', {'ip': source})

    def check(name, condition):
        checks[name] = bool(condition)
        print(('PASS ' if condition else 'FAIL ') + name, flush=True)
        if not condition:
            raise RuntimeError(name)

    def wait(predicate, description, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.1)
        raise RuntimeError('Timeout: ' + description)

    with TestClient(create_grant_app(TargetAccess([KubernetesTargetAdapter(access)]), 'os',
          authenticator=lambda token: Actor(token, token))) as client:
        def issue(role='operator', ttl=300, actor='actor-alice'):
            headers = {'X-Auth-Token': actor}
            response = client.post('/v1/grants', headers=headers, json={
                'target_id': 'kube', 'transport': 'kubernetes', 'access_role': role, 'ttl_seconds': ttl})
            response.raise_for_status()
            grant = response.json()
            grants.append((actor, grant))
            response = client.get('/v1/grants/' + grant['grant_id'] + '/credentials', headers=headers)
            response.raise_for_status()
            # Use the same kubeconfig writer as the native Latch CLI.
            path = kubernetes_client.write_kubeconfig(directory / 'streaming-client', grant, response.json())
            return grant, path

        def command(path, operation):
            base = [str(directory / 'kubectl'), '--kubeconfig', str(path), '-n', target.namespace,
                    '--request-timeout=0']
            if operation == 'exec':
                return base + ['exec', '-i', 'streaming', '--', 'python', '-u', '-c',
                    "import sys; print('exec-ready',flush=True); [(print('exec:'+s.strip(),flush=True)) for s in sys.stdin]"]
            if operation == 'attach':
                return base + ['attach', '-i', 'streaming']
            return base + ['port-forward', 'pod/streaming', '18081:18080', '--address=127.0.0.1']

        def launch(path, operation, label):
            log = directory / (label + '.log')
            with log.open('wb') as output:
                process = subprocess.Popen(command(path, operation), stdin=subprocess.PIPE, stdout=output, stderr=output)
            processes.append(process)
            return process, log

        def forwarded(marker):
            try:
                with urllib.request.urlopen('http://127.0.0.1:18081/' + marker, timeout=1) as response:
                    return response.read().decode() == '/' + marker
            except (OSError, ValueError):
                return False

        def prove(process, log, operation, marker):
            if operation == 'port-forward':
                wait(lambda: forwarded(marker), marker)
            else:
                process.stdin.write((marker + '\n').encode())
                process.stdin.flush()
                wait(lambda: operation + ':' + marker in log.read_text(), marker)

        def active(grant):
            return api.request('GET', '/sessions?username=' + grant['gateway_username'] + '&active_only=true&limit=100')['items']

        try:
            reader, reader_path = issue('readonly', actor='actor-bob')
            for operation in ('exec', 'attach', 'port-forward'):
                process, log = launch(reader_path, operation, 'denied-' + operation)
                wait(lambda: process.poll() is not None, 'RBAC denial ' + operation)
                check(operation + ': readonly denied by cluster RBAC',
                      process.returncode != 0 and 'forbidden' in log.read_text().lower())

            controls = []
            for actor in ('actor-alice', 'actor-bob'):
                grant, path = issue(actor=actor)
                process, log = launch(path, 'exec', actor + '-control')
                wait(lambda: 'exec-ready' in log.read_text(), 'control exec readiness')
                prove(process, log, 'exec', actor + '-control-ready')
                controls.append((process, log, actor))
            check('other actor cannot read or revoke operator grant', all(
                client.request(method, '/v1/grants/' + controls_grant['grant_id'],
                    headers={'X-Auth-Token': 'actor-bob'}).status_code == 404
                for method in ('GET', 'DELETE') for controls_actor, controls_grant in grants
                if controls_actor == 'actor-alice'))

            for reason in ('revocation', 'expiry'):
                for operation in ('exec', 'attach', 'port-forward'):
                    grant, path = issue(ttl=15 if reason == 'expiry' else 300)
                    label = operation + '-' + reason
                    process, log = launch(path, operation, label)
                    wait(lambda: active(grant), 'gateway session ' + label)
                    if operation == 'exec':
                        wait(lambda: 'exec-ready' in log.read_text(), 'exec readiness')
                    # Attach receives no initial output until stdin is sent.
                    time.sleep(.5)
                    prove(process, log, operation, label + '-before')
                    check(label + ': bidirectional stream established', True)
                    held = None
                    if operation == 'port-forward':
                        held = socket.create_connection(('127.0.0.1', 18081), timeout=2)
                        sockets.append(held)
                        held.sendall(('GET /hold-' + label + ' HTTP/1.0\r\nHost: fixture\r\n\r\n').encode())
                        received = b''
                        while ('/hold-' + label).encode() not in received:
                            chunk = held.recv(4096)
                            if not chunk:
                                raise RuntimeError(label + ': forwarded connection closed before marker')
                            received += chunk
                        check(label + ': existing forwarded TCP connection carries traffic', True)
                    session_ids = [session['id'] for session in active(grant)]
                    started = time.monotonic()
                    if reason == 'revocation':
                        response = client.delete('/v1/grants/' + grant['grant_id'], headers={'X-Auth-Token': 'actor-alice'})
                        response.raise_for_status()
                        check(label + ': grant cleanup completed', response.json()['state'] == 'revoked')
                    wait(lambda: process.poll() is not None, label + ' terminates active kubectl', timeout=25)
                    terminated = time.time()
                    termination_seconds = time.monotonic() - started
                    check(label + ': active stream terminated', process.poll() is not None)
                    wait(lambda: not active(grant), label + ' inactive gateway session')
                    if operation == 'port-forward':
                        check(label + ': forwarded endpoint no longer reachable', not forwarded(label + '-after'))
                        closed = False
                        try:
                            while held.recv(4096):
                                pass
                            closed = True
                        except ConnectionResetError:
                            closed = True
                        except socket.timeout:
                            pass
                        check(label + ': existing forwarded TCP connection closed', closed)
                        held.close()
                    check(label + ': denial probe source is not IP-blocked', not any(
                        item['ip_address'] in (source, '::ffff:' + source)
                        for item in api.request('GET', '/login-protection/blocked-ips')))
                    try:
                        reconnect, retry_log = launch(path, operation, label + '-retry')
                        wait(lambda: reconnect.poll() is not None, label + ' cached credential denial')
                        check(label + ': cached kubeconfig denied', reconnect.returncode != 0 and
                              ('provide credentials' in retry_log.read_text() or 'Unauthorized' in retry_log.read_text()))
                    finally:
                        api.request('DELETE', '/login-protection/blocked-ips', {'ip': source})
                    state = client.get('/v1/grants/' + grant['grant_id'], headers={'X-Auth-Token': 'actor-alice'}).json()['state']
                    check(label + ': lifecycle reconciled', state == 'revoked')
                    for control, control_log, actor in controls:
                        prove(control, control_log, 'exec', label + '-survivor-' + actor)
                    check(label + ': same and different actor streams survive', all(p.poll() is None for p, _, _ in controls))
                    evidence.append({'operation': operation, 'reason': reason, 'grant_id': grant['grant_id'],
                        'username': grant['gateway_username'], 'sessions': session_ids,
                        'termination_seconds': round(termination_seconds, 3),
                        'after_expiry_seconds': round(terminated - datetime.fromisoformat(
                            grant['expires_at'].replace('Z', '+00:00')).timestamp(), 3) if reason == 'expiry' else None})

            # Query persisted recordings after all streams have ended.
            time.sleep(1)
            for actor, grant in grants:
                entries, terminals = [], []
                for session in api.request('GET', '/sessions?username=' + grant['gateway_username'] + '&limit=100')['items']:
                    for recording in api.request('GET', '/sessions/' + session['id'] + '/recordings'):
                        raw = api.request('GET', '/recordings/' + recording['id'] + '/data', raw=True)
                        if recording['kind'] == 'Kubernetes':
                            entries.extend(json.loads(line) for line in raw.splitlines() if line)
                        elif recording['kind'] == 'Terminal':
                            output = b''.join(base64.b64decode(event['data']) for event in
                                (json.loads(line) for line in raw.splitlines() if line)
                                if 'data' in event and event.get('stream') in ('Output', 'Error'))
                            terminals.append({'kind': recording['kind'], 'size': len(raw), 'id': recording['id'],
                                              'metadata': json.loads(recording['metadata']),
                                              'markers': [item['operation'] + '-' + item['reason'] + '-before'
                                                  for item in evidence if (item['operation'] + ':' + item['operation'] + '-' + item['reason'] + '-before').encode() in output]})
                audit = api.request('POST', '/logs', {'username': grant['gateway_username'], 'limit': 1000})
                for item in [item for item in evidence if item['grant_id'] == grant['grant_id']]:
                    event_type = {'exec': 'KubernetesExecStarted1', 'attach': 'KubernetesAttachStarted1',
                                  'port-forward': 'KubernetesPortForwardStarted1'}[item['operation']]
                    events = [entry for entry in audit if entry.get('values', {}).get('_type') == event_type
                              and entry['values'].get('namespace') == target.namespace
                              and entry['values'].get('pod') == 'streaming'
                              and entry['values'].get('username') == grant['gateway_username']
                              and entry['values'].get('target_name') == grant['gateway_username']]
                    check(item['operation'] + '-' + item['reason'] + ': attributed stream audit persisted', bool(events))
                    item['recordings'] = {'api': entries, 'streams': terminals, 'audit': events}
                    if item['operation'] in ('exec', 'attach'):
                        check(item['operation'] + '-' + item['reason'] + ': terminal payload recorded',
                              any(item['operation'] + '-' + item['reason'] + '-before' in r['markers'] for r in terminals))
                if grant['grant_id'] == reader['grant_id']:
                    for subresource in ('exec', 'attach', 'portforward'):
                        denied = [entry for entry in entries if '/' + subresource in json.dumps(entry)
                                  and entry.get('response_status') == 403]
                        check(subresource + ': RBAC denial audit recorded', bool(denied))
                        denials[subresource] = {'username': reader['gateway_username'], 'gateway_recordings': denied}
            results.write_text(json.dumps({'checks': checks, 'streams': evidence, 'rbac_denials': denials, 'grants': [
                {'actor': actor, 'grant_id': grant['grant_id'], 'username': grant['gateway_username'],
                 'access_role': grant['access_role']} for actor, grant in grants]}, indent=2))
        finally:
            for connection in sockets:
                connection.close()
            for process in processes:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
            for actor, grant in grants:
                access.revoke(actor, grant['grant_id'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inside', action='store_true')
    args = parser.parse_args()
    if args.inside:
        inside()
    else:
        from kubernetes_grant_poc import host
        host(False, streaming=True)

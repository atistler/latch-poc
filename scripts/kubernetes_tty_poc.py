#!/usr/bin/env python3
"""Native kubectl TTY acceptance against the isolated Kubernetes grant fixture."""
import argparse
import base64
from datetime import datetime
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import signal
import socket
import struct
import subprocess
import sys
import termios
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]


class Terminal:
    """Give kubectl real terminal descriptors and retain its observed output."""
    def __init__(self, command, path, rows=31, columns=97):
        self.master, slave = pty.openpty()
        self.output = b''
        self.log = path.open('wb')
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))
            self.process = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave,
                                            start_new_session=True)
        finally:
            os.close(slave)

    def read(self):
        while select.select([self.master], [], [], 0)[0]:
            try:
                chunk = os.read(self.master, 65536)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                break
            if not chunk:
                break
            self.output += chunk
            self.log.write(chunk)
            self.log.flush()
        return self.output.decode(errors='replace')

    def send(self, data):
        os.write(self.master, data.encode() if isinstance(data, str) else data)

    def expect(self, text, timeout=15, offset=0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if text in self.read()[offset:]:
                return
            if self.process.poll() is not None:
                break
            time.sleep(.05)
        raise RuntimeError('Terminal did not produce ' + repr(text) + ': ' + self.read()[-1200:])

    def marker(self, value):
        # The complete marker never occurs in the command's terminal echo.
        offset = len(self.read())
        self.send("printf '\\n%s%s\\n' 'remote:' '" + value + "'\n")
        self.expect('remote:' + value, offset=offset)

    def size(self, rows, columns):
        offset = len(self.read())
        expected = '\r\n' + str(rows) + ' ' + str(columns) + '\r\n'
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.send('stty size\n')
            time.sleep(.15)
            if expected in self.read()[offset:]:
                return
        raise RuntimeError('Remote terminal size did not reach ' + expected.strip())

    def resize(self, rows, columns):
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))
        os.kill(self.process.pid, signal.SIGWINCH)

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.read()
        os.close(self.master)
        self.log.close()


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        terminal = Terminal(['/bin/sh', '-i'], Path(directory) / 'terminal.log')
        try:
            terminal.marker('local-driver')
            terminal.size(31, 97)
            terminal.resize(43, 113)
            terminal.size(43, 113)
            print('PASS local PTY input/output and resize')
        finally:
            terminal.close()


def inside():
    from fastapi.testclient import TestClient
    from kubernetes_client import write_kubeconfig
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
    checks, grants, terminals, streams, denials = {}, [], [], [], {}
    results = directory / 'tty-results.json'
    results.unlink(missing_ok=True)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(('warpgate.local', 8443))
        source = route.getsockname()[0]
    api.request('DELETE', '/login-protection/blocked-ips', {'ip': source})

    def check(label, condition):
        checks[label] = bool(condition)
        print(('PASS ' if condition else 'FAIL ') + label, flush=True)
        if not condition:
            raise RuntimeError(label)

    def wait(predicate, label, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.05)
        raise RuntimeError('Timeout: ' + label)

    with TestClient(create_grant_app(TargetAccess([KubernetesTargetAdapter(access)]), 'os',
          authenticator=lambda token: Actor(token, token))) as client:
        def issue(actor='actor-alice', role='operator', ttl=300):
            headers = {'X-Auth-Token': actor}
            response = client.post('/v1/grants', headers=headers, json={
                'target_id': 'kube', 'transport': 'kubernetes', 'access_role': role, 'ttl_seconds': ttl})
            response.raise_for_status()
            grant = response.json()
            grants.append((actor, grant))
            response = client.get('/v1/grants/' + grant['grant_id'] + '/credentials', headers=headers)
            response.raise_for_status()
            return grant, write_kubeconfig(directory / 'tty-client', grant, response.json())

        def launch(path, operation, label):
            command = [str(directory / 'kubectl'), '--kubeconfig', str(path), '-n', target.namespace,
                '--request-timeout=0', operation, '-it', 'streaming']
            if operation == 'exec':
                command += ['--', '/bin/sh', '-i']
            terminal = Terminal(command, directory / ('tty-' + label + '.log'))
            terminals.append(terminal)
            return terminal

        def active(grant):
            return api.request('GET', '/sessions?username=' + grant['gateway_username'] + '&active_only=true&limit=100')['items']

        def pod(path):
            response = subprocess.run([str(directory / 'kubectl'), '--kubeconfig', str(path), '-n',
                target.namespace, 'get', 'pod/streaming', '-o', 'json'], capture_output=True, timeout=15, check=True)
            data = json.loads(response.stdout)
            return {'uid': data['metadata']['uid'], 'restarts': data['status']['containerStatuses'][0]['restartCount'],
                    'ready': data['status']['containerStatuses'][0]['ready']}

        try:
            reader, path = issue('actor-bob', 'readonly')
            for operation in ('exec', 'attach'):
                terminal = launch(path, operation, 'denied-' + operation)
                wait(lambda: terminal.process.poll() is not None, operation + ' RBAC denial')
                check(operation + ': readonly TTY denied by cluster RBAC',
                      terminal.process.returncode != 0 and 'forbidden' in terminal.read().lower())

            controls = []
            for actor in ('actor-alice', 'actor-bob'):
                grant, path = issue(actor)
                terminal = launch(path, 'exec', actor + '-control')
                terminal.marker(actor + '-control-ready')
                controls.append((actor, terminal, path))
            before = pod(controls[0][2])
            check('workload initially healthy', before['ready'] and before['restarts'] == 0)
            check('other actor cannot read or revoke grant', all(
                client.request(method, '/v1/grants/' + grant['grant_id'],
                    headers={'X-Auth-Token': 'actor-bob'}).status_code == 404
                for method in ('GET', 'DELETE') for actor, grant in grants if actor == 'actor-alice'))

            for reason in ('revocation', 'expiry'):
                for operation in ('exec', 'attach'):
                    grant, path = issue(ttl=20 if reason == 'expiry' else 300)
                    label = operation + '-' + reason
                    terminal = launch(path, operation, label)
                    terminal.marker(label + '-before')
                    check(label + ': interactive shell responds', terminal.process.poll() is None)
                    terminal.send("python -c 'import os; print(\"terminal:%s:%s\" % (os.isatty(0), os.isatty(1)))'\n")
                    terminal.expect('terminal:True:True')
                    check(label + ': remote stdin and stdout are TTYs', True)
                    sizes = [(31, 97), (43, 113), (24, 80)]
                    for index, (rows, columns) in enumerate(sizes):
                        if index:
                            terminal.resize(rows, columns)
                        terminal.size(rows, columns)
                        check(label + ': remote size ' + str(rows) + 'x' + str(columns), True)
                    offset = len(terminal.read())
                    terminal.send("printf '\\n%s%s\\n' 'running:' '" + label + "'; sleep 30\n")
                    terminal.expect('running:' + label, offset=offset)
                    terminal.send(b'\x03')
                    terminal.marker(label + '-after-interrupt')
                    check(label + ': Ctrl-C interrupts foreground sleep and preserves shell', True)
                    session_ids = [item['id'] for item in active(grant)]
                    check(label + ': gateway session established', bool(session_ids))
                    started = time.monotonic()
                    if reason == 'revocation':
                        response = client.delete('/v1/grants/' + grant['grant_id'], headers={'X-Auth-Token': 'actor-alice'})
                        response.raise_for_status()
                        check(label + ': grant cleanup completed', response.json()['state'] == 'revoked')
                    wait(lambda: terminal.process.poll() is not None, label + ' active TTY closes', 30)
                    terminated = time.time()
                    latency = time.monotonic() - started
                    terminal.read()
                    check(label + ': active TTY terminated', terminal.process.returncode != 0)
                    wait(lambda: not active(grant), label + ' gateway sessions inactive')
                    check(label + ': gateway has no active grant sessions', not active(grant))
                    check(label + ': reconnect source is not IP-blocked', not any(
                        item['ip_address'] in (source, '::ffff:' + source)
                        for item in api.request('GET', '/login-protection/blocked-ips')))
                    try:
                        retry = launch(path, operation, label + '-retry')
                        wait(lambda: retry.process.poll() is not None, label + ' cached credential denial')
                        check(label + ': cached kubeconfig denied', retry.process.returncode != 0 and any(
                            text in retry.read() for text in ('provide credentials', 'Unauthorized')))
                    finally:
                        api.request('DELETE', '/login-protection/blocked-ips', {'ip': source})
                    response = client.get('/v1/grants/' + grant['grant_id'], headers={'X-Auth-Token': 'actor-alice'})
                    response.raise_for_status()
                    check(label + ': lifecycle reconciled', response.json()['state'] == 'revoked')
                    for actor, control, _ in controls:
                        control.marker(label + '-survivor-' + actor)
                    check(label + ': same and different actor TTYs survive',
                          all(control.process.poll() is None for _, control, _ in controls))
                    if operation == 'attach':
                        check(label + ': attached workload remains healthy without restart', pod(controls[0][2]) == before)
                    streams.append({'operation': operation, 'reason': reason, 'grant_id': grant['grant_id'],
                        'username': grant['gateway_username'], 'sessions': session_ids, 'sizes': sizes,
                        'termination_seconds': round(latency, 3), 'after_expiry_seconds': round(terminated -
                            datetime.fromisoformat(grant['expires_at'].replace('Z', '+00:00')).timestamp(), 3)
                            if reason == 'expiry' else None})

            time.sleep(1)
            for actor, grant in grants:
                requests, recordings = [], []
                for session in api.request('GET', '/sessions?username=' + grant['gateway_username'] + '&limit=100')['items']:
                    for recording in api.request('GET', '/sessions/' + session['id'] + '/recordings'):
                        raw = api.request('GET', '/recordings/' + recording['id'] + '/data', raw=True)
                        events = [json.loads(line) for line in raw.splitlines() if line]
                        if recording['kind'] == 'Kubernetes':
                            requests.extend(events)
                        elif recording['kind'] == 'Terminal':
                            recordings.append({'id': recording['id'], 'metadata': json.loads(recording['metadata']),
                                               'events': events})
                if grant['grant_id'] == reader['grant_id']:
                    for operation in ('exec', 'attach'):
                        denied = [entry for entry in requests if '/' + operation in entry.get('request_path', '')
                                  and entry.get('response_status') == 403]
                        # Request-path field names are owned by Warpgate; retain the full matched event.
                        if not denied:
                            denied = [entry for entry in requests if '/' + operation in json.dumps(entry)
                                      and entry.get('response_status') == 403]
                        check(operation + ': TTY RBAC denial recorded', bool(denied))
                        denials[operation] = {'username': reader['gateway_username'], 'gateway_recordings': denied}
                for stream in (item for item in streams if item['grant_id'] == grant['grant_id']):
                    label = stream['operation'] + '-' + stream['reason']
                    audit_type = 'Kubernetes' + stream['operation'].title() + 'Started1'
                    audit = [entry for entry in api.request('POST', '/logs', {'username': grant['gateway_username'], 'limit': 1000})
                        if entry.get('values', {}).get('_type') == audit_type
                        and all(entry['values'].get(key) == value for key, value in {
                            'username': grant['gateway_username'], 'target_name': grant['gateway_username'],
                            'namespace': target.namespace, 'pod': 'streaming', 'tty': 'true'}.items())]
                    check(label + ': attributed TTY stream audit persisted', bool(audit))
                    check(label + ': terminal recording persisted', bool(recordings))
                    for recording in recordings:
                        events = recording['events']
                        output = b''.join(base64.b64decode(event['data']) for event in events
                            if event.get('stream') in ('Output', 'Error') and 'data' in event)
                        inputs = b''.join(base64.b64decode(event['data']) for event in events
                            if event.get('stream') == 'Input' and 'data' in event)
                        recording['sizes'] = [[event['rows'], event['cols']] for event in events if 'cols' in event and 'rows' in event]
                        check(label + ': recorded output proves interactive shell and Ctrl-C recovery', all(
                            ('remote:' + label + suffix).encode() in output for suffix in ('-before', '-after-interrupt'))
                            and b'terminal:True:True' in output)
                        check(label + ': recorded input includes interrupt and size queries', b'\x03' in inputs and b'stty size' in inputs)
                        expected = [list(size) for size in stream['sizes']]
                        # kubectl attach can send an initial bootstrap resize before
                        # settling on the local PTY dimensions; retain it as evidence.
                        check(label + ': recording preserves ordered terminal resizes',
                              recording['sizes'][-len(expected):] == expected)
                        check(label + ': recorded output confirms all remote dimensions', all(
                            (str(rows) + ' ' + str(columns) + '\r\n').encode() in output for rows, columns in stream['sizes']))
                    stream['recordings'] = recordings
                    stream['audit'] = audit
            results.write_text(json.dumps({'tty': True, 'checks': checks, 'streams': streams, 'rbac_denials': denials,
                'grants': [{'actor': actor, 'grant_id': grant['grant_id'], 'username': grant['gateway_username'],
                            'access_role': grant['access_role']} for actor, grant in grants]}, indent=2))
        finally:
            for terminal in terminals:
                terminal.close()
            for actor, grant in grants:
                access.revoke(actor, grant['grant_id'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--inside', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.self_test:
        self_test()
    elif args.inside:
        inside()
    else:
        from kubernetes_grant_poc import host
        host(False, streaming=True, tty=True)

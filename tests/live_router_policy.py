"""Opt-in SSH tests against isolated freeRouter and TACACS+ containers.

Run ``python3 tests/live_router_policy.py`` after building both lab images in
Lima. The test uses the production command profiles with temporary local users,
an internal Docker network, and direct SSH from the Lima host without publishing
any container port.
It never connects to the running lab, Latch API, Identity, LDAP, or Warpgate.
"""
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import tempfile
import time


def docker(*arguments, check=True):
    return subprocess.run(
        ['sudo', 'env', '-u', 'DOCKER_HOST', '-u', 'DOCKER_CONTEXT',
         '-u', 'DOCKER_DEFAULT_PLATFORM', '-u', 'DOCKER_CONFIG', 'docker', *arguments],
        text=True, capture_output=True, check=check, timeout=60)


class RouterSession:
    """Keep SSH stdin open and wait for each actual router prompt."""

    def __init__(self, role, host, directory):
        environment = dict(os.environ, SSH_ASKPASS=str(directory / 'askpass'),
                           SSH_ASKPASS_REQUIRE='force', DISPLAY='latch-fixture:0')
        self.process = subprocess.Popen(
            ['ssh', '-tt', '-o', 'PubkeyAuthentication=no',
             '-o', 'PreferredAuthentications=password,keyboard-interactive',
             '-o', 'NumberOfPasswordPrompts=1', '-o', 'ConnectTimeout=10',
             '-o', 'StrictHostKeyChecking=yes', '-o', 'HostKeyAlgorithms=+ssh-rsa',
             '-o', 'HostKeyAlias=latch-policy-router',
             '-o', 'UserKnownHostsFile=' + str(directory / 'known_hosts'),
             'policy-' + role + '@' + host],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env=environment)
        try:
            self.read_prompt()
        except BaseException:
            self.close()
            raise

    def read_prompt(self):
        output = bytearray()
        deadline = time.monotonic() + 30
        while True:
            rendered = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', output.decode(errors='replace'))
            if re.search(r'latch-router(?:\([^\r\n)]*\))?#\s*$', rendered):
                return rendered
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError('Timed out waiting for router prompt: ' + rendered[-2000:])
            ready, _, _ = select.select([self.process.stdout], [], [], min(.25, remaining))
            if ready:
                data = os.read(self.process.stdout.fileno(), 65536)
                if not data:
                    raise RuntimeError('SSH closed before router prompt: ' + rendered[-2000:])
                output.extend(data)

    def command(self, command, denied=False):
        self.process.stdin.write((command + '\n').encode())
        self.process.stdin.flush()
        output = self.read_prompt()
        actual_denial = 'not authorized to ' in output
        if actual_denial != denied or 'bad command' in output:
            raise AssertionError(f'Unexpected authorization for {command!r}: {output}')
        return output

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate(timeout=5)


def fixture_policy(policy, password, secret, router_address):
    # Change only identity lookup. The role profiles and ruleset remain intact.
    policy, count = re.subn(
        r'    mavis module ldap = external \{.*?    cache timeout = 0',
        '', policy, flags=re.S)
    if count != 1:
        raise RuntimeError('The fixture no longer matches the policy identity block')
    users = '\n'.join(
        '    user policy-' + role + ' { member = ' + role
        + ' password login = clear ' + password + ' }'
        for role in ('readonly', 'operator', 'admin'))
    if policy.count('    device freertr {') != 1:
        raise RuntimeError('The fixture no longer matches the policy device block')
    return policy.replace('    device freertr {', users + '\n    device freertr {').replace(
        '@TACACS_SECRET@', secret).replace('@FREERTR_ADDRESS@', router_address)


def exercise(role, host, directory):
    session = RouterSession(role, host, directory)
    checks = 0

    def command(value, denied=False):
        nonlocal checks
        result = session.command(value, denied)
        checks += 1
        return result

    try:
        output = command('show version')
        if 'freeRouter' not in output and 'freeRtr v' not in output:
            raise AssertionError('SSH did not return the freeRouter version')
        if 'hostname latch-router' not in command('show running-config'):
            raise AssertionError('The role could not read the router configuration')
        if role == 'readonly':
            for value in ('configure terminal', 'write memory', 'sleep 1',
                          'show version | redirect /tmp/latch-denied'):
                command(value, denied=True)
            output = command('ping 127.0.0.1 vrf management repeat 1 timeout 10')
            if 'pinging 127.0.0.1' not in output:
                raise AssertionError('Readonly ping was not admitted')
        else:
            description = 'latch-' + role + '-isolated-policy'
            command('configure terminal')
            command('interface loopback99')
            command('description ' + description)
            command('end')
            output = command('show interfaces description')
            if not re.search(r'loopback99[^\r\n]*' + description, output):
                raise AssertionError('The approved description did not change')
            output = command('write memory')
            if 'saving configuration' not in output or '% success' not in output:
                raise AssertionError('The approved configuration was not saved')
            command('sleep 1', denied=role == 'operator')
            if role == 'operator':
                command('configure terminal')
                for value in ('aaa tacacs central', 'no aaa tacacs central',
                              'server telnet ssh', 'hostname latch-router',
                              'interface loopback98', 'do sleep 1', 'editor',
                              'show running-config'):
                    command(value, denied=True)
                command('interface loopback99')
                for value in ('do sleep 1', 'editor', 'show running-config',
                              'shutdown', 'vrf forwarding management'):
                    command(value, denied=True)
                command('no description')
                command('end')
                output = command('show interfaces description')
                if re.search(r'loopback99[^\r\n]*' + description, output):
                    raise AssertionError('The approved description was not removed')
            else:
                # Enter an existing security object without changing its settings.
                command('configure terminal')
                command('aaa tacacs central')
                command('end')
        print(f'PASS {role}: {checks} real SSH command checks', flush=True)
        return checks
    finally:
        session.close()


def run_fixture(policy):
    suffix = os.urandom(6).hex()
    network, router, tacacs = ('latch-policy-' + suffix + part for part in ('', '-router', '-tacacs'))
    password, secret = os.urandom(24).hex(), os.urandom(24).hex()
    with tempfile.TemporaryDirectory(prefix='latch-router-policy-') as temporary:
        directory = Path(temporary)
        try:
            docker('network', 'create', '--internal', network)
            subnet = json.loads(docker('network', 'inspect', network).stdout)[0]['IPAM']['Config'][0]['Subnet']
            (directory / 'tacacs-secret').write_text(secret)
            (directory / 'askpass').write_text('#!/bin/sh\nprintf "%s\\n" "' + password + '"\n')
            (directory / 'askpass').chmod(0o700)
            docker('create', '--name', router, '--network', network,
                   '--env', 'TACACS_HOST=' + tacacs,
                   '--mount', f'type=bind,src={directory / "tacacs-secret"},dst=/run/network-secrets/tacacs-secret,readonly',
                   'latch-poc-freertr:latest')
            config = directory / 'tacacs.cfg'
            # Docker assigns the router's address on start. Permit only this
            # disposable internal subnet in the test daemon, then start it
            # before the router needs to resolve its TACACS hostname.
            config.write_text(fixture_policy(policy, password, secret, subnet))
            mount = f'type=bind,src={config},dst=/tmp/tacacs.cfg,readonly'
            docker('run', '--rm', '--network', 'none', '--mount', mount,
                   '--entrypoint', '/usr/local/sbin/tac_plus-ng',
                   'latch-poc-tacacs:latest', '-P', '/tmp/tacacs.cfg')
            docker('run', '-d', '--name', tacacs, '--network', network,
                   '--no-healthcheck', '--mount', mount,
                   '--entrypoint', '/usr/local/sbin/tac_plus-ng',
                   'latch-poc-tacacs:latest', '/tmp/tacacs.cfg')
            docker('start', router)
            inspect = json.loads(docker('inspect', router).stdout)[0]
            address = inspect['NetworkSettings']['Networks'][network]['IPAddress']
            deadline = time.monotonic() + 45
            while True:
                result = docker('exec', router, 'cat', '/var/lib/freertr/hostkey.pub', check=False)
                if result.returncode == 0 and result.stdout.startswith('ssh-rsa '):
                    (directory / 'known_hosts').write_text(
                        'latch-policy-router ' + result.stdout.strip() + '\n')
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError('The isolated router did not publish its public host key')
                time.sleep(.2)
            # The host key is generated before the Java SSH listener starts.
            import socket
            while True:
                try:
                    with socket.create_connection((address, 22), timeout=1) as stream:
                        if stream.recv(256).startswith(b'SSH-'):
                            break
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError('The isolated router SSH service did not start')
                time.sleep(.2)
            total = sum(exercise(role, address, directory) for role in ('readonly', 'operator', 'admin'))
            print(f'PASS: {total} isolated real-router SSH policy checks; fixture cleanup follows', flush=True)
        except BaseException as error:
            # Never include generated authentication material in diagnostics.
            safe = str(error).replace(password, '[test password]').replace(secret, '[test secret]')
            for name in (router, tacacs):
                logs = docker('logs', '--tail', '20', name, check=False)
                safe += '\n' + name + ': ' + (logs.stdout + logs.stderr).replace(
                    password, '[test password]').replace(secret, '[test secret]')
            raise RuntimeError(safe) from None
        finally:
            docker('rm', '-f', router, tacacs, check=False)
            docker('network', 'rm', network, check=False)


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'scripts'))
    import lima_backend as lima
    source = Path(__file__).read_text().split("if __name__ == '__main__':")[0]
    source += '\nrun_fixture(' + repr((root / 'config/network/tacacs.cfg').read_text()) + ')\n'
    subprocess.run(lima.shell('python3', '-'), input=source, text=True, check=True)

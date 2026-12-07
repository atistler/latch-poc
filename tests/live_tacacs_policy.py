"""Test the real TACACS+ policy without Identity, LDAP or a device grant.

Run ``python3 tests/live_tacacs_policy.py`` after building the lab TACACS image.
An isolated container uses the repository's command profiles with temporary
local test users. No running lab service, account or policy is changed.
"""
import hashlib
import os
from pathlib import Path
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time


def crypt(body, session, secret, version, sequence):
    """Encode/decode the RFC 8907 TACACS+ body with the test shared secret."""
    seed = struct.pack('!I', session) + secret + bytes((version, sequence))
    pad, previous = b'', b''
    while len(pad) < len(body):
        previous = hashlib.md5(seed + previous).digest()
        pad += previous
    return bytes(a ^ b for a, b in zip(body, pad))


def receive(stream, size):
    result = b''
    while len(result) < size:
        part = stream.recv(size - len(result))
        if not part:
            raise RuntimeError('TACACS+ closed an incomplete response')
        result += part
    return result


def authorize(role, service, command, secret):
    # Match freeRouter: the first word is cmd, remaining words (including
    # the terminating empty argument) are separate cmd-arg attributes.
    words = command.split()
    args = ['service=' + service, 'cmd=' + (words[0] if words else '')]
    args += ['cmd-arg=' + word for word in words[1:]] + ['cmd-arg=']
    args = [value.encode() for value in args]
    user = ('policy-' + role).encode()
    body = bytes((6, 15, 1, 1, len(user), 0, 0, len(args)))
    body += bytes(map(len, args)) + user + b''.join(args)
    session = int.from_bytes(os.urandom(4), 'big')
    header = struct.pack('!BBBBII', 0xc0, 2, 1, 0, session, len(body))
    with socket.create_connection(('127.0.0.1', 49), timeout=5) as stream:
        stream.sendall(header + crypt(body, session, secret, 0xc0, 1))
        version, kind, sequence, flags, reply_session, length = struct.unpack(
            '!BBBBII', receive(stream, 12))
        if (kind, sequence, flags, reply_session) != (2, 2, 0, session):
            raise RuntimeError('Unexpected TACACS+ response header')
        reply = crypt(receive(stream, length), session, secret, version, sequence)
    # PASS_ADD and PASS_REPL both permit; FAIL is an explicit denial.
    if reply[0] not in (1, 2, 0x10):
        raise RuntimeError('TACACS+ returned an error rather than a policy decision')
    return reply[0] in (1, 2)


def cases():
    for role in ('readonly', 'operator', 'admin'):
        for command in ('show version', 'show running-config',
                        'ping 127.0.0.1', 'telnet 127.0.0.1 22', 'exit'):
            yield role, 'shell', command, True
        for command in ('show version | redirect /tmp/test',
                        'show version | pastebin', 'telnet 127.0.0.1 22 record test',
                        'sleep 1'):
            yield role, 'shell', command, role == 'admin'
        for command in ('configure terminal', 'write memory', 'write terminal'):
            yield role, 'shell', command, role != 'readonly'
        for command in ('global interface loopback99',
                        'interface loopback99 description test description',
                        'interface loopback99 no description',
                        'global end', 'interface loopback99 exit',
                        'interface loopback99 end'):
            yield role, 'latch-config', command, role != 'readonly'
        for command in (
                'global aaa tacacs central', 'global no aaa tacacs central',
                'global aaa local backdoor', 'global server telnet ssh',
                'global no server telnet ssh', 'global crypto rsakey ssh generate',
                'global alias exec show running-config', 'global script backdoor',
                'global scheduler backdoor', 'global process definition backdoor',
                'global interface ethernet1', 'global interface loopback990',
                'global no interface loopback99',
                'global interface loopback99 extra', 'global hostname replaced',
                'global do sleep 1', 'global editor', 'global commit',
                'global show running-config',
                'interface loopback99 do sleep 1', 'interface loopback99 editor',
                'interface loopback99 commit', 'interface loopback99 shutdown',
                'interface loopback99 ipv4 address 192.0.2.1 255.255.255.0',
                'interface loopback99 vrf forwarding management',
                'interface loopback99 no description extra',
                'interface loopback99 end extra',
                'interface loopback98 description wrong interface',
                'aaa tacacs central description wrong context',
                'unknown description fail closed',
                'description missing context', 'end',
                'global int lo99', 'interface loopback99 desc shortcut'):
            yield role, 'latch-config', command, role == 'admin'


def run_policy(policy):
    # Replace only identity lookup in the fixture; keep the real profiles and
    # ruleset unchanged. Static users isolate authorization from authentication.
    policy, count = re.subn(
        r'    mavis module ldap = external \{.*?    cache timeout = 0',
        '', policy, flags=re.S)
    if count != 1:
        raise RuntimeError('The test fixture no longer matches the policy identity block')
    users = '\n'.join('    user policy-' + role + ' { member = ' + role + ' }'
                      for role in ('readonly', 'operator', 'admin'))
    policy = policy.replace('    device freertr {', users + '\n    device freertr {')
    secret = os.urandom(24).hex()
    policy = policy.replace('@TACACS_SECRET@', secret).replace('@FREERTR_ADDRESS@', '127.0.0.1')
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'tacacs.cfg'
        path.write_text(policy)
        subprocess.run(['/usr/local/sbin/tac_plus-ng', '-P', str(path)], check=True,
                       stdout=subprocess.DEVNULL)
        with (Path(directory) / 'daemon.log').open('w+') as logs:
            process = subprocess.Popen(['/usr/local/sbin/tac_plus-ng', str(path)],
                                       stdout=logs, stderr=logs, start_new_session=True)
            try:
                deadline = time.monotonic() + 10
                while True:
                    try:
                        with socket.create_connection(('127.0.0.1', 49), timeout=.2):
                            break
                    except OSError:
                        if process.poll() is not None or time.monotonic() >= deadline:
                            logs.seek(0)
                            raise RuntimeError('TACACS+ fixture failed to start: ' + logs.read())
                        time.sleep(.05)
                failures, total = [], 0
                for role, service, command, expected in cases():
                    actual = authorize(role, service, command, secret.encode())
                    total += 1
                    if actual != expected:
                        failures.append(f'{role}: {service}: {command}: expected {expected}, got {actual}')
                if failures:
                    raise AssertionError('\n'.join(failures))
                print(f'PASS: {total} real TACACS+ authorization decisions across all three roles')
            finally:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=10)


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'scripts'))
    import lima_backend as lima
    source = Path(__file__).read_text().split("if __name__ == '__main__':")[0]
    source += '\nrun_policy(' + repr((root / 'config/network/tacacs.cfg').read_text()) + ')\n'
    subprocess.run(lima.shell('sudo', 'docker', 'run', '--rm', '-i', '--network', 'none',
                             '--entrypoint', 'python3', 'latch-poc-tacacs:latest', '-'),
                   input=source, text=True, check=True)

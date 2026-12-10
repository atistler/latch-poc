"""Start/stop the locally provisioned x64 Windows SSH/RDP lab on Apple Silicon.

Uses the existing private .state/windows-target disk; does not download or
redistribute Windows media. Start the Lima Latch services before using `start`.
"""
import argparse
import json
from pathlib import Path
import shutil
import socket
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / '.state/windows-target'
SOCKET = '/private/tmp/latch-windows-qmp.sock'


def qmp(name, arguments=None):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(10)
        connection.connect(SOCKET)
        stream = connection.makefile('rwb', buffering=0)
        stream.readline()
        def execute(command, arguments=None):
            request = {'execute': command}
            if arguments is not None:
                request['arguments'] = arguments
            stream.write((json.dumps(request) + '\n').encode())
            while True:
                result = json.loads(stream.readline())
                if 'error' in result:
                    raise RuntimeError(result['error'])
                if 'return' in result:
                    return result['return']
        execute('qmp_capabilities')
        return execute(name, arguments)


def status():
    try:
        return qmp('query-status')
    except (FileNotFoundError, ConnectionRefusedError):
        return {'status': 'stopped', 'running': False}


def route():
    # The isolated gateway intentionally has no default route. Permit only the
    # Lima host endpoint; Windows forwards remain bound to host loopback.
    subprocess.run(['limactl', 'shell', 'latch-arm64', 'sudo', 'docker', 'exec',
                    'latch-poc-warpgate-1', 'ip', 'route', 'replace',
                    '192.168.5.2/32', 'via', '10.1.1.254', 'src', '10.1.1.2'], check=True)


def rdp():
    """Restore this existing guest's forwarding, TLS name and trusted certificate."""
    certificate = STATE / 'rdp-ca.cer'
    if not certificate.is_file():
        raise RuntimeError('Export the trusted Windows RDP certificate to ' + str(certificate))
    forwards = qmp('human-monitor-command', {'command-line': 'info usernet'})
    if '23389' not in forwards:
        result = qmp('human-monitor-command', {'command-line': 'hostfwd_add net0 tcp:127.0.0.1:23389-:3389'})
        if result.strip():
            raise RuntimeError('Cannot add Windows RDP forwarding: ' + result)
    pem = STATE / 'rdp-ca.pem'
    subprocess.run(['openssl', 'x509', '-inform', 'DER', '-in', str(certificate), '-out', str(pem)], check=True)
    subprocess.run(['limactl', 'copy', str(pem), 'latch-arm64:/tmp/latch-windows-rdp.crt'], check=True)
    docker = ['limactl', 'shell', 'latch-arm64', 'sudo', 'docker']
    subprocess.run(docker + ['cp', '/tmp/latch-windows-rdp.crt',
                            'latch-poc-warpgate-1:/usr/local/share/ca-certificates/latch-windows-rdp.crt'], check=True)
    source = ("from pathlib import Path; p=Path('/etc/hosts'); "
              "lines=[line for line in p.read_text().splitlines() if 'latch-win25.lab' not in line.split()]; "
              "p.write_text('\\n'.join(lines+['192.168.5.2 latch-win25.lab'])+'\\n')")
    subprocess.run(docker + ['exec', 'latch-poc-warpgate-1', 'python3', '-c', source], check=True)
    subprocess.run(docker + ['exec', 'latch-poc-warpgate-1', 'update-ca-certificates'], check=True)


def start(provisioning_media=False):
    if not status()['running']:
        binary = shutil.which('qemu-system-x86_64')
        if not binary:
            raise RuntimeError('Install QEMU first (brew install qemu)')
        firmware = Path(binary).resolve().parents[1] / 'share/qemu/edk2-x86_64-code.fd'
        for path in (STATE / 'windows.qcow2', STATE / 'uefi-vars.fd', firmware):
            if not path.is_file():
                raise RuntimeError('Required existing Windows lab file is missing: ' + str(path))
        args = [binary, '-name', 'latch-windows-server-2025', '-machine', 'q35',
                '-accel', 'tcg,thread=multi', '-cpu', 'max', '-smp', '4', '-m', '4096',
                '-drive', f'if=pflash,format=raw,readonly=on,file={firmware}',
                '-drive', f'if=pflash,format=raw,file={STATE / "uefi-vars.fd"}',
                '-drive', f'file={STATE / "windows.qcow2"},format=qcow2,if=ide,index=0',
                '-netdev', 'user,id=net0,hostfwd=tcp:127.0.0.1:22225-:22,hostfwd=tcp:127.0.0.1:23389-:3389',
                '-device', 'e1000e,netdev=net0', '-display', 'none',
                '-qmp', f'unix:{SOCKET},server=on,wait=off',
                '-serial', f'file:{STATE / "serial.log"}',
                '-D', str(STATE / 'qemu.log'), '-pidfile', str(STATE / 'qemu.pid'), '-daemonize']
        if provisioning_media:
            args += ['-device', 'qemu-xhci', '-drive',
                     f'file={STATE / "seed.img"},format=raw,if=none,id=seed',
                     '-device', 'usb-storage,drive=seed,removable=on']
        subprocess.run(args, check=True, cwd=ROOT)
    route()
    if (STATE / 'rdp-ca.cer').is_file():
        rdp()
    print('Windows VM running; gateway route restored. Guest boot may take several minutes.')


def stop():
    if status()['running']:
        qmp('system_powerdown')
        deadline = time.monotonic() + 60
        while status()['running'] and time.monotonic() < deadline:
            time.sleep(1)
        if status()['running']:
            raise RuntimeError('Windows is still shutting down; no forced power-off was performed')
    print('Windows VM stopped')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'stop', 'status', 'route', 'rdp'])
    parser.add_argument('--provisioning-media', action='store_true', help='Attach the private initial setup seed')
    args = parser.parse_args()
    if args.action == 'start':
        start(args.provisioning_media)
    elif args.action == 'stop':
        stop()
    elif args.action == 'route':
        route()
    elif args.action == 'rdp':
        route()
        rdp()
    else:
        print(json.dumps(status()))

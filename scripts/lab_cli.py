#!/usr/bin/env python3
"""Manage the local Latch lab and its acceptance environment."""
import argparse
import json
import platform
import subprocess
import sys

import cli as access


COMMANDS = (
    'up', 'install', 'provision', 'status', 'logs', 'host-shell', 'certificate',
    'verify', 'down', 'doctor', 'network-up', 'network-verify', 'network-down', 'windows-enable-rdp',
)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='latch-lab', description=__doc__, allow_abbrev=False)
    parser.add_argument('command', choices=COMMANDS,
                        help='Manage lab services, provisioning and verification')
    parser.add_argument('--target', help='Windows inventory target for windows-enable-rdp')
    args = parser.parse_args(argv)
    if (args.command == 'windows-enable-rdp') != bool(args.target):
        parser.error('--target is required only for windows-enable-rdp')
    command = args.command
    if command == 'windows-enable-rdp':
        if access.backend() != 'lima':
            raise RuntimeError('Windows lab setup requires the Lima backend')
        import windows_lab
        windows_lab.enable_rdp(args.target, access.settings())
    elif command.startswith('network-'):
        if access.backend() != 'lima':
            raise RuntimeError('Network-device integration requires the Lima backend')
        if command == 'network-up':
            access.sync()
            access.network_integration.up(access.ROOT, access.STATE, access.settings())
        elif command == 'network-verify':
            access.network_integration.verify(access.ROOT, access.STATE, access.settings())
        else:
            access.network_integration.down(access.ROOT, access.STATE, access.settings())
    elif command == 'up':
        access.prepare()
        if access.backend() == 'lima':
            access.lima.start(access.ROOT, access.STATE, access.settings())
            access.sync()
            access.run(['docker', 'compose', 'build'])
            if (access.STATE / 'vm/inventory.json').exists():
                access.run(access.server_integration.compose(['build', 'server-api'], access.settings()))
            access.management_host(f'sudo env LAB_BAO_PORT={access.settings().get("LAB_BAO_PORT", "8200")} python3 /home/stack/latch/guest/management-migrate.py prepare')
            access.management_host('sudo python3 /home/stack/latch/guest/network-names-migrate.py')
            access.run(['docker', 'compose', 'up', '--no-build', '-d', '--wait', '--wait-timeout', '300'])
            access.management_host(f'sudo env LAB_BAO_PORT={access.settings().get("LAB_BAO_PORT", "8200")} python3 /home/stack/latch/guest/management-migrate.py verify')
        else:
            access.run(['docker', 'compose', 'build'])
            access.run(['docker', 'compose', 'up', '--no-build', '-d', '--wait', '--wait-timeout', '300'])
        if access.backend() == 'legacy':
            access.wait_ssh()
            access.sync()
        elif access.management_host('test -f /opt/latch/install-complete', check=False).returncode == 0:
            access.management_host('sudo install -m 755 /home/stack/latch/guest/network.sh /usr/local/sbin/latch-network')
            access.management_host('sudo systemctl restart latch-network')
            access.management_host('sudo /bin/bash /home/stack/latch/guest/resume.sh')
            if (access.STATE / 'vm/inventory.json').exists():
                access.server_integration.retire_legacy_api(access.settings())
                access.run(access.server_integration.compose(['up', '-d', '--no-deps', '--wait', 'server-api'], access.settings()))
            if (access.STATE / 'device/inventory.json').exists():
                access.network_integration.up(access.ROOT, access.STATE, access.settings())
        print('Management host ready. Run latch-lab provision to configure the Warpgate target, or latch-lab install for a new host.')
    elif command == 'install':
        access.sync()
        access.management_host('sudo systemd-run --unit=latch-install --collect /bin/bash /home/stack/latch/guest/install.sh')
        print('Installation started. Follow latch-lab logs; run latch-lab status to check completion.')
    elif command in ('provision', 'verify'):
        if command == 'provision':
            access.require_managed_os_backend()
        access.sync()
        access.management_host(f'sudo /bin/bash /home/stack/latch/guest/{command}.sh')
        if command == 'provision':
            access.configure_gateway()
            access.network_integration.up(access.ROOT, access.STATE, access.settings())
            print('Provisioned. Next: latch-lab verify, then latch grant --target TARGET_ID and latch connect --grant GRANT_UUID')
        elif command == 'verify':
            grant = access.server_integration.current(access.STATE, access.settings()) if access.backend() == 'lima' else None
            created = access.backend() == 'lima' and grant is None
            if created:
                grant = access.server_integration.issue(access.STATE, access.settings())
                access.grant_routes(grant['grant_id'], 'linux')
                access.server_integration.remember(access.STATE, grant)
            try:
                access.verify_gateway_network()
                access.verify_certificates(grant_id=grant['grant_id'] if grant else None)
            finally:
                if created:
                    access.server_integration.revoke(access.STATE, access.settings(), grant['grant_id'])
    elif command == 'status':
        access.run(['docker', 'compose', 'ps'])
        access.management_host('sudo /bin/bash /home/stack/latch/guest/status.sh')
    elif command == 'logs':
        access.management_host('sudo journalctl -u latch-install -n 100 -f')
    elif command == 'host-shell':
        if access.backend() == 'lima':
            access.run(access.lima.shell('sudo', '-H', '-u', 'stack', 'bash', '-l'))
        else:
            access.run(access.management_ssh_args()[:-1] + ['-t', access.management_ssh_args()[-1]])
    elif command == 'certificate':
        print('Diagnostic certificate only: managed targets deny native ubuntu/root/admin login. Use latch grant and latch connect for actor access.')
        _, certificate = access.issue(access.bao_address(), access.STATE)
        access.run(['ssh-keygen', '-L', '-f', str(certificate)])
    elif command == 'down':
        if access.backend() == 'lima':
            access.run(access.device_integration.compose(['--profile', 'network', '--profile', 'servers', 'down'], access.settings()))
        else:
            access.run(['docker', 'compose', 'down'])
        if access.backend() == 'lima':
            access.run(['limactl', 'stop', access.lima.NAME])
        if access.backend() == 'lima':
            print('Stopped. OpenStack disk and service volumes remain in Lima; laptop keys remain in .state/lima/.')
        else:
            print('Stopped. Guest disk and keys remain in .state/; service data remains in Docker volumes.')
    elif command == 'doctor':
        if access.backend() == 'lima':
            access.run(['limactl', '--version'])
            if platform.system() != 'Darwin' or platform.machine() != 'arm64':
                raise RuntimeError('Lima backend requires an Apple Silicon Mac')
            chip = access.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True).stdout.strip()
            config = access.lima.configuration(access.settings(), chip, platform.mac_ver()[0])
            print(f'{chip}; ARM64 VZ host; nested virtualization requested: {config["nestedVirtualization"]}')
            access.run(['limactl', 'list'])
            return
        response = access.run(['docker', 'info', '--format', '{{json .}}'], capture_output=True, text=True)
        info = json.loads(response.stdout)
        print(f'Docker: {info["Architecture"]}; CPUs: {info["NCPU"]}; memory: {info["MemTotal"] / 2 ** 30:.1f} GiB')
        if info['MemTotal'] < 7 * 2 ** 30:
            raise RuntimeError('Allocate at least 8 GB to Docker Desktop; 12–16 GB is recommended.')
        access.run(['docker', 'compose', 'config', '--quiet'])
        access.run(['ssh', '-V'])


def cli(argv=None):
    """Report lab command errors without entering the access command dispatcher."""
    try:
        main(argv)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, RuntimeError, ValueError, OSError) as error:
        print(f'Error: {error}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    cli()

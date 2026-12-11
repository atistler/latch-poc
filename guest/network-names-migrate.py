#!/usr/bin/env python3
"""Remove stopped Compose resources using retired lab network names.

Run during planned maintenance, after ``latch-lab down`` and before Compose up.
Never stops services, removes volumes, or changes unrelated Docker networks.
"""
import json
import re
import subprocess
import sys


PROJECT = 'latch-poc'
RENAMES = {
    'management': 'service_management',
    'control': 'gateway_transit',
    'device_management': 'device_target_management',
}


def run(*command):
    return subprocess.run(command, check=True, text=True, capture_output=True).stdout


def plan():
    """Validate every affected resource before making any changes."""
    existing = set(run('docker', 'network', 'ls', '--format', '{{.Name}}').splitlines())
    networks = []
    containers = {}
    for old in RENAMES:
        name = f'{PROJECT}_{old}'
        if name not in existing:
            continue
        network = json.loads(run('docker', 'network', 'inspect', name))[0]
        labels = network.get('Labels') or {}
        if (labels.get('com.docker.compose.project') != PROJECT
                or labels.get('com.docker.compose.network') != old):
            raise RuntimeError(f'{name} is not a managed lab network; detach/remove it explicitly')
        networks.append(name)
        for identifier in network.get('Containers') or {}:
            if identifier in containers:
                continue
            container = json.loads(run('docker', 'inspect', identifier))[0]
            labels = container.get('Config', {}).get('Labels') or {}
            if (labels.get('com.docker.compose.project') != PROJECT
                    or not labels.get('com.docker.compose.service')):
                raise RuntimeError(f'Unmanaged container {identifier} is attached to {name}; detach it explicitly')
            state = container.get('State') or {}
            if state.get('Running') or state.get('Paused') or state.get('Restarting'):
                raise RuntimeError('Legacy lab networks still have running services. '
                                   'Finish active grants/sessions and run latch-lab down, '
                                   'then latch-lab up during planned maintenance')
            # Compose cannot reliably reconnect an anonymous volume after removal.
            # Named lab volumes and bind mounts remain reusable by Compose.
            if any(mount.get('Type') == 'volume'
                   and re.fullmatch(r'[0-9a-f]{64}', mount.get('Name', ''))
                   for mount in container.get('Mounts', [])):
                raise RuntimeError(f'Container {identifier} has an anonymous volume; '
                                   'migrate it to a named volume before network migration')
            containers[identifier] = container
    return networks, list(containers)


def migrate():
    networks, containers = plan()
    for identifier in containers:
        # No force: a service started after preflight must cause a safe failure.
        # No -v: all persistent volumes are retained.
        run('docker', 'rm', identifier)
    for name in networks:
        run('docker', 'network', 'rm', name)
    if networks:
        print('Retired lab network names removed; Compose will create the replacement networks. '
              'Persistent volumes retained.')


def main():
    try:
        migrate()
    except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError) as error:
        detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
        print(f'Lab network name migration: {detail}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

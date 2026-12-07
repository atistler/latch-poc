"""Deployment adapter for the shared target grant API."""
import json
import os
from pathlib import Path
import shutil

from latch_api.grant_app import create_grant_app
from latch_api.inventory import migrate_inventory
from latch_api.device_access import NetworkDeviceTarget, DeviceTargetAccess, OpenBaoLDAP, WarpgateGateway
from latch_api.target_access import NetworkDeviceTargetAdapter, TargetAccess


def create_app(access, *, authenticator=None, sweep_interval=2):
    return create_grant_app(access, 'network_device', authenticator=authenticator, sweep_interval=sweep_interval)


def configured_app(directory=Path('/run/device-api')):
    from latch_common.warpgate import Api
    config = migrate_inventory(json.loads((directory / 'inventory.json').read_text()), 'network_device')
    inventory = {name: NetworkDeviceTarget(**target) for name, target in config['targets'].items()}
    bao = OpenBaoLDAP('http://ldap-openbao:8200', directory / 'device-bao-token')
    gateway = WarpgateGateway(Api('https://warpgate:8888', directory,
                                  control_plane_host='localhost'))
    access = DeviceTargetAccess('/data/grants.sqlite', inventory, config['permissions'], bao, gateway)
    return create_app(TargetAccess([NetworkDeviceTargetAdapter(access)]))


def main():
    # Root only prepares private files from owner-only host bind mounts. Requests
    # and the expiry worker run as the same unprivileged UID as the vendor API.
    directory = Path('/run/device-api')
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    (directory / 'warpgate').mkdir(mode=0o700, exist_ok=True)
    sources = {
        '/secrets/device-bao-token': 'device-bao-token',
        '/config/inventory.json': 'inventory.json',
        '/gateway/admin-password': 'warpgate/admin-password',
        '/gateway/tls.certificate.pem': 'warpgate/tls.certificate.pem',
    }
    for source, destination in sources.items():
        path = directory / destination
        shutil.copyfile(source, path)
        path.chmod(0o600)
        os.chown(path, 10001, 10001)
    for path in (directory / 'warpgate', directory, Path('/data')):
        os.chown(path, 10001, 10001)
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10001)
    import uvicorn
    uvicorn.run(configured_app(directory), host='0.0.0.0', port=8310, access_log=False)


if __name__ == '__main__':
    main()

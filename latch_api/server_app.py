"""Deployment adapter for the shared target grant API."""
import json
import os
from pathlib import Path
import shutil

from latch_api.grant_app import create_grant_app
from latch_api.inventory import migrate_inventory
from latch_api.server_access import OpenStackLinuxTarget, ServerTargetAccess, ServerGateway


def create_app(access, *, authenticator=None, sweep_interval=2):
    return create_grant_app(access, 'os', authenticator=authenticator, sweep_interval=sweep_interval)


def configured_app(directory=Path('/run/server-api')):
    from latch_api.openstack import OpenStackNetwork
    from latch_common.warpgate import Api
    config = migrate_inventory(json.loads((directory / 'inventory.json').read_text()), 'linux')
    from latch_api.linux_accounts import GatewayAccountManager
    from latch_api.windows_accounts import WindowsAccountManager
    from latch_api.account_strategies import LocalAccountManagement
    from latch_api.os_access import OSTargetAccess
    from latch_api.windows_access import WindowsGateway, WindowsTarget, WindowsTargetAccess
    inventory = {name: OpenStackLinuxTarget(**target) for name, target in config['targets'].items()
                 if target['target_type'] == 'linux'}
    windows = {name: WindowsTarget(**target) for name, target in config['targets'].items()
               if target['target_type'] == 'windows'}
    if {item.server_id for item in inventory.values()} & {item.network['server_id'] for item in windows.values() if item.network}:
        raise ValueError('A Nova server cannot be both Linux and Windows inventory')
    network = (OpenStackNetwork(json.loads((directory / 'openstack.json').read_text()))
               if (directory / 'openstack.json').exists() else None)
    api = Api('https://warpgate:8888', directory, control_plane_host='localhost')
    gateway = ServerGateway(api)
    accounts = (LocalAccountManagement(GatewayAccountManager(gateway, '/data/account-management', config['management_gateway']))
                if config.get('management_gateway') else None)
    windows_accounts = (LocalAccountManagement(WindowsAccountManager(gateway, '/data/windows-account-management', config['management_gateway']))
                        if config.get('management_gateway') else None)
    access = ServerTargetAccess('/data/grants.sqlite', inventory, config['permissions'], network, gateway,
                      config['gateway'], accounts=accounts)
    endpoints = config['gateway']
    window_access = WindowsTargetAccess('/data/windows.sqlite', windows, config['permissions'], WindowsGateway(api),
                                       {'ssh': endpoints, 'rdp': {'host': endpoints.get('rdp_host', 'localhost'),
                                                                 'port': endpoints.get('rdp_port', 9203)}}, accounts=windows_accounts, network=network)
    kubernetes = configured_kubernetes(config, api, directory)
    return create_app(OSTargetAccess(access, window_access, kubernetes))


def configured_kubernetes(config, api, directory, data_directory=Path('/data')):
    from latch_api.kubernetes_access import KubernetesTarget, KubernetesTargetAccess
    from latch_api.kubernetes_control import KubernetesCluster, KubernetesGateway
    from latch_api.kubernetes_credentials import TestFileCredentialProvider
    inventory = {name: KubernetesTarget(**target) for name, target in config['targets'].items()
                 if target['target_type'] == 'kubernetes'}
    path = directory / 'kubernetes.json'
    if not path.exists():
        if inventory or (data_directory / 'kubernetes.sqlite').exists():
            raise ValueError('Kubernetes provider configuration required, including for pending cleanup')
        return None
    options = json.loads(path.read_text())
    definition = options['provider']
    if definition['kind'] != 'test-file':
        raise ValueError('Unsupported Kubernetes credential provider')
    provider = TestFileCredentialProvider(definition['path'], enabled=options.get('test_credentials_enabled', False))
    return KubernetesTargetAccess(data_directory / 'kubernetes.sqlite', inventory, config['permissions'],
        provider, KubernetesCluster(provider), KubernetesGateway(api), options['gateway'])



def main():
    # Root prepares owner-only bind-mounted configuration, then drops privileges.
    directory = Path('/run/server-api')
    (directory / 'warpgate').mkdir(mode=0o700, parents=True, exist_ok=True)
    sources = {'/secrets/openstack.json': 'openstack.json',
               '/kubernetes-fixture/config.json': 'kubernetes.json',
               '/config/inventory.json': 'inventory.json',
               '/gateway/admin-password': 'warpgate/admin-password',
               '/gateway/tls.certificate.pem': 'warpgate/tls.certificate.pem'}
    for source, destination in sources.items():
        path = directory / destination
        if source in ('/secrets/openstack.json', '/kubernetes-fixture/config.json') and not Path(source).exists():
            continue
        shutil.copyfile(source, path)
        path.chmod(0o600)
        os.chown(path, 10001, 10001)
    for path in (directory / 'warpgate', directory, Path('/data')):
        os.chown(path, 10001, 10001)
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10001)
    import uvicorn
    uvicorn.run(configured_app(directory), host='0.0.0.0', port=8320, access_log=False)


if __name__ == '__main__':
    main()

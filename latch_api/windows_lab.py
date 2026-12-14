"""Privileged lab setup, deliberately separate from the actor HTTP API."""
import base64
import json
import os
import shutil
from pathlib import Path
import sqlite3
import sys

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from latch_api.access import validate_target_id
from latch_api.inventory import migrate_inventory
from latch_api.network_access import NetworkAccess
from latch_api.openstack import OpenStackNetwork
from latch_api.server_access import ServerGateway
from latch_api.windows_access import WindowsTarget
from latch_api.windows_accounts import WindowsAccountManager
from latch_common.warpgate import Api


def require_quiescent_gateway(api):
    """Ignore only administrative HTTP control sessions, including our own.

    Fetch every page: old administrative sessions can otherwise conceal an
    active SSH/RDP session beyond the first result. Bound malformed/unending
    pagination and reject unknown session shapes rather than permit a restart.
    """
    page_size = 100
    for offset in range(0, 10000, page_size):
        response = api.request('GET', '/sessions?active_only=true&limit=' + str(page_size) + '&offset=' + str(offset))
        items = response['items']
        if not isinstance(items, list) or len(items) > page_size:
            raise ValueError('Could not verify gateway sessions before enabling lab RDP')
        for session in items:
            if not (isinstance(session, dict)
                    and isinstance(session.get('protocol'), str)
                    and session['protocol'].lower() == 'http'
                    and session.get('username') == 'admin'
                    and session.get('target_sessions') == []):
                raise ValueError('Close all gateway target sessions before enabling lab RDP')
        if len(items) < page_size:
            return
    raise ValueError('Could not finish verifying gateway sessions before enabling lab RDP')


def enable(target_id, directory=Path('/run/server-api'), data=Path('/data')):
    """Run only while the lab CLI has stopped the API; refuse outstanding leases."""
    validate_target_id(target_id)
    config = migrate_inventory(json.loads((directory / 'inventory.json').read_text()), 'linux')
    definition = config['targets'].get(target_id)
    if not definition or definition['target_type'] != 'windows':
        raise ValueError('Select a Windows target from the lab inventory')
    target = WindowsTarget(**definition)
    path = target.network_path('ssh')
    if path.strategy != 'neutron_dnat' or target.network_path('rdp').strategy != 'neutron_dnat':
        raise ValueError('Lab RDP setup requires a managed Neutron Windows target')
    databases = [(data/'windows.sqlite','windows_grants'), (data/'grants.sqlite','server_grants'),
                 (data/'kubernetes.sqlite','kubernetes_grants'), (Path('/device-data/grants.sqlite'),'grants')]
    for database, table in databases:
        if database.exists():
            with sqlite3.connect('file:'+str(database)+'?mode=ro',uri=True) as connection:
                if connection.execute("SELECT 1 FROM "+table+" WHERE state != 'revoked' LIMIT 1").fetchone():
                    raise ValueError('Revoke all gateway grants before enabling lab RDP')
    backend = OpenStackNetwork(json.loads((directory / 'openstack.json').read_text()))
    network = NetworkAccess(backend)
    api = Api('https://warpgate:8888', directory, control_plane_host='localhost')
    require_quiescent_gateway(api)
    gateway = ServerGateway(api)
    manager = WindowsAccountManager(gateway, data / 'windows-account-management', config['management_gateway'])
    try:
        network.ensure(path)
        result = manager._operate('enable_rdp', target, {'name': target.transports['rdp']['host'], 'port': 3389})
    finally:
        network.remove(path)
    if not isinstance(result, dict) or set(result) != {'ok', 'certificate'}:
        raise ValueError('Lab RDP setup did not return its public certificate')
    certificate = x509.load_der_x509_certificate(base64.b64decode(result['certificate'], validate=True))
    return certificate.public_bytes(serialization.Encoding.PEM).decode('ascii')


if __name__ == '__main__':
    try:
        # One-shot container starts with the same protected bind mounts as the API.
        directory=Path('/run/server-api')
        (directory/'warpgate').mkdir(parents=True, mode=0o700)
        for source, destination in (('/config/inventory.json','inventory.json'),('/secrets/openstack.json','openstack.json'),('/gateway/admin-password','warpgate/admin-password'),('/gateway/tls.certificate.pem','warpgate/tls.certificate.pem')):
            path=directory/destination
            shutil.copyfile(source,path)
            path.chmod(0o600)
            os.chown(path,10001,10001)
        for path in (directory,directory/'warpgate',Path('/data')):
            os.chown(path,10001,10001)
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)
        print(enable(json.load(sys.stdin)['target']), end='')
    except Exception:
        sys.exit('Lab RDP setup failed. Verify bootstrap -EnableLabRdpSetup, Windows Pro/Enterprise/Education, scoped local firewall policy and gateway SSH connectivity. Revoke outstanding gateway grants before retrying. No RDP DNAT is created; partial target configuration may remain, so retry setup after correcting the cause.')

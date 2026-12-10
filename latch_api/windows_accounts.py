"""Windows helper operations over the certificate-backed SSH management path."""
from types import SimpleNamespace

from latch_api.management_ssh import GatewayAccountManager


class WindowsAccountManager(GatewayAccountManager):
    platform = 'Windows'
    # Windows profile logoff and ownership checks can outlast the SSH deadline,
    # particularly on emulated lab guests. Keep this below the API client limit.
    operation_timeout = 90

    def _operate(self, operation, target, lease):
        transport = lease.get('transport')
        if transport in {'ssh', 'rdp'}:
            lease = {key: value for key, value in lease.items() if key != 'transport'}
            operation += '_' + transport
        return super()._operate(operation, target, lease)

    def _management_target(self, target):
        endpoint = target.transports['ssh']
        # Stable across grant and inventory restarts, separate from Nova UUIDs.
        identity = 'latch:windows:' + endpoint['host'] + ':' + str(endpoint['port'])
        return SimpleNamespace(management_identity=identity, username='latch', **endpoint)

"""Windows helper operations over the certificate-backed SSH management path."""
from types import SimpleNamespace

from latch_api.management_ssh import GatewayAccountManager


class WindowsAccountManager(GatewayAccountManager):
    platform = 'Windows'

    def _operate(self, operation, target, lease):
        if lease.get('transport') == 'ssh':
            lease = {key: value for key, value in lease.items() if key != 'transport'}
            operation += '_ssh'
        return super()._operate(operation, target, lease)

    def _management_target(self, target):
        endpoint = target.transports['ssh']
        # Stable across grant and inventory restarts, separate from Nova UUIDs.
        identity = 'latch:windows:' + endpoint['host'] + ':' + str(endpoint['port'])
        return SimpleNamespace(management_identity=identity, username='latch', **endpoint)

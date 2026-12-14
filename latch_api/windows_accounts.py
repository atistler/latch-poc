"""Windows helper operations over the certificate-backed SSH management path."""
from types import SimpleNamespace

from latch_api.access import AccessError
from latch_api.management_ssh import GatewayAccountManager


class WindowsRdpUnavailable(AccessError):
    """A known target readiness failure, safe to show to the actor."""


class WindowsAccountManager(GatewayAccountManager):
    platform = 'Windows'
    # Windows profile logoff and ownership checks can outlast the SSH deadline,
    # particularly on emulated lab guests. Keep this below the API client limit.
    operation_timeout = 90

    def check_rdp(self, target):
        path = target.network_path('rdp')
        # Direct endpoints may themselves forward to a different listener port.
        # Managed DNAT has an explicit internal port that the listener must use.
        port = path.internal_port if path.strategy == 'neutron_dnat' else 0
        self._operate('check_rdp', target, {'name': target.transports['rdp']['host'], 'port': port})

    def _helper_rejection(self, operation, response):
        if operation == 'check_rdp' and isinstance(response, dict) and set(response) == {'ok', 'error'} and response['ok'] is False:
            messages = {
                'rdp_disabled': 'RDP is not enabled on the target server',
                'rdp_misconfigured': 'RDP is not configured correctly on the target server',
            }
            if isinstance(response['error'], str) and response['error'] in messages:
                return WindowsRdpUnavailable(messages[response['error']], 409)
        return None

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

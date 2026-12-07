"""Trusted target reachability: preconfigured paths or owned Neutron DNAT."""
from dataclasses import dataclass
import ipaddress
import re
from uuid import UUID

from latch_api.access import AccessError


def _uuid(value):
    try:
        UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise ValueError('Network resource identities must be UUIDs') from None



@dataclass(frozen=True)
class NetworkPath:
    strategy: str
    host: str
    port: int
    internal_port: int = 22
    server_id: str | None = None
    project_id: str | None = None
    port_id: str | None = None
    floating_ip_id: str | None = None
    internal_ip: str | None = None
    security_group_id: str | None = None

    def __post_init__(self):
        if self.strategy not in ('direct', 'neutron_dnat'):
            raise ValueError('Unknown target network strategy')
        if (not isinstance(self.host, str) or not self.host or len(self.host) > 253
                or not re.fullmatch(r'[A-Za-z0-9_.:-]+', self.host)):
            raise ValueError('Invalid target network host')
        for port in (self.port, self.internal_port):
            if type(port) is not int or not 1 <= port <= 65535:
                raise ValueError('Invalid target network port')
        if self.server_id is not None:
            _uuid(self.server_id)
        coordinates = (self.project_id, self.port_id, self.floating_ip_id,
                       self.internal_ip, self.security_group_id)
        if self.strategy == 'direct':
            if any(value is not None for value in coordinates):
                raise ValueError('Direct networking does not accept Nova/Neutron coordinates')
        else:
            if self.server_id is None or any(value is None for value in coordinates):
                raise ValueError('Neutron DNAT requires complete Nova/Neutron coordinates')
            for value in (self.project_id, self.port_id, self.floating_ip_id, self.security_group_id):
                _uuid(value)
            ipaddress.IPv4Address(self.host)
            ipaddress.IPv4Address(self.internal_ip)


def _require(path, strategy):
    if not isinstance(path, NetworkPath) or path.strategy != strategy:
        raise ValueError('Network strategy requires its validated NetworkPath')


class DirectNetwork:
    """Use operator-preconfigured reachability; never mutate a firewall or route."""
    name = 'direct'

    def ensure(self, path):
        _require(path, self.name)

    def remove(self, path):
        _require(path, self.name)


class NeutronDnat:
    """Delegate only validated Neutron paths to the existing ownership adapter."""
    name = 'neutron_dnat'

    def __init__(self, backend):
        self.backend = backend

    def ensure(self, path):
        _require(path, self.name)
        if self.backend is None:
            raise AccessError('Neutron DNAT networking is unavailable', 409)
        self.backend.ensure(path)

    def remove(self, path):
        _require(path, self.name)
        if self.backend is None:
            raise AccessError('Neutron DNAT networking is unavailable', 409)
        self.backend.remove(path)


class NetworkAccess:
    """Select solely from the validated strategy stored in trusted target intent."""
    def __init__(self, neutron_backend=None):
        self.direct = DirectNetwork()
        self.neutron = NeutronDnat(neutron_backend)

    def _strategy(self, path):
        if not isinstance(path, NetworkPath):
            raise ValueError('A validated NetworkPath is required')
        return self.direct if path.strategy == 'direct' else self.neutron

    def ensure(self, path):
        self._strategy(path).ensure(path)

    def remove(self, path):
        self._strategy(path).remove(path)

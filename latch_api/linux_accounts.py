"""Compatibility import for the Linux local-account SSH adapter."""
from latch_api.management_ssh import GatewayAccountManager as SharedGatewayAccountManager


class GatewayAccountManager(SharedGatewayAccountManager):
    platform = 'Linux'

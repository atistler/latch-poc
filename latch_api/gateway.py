"""Shared gateway control operations; target authentication is composed separately."""
import urllib.error

class GatewayControl:
    def __init__(self, api):
        self.api = api

    def _delete_or_close(self, method, path):
        try:
            self.api.request(method, path)
        except (urllib.error.HTTPError, RuntimeError) as error:
            if getattr(error, 'code', None) != 404 and not str(error).endswith('HTTP 404'):
                raise

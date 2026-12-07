"""Validate opaque internal Identity tokens without retaining their contents."""
from datetime import datetime, timezone
from dataclasses import dataclass
import json
import urllib.error
import urllib.parse
import urllib.request

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

IDENTITY_ENDPOINT = 'https://identity-internal.api.rackspacecloud.com/v2.0'
MAX_RESPONSE_BYTES = 65536


@dataclass(frozen=True)
class Actor:
    actor_id: str
    name: str


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the actor's token to another endpoint.
        return None


class RackspaceIdentity:
    def __init__(self, *, opener=None, clock=None):
        self.opener = opener or urllib.request.build_opener(NoRedirect()).open
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def __call__(self, token):
        if (not isinstance(token, str) or not 1 <= len(token) <= 8192
                or any(ord(char) < 33 or ord(char) > 126 for char in token)):
            raise HTTPException(401, 'A valid X-Auth-Token is required')
        request = urllib.request.Request(
            IDENTITY_ENDPOINT + '/tokens/' + urllib.parse.quote(token, safe=''),
            headers={'X-Auth-Token': token, 'Accept': 'application/json'})
        try:
            with self.opener(request, timeout=5) as response:
                if response.status != 200:
                    raise ValueError('Unexpected identity status')
                body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError('Oversized identity response')
            access = json.loads(body)['access']
            identity_token, user = access['token'], access['user']
            if identity_token['id'] != token:
                raise ValueError('Mismatched identity response')
            expires = datetime.fromisoformat(identity_token['expires'].replace('Z', '+00:00'))
            if expires.tzinfo is None:
                raise ValueError('Expiry must be timezone aware')
            actor_id, roles, name = user['id'], user['roles'], user['name']
            if (not isinstance(actor_id, str) or not 1 <= len(actor_id) <= 255
                    or any(ord(c) < 33 or ord(c) > 126 for c in actor_id)
                    or actor_id == 'lab-operator' or actor_id.startswith('role:')
                    or not isinstance(name, str) or not 1 <= len(name) <= 255
                    or any(ord(c) < 32 or ord(c) == 127 for c in name)
                    or not isinstance(roles, list)
                    or any(not isinstance(role, dict) or not isinstance(role.get('name'), str)
                           for role in roles)):
                raise ValueError('Malformed identity user')
        except urllib.error.HTTPError as error:
            status = error.code
            error.close()
            if status in (401, 403, 404):
                raise HTTPException(401, 'Invalid or expired X-Auth-Token') from None
            raise HTTPException(503, 'Identity validation unavailable') from None
        except Exception:
            # Exceptions may embed the credential-bearing URL or response body.
            raise HTTPException(503, 'Identity validation unavailable') from None
        if expires <= self.clock():
            raise HTTPException(401, 'Invalid or expired X-Auth-Token')
        if not any(role['name'] == 'Racker' for role in roles):
            raise HTTPException(403, 'The Racker role is required')
        return Actor(actor_id, name)


def authentication(app, authenticator=None):
    validate = authenticator if authenticator is not None else RackspaceIdentity()
    header = APIKeyHeader(name='X-Auth-Token', auto_error=False,
                          scheme_name='RackspaceIdentity',
                          description='Internal Identity token obtained with tok; requires the Racker role.')

    @app.middleware('http')
    async def protect_responses(request, call_next):
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        return response

    def authenticate(token=Security(header)):
        if token is None:
            raise HTTPException(401, 'X-Auth-Token is required')
        return validate(token)

    return authenticate

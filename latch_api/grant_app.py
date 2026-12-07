"""The shared grant HTTP contract used by inventory-scoped target adapters."""
import asyncio
from contextlib import asynccontextmanager
import logging
from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from latch_api.access import TARGET_ID_PATTERN, AccessError
from latch_api.documentation import (LivenessResponse, RequestErrorResponse,
                                     error_responses, install_documentation)
from latch_api.identity import Actor, authentication
from latch_api.target_access import TargetAccess

logger = logging.getLogger('uvicorn.error')


class GrantRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    target_id: str = Field(pattern=TARGET_ID_PATTERN,
                           description='A target ID in the service inventory.')
    transport: Literal['ssh', 'rdp']
    public_key: str | None = Field(default=None, min_length=20, max_length=16384,
                            description='Client OpenSSH public key used to authenticate to the gateway.')
    ttl_seconds: int = Field(default=300, ge=1, le=300)
    access_role: Literal['standard', 'readonly', 'operator', 'admin'] | None = Field(
        default=None, description='Linux: standard/admin. Network device: readonly/operator/admin. Windows: omitted.')


class GrantResponse(BaseModel):
    grant_id: str
    target_id: str
    target_type: Literal['linux', 'windows', 'network_device']
    transport: Literal['ssh', 'rdp']
    state: Literal['creating', 'active', 'revoking', 'cleanup_pending', 'revoked']
    expires_at: str = Field(description='UTC expiry timestamp in RFC 3339 format.')
    gateway_ssh_username: str | None = Field(default=None, description='Warpgate SSH user:target selector.')
    gateway_username: str | None = Field(default=None, description='Warpgate native RDP user:target selector.')
    access_role: Literal['standard', 'readonly', 'operator', 'admin'] | None = None
    gateway_host: str | None = None
    gateway_port: int | None = None
    gateway_host_public_key: str | None = Field(default=None, description='Trusted gateway SSH host key.')


class GrantCredentials(BaseModel):
    gateway_username: str
    password: str
    grant_id: str | None = None
    transport: Literal['rdp'] | None = None
    expires_at: str | None = None


def create_grant_app(access, target_type, *, authenticator=None, sweep_interval=2):
    if target_type not in ('linux', 'os', 'network_device'):
        raise ValueError('Unsupported target type')

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(access.sweep)

        async def expire():
            while True:
                await asyncio.sleep(sweep_interval)
                try:
                    await asyncio.to_thread(access.sweep)
                except Exception:
                    logger.error('Target grant reconciliation failed; retry scheduled')

        task = asyncio.create_task(expire())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    app = FastAPI(title='Latch target access API', version='1.0.0', docs_url=None,
                  redoc_url='/docs', lifespan=lifespan,
                  description=('Short-lived SSH or native RDP grants for targets in this service inventory. Sessions are recorded. '
                               'The inventory selects the target type. Internal Identity tokens require '
                               'the Racker role; Warpgate injects target credentials; native RDP gateway credentials have an owner-only endpoint.'))
    install_documentation(app)
    authenticate = authentication(app, authenticator)

    def invoke(operation, *args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except AccessError as error:
            raise HTTPException(error.status_code, str(error)) from None

    errors = error_responses(**{
        '401': 'Missing, invalid or expired X-Auth-Token.',
        '403': 'Racker role required, or actor not authorized for this target or access role.',
        '404': 'Grant not found or belongs to another actor.',
        '409': 'Idempotency key conflicts with an earlier request, or shared server network coordinates conflict.',
        '503': 'Identity unavailable, or provisioning failed with cleanup scheduled.'})

    @app.get('/health/live', response_model=LivenessResponse, tags=['Health'], operation_id='grantLiveness')
    def live():
        return {'status': 'alive'}

    @app.post('/v1/grants', status_code=201, response_model=GrantResponse,
              response_model_exclude_none=True, tags=['Grants'], operation_id='issueGrant',
              responses={**errors, 422: {'model': RequestErrorResponse,
                         'description': 'Invalid target request, transport, access role, TTL or SSH public key.'}})
    def issue(request: GrantRequest, actor_id=Depends(authenticate),
              idempotency_key: str | None = Header(default=None, max_length=128,
                  description=('Retry key scoped to the authenticated actor. Supported for Linux and Windows targets; '
                               'network device targets reject this header.'))):
        if request.transport == 'ssh' and request.public_key is None:
            raise HTTPException(422, 'SSH requires a client public key')
        if request.transport == 'rdp' and (request.public_key is not None or request.access_role is not None):
            raise HTTPException(422, 'RDP does not accept an SSH key or Linux access role')
        if isinstance(access, TargetAccess) or target_type in ('linux', 'os'):
            return invoke(access.issue, actor_id, request.target_id, request.public_key,
                          request.ttl_seconds, idempotency_key,
                          access_role=request.access_role, transport=request.transport)
        if request.transport != 'ssh' or request.access_role not in ('readonly', 'operator', 'admin'):
            raise HTTPException(422, 'Network device targets require an access role')
        if idempotency_key is not None:
            raise HTTPException(422, 'Network device targets do not support idempotency keys')
        return invoke(access.issue, actor_id.actor_id if isinstance(actor_id, Actor) else actor_id,
                      request.target_id, request.access_role,
                      request.public_key, request.ttl_seconds)

    @app.get('/v1/grants/{grant_id}', response_model=GrantResponse, response_model_exclude_none=True,
             responses=errors, tags=['Grants'], operation_id='getGrant')
    def get(grant_id: UUID, actor_id=Depends(authenticate)):
        return invoke(access.get, actor_id.actor_id if isinstance(actor_id, Actor) else actor_id, str(grant_id))

    @app.delete('/v1/grants/{grant_id}', response_model=GrantResponse, response_model_exclude_none=True,
                responses=errors, tags=['Grants'], operation_id='revokeGrant',
                description='Idempotent. cleanup_pending means dependency failure delayed complete revocation.')
    def revoke(grant_id: UUID, actor_id=Depends(authenticate)):
        return invoke(access.revoke, actor_id.actor_id if isinstance(actor_id, Actor) else actor_id, str(grant_id))

    if target_type in ('linux', 'os'):
        @app.get('/v1/grants/{grant_id}/credentials', response_model=GrantCredentials,
                 response_model_exclude_none=True, responses=errors, tags=['Grants'],
                 operation_id='getGrantCredentials',
                 description='Owner-only native RDP gateway credentials. Keep in a protected client file; never log.')
        def credentials(grant_id: UUID, actor_id=Depends(authenticate)):
            return invoke(access.credentials, actor_id.actor_id if isinstance(actor_id, Actor) else actor_id, str(grant_id))

    return app

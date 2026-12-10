"""Latch API: Nova vendor data is the application's first capability."""
import json
import logging
import os
import time
from typing import Any
from uuid import UUID

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from latch_api.openbao import CAUnavailable, OpenBaoClient
from latch_api.profiles import render
from latch_common.windows import render_windows, validate_windows_profiles
from latch_api.documentation import (LivenessResponse, ReadinessResponse,
                                     error_responses, install_documentation)

logger = logging.getLogger('uvicorn.error')


class NovaContext(BaseModel):
    model_config = ConfigDict(extra='ignore')
    instance_id: UUID = Field(alias='instance-id')
    project_id: UUID = Field(alias='project-id')
    image_id: str | None = Field(default=None, alias='image-id')
    hostname: str | None = Field(default=None, max_length=255)
    metadata: dict[str, Any] = Field(default_factory=dict)
    user_data: str | None = Field(default=None, alias='user-data')


def create_app(bao=None, profile_revision=None, windows_profiles=None):
    app = FastAPI(title='Latch vendor-data API', version='1.0.0', docs_url=None,
                  redoc_url='/docs', description=(
                      'Nova dynamic vendor-data delivery. Returns public SSH CA trust '
                      'configuration; this service has no signing credentials. '
                      'Restrict its listener to the service-management network.'))
    install_documentation(app)
    client = bao or OpenBaoClient(os.environ.get('OPENBAO_ADDR', 'http://openbao:8200'))
    revision = profile_revision or os.environ.get('LATCH_PROFILE_REVISION', 'openbao-v1')
    # Reject invalid operator configuration during application startup.
    render('', '', revision)
    if windows_profiles is None:
        profile_path = os.environ.get('LATCH_WINDOWS_PROFILES_FILE')
        if profile_path:
            from pathlib import Path
            try:
                windows_profiles = json.loads(Path(profile_path).read_text())
            except (OSError, ValueError):
                raise ValueError('Cannot load operator Windows image profiles') from None
    windows_profiles = validate_windows_profiles({} if windows_profiles is None else windows_profiles)

    @app.get('/health/live', operation_id='vendorLiveness', tags=['Vendor-data health'],
             responses={200: {'model': LivenessResponse}})
    async def live():
        return {'status': 'alive'}

    @app.get('/health/ready', operation_id='vendorReadiness', tags=['Vendor-data health'],
             responses={200: {'model': ReadinessResponse},
                        **error_responses(**{'503': 'The SSH CA is unavailable or invalid.'})})
    async def ready():
        try:
            _, fingerprint = await client.public_ca()
        except CAUnavailable:
            raise HTTPException(status_code=503, detail='SSH CA unavailable') from None
        return {'status': 'ready', 'profile_revision': revision, 'ssh_ca_fingerprint': fingerprint}

    @app.post('/v1/vendor-data', response_model=str, operation_id='getVendorData',
              tags=['Vendor data'], summary='Render Nova platform vendor data',
              description=('Nova supplies instance context. The response is a JSON string '
                           'containing Linux cloud-config or marked Windows PowerShell, not a JSON object. '
                           'An operator image-ID map selects Windows policy. Stock Cloudbase-Init does '
                           'not execute this vendor-data envelope; deliver the shared Windows renderer '
                           'output as config-drive user data instead. No custom image plugin or '
                           'guest HTTP metadata access is required. Tenant metadata cannot '
                           'override platform policy. Windows actor credentials are created on demand; '
                           'RDP must already be enabled and configured on the target. Bootstrap validates '
                           'local RDP readiness without changing its listener, certificate or firewall. '
                           'API and config-drive payloads contain public configuration only.'),
              responses=error_responses(**{'503': 'The SSH CA is unavailable or invalid.'}))
    async def vendor_data(context: NovaContext):
        started = time.monotonic()
        fields = {'instance_id': str(context.instance_id), 'profile_revision': revision}
        try:
            image_id = str(UUID(context.image_id)) if context.image_id else None
        except ValueError:
            image_id = None
        if image_id in windows_profiles:
            fields.update(outcome='served', target_type='windows',
                          latency_ms=round((time.monotonic() - started) * 1000))
            logger.info(json.dumps(fields))
            return render_windows(windows_profiles[image_id], revision)
        try:
            ca, fingerprint = await client.public_ca()
        except CAUnavailable:
            fields.update(outcome='ca_unavailable', latency_ms=round((time.monotonic() - started) * 1000))
            logger.warning(json.dumps(fields))
            raise HTTPException(status_code=503, detail='SSH CA unavailable') from None
        fields.update(outcome='served', ssh_ca_fingerprint=fingerprint,
                      latency_ms=round((time.monotonic() - started) * 1000))
        logger.info(json.dumps(fields))
        # Nova adds the cloud-init target name. Return a JSON string, not an object.
        return render(ca, fingerprint, revision)

    return app


app = create_app()

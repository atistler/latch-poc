"""Platform-neutral grant errors, validation and durable snapshot compatibility."""
from datetime import datetime, timezone
import re

from cryptography.hazmat.primitives import serialization


class AccessError(Exception):
    def __init__(self, message, status_code=503):
        super().__init__(message)
        self.status_code = status_code


TARGET_ID_PATTERN = r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$'


def validate_target_id(value):
    if not isinstance(value, str) or not re.fullmatch(TARGET_ID_PATTERN, value):
        raise ValueError('Invalid target ID')
    return value


def canonical_target_snapshot(snapshot, target_type):
    """Upgrade durable login/metadata names without changing historical intent."""
    for old, new in (('login', 'username'), ('roles', 'access_roles'),
                     ('account_type', 'target_type'), ('connection_protocol', 'transport')):
        if old in snapshot:
            value = snapshot.pop(old)
            if old == 'account_type' and value == 'linux_local':
                value = 'linux'
            if new in snapshot and snapshot[new] != value:
                raise ValueError('Conflicting target snapshot metadata')
            snapshot[new] = value
    snapshot.setdefault('target_type', target_type)
    snapshot.setdefault('transport', 'ssh')
    if snapshot['target_type'] != target_type or snapshot['transport'] != 'ssh':
        raise ValueError('Unsupported target snapshot metadata')
    return snapshot


def validate_public_key(value):
    if not isinstance(value, str) or len(value) > 16384 or '\n' in value or '\r' in value:
        raise AccessError('A single OpenSSH public key is required', 422)
    try:
        serialization.load_ssh_public_key(value.encode())
    except Exception:
        # cryptography also raises UnsupportedAlgorithm for unsupported key types.
        raise AccessError('Invalid OpenSSH public key', 422) from None
    return value.strip()


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace('+00:00', 'Z')

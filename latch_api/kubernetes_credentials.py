"""Cluster credential boundary; Cloud Environments implementation is deferred."""
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
import stat
import time
from typing import Protocol

from latch_api.access import AccessError


def protected_json(path):
    """Read a bounded owner-only regular file without following a final symlink."""
    descriptor = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        metadata = os.fstat(descriptor)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid()
                or metadata.st_mode & 0o077 or metadata.st_size > 262144):
            raise ValueError()
        with os.fdopen(descriptor, encoding='utf-8') as stream:
            descriptor = None
            return json.loads(stream.read(262145))
    except (OSError, ValueError, UnicodeError, TypeError):
        raise AccessError('A valid owner-only Kubernetes credential file is required') from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


@dataclass(frozen=True)
class ClusterCredential:
    token: str = field(repr=False)
    expires_at: float


class CredentialProvider(Protocol):
    def credential(self, cluster_id: str, purpose: str) -> ClusterCredential: ...


class TestFileCredentialProvider:
    """Explicit lab fixture, reread on every call so atomic replacement rotates tokens.

    This does not mint tokens. The fixture owner must obtain real TokenRequest
    tokens and record their actual expiration timestamps. No cluster callback or
    OpenBao publisher is involved.
    """
    def __init__(self, path, *, enabled=False, clock=time.time):
        if enabled is not True:
            raise ValueError('The Kubernetes test credential provider must be explicitly enabled')
        self.path, self.clock = path, clock

    def credential(self, cluster_id, purpose):
        try:
            if purpose not in ('proxy', 'controller'):
                raise ValueError()
            value = protected_json(self.path)['clusters'][cluster_id][purpose]
            token = value['token']
            if (not isinstance(token, str) or not 1 <= len(token) <= 16384
                    or any(ord(c) < 33 or ord(c) > 126 for c in token)):
                raise ValueError()
            expiry = datetime.fromisoformat(value['expires_at'].replace('Z', '+00:00'))
            if expiry.tzinfo is None or expiry.timestamp() <= self.clock():
                raise ValueError()
            return ClusterCredential(token, expiry.timestamp())
        except (KeyError, TypeError, ValueError, AccessError, AttributeError):
            raise AccessError('Kubernetes cluster credential unavailable or expired') from None

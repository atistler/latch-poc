#!/usr/bin/env python3
"""Render Windows first-boot user data for Nova/Ironic config-drive delivery.

Uses the same trusted profiles and bootstrap as the vendor-data API. Stock
Cloudbase-Init consumes this self-contained script as user_data; it does not
need a custom plugin or a metadata network connection.
"""
import argparse
import base64
import json
import ipaddress
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
import sys
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from latch_common.windows import render_windows, validate_windows_profiles


def _protected_bytes(path, limit):
    # Private material must already be private; do not legitimize an exposed file.
    descriptor=os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    try:
        info=os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or
                (hasattr(os,'geteuid') and info.st_uid != os.geteuid()) or not 0 < info.st_size <= limit):
            raise ValueError('RDP certificate inputs must be protected owner-only regular files')
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            value=stream.read(limit+1)
        if len(value)>limit:
            raise ValueError('RDP certificate input is too large')
        return value
    finally:
        os.close(descriptor)


def load_rdp_certificate(pfx_path, password_path, ca_path, profile):
    """Validate an operator TLS bundle before including it in private user-data."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import ExtendedKeyUsageOID
    pfx=_protected_bytes(pfx_path,65536)
    password=_protected_bytes(password_path,4096).rstrip(b'\r\n')
    if not password or any(value < 32 or value==127 for value in password):
        raise ValueError('RDP certificate passphrase must be nonempty UTF-8 without controls')
    try:
        password.decode('utf-8')
        key,leaf,extra=pkcs12.load_key_and_certificates(pfx,password)
        cas=x509.load_pem_x509_certificates(ca_path.read_bytes())
        if (not isinstance(key,rsa.RSAPrivateKey) or leaf is None or not cas or
                key.public_key().public_numbers()!=leaf.public_key().public_numbers()):
            raise ValueError()
        now=datetime.now(timezone.utc)
        san=leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        identity=profile['rdp_dns_name']  # Historical key also accepts an endpoint IP address.
        try:
            matches=ipaddress.ip_address(identity) in san.get_values_for_type(x509.IPAddress)
        except ValueError:
            matches=identity.lower() in [name.lower() for name in san.get_values_for_type(x509.DNSName)]
        if (not matches or
                ExtendedKeyUsageOID.SERVER_AUTH not in leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value or
                leaf.fingerprint(hashes.SHA1()).hex().upper()!=profile['rdp_certificate_thumbprint'].upper()):
            raise ValueError()
        remaining=list(extra or [])+cas
        current=leaf
        for depth in range(10):
            if not current.not_valid_before_utc<=now<current.not_valid_after_utc:
                raise ValueError()
            if depth and current in cas and current.subject==current.issuer:
                current.verify_directly_issued_by(current)
                break
            issuer=next(cert for cert in remaining if cert.subject==current.issuer and cert!=current)
            if not issuer.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                raise ValueError()
            try:
                usage=issuer.extensions.get_extension_for_class(x509.KeyUsage).value
                if not usage.key_cert_sign: raise ValueError()
            except x509.ExtensionNotFound:
                pass
            current.verify_directly_issued_by(issuer)
            remaining.remove(issuer)
            current=issuer
        else:
            raise ValueError()
    except Exception:
        raise ValueError('RDP certificate must have a matching private key, current trusted chain, Server Authentication EKU, endpoint DNS/IP SAN and configured thumbprint') from None
    return {'pfx':base64.b64encode(pfx).decode('ascii'),
            'password':base64.b64encode(password).decode('ascii'),
            'ca_certificates':[base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode('ascii') for cert in cas]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profiles', required=True, type=Path, help='Trusted operator Windows profile map')
    parser.add_argument('--image-id', required=True, help='Nova image UUID used for the launch')
    parser.add_argument('--revision', default='openbao-v1', help='Platform profile revision')
    parser.add_argument('--output', required=True, type=Path, help='New output file; existing files are preserved')
    parser.add_argument('--rdp-pfx-file', type=Path, help='Owner-only per-target TLS certificate/private key bundle')
    parser.add_argument('--rdp-pfx-password-file', type=Path, help='Owner-only PFX passphrase file; never an account password')
    parser.add_argument('--rdp-ca-file', type=Path, help='Public PEM root CA certificates for target trust')
    args = parser.parse_args(argv)
    try:
        profiles = validate_windows_profiles(json.loads(args.profiles.read_text(encoding='utf-8')))
        image_id = str(UUID(args.image_id))
        if image_id not in profiles:
            raise ValueError('The image UUID has no operator Windows profile')
        delivery_args=(args.rdp_pfx_file,args.rdp_pfx_password_file,args.rdp_ca_file)
        if any(delivery_args) and not all(delivery_args):
            raise ValueError('RDP certificate delivery requires all three --rdp-pfx-file, --rdp-pfx-password-file and --rdp-ca-file options')
        bundle=load_rdp_certificate(*delivery_args, profiles[image_id]) if all(delivery_args) else None
        payload = render_windows(profiles[image_id], args.revision, **({'rdp_certificate':bundle} if bundle else {})).encode('utf-8')
        # Nova's create schema bounds the base64-encoded user_data string.
        if len(base64.b64encode(payload)) > 65535:
            raise ValueError('Windows bootstrap exceeds the Nova user_data limit')
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(payload)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f'Rendered Windows user data: {args.output}')
    if bundle:
        print('This owner-only output and its config drive contain TLS private material; protect and remove them after provisioning.')


if __name__ == '__main__':
    main()

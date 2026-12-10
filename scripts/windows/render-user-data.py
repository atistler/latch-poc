#!/usr/bin/env python3
"""Render Windows first-boot user data for Nova/Ironic config-drive delivery.

Uses the same trusted profiles and bootstrap as the vendor-data API. Stock
Cloudbase-Init consumes this self-contained script as user_data; it does not
need a custom plugin or a metadata network connection.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import sys
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from latch_common.windows import render_windows, validate_windows_profiles


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profiles', required=True, type=Path, help='Trusted operator Windows profile map')
    parser.add_argument('--image-id', required=True, help='Nova image UUID used for the launch')
    parser.add_argument('--revision', default='openbao-v1', help='Platform profile revision')
    parser.add_argument('--output', required=True, type=Path, help='New output file; existing files are preserved')
    args = parser.parse_args(argv)
    try:
        profiles = validate_windows_profiles(json.loads(args.profiles.read_text(encoding='utf-8')))
        image_id = str(UUID(args.image_id))
        if image_id not in profiles:
            raise ValueError('The image UUID has no operator Windows profile')
        payload = render_windows(profiles[image_id], args.revision).encode('utf-8')
        # Nova's create schema bounds the base64-encoded user_data string.
        if len(base64.b64encode(payload)) > 65535:
            raise ValueError('Windows bootstrap exceeds the Nova user_data limit')
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(payload)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f'Rendered Windows user data: {args.output}')


if __name__ == '__main__':
    main()

"""Installed entry point for requesting access through a Latch checkout.

Install with ``pip install .``. Configuration and persistent state stay
associated with the checkout, independently of the caller's working directory.
"""
from pathlib import Path
from importlib.metadata import distribution
import json
import os
import sys
from urllib.parse import unquote, urlparse


def checkout():
    """Resolve an explicit checkout or the local source recorded by pip."""
    if os.environ.get('LATCH_ROOT'):
        return Path(os.environ['LATCH_ROOT']).expanduser().resolve()
    root = Path(__file__).resolve().parent
    if (root / 'scripts/cli.py').is_file():
        return root
    source = distribution('latch-poc').read_text('direct_url.json')
    if source:
        url = urlparse(json.loads(source)['url'])
        if url.scheme == 'file':
            return Path(unquote(url.path)).resolve()
    return root


def main():
    root = checkout()
    if not (root / 'scripts/cli.py').is_file():
        raise SystemExit('Set LATCH_ROOT to your Latch checkout, or install from it with: python -m pip install .')
    sys.path.insert(0, str(root / 'scripts'))
    from cli import cli
    cli()

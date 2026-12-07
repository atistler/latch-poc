"""Installed entry point for managing the local Latch lab."""
import sys

from latch_cli import checkout


def main():
    root = checkout()
    if not (root / 'scripts/lab_cli.py').is_file():
        raise SystemExit('Set LATCH_ROOT to your Latch checkout, or install from it with: python -m pip install .')
    sys.path.insert(0, str(root / 'scripts'))
    from lab_cli import cli
    cli()

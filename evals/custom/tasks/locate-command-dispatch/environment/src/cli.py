"""Parse command-line arguments and invoke the router."""

import argparse

from src.router import execute


def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("scan", "status", "sync"))
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    return execute(args.command, dry_run=args.dry_run)

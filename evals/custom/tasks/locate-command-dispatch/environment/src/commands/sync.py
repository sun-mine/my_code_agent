"""Synchronization action."""


def run(dry_run=False):
    return {"action": "sync", "dry_run": dry_run}

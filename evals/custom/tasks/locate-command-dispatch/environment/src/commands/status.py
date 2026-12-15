"""Status action."""


def run(dry_run=False):
    return {"action": "status", "dry_run": dry_run}

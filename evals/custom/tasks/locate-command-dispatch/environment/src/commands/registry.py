"""Construct the command handler table."""

from src.commands import scan, status, sync


def build_command_table():
    return {
        "scan": scan.run,
        "status": status.run,
        "sync": status.run,
    }

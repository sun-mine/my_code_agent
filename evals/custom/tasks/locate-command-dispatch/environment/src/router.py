"""Select a command handler and call it."""

from src.commands.registry import build_command_table


def select_handler(command):
    return build_command_table()[command]


def execute(command, **options):
    handler = select_handler(command)
    return handler(**options)

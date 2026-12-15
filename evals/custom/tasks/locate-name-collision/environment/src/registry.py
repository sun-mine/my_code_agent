"""Build and invoke the command plugin registry."""

from src.plugins.audit_export import AuditExportCommand
from src.plugins.cloud_export import CloudExportCommand
from src.plugins.local_export import LocalExportCommand


PLUGIN_CLASSES = (LocalExportCommand, AuditExportCommand, CloudExportCommand)


def build_registry():
    registry = {}
    for plugin_class in PLUGIN_CLASSES:
        registry[plugin_class.command_name] = plugin_class
    return registry


def run_command(name, payload):
    plugin_class = build_registry()[name]
    return plugin_class().run(payload)

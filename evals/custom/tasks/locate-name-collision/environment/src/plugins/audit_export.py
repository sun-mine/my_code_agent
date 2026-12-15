"""Audit plugin with a distinct command name."""


class AuditExportCommand:
    command_name = "audit-export"

    def run(self, payload):
        return {"audited": len(payload["records"])}

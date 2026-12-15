"""Local file exporter."""


class LocalExportCommand:
    command_name = "export"

    def run(self, payload):
        return {"path": payload["output_path"], "records": len(payload["records"])}

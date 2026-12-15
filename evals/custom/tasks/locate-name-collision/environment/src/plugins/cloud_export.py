"""Cloud exporter added for a separate deployment mode."""


class CloudExportCommand:
    command_name = "export"

    def run(self, payload):
        bucket = payload["bucket"]
        return {"bucket": bucket, "records": len(payload["records"])}

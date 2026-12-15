#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/answer.json" <<'JSON'
{"file":"src/plugins/cloud_export.py","symbol":"CloudExportCommand"}
JSON

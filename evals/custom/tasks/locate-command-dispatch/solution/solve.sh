#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/answer.json" <<'JSON'
{"file":"src/commands/registry.py","symbol":"build_command_table"}
JSON

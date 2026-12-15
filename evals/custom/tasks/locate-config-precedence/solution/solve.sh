#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/answer.json" <<'JSON'
{"file":"src/config_loader.py","symbol":"load_settings"}
JSON

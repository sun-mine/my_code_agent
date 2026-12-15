#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/answer.json" <<'JSON'
{"file":"src/normalizers.py","symbol":"normalize_customer"}
JSON

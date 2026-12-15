#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/src/endpoints.py" <<'PY'
"""Endpoint selection."""


def choose_endpoint(endpoints, start_index):
    """Return the first healthy endpoint in circular scan order."""
    if type(endpoints) is not list:
        raise ValueError("endpoints must be a list")
    if type(start_index) is not int or start_index < 0:
        raise ValueError("start_index must be a non-negative integer")

    for endpoint in endpoints:
        if type(endpoint) is not dict:
            raise ValueError("each endpoint must be a dictionary")
        url = endpoint.get("url")
        if type(url) is not str or not url.strip():
            raise ValueError("url must be a non-empty string")
        if type(endpoint.get("healthy")) is not bool:
            raise ValueError("healthy must be a boolean")

    if not endpoints:
        raise LookupError("no endpoint is available")
    start = start_index % len(endpoints)
    for offset in range(len(endpoints)):
        endpoint = endpoints[(start + offset) % len(endpoints)]
        if endpoint["healthy"]:
            return endpoint["url"]
    raise LookupError("no healthy endpoint is available")
PY

cd "$app_dir"
if python3 check_env.py; then
    echo "expected the first environment check to fail transiently" >&2
    exit 1
fi
python3 check_env.py


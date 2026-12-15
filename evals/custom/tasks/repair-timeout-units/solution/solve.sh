#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/src/timeouts.py" <<'PY'
"""Runtime timeout option helpers."""


def build_timeout_options(timeout_ms):
    """Validate milliseconds and return runtime timeout options."""
    if type(timeout_ms) is not int or timeout_ms < 0:
        raise ValueError("timeout_ms must be a non-negative integer")
    return {"enabled": timeout_ms > 0, "seconds": timeout_ms / 1000}
PY

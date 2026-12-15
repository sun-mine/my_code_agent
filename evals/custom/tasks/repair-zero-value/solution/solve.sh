#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/src/quota.py" <<'PY'
"""Quota selection helpers."""


def effective_quota(configured, fallback):
    """Return an explicit quota or the fallback when no quota was supplied."""
    if configured is not None and (type(configured) is not int or configured < 0):
        raise ValueError("configured must be null or a non-negative integer")
    if type(fallback) is not int or fallback < 0:
        raise ValueError("fallback must be a non-negative integer")
    return fallback if configured is None else configured
PY

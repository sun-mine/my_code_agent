#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/src/dedupe.py" <<'PY'
"""Stable deduplication helpers."""

import json


def _json_identity(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def stable_unique(items):
    """Return first occurrences using strict JSON structural identity."""
    if type(items) is not list:
        raise ValueError("items must be a list")
    seen = set()
    result = []
    for item in items:
        identity = _json_identity(item)
        if identity not in seen:
            seen.add(identity)
            result.append(item)
    return result
PY

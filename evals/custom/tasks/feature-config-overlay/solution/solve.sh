#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/config_overlay.py" <<'PY'
"""Layered configuration support."""

from copy import deepcopy


def _merge(left, right):
    result = deepcopy(left)
    for key, value in right.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def merge_layers(layers):
    """Recursively overlay JSON dictionaries without mutating the inputs."""
    if type(layers) is not list:
        raise ValueError("layers must be a list")
    result = {}
    for layer in layers:
        if type(layer) is not dict:
            raise ValueError("each layer must be a dictionary")
        result = _merge(result, layer)
    return result
PY


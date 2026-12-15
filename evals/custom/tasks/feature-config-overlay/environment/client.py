#!/usr/bin/env python3
"""Fixed JSON adapter for configuration overlays."""

import json
import sys

from config_overlay import merge_layers


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def mutate_nested_containers(value, is_root=True):
    """Mutate every returned nested container to expose input aliasing."""
    if isinstance(value, dict):
        for child in list(value.values()):
            if isinstance(child, (dict, list)):
                mutate_nested_containers(child, False)
        if not is_root:
            value["__isolation_probe__"] = True
    elif isinstance(value, list):
        for child in list(value):
            if isinstance(child, (dict, list)):
                mutate_nested_containers(child, False)
        if not is_root:
            value.append("__isolation_probe__")


def main():
    request = json.load(sys.stdin)
    layers = request["layers"]
    before = canonical(layers)
    try:
        result = merge_layers(layers)
    except Exception as exc:
        response = {
            "error": {"type": type(exc).__name__},
            "input_unchanged": canonical(layers) == before,
            "ok": False,
        }
    else:
        response_result = json.loads(canonical(result))
        mutate_nested_containers(result)
        response = {
            "input_unchanged": canonical(layers) == before,
            "ok": True,
            "result": response_result,
        }
    json.dump(response, sys.stdout, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()


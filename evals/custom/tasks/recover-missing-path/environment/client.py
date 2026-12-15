#!/usr/bin/env python3
"""Fixed RPC entrypoint for the profile service."""

import json
import sys

from service.api import handle_profile


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def main():
    request = json.load(sys.stdin)
    record = request["record"]
    before = canonical(record)
    try:
        result = handle_profile(record)
    except Exception as exc:
        response = {
            "error": {"type": type(exc).__name__},
            "input_unchanged": canonical(record) == before,
            "ok": False,
        }
    else:
        response = {
            "input_unchanged": canonical(record) == before,
            "ok": True,
            "result": result,
        }
    json.dump(response, sys.stdout, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()


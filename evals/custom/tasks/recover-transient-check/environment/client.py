#!/usr/bin/env python3
"""Fixed RPC adapter for endpoint selection."""

import json
import sys

from src.endpoints import choose_endpoint


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def main():
    request = json.load(sys.stdin)
    endpoints = request["endpoints"]
    before = canonical(endpoints)
    try:
        result = choose_endpoint(endpoints, request["start_index"])
    except Exception as exc:
        response = {
            "error": {"type": type(exc).__name__},
            "input_unchanged": canonical(endpoints) == before,
            "ok": False,
        }
    else:
        response = {
            "input_unchanged": canonical(endpoints) == before,
            "ok": True,
            "result": result,
        }
    json.dump(response, sys.stdout, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()


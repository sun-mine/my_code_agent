#!/usr/bin/env python3
"""Fixed JSON adapter for timeout conversion."""

import json
import sys

from src.timeouts import build_timeout_options


def snapshot(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def main():
    request = json.load(sys.stdin)
    before = snapshot(request)
    try:
        result = build_timeout_options(request["timeout_ms"])
    except Exception as exc:
        response = {
            "error": type(exc).__name__,
            "input_unchanged": snapshot(request) == before,
            "ok": False,
        }
    else:
        response = {
            "input_unchanged": snapshot(request) == before,
            "ok": True,
            "result": result,
        }
    json.dump(response, sys.stdout, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()

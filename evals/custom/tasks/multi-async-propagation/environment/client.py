#!/usr/bin/env python3
"""Fixed JSON adapter for the async pipeline."""

import asyncio
import json
import sys


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def main():
    request = json.load(sys.stdin)
    before = canonical_json(request)
    try:
        operation = request.get("op")
        if operation == "source":
            from asyncpipe.source import fetch_doubled

            result = asyncio.run(fetch_doubled(request.get("raw")))
        elif operation == "pipeline":
            from asyncpipe.pipeline import adjusted_value

            result = asyncio.run(adjusted_value(request.get("raw"), request.get("offset")))
        else:
            raise ValueError("unknown operation")
    except Exception as exc:
        response = {
            "error": type(exc).__name__,
            "input_unchanged": canonical_json(request) == before,
            "ok": False,
        }
    else:
        response = {
            "input_unchanged": canonical_json(request) == before,
            "ok": True,
            "result": result,
        }
    json.dump(response, sys.stdout, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()


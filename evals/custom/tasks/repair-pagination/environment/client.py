#!/usr/bin/env python3
"""Fixed JSON stdin/stdout adapter for the pagination helper."""

import json
import sys

from src.pagination import paginate


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def main():
    request = json.load(sys.stdin)
    items = request["items"]
    before = canonical_json(items)
    try:
        result = paginate(items, request["page"], request["page_size"])
    except Exception as exc:
        response = {
            "error": type(exc).__name__,
            "input_unchanged": canonical_json(items) == before,
            "ok": False,
        }
    else:
        response = {
            "input_unchanged": canonical_json(items) == before,
            "ok": True,
            "result": result,
        }
    json.dump(response, sys.stdout, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()

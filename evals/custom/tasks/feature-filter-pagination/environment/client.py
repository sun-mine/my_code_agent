#!/usr/bin/env python3
"""Fixed JSON adapter for item filtering and pagination."""

import json
import sys

from item_query import query_items


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def main():
    request = json.load(sys.stdin)
    before = canonical_json(request)
    try:
        result = query_items(
            request.get("items"),
            request.get("category"),
            request.get("max_price"),
            request.get("order"),
            request.get("page"),
            request.get("page_size"),
        )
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


#!/usr/bin/env python3
"""Fixed RPC adapter for cart summarization."""

import json
import sys


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def main():
    request = json.load(sys.stdin)
    payload = request
    before = canonical(payload)
    try:
        operation = request.get("op", "summarize_cart")
        if operation == "summarize_cart":
            from src.cart import summarize_cart

            payload = request["items"]
            before = canonical(payload)
            result = summarize_cart(payload)
        elif operation == "canonical_sku":
            from src.catalog import canonical_sku

            payload = request["sku"]
            before = canonical(payload)
            result = canonical_sku(payload)
        else:
            raise ValueError("unknown operation")
    except Exception as exc:
        response = {
            "error": {"type": type(exc).__name__},
            "input_unchanged": canonical(payload) == before,
            "ok": False,
        }
    else:
        response = {
            "input_unchanged": canonical(payload) == before,
            "ok": True,
            "result": result,
        }
    json.dump(response, sys.stdout, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()


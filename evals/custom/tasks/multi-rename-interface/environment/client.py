#!/usr/bin/env python3
"""Fixed JSON adapter for the pricing interface task."""

import json
import sys


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def main():
    request = json.load(sys.stdin)
    before = canonical_json(request)
    try:
        operation = request.get("op")
        if operation == "surface":
            import pricing.catalog as catalog

            result = {
                "has_lookup_price": callable(getattr(catalog, "lookup_price", None)),
                "has_unit_price": callable(getattr(catalog, "unit_price", None)),
            }
        elif operation == "price":
            import pricing.catalog as catalog

            result = catalog.unit_price(request.get("sku"))
        elif operation == "invoice":
            from pricing.invoice import total_cents

            result = total_cents(request.get("lines"))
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


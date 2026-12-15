#!/usr/bin/env python3
"""Fixed JSON adapter for slug generation."""

import json
import sys

from src.slug import slugify


def main():
    request = json.load(sys.stdin)
    try:
        result = slugify(request["title"], request["max_length"])
    except Exception as exc:
        response = {"error": {"type": type(exc).__name__}, "ok": False}
    else:
        response = {"ok": True, "result": result}
    json.dump(response, sys.stdout, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()


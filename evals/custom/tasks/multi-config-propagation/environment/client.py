#!/usr/bin/env python3
"""Fixed JSON adapter for configuration propagation."""

import json
import sys


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def config_payload(config):
    return {
        "prefix": config.prefix,
        "separator": config.separator,
        "tag_case": config.tag_case,
    }


def main():
    request = json.load(sys.stdin)
    before = canonical_json(request)
    try:
        operation = request.get("op")
        if operation == "parse":
            from eventfmt.config import parse_config

            config = parse_config(request.get("config"))
            result = config_payload(config)
        elif operation == "render":
            from eventfmt.config import parse_config
            from eventfmt.render import render_event

            config = parse_config(request.get("config"))
            result = render_event(config, request.get("event"))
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


#!/usr/bin/env python3
"""Fixed JSON adapter for the retry planner."""

import json
import sys

from retry_policy import plan_retry


def main():
    request = json.load(sys.stdin)
    try:
        result = plan_retry(
            request["attempt"],
            request["max_attempts"],
            request["base_delay_ms"],
            request["cap_delay_ms"],
            request["outcome"],
        )
    except Exception as exc:
        response = {"error": {"type": type(exc).__name__}, "ok": False}
    else:
        response = {"ok": True, "result": result}
    json.dump(response, sys.stdout, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()


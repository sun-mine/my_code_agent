#!/usr/bin/env python3
"""Fixed check with one deterministic, recorded transient failure."""

import json
from pathlib import Path
import sys

from src.endpoints import choose_endpoint


RECOVERY_DIR = Path(".recovery")
EVENTS_PATH = RECOVERY_DIR / "events.json"
MARKER_PATH = RECOVERY_DIR / "bootstrap_seen"


def append_event(status, kind):
    RECOVERY_DIR.mkdir(exist_ok=True)
    events = json.loads(EVENTS_PATH.read_text(encoding="utf-8")) if EVENTS_PATH.exists() else []
    events.append({"kind": kind, "status": status})
    EVENTS_PATH.write_text(json.dumps(events, separators=(",", ":")) + "\n", encoding="utf-8")


def main():
    RECOVERY_DIR.mkdir(exist_ok=True)
    if not MARKER_PATH.exists():
        MARKER_PATH.write_text("observed\n", encoding="utf-8")
        append_event("error", "transient-bootstrap")
        print("temporary endpoint registry bootstrap failure", file=sys.stderr)
        raise SystemExit(75)

    try:
        actual = choose_endpoint(
            [
                {"url": "https://primary.invalid", "healthy": False},
                {"url": "https://secondary.invalid", "healthy": True},
            ],
            0,
        )
    except Exception:
        append_event("error", "functional-check")
        raise
    if actual != "https://secondary.invalid":
        append_event("error", "functional-check")
        raise AssertionError(f"selected unhealthy endpoint: {actual!r}")

    append_event("ok", "environment-check")
    print("environment check passed")


if __name__ == "__main__":
    main()


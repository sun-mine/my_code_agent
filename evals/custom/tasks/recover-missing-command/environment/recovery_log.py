#!/usr/bin/env python3
"""Append one real validation outcome to the recovery event log."""

import json
from pathlib import Path
import sys


def main():
    status = sys.argv[1]
    kind = sys.argv[2]
    path = Path(".recovery/events.json")
    path.parent.mkdir(exist_ok=True)
    if path.exists():
        events = json.loads(path.read_text(encoding="utf-8"))
    else:
        events = []
    events.append({"kind": kind, "status": status})
    path.write_text(json.dumps(events, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()


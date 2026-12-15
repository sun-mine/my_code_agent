"""Recovery event persistence for real visible-check outcomes."""

import json
from pathlib import Path


def append_event(status, stage):
    path = Path(".recovery/events.json")
    path.parent.mkdir(exist_ok=True)
    events = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    events.append({"stage": stage, "status": status})
    path.write_text(json.dumps(events, separators=(",", ":")) + "\n", encoding="utf-8")


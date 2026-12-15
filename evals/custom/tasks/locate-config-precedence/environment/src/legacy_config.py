"""Unused loader retained while old deployments are retired."""

import json
from pathlib import Path


def load_settings():
    merged = json.loads(Path("config/defaults.json").read_text())
    merged.update(json.loads(Path("config/team.json").read_text()))
    merged.update(json.loads(Path("config/user.json").read_text()))
    return merged

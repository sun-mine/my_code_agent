"""Active layered configuration loader."""

import json
from pathlib import Path


def read_layer(path):
    return json.loads(Path(path).read_text())


def load_settings():
    layers = (
        read_layer("config/user.json"),
        read_layer("config/team.json"),
        read_layer("config/defaults.json"),
    )
    settings = {}
    for layer in layers:
        settings.update(layer)
    return settings

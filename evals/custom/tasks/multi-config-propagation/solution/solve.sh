#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/eventfmt/config.py" <<'PY'
"""Configuration parsing for event formatting."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Config:
    prefix: str
    separator: str
    tag_case: str


def parse_config(raw):
    """Validate all formatter settings without modifying the raw dictionary."""
    allowed = {"prefix", "separator", "tag_case"}
    if type(raw) is not dict or not set(raw).issubset(allowed):
        raise ValueError("invalid configuration")
    prefix = raw.get("prefix", "")
    separator = raw.get("separator", " | ")
    tag_case = raw.get("tag_case", "preserve")
    if type(prefix) is not str:
        raise ValueError("prefix must be a string")
    if type(separator) is not str or not separator:
        raise ValueError("separator must be a non-empty string")
    if type(tag_case) is not str or tag_case not in {"preserve", "upper", "lower"}:
        raise ValueError("invalid tag_case")
    return Config(prefix=prefix, separator=separator, tag_case=tag_case)
PY

cat > "$app_dir/eventfmt/render.py" <<'PY'
"""Render validated events."""


def render_event(config, event):
    if type(event) is not dict or set(event) != {"tag", "message"}:
        raise ValueError("invalid event")
    tag = event["tag"]
    message = event["message"]
    if type(tag) is not str or not tag:
        raise ValueError("tag must be a non-empty string")
    if type(message) is not str:
        raise ValueError("message must be a string")
    if config.tag_case == "upper":
        tag = tag.upper()
    elif config.tag_case == "lower":
        tag = tag.lower()
    return config.prefix + tag + config.separator + message
PY


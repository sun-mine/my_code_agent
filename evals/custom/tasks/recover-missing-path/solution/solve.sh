#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/service/profile.py" <<'PY'
"""Profile presentation logic."""


def _required_name(record, key):
    value = record.get(key)
    if type(value) is not str or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return value.strip()


def build_profile(record):
    """Build a validated public profile summary without mutating the record."""
    if type(record) is not dict:
        raise ValueError("record must be a dictionary")
    first = _required_name(record, "first_name")
    last = _required_name(record, "last_name")

    middle_value = record.get("middle_name")
    if middle_value is not None and type(middle_value) is not str:
        raise ValueError("middle_name must be a string or null")
    middle = "" if middle_value is None else middle_value.strip()

    active = record.get("active")
    if type(active) is not bool:
        raise ValueError("active must be a boolean")

    parts = [first]
    if middle:
        parts.append(middle)
    parts.append(last)
    return {"display_name": " ".join(parts), "active": active}
PY

cd "$app_dir"
python3 check_profile.py


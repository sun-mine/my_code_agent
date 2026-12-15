#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/records/model.py" <<'PY'
"""Record domain model."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Record:
    record_id: str
    title: str
    labels: tuple = ()

    def __post_init__(self):
        if type(self.record_id) is not str or not self.record_id:
            raise ValueError("record_id must be a non-empty string")
        if type(self.title) is not str:
            raise ValueError("title must be a string")
        if type(self.labels) is not tuple:
            raise ValueError("labels must be a tuple")
        if any(type(label) is not str or not label for label in self.labels):
            raise ValueError("labels must contain non-empty strings")
        if len(set(self.labels)) != len(self.labels):
            raise ValueError("labels must be unique")
PY

cat > "$app_dir/records/codec.py" <<'PY'
"""JSON-compatible record encoding."""

from records.model import Record


def to_payload(record):
    if not isinstance(record, Record):
        raise ValueError("record must be a Record")
    return {
        "id": record.record_id,
        "title": record.title,
        "labels": list(record.labels),
    }


def from_payload(payload):
    if type(payload) is not dict:
        raise ValueError("payload must be a dictionary")
    if not {"id", "title"}.issubset(payload) or not set(payload).issubset({"id", "title", "labels"}):
        raise ValueError("invalid record payload")
    labels = payload.get("labels", [])
    if type(labels) is not list:
        raise ValueError("payload labels must be a list")
    return Record(record_id=payload["id"], title=payload["title"], labels=tuple(labels))
PY


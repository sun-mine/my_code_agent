"""JSON-compatible record encoding."""

from records.model import Record


def to_payload(record):
    if not isinstance(record, Record):
        raise ValueError("record must be a Record")
    return {"id": record.record_id, "title": record.title}


def from_payload(payload):
    if type(payload) is not dict or set(payload) != {"id", "title"}:
        raise ValueError("invalid record payload")
    return Record(record_id=payload["id"], title=payload["title"])


#!/usr/bin/env python3
"""Fixed JSON adapter for record model and codec operations."""

import dataclasses
import json
import sys


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def request_record(request):
    from records.model import Record

    labels = request.get("labels", [])
    if type(labels) is list:
        labels = tuple(labels)
    return Record(record_id=request.get("id"), title=request.get("title"), labels=labels)


def record_payload(record):
    return {"id": record.record_id, "title": record.title, "labels": list(record.labels)}


def record_surface():
    from records.model import Record

    result = {
        "has_slots": "__slots__" in Record.__dict__,
        "is_dataclass": dataclasses.is_dataclass(Record),
    }
    record = Record(record_id="surface", title="Surface")
    try:
        record.title = "changed"
    except Exception as exc:
        result["assignment_error"] = type(exc).__name__
    else:
        result["assignment_error"] = None
    return result


def main():
    request = json.load(sys.stdin)
    before = canonical_json(request)
    try:
        operation = request.get("op")
        if operation == "surface":
            result = record_surface()
        elif operation == "model":
            result = record_payload(request_record(request))
        elif operation == "encode":
            from records.codec import to_payload

            result = to_payload(request_record(request))
        elif operation == "decode":
            from records.codec import from_payload

            result = record_payload(from_payload(request.get("payload")))
        elif operation == "roundtrip":
            from records.codec import from_payload, to_payload

            result = to_payload(from_payload(to_payload(request_record(request))))
        else:
            raise ValueError("unknown operation")
    except Exception as exc:
        response = {
            "error": type(exc).__name__,
            "input_unchanged": canonical_json(request) == before,
            "ok": False,
        }
    else:
        response = {
            "input_unchanged": canonical_json(request) == before,
            "ok": True,
            "result": result,
        }
    json.dump(response, sys.stdout, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()


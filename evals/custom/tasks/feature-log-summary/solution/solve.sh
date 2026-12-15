#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/log_summary.py" <<'PY'
"""Summaries for a fixed reporting day."""

from datetime import datetime
import re


REPORT_DATE = "2025-04-18"
LEVELS = ("DEBUG", "INFO", "WARN", "ERROR")
LINE_PATTERN = re.compile(
    r"(?P<timestamp>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z) "
    r"(?P<level>[A-Z]+) (?P<message>.*)"
)


def summarize_logs(lines):
    if type(lines) is not list:
        raise ValueError("lines must be a list")
    counts = {level: 0 for level in LEVELS}
    for line in lines:
        if type(line) is not str:
            raise ValueError("log lines must be strings")
        match = LINE_PATTERN.fullmatch(line)
        if match is None or match.group("level") not in counts:
            raise ValueError("invalid log line")
        try:
            datetime.strptime(match.group("timestamp"), "%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise ValueError("invalid log timestamp") from exc
        if match.group("timestamp")[:10] == REPORT_DATE:
            counts[match.group("level")] += 1
    return {"date": REPORT_DATE, "counts": counts, "total": sum(counts.values())}
PY


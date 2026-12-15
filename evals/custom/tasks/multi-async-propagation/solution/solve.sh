#!/bin/sh
set -eu

app_dir=${APP_DIR:-/app}
cat > "$app_dir/asyncpipe/source.py" <<'PY'
"""Asynchronous number source."""

import asyncio
import re


async def _read_number(raw):
    await asyncio.sleep(0)
    if type(raw) is not str:
        raise ValueError("raw value must be a string")
    text = raw.strip()
    if re.fullmatch(r"[+-]?[0-9]+", text) is None:
        raise ValueError("raw value is not an integer")
    return int(text)


async def fetch_doubled(raw):
    number = await _read_number(raw)
    return number * 2
PY

cat > "$app_dir/asyncpipe/pipeline.py" <<'PY'
"""Higher-level asynchronous calculations."""

from asyncpipe import source


async def adjusted_value(raw, offset):
    if type(offset) is not int:
        raise ValueError("offset must be an integer")
    doubled = await source.fetch_doubled(raw)
    return doubled + offset
PY


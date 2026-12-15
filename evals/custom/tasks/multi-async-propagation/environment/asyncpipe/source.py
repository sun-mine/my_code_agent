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
    number = _read_number(raw)
    return number * 2


"""Higher-level asynchronous calculations."""

from asyncpipe import source


async def adjusted_value(raw, offset):
    if type(offset) is not int:
        raise ValueError("offset must be an integer")
    doubled = source.fetch_doubled(raw)
    return doubled + offset

